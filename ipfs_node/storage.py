"""PostgreSQL storage; every node uses its own database."""
class PostgresStorage:
    def __init__(self, dsn: str):
        self.dsn = dsn

    def connect(self):
        import psycopg
        return psycopg.connect(self.dsn, connect_timeout=3)

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS blocks (cid TEXT PRIMARY KEY, data BYTEA NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS manifests (cid TEXT PRIMARY KEY, data BYTEA NOT NULL)")

    def get_block(self, cid: str) -> bytes | None:
        with self.connect() as conn:
            row = conn.execute("SELECT data FROM blocks WHERE cid = %s", (cid,)).fetchone()
            return bytes(row[0]) if row else None

    def get_manifest(self, cid: str) -> bytes | None:
        with self.connect() as conn:
            row = conn.execute("SELECT data FROM manifests WHERE cid = %s", (cid,)).fetchone()
            return bytes(row[0]) if row else None

    def put_block(self, cid: str, data: bytes) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO blocks (cid, data) VALUES (%s, %s) ON CONFLICT (cid) DO UPDATE SET data = EXCLUDED.data WHERE blocks.data IS DISTINCT FROM EXCLUDED.data", (cid, data))

    def put_manifest(self, cid: str, raw: bytes) -> None:
        # Called only after all referenced blocks have been committed.
        with self.connect() as conn:
            conn.execute("INSERT INTO manifests (cid, data) VALUES (%s, %s) ON CONFLICT (cid) DO UPDATE SET data = EXCLUDED.data WHERE manifests.data IS DISTINCT FROM EXCLUDED.data", (cid, raw))

    def list_manifests(self) -> list[str]:
        with self.connect() as conn:
            return [row[0] for row in conn.execute("SELECT cid FROM manifests ORDER BY cid").fetchall()]
