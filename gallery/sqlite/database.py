import atexit
import json
import os
import re
import sqlite3
import threading
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from typing import Any

from ..core.node import Node

_connections: dict[str, sqlite3.Connection] = {}
_connection_locks: dict[str, threading.RLock] = {}
_cache_lock = threading.RLock()


def _database_key(db_file: str | os.PathLike[str]) -> str:
    path = os.fspath(db_file)
    return path if path == ':memory:' else os.path.abspath(path)


def _quote_table(table: str) -> str:
    if not isinstance(table, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', table):
        raise ValueError(f'Invalid SQLite table name: {table!r}')
    return f'"{table}"'


def get_connection(db_file: str | os.PathLike[str]) -> sqlite3.Connection:
    """Return the shared connection for a SQLite database file."""
    key = _database_key(db_file)
    with _cache_lock:
        connection = _connections.get(key)
        if connection is None:
            connection = sqlite3.connect(key, check_same_thread=False)
            connection.row_factory = sqlite3.Row
            _connections[key] = connection
            _connection_locks[key] = threading.RLock()
        return connection


@contextmanager
def _database_activity(db_file: str | os.PathLike[str]):
    key = _database_key(db_file)
    connection = get_connection(key)
    connection_lock = _connection_locks[key]

    with connection_lock:
        try:
            yield connection
        except Exception:
            connection.rollback()
            raise
        else:
            connection.commit()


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
        self._ensure_table()

    def _ensure_table(self):
        sql = (
            f'CREATE TABLE IF NOT EXISTS {self._quoted_table} '
            '("index" TEXT PRIMARY KEY, "row" TEXT NOT NULL)'
        )
        with _database_activity(self.db_file) as connection:
            connection.execute(sql)

    def read(self, index: str) -> dict[str, Any] | None:
        if not isinstance(index, str) or not index:
            raise ValueError('SQLite row index must be a non-empty string')
        with _database_activity(self.db_file) as connection:
            result = connection.execute(
                f'SELECT "row" FROM {self._quoted_table} WHERE "index" = ?',
                (index,),
            ).fetchone()
        return json.loads(result['row']) if result else None

    def read_all(self) -> list[dict[str, Any]]:
        with _database_activity(self.db_file) as connection:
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
        with _database_activity(self.db_file) as connection:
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
        with _database_activity(self.db_file) as connection:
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
        with _database_activity(next(iter(databases))) as connection:
            connection.execute('BEGIN IMMEDIATE')
            yield {
                name: _SQLiteTransactionTable(connection, table)
                for name, table in tables.items()
            }


class _SQLiteTransactionTable:
    def __init__(self, connection: sqlite3.Connection, table: SQLiteTable):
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
