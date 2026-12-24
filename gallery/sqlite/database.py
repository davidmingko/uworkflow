import atexit
import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager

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


class _SQLiteNode(Node):
    def __init__(
        self,
        table: str,
        db_file: str | os.PathLike[str],
        endpoints: list[str],
        node_id=None,
    ):
        self._quoted_table = _quote_table(table)
        self.table = table
        self.db_file = _database_key(db_file)
        super().__init__(endpoints=endpoints, node_id=node_id)
        self._ensure_table()

    def _ensure_table(self):
        sql = (
            f'CREATE TABLE IF NOT EXISTS {self._quoted_table} '
            '("index" TEXT PRIMARY KEY, "row" TEXT NOT NULL)'
        )
        with _database_activity(self.db_file) as connection:
            connection.execute(sql)


class SQLiteInput(_SQLiteNode):
    """Source node that reads JSON rows from a SQLite table."""

    def __init__(
        self,
        table: str,
        db_file: str | os.PathLike[str] = 'data.db',
        node_id=None,
    ):
        super().__init__(table, db_file, endpoints=['out'], node_id=node_id)
        self.print(f'SQLiteInput for table {self.table} on {self.db_file}')

    def fetch(self, index: str):
        row = self.read(index)
        self.inject('out', {
            'table': self.table,
            'index': index,
            'row': row,
        })
        self.post()

    def read(self, index: str):
        if not isinstance(index, str) or not index:
            raise ValueError('SQLite row index must be a non-empty string')
        with _database_activity(self.db_file) as connection:
            result = connection.execute(
                f'SELECT "row" FROM {self._quoted_table} WHERE "index" = ?',
                (index,),
            ).fetchone()
        return json.loads(result['row']) if result else None

    def read_all(self):
        with _database_activity(self.db_file) as connection:
            results = connection.execute(
                f'SELECT "index", "row" FROM {self._quoted_table} ORDER BY "index"'
            ).fetchall()
        return [
            {'index': result['index'], 'row': json.loads(result['row'])}
            for result in results
        ]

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
    ):
        super().__init__(table, db_file, endpoints=['in'], node_id=node_id)
        self.print(f'SQLiteOutput for table {self.table} on {self.db_file}')

    def delete(self, index: str) -> bool:
        if not isinstance(index, str) or not index:
            raise ValueError('SQLite row index must be a non-empty string')
        with _database_activity(self.db_file) as connection:
            cursor = connection.execute(
                f'DELETE FROM {self._quoted_table} WHERE "index" = ?',
                (index,),
            )
            return cursor.rowcount > 0

    async def process(self):
        sql = (
            f'INSERT INTO {self._quoted_table} ("index", "row") VALUES (?, ?) '
            'ON CONFLICT("index") DO UPDATE SET "row" = excluded."row"'
        )
        entries = list(self.ep['in'])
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
                self.print(f'Upserted row into {self.table}: {index}')
        self.ep['in'].clear()
        self.post()


SQLiteSink = SQLiteOutput

__all__ = [
    'SQLiteInput',
    'SQLiteSource',
    'SQLiteOutput',
    'SQLiteSink',
    'get_connection',
    'close_connections',
]
