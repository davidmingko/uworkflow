import sqlite3
from collections import deque
from ..core.node import Node

# Shared SQLite connection cache per database file
_connections = {}


def get_connection(db_file: str) -> sqlite3.Connection:
    """Return a shared sqlite3.Connection for *db_file*.

    Connections are cached per file so that multiple SQLiteInput or
    SQLiteOutput instances that operate on the same database share a
    single connection, improving efficiency when many nodes are
    instantiated.
    """
    if db_file not in _connections:
        conn = sqlite3.connect(db_file, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        _connections[db_file] = conn
    return _connections[db_file]


class SQLiteInput(Node):
    """Source node that reads rows from a SQLite table.

    Parameters
    ----------
    table: str
        Name of the table to read from.
    db_file: str, default ``data.db``
        Path to the SQLite database file.
    node_id: str | None
        Optional explicit node id.
    """

    def __init__(self, table: str, db_file: str = 'data.db', node_id=None):
        super().__init__(endpoints=['out'], node_id=node_id)
        self.table = table
        self.db_file = db_file
        self.conn = get_connection(self.db_file)
        self.cursor = self.conn.cursor()
        self.print(f'SQLiteInput for table {self.table} on {self.db_file}')

    def fetch(self, index):
        """Fetch a row by its primary‑key *index*.

        The method queries the configured table, injects a dictionary
        containing ``table``, ``index`` and ``row`` (a plain dict) into
        the ``out`` endpoint, and triggers a post.
        """
        sql = f'SELECT * FROM {self.table} WHERE index=?'
        self.cursor.execute(sql, (index,))
        row = self.cursor.fetchone()
        if row:
            data = {'table': self.table, 'index': index, 'row': dict(row)}
        else:
            data = {'table': self.table, 'index': index, 'row': None}
        self.inject('out', data)
        self.post()

    async def process(self):
        # The input node only emits data via ``fetch``.
        self.post()


# Backward compatibility: expose ``SQLiteInput`` as ``SQLiteSource`` if
# older code imports it under that name.
SQLiteSource = SQLiteInput
