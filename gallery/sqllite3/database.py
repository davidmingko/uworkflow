import atexit
import os
import sqlite3
import threading
from contextlib import contextmanager

from ..core.node import Node

IDLE_TIMEOUT_SECONDS = 30

_connections = {}
_connection_locks = {}
_commit_timers = {}
_generations = {}
_cache_lock = threading.RLock()


def _database_key(db_file: str) -> str:
    return os.path.abspath(os.fspath(db_file))


def get_connection(db_file: str) -> sqlite3.Connection:
    """Return the shared connection for a database file."""
    key = _database_key(db_file)
    with _cache_lock:
        connection = _connections.get(key)
        if connection is None:
            connection = sqlite3.connect(key, check_same_thread=False)
            connection.row_factory = sqlite3.Row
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
def _database_activity(db_file):
    key = _database_key(db_file)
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


class SQLiteInput(Node):
    """Source node that reads rows from a SQLite table."""

    def __init__(self, table: str, db_file: str = 'data.db', node_id=None):
        super().__init__(endpoints=['out'], node_id=node_id)
        self.table = table
        self.db_file = db_file
        self.db_conn = get_connection(self.db_file)
        self.cursor = self.db_conn.cursor()
        self.print(f'SQLiteInput for table {self.table} on {self.db_file}')

    def fetch(self, index):
        with _database_activity(self.db_file):
            sql = f'SELECT * FROM {self.table} WHERE "index"=?'
            self.cursor.execute(sql, (index,))
            row = self.cursor.fetchone()
            data = {
                'table': self.table,
                'index': index,
                'row': dict(row) if row else None,
            }
        self.inject('out', data)
        self.post()

    async def process(self):
        self.post()


SQLiteSource = SQLiteInput


class SQLiteOutput(Node):
    """Sink node that writes rows into a SQLite table."""

    def __init__(self, table: str, db_file: str = 'data.db', node_id=None):
        super().__init__(endpoints=['in'], node_id=node_id)
        self.table = table
        self.db_file = db_file
        self.db_conn = get_connection(self.db_file)
        self.cursor = self.db_conn.cursor()
        self.print(f'SQLiteOutput for table {self.table} on {self.db_file}')

    async def process(self):
        with _database_activity(self.db_file):
            while self.ep['in']:
                payload = self.ep['in'].popleft()
                index = payload.get('index')
                row = payload.get('row') or {}
                columns = ','.join(row.keys())
                placeholders = ','.join('?' for _ in row)
                sql = (
                    f'INSERT OR REPLACE INTO {self.table} '
                    f'("index",{columns}) VALUES (?,{placeholders})'
                )
                values = [index] + list(row.values())
                self.cursor.execute(sql, values)
                self.print(f'Inserted row into {self.table}: {payload}')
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
