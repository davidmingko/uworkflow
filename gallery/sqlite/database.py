import atexit
import json
import os
import re
import sqlite3
import threading
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from typing import Any

from ..core.node import LogSource, Node

_connections: dict[str, '_SQLiteConnection'] = {}
_connection_locks: dict[str, threading.RLock] = {}
_cache_lock = threading.RLock()
_sqlite_log = LogSource('SQLite')


class _SQLActivity:
    def __init__(self, logger: LogSource, operation: str, details: dict):
        self.logger = logger
        self.operation = operation
        self.details = details
        self.statements: list[str] = []

    def log_sql(self, sql: str):
        self.statements.append(sql)
        self.logger.log('debug', f'{self.operation}: executing SQL',
                        dict(self.details, sql=sql))


class _SQLiteCursor(sqlite3.Cursor):
    def _log_sql(self, sql: str):
        connection = self.connection
        if isinstance(connection, _SQLiteConnection):
            connection._log_sql(sql)

    def execute(self, sql, parameters=(), /):
        self._log_sql(sql)
        return super().execute(sql, parameters)

    def executemany(self, sql, parameters, /):
        self._log_sql(sql)
        return super().executemany(sql, parameters)

    def executescript(self, sql, /):
        self._log_sql(sql)
        return super().executescript(sql)


class _SQLiteConnection(sqlite3.Connection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._activity: _SQLActivity | None = None

    def _log_sql(self, sql: str):
        if self._activity is not None:
            self._activity.log_sql(sql)

    def execute(self, sql, parameters=(), /):
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, parameters, /):
        return self.cursor().executemany(sql, parameters)

    def executescript(self, sql, /):
        return self.cursor().executescript(sql)

    def cursor(self, factory=_SQLiteCursor):
        return super().cursor(factory)


def _database_key(db_file: str | os.PathLike[str]) -> str:
    path = os.fspath(db_file)
    return path if path == ':memory:' else os.path.abspath(path)


def _quote_table(table: str) -> str:
    if not isinstance(table, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', table):
        raise ValueError(f'Invalid SQLite table name: {table!r}')
    return f'"{table}"'


def get_connection(db_file: str | os.PathLike[str]) -> _SQLiteConnection:
    """Return the shared connection for a SQLite database file."""
    key = _database_key(db_file)
    with _cache_lock:
        connection = _connections.get(key)
        if connection is None:
            connection = sqlite3.connect(key, check_same_thread=False, factory=_SQLiteConnection)
            connection.row_factory = sqlite3.Row
            _connections[key] = connection
            _connection_locks[key] = threading.RLock()
        return connection


@contextmanager
def _database_activity(
    db_file: str | os.PathLike[str], logger: LogSource | None = None, *,
    operation: str = 'database activity', tables: tuple[str, ...] = (),
):
    key = _database_key(db_file)
    logger = logger if logger is not None else _sqlite_log
    details = {'database': key, 'operation': operation, 'tables': list(tables)}
    logger.log('debug', f'{operation}: activity started', details)
    try:
        connection = get_connection(key)
    except Exception as error:
        logger.log_exception(f'{operation}: connection failed', error, details)
        raise
    connection_lock = _connection_locks[key]

    with connection_lock:
        activity = _SQLActivity(logger, operation, details)
        previous_activity = connection._activity
        connection._activity = activity
        try:
            try:
                yield connection
                had_transaction = connection.in_transaction
                connection.commit()
            except Exception as error:
                context = dict(details, statements=activity.statements)
                try:
                    connection.rollback()
                except Exception as rollback_error:
                    logger.log_exception(f'{operation}: rollback failed', rollback_error, context)
                    raise
                logger.log_exception(f'{operation}: activity failed; rollback requested', error, context)
                raise
            else:
                context = dict(details, statements=activity.statements)
                if had_transaction:
                    try:
                        logger.log('info', f'{operation}: committed', context)
                    except Exception as error:
                        raise RuntimeError('SQLite transaction committed, but logging failed') from error
                else:
                    logger.log('debug', f'{operation}: completed', context)
        finally:
            connection._activity = previous_activity


def close_connections():
    with _cache_lock:
        connections = list(_connections.items())
        locks = dict(_connection_locks)

    for key, connection in connections:
        with locks[key]:
            connection.close()

    with _cache_lock:
        for key, _ in connections:
            _connections.pop(key, None)
            _connection_locks.pop(key, None)


atexit.register(close_connections)


class SQLiteTable:
    """Synchronous JSON-row storage for one SQLite table."""

    def __init__(self, table: str, db_file: str | os.PathLike[str]):
        self._quoted_table = _quote_table(table)
        self.table = table
        self.db_file = _database_key(db_file)
        self._logger: LogSource = _sqlite_log
        self._ensure_table()

    def _ensure_table(self):
        sql = (
            f'CREATE TABLE IF NOT EXISTS {self._quoted_table} '
            '("index" TEXT PRIMARY KEY, "row" TEXT NOT NULL)'
        )
        with _database_activity(self.db_file, self._logger, operation='ensure table', tables=(self.table,)) as connection:
            connection.execute(sql)

    def read(self, index: str) -> dict[str, Any] | None:
        if not isinstance(index, str) or not index:
            raise ValueError('SQLite row index must be a non-empty string')
        with _database_activity(self.db_file, self._logger, operation='read', tables=(self.table,)) as connection:
            result = connection.execute(
                f'SELECT "row" FROM {self._quoted_table} WHERE "index" = ?',
                (index,),
            ).fetchone()
        return json.loads(result['row']) if result else None

    def read_all(self) -> list[dict[str, Any]]:
        with _database_activity(self.db_file, self._logger, operation='read all', tables=(self.table,)) as connection:
            results = connection.execute(
                f'SELECT "index", "row" FROM {self._quoted_table} ORDER BY "index"'
            ).fetchall()
        return [
            {'index': result['index'], 'row': json.loads(result['row'])}
            for result in results
        ]

    def upsert(self, index: str, row: dict[str, Any]) -> None:
        self.upsert_many([{'index': index, 'row': row}])

    def upsert_many(self, entries: Iterable[dict[str, Any]]) -> None:
        sql = (
            f'INSERT INTO {self._quoted_table} ("index", "row") VALUES (?, ?) '
            'ON CONFLICT("index") DO UPDATE SET "row" = excluded."row"'
        )
        with _database_activity(self.db_file, self._logger, operation='upsert', tables=(self.table,)) as connection:
            for payload in entries:
                if not isinstance(payload, dict):
                    raise TypeError(
                        f'SQLite output expects dict payloads, got {type(payload)}'
                    )
                index = payload.get('index')
                row = payload.get('row')
                if not isinstance(index, str) or not index:
                    raise ValueError('SQLite output requires a non-empty string "index"')
                if not isinstance(row, dict):
                    raise TypeError('SQLite output requires "row" to be a dict')
                connection.execute(sql, (index, json.dumps(row)))

    def delete(self, index: str) -> bool:
        if not isinstance(index, str) or not index:
            raise ValueError('SQLite row index must be a non-empty string')
        with _database_activity(self.db_file, self._logger, operation='delete', tables=(self.table,)) as connection:
            cursor = connection.execute(
                f'DELETE FROM {self._quoted_table} WHERE "index" = ?',
                (index,),
            )
            return cursor.rowcount > 0

    @staticmethod
    @contextmanager
    def transaction(tables: Mapping[str, 'SQLiteTable']):
        """Access tables in one database within a single atomic transaction."""
        if not tables or any(not isinstance(table, SQLiteTable) for table in tables.values()):
            raise TypeError('SQLite transactions require SQLiteTable instances')
        databases = {table.db_file for table in tables.values()}
        if len(databases) != 1:
            raise ValueError('SQLite transaction tables must use the same database')
        logger = next(iter(tables.values()))._logger
        with _database_activity(next(iter(databases)), logger, operation='transaction',
                                tables=tuple(table.table for table in tables.values())) as connection:
            connection.execute('BEGIN IMMEDIATE')
            yield {
                name: _SQLiteTransactionTable(connection, table)
                for name, table in tables.items()
            }


class _SQLiteTransactionTable:
    def __init__(self, connection: _SQLiteConnection, table: SQLiteTable):
        self.connection = connection
        self.quoted_table = table._quoted_table

    def read(self, index: str) -> dict[str, Any] | None:
        result = self.connection.execute(
            f'SELECT "row" FROM {self.quoted_table} WHERE "index" = ?', (index,)
        ).fetchone()
        return json.loads(result['row']) if result else None

    def upsert(self, index: str, row: dict[str, Any]) -> None:
        self.connection.execute(
            f'INSERT INTO {self.quoted_table} ("index", "row") VALUES (?, ?) '
            'ON CONFLICT("index") DO UPDATE SET "row" = excluded."row"',
            (index, json.dumps(row)),
        )

    def delete(self, index: str) -> bool:
        cursor = self.connection.execute(
            f'DELETE FROM {self.quoted_table} WHERE "index" = ?', (index,)
        )
        return cursor.rowcount > 0


class _SQLiteNode(Node):
    def __init__(
        self,
        table: str,
        db_file: str | os.PathLike[str],
        endpoints: list[str],
        node_id=None,
        name=None,
    ):
        self.store = SQLiteTable(table, db_file)
        self.table = self.store.table
        self.db_file = self.store.db_file
        super().__init__(name=name, endpoints=endpoints, node_id=node_id)
        self.store._logger = self


class SQLiteInput(_SQLiteNode):
    """Source node that reads JSON rows from a SQLite table."""

    def __init__(
        self,
        table: str,
        db_file: str | os.PathLike[str] = 'data.db',
        node_id=None,
        name=None,
    ):
        super().__init__(table, db_file, endpoints=['out'], node_id=node_id, name=name)
        self.log('info', f'{self.name}: SQLite input ready', {'table': self.table, 'database': self.db_file})

    def fetch(self, index: str):
        row = self.read(index)
        self.inject('out', {
            'table': self.table,
            'index': index,
            'row': row,
        })
        self.post()

    def read(self, index: str):
        return self.store.read(index)

    def read_all(self):
        return self.store.read_all()

    async def process(self):
        self.post()


SQLiteSource = SQLiteInput


class SQLiteOutput(_SQLiteNode):
    """Sink node that upserts JSON rows into a SQLite table."""

    def __init__(
        self,
        table: str,
        db_file: str | os.PathLike[str] = 'data.db',
        node_id=None,
        name=None,
    ):
        super().__init__(table, db_file, endpoints=['in'], node_id=node_id, name=name)
        self.log('info', f'{self.name}: SQLite output ready', {'table': self.table, 'database': self.db_file})

    def delete(self, index: str) -> bool:
        return self.store.delete(index)

    def upsert(self, index: str, row: dict):
        self.store.upsert(index, row)
        self.log('info', f'{self.name}: Upserted SQLite row', {'table': self.table, 'index': index, 'row': row})

    async def process(self):
        entries = list(self.ep['in'])
        self.store.upsert_many(entries)
        for payload in entries:
            self.log('info', f'{self.name}: Upserted SQLite row', {'table': self.table, **payload})
        self.ep['in'].clear()
        self.post()


SQLiteSink = SQLiteOutput

__all__ = [
    'SQLiteInput',
    'SQLiteSource',
    'SQLiteOutput',
    'SQLiteSink',
    'SQLiteTable',
    'get_connection',
    'close_connections',
]
