import atexit
import json
import os
import re
import threading
from contextlib import contextmanager
from importlib import import_module

from ..core.node import Node

IDLE_TIMEOUT_SECONDS = 30

_connections = {}
_connection_locks = {}
_commit_timers = {}
_generations = {}
_cache_lock = threading.RLock()


def _resolve_dsn(dsn: str | None) -> str:
    if dsn is None:
        dsn = os.getenv('DATABASE_URL')
    if not dsn:
        raise ValueError('Provide a PostgreSQL DSN or set the DATABASE_URL environment variable')
    return dsn


def _quote_table(table: str) -> str:
    if not isinstance(table, str):
        raise TypeError(f'Table name must be a string, got {type(table)}')
    parts = table.split('.')
    if any(not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', part) for part in parts):
        raise ValueError(f'Invalid PostgreSQL table name: {table!r}')
    return '.'.join(f'"{part}"' for part in parts)


def get_connection(dsn: str | None = None):
    """Return the shared psycopg connection for a PostgreSQL DSN."""
    key = _resolve_dsn(dsn)
    with _cache_lock:
        connection = _connections.get(key)
        if connection is None or connection.closed:
            try:
                psycopg = import_module('psycopg')
            except ImportError as exc:
                raise ImportError(
                    'PostgreSQL support requires psycopg 3; install it with '
                    '`pip install "psycopg[binary]"`.'
                ) from exc
            connection = psycopg.connect(key)
            _connections[key] = connection
            _connection_locks[key] = threading.RLock()
        return connection


def _schedule_commit(key):
    previous = _commit_timers.pop(key, None)
    if previous is not None:
        previous.cancel()

    generation = _generations.get(key, 0) + 1
    _generations[key] = generation
    timer = threading.Timer(
        IDLE_TIMEOUT_SECONDS,
        _commit_if_idle,
        args=(key, generation),
    )
    timer.daemon = True
    _commit_timers[key] = timer
    timer.start()


def _commit_if_idle(key, generation):
    with _cache_lock:
        connection_lock = _connection_locks.get(key)
    if connection_lock is None:
        return

    with connection_lock:
        with _cache_lock:
            if _generations.get(key) != generation:
                return
            connection = _connections.get(key)
            _commit_timers.pop(key, None)
            if connection is not None:
                connection.commit()


@contextmanager
def _database_activity(dsn):
    key = _resolve_dsn(dsn)
    connection = get_connection(key)
    connection_lock = _connection_locks[key]

    with connection_lock:
        with _cache_lock:
            timer = _commit_timers.pop(key, None)
            if timer is not None:
                timer.cancel()
            _generations[key] = _generations.get(key, 0) + 1
        try:
            yield connection
        except Exception:
            connection.rollback()
            raise
        finally:
            with _cache_lock:
                _schedule_commit(key)


def close_connections():
    with _cache_lock:
        for timer in _commit_timers.values():
            timer.cancel()
        _commit_timers.clear()
        connections = list(_connections.items())
        locks = dict(_connection_locks)
        for key in locks:
            _generations[key] = _generations.get(key, 0) + 1

    for key, connection in connections:
        with locks[key]:
            connection.commit()
            connection.close()

    with _cache_lock:
        for key, _ in connections:
            _connections.pop(key, None)
            _connection_locks.pop(key, None)
            _generations.pop(key, None)


atexit.register(close_connections)


class _PostgreSQLNode(Node):
    def __init__(self, table: str, dsn: str | None, endpoints: list[str], node_id=None):
        quoted_table = _quote_table(table)
        resolved_dsn = _resolve_dsn(dsn)
        super().__init__(endpoints=endpoints, node_id=node_id)
        self.table = table
        self._quoted_table = quoted_table
        self.dsn = resolved_dsn
        self._ensure_table()

    def _ensure_table(self):
        sql = (
            f'CREATE TABLE IF NOT EXISTS {self._quoted_table} '
            '("index" TEXT PRIMARY KEY, "row" JSONB NOT NULL)'
        )
        with _database_activity(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql)


class PostgreSQLInput(_PostgreSQLNode):
    """Source node that reads JSONB rows from a PostgreSQL table."""

    def __init__(self, table: str, dsn: str | None = None, node_id=None):
        super().__init__(table, dsn, endpoints=['out'], node_id=node_id)
        self.print(f'PostgreSQLInput for table {self.table}')

    def fetch(self, index: str):
        if not isinstance(index, str) or not index:
            raise ValueError('PostgreSQL row index must be a non-empty string')
        with _database_activity(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f'SELECT "row" FROM {self._quoted_table} WHERE "index" = %s',
                    (index,),
                )
                result = cursor.fetchone()
        self.inject('out', {
            'table': self.table,
            'index': index,
            'row': result[0] if result else None,
        })
        self.post()

    async def process(self):
        self.post()


PostgreSQLSource = PostgreSQLInput


class PostgreSQLOutput(_PostgreSQLNode):
    """Sink node that upserts JSONB rows into a PostgreSQL table."""

    def __init__(self, table: str, dsn: str | None = None, node_id=None):
        super().__init__(table, dsn, endpoints=['in'], node_id=node_id)
        self.print(f'PostgreSQLOutput for table {self.table}')

    async def process(self):
        sql = (
            f'INSERT INTO {self._quoted_table} ("index", "row") '
            'VALUES (%s, %s::jsonb) '
            'ON CONFLICT ("index") DO UPDATE SET "row" = EXCLUDED."row"'
        )
        entries = list(self.ep['in'])
        with _database_activity(self.dsn) as connection:
            with connection.cursor() as cursor:
                for payload in entries:
                    if not isinstance(payload, dict):
                        raise TypeError(f'PostgreSQL output expects dict payloads, got {type(payload)}')
                    index = payload.get('index')
                    row = payload.get('row')
                    if not isinstance(index, str) or not index:
                        raise ValueError('PostgreSQL output requires a non-empty string "index"')
                    if not isinstance(row, dict):
                        raise TypeError('PostgreSQL output requires "row" to be a dict')
                    cursor.execute(sql, (index, json.dumps(row)))
                    self.print(f'Upserted row into {self.table}: {index}')
        self.ep['in'].clear()
        self.post()


PostgreSQLSink = PostgreSQLOutput

__all__ = [
    'PostgreSQLInput',
    'PostgreSQLSource',
    'PostgreSQLOutput',
    'PostgreSQLSink',
    'get_connection',
    'close_connections',
]
