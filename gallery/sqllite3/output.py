import sqlite3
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


class SQLiteOutput(Node):
    """Sink node that writes rows into a SQLite table.

    Parameters
    ----------
    table: str
        Name of the table to write to.
    db_file: str, default ``data.db``
        Path to the SQLite database file.
    node_id: str | None
        Optional explicit node id.
    """

    def __init__(self, table: str, db_file: str = 'data.db', node_id=None):
        super().__init__(endpoints=['in'], node_id=node_id)
        self.table = table
        self.db_file = db_file
        self.conn = get_connection(self.db_file)
        self.cursor = self.conn.cursor()
        self.print(f'SQLiteOutput for table {self.table} on {self.db_file}')

    async def process(self):
        """Consume rows from the ``in`` endpoint and insert them.

        Each payload is expected to be a mapping containing at least
        ``index`` and ``row`` keys.  ``index`` is bound as the primary
        key, and ``row`` is a mapping of column names to values.
        """
        # Drain the ``in`` queue and write rows.
        while self.ep['in']:
            payload = self.ep['in'].popleft()
            index = payload.get('index')
            row = payload.get('row') or {}
            columns = ",".join(row.keys())
            placeholders = ",".join(["?" for _ in row])
            sql = f"INSERT OR REPLACE INTO {self.table} (index,{columns}) VALUES (?,{placeholders})"
            values = [index] + list(row.values())
            try:
                self.cursor.execute(sql, values)
                self.conn.commit()
                self.print(f'Inserted row into {self.table}: {payload}')
            except Exception as exc:
                self.print(f'Failed to insert into {self.table}: {exc}')

        # After processing, forward any data that may be attached to the
        # ``out`` endpoint if downstream nodes expect it.  In many
        # designs the output node is terminal, but the framework allows
        # for further chaining.
        self.post()


# Backward compatibility: expose ``SQLiteOutput`` as ``SQLiteSink`` if
# older code imports it under that name.
SQLiteSink = SQLiteOutput
