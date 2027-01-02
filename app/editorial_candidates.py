"""Independent candidate inbox; never modifies existing editorial episode storage."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import sqlite3

from app.editorial_discovery import Candidate, article_url


class CandidateConflict(ValueError):
    """Candidate changed since the operator reviewed it."""


def now():
    return datetime.now(timezone.utc).isoformat()


class CandidateInbox:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def transaction(self, write=False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def initialize(self):
        with self.transaction(True) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise RuntimeError("Unsupported candidate database version")
            if version == 0:
                conn.execute("""CREATE TABLE IF NOT EXISTS candidate (
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('new','selected','dismissed')),
                    version INTEGER NOT NULL, first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL
                )""")
                conn.execute("PRAGMA user_version=1")

    @staticmethod
    def _record(row):
        result = dict(row)
        result["payload"] = json.loads(result["payload"])
        return result

    def ingest(self, candidates: list[dict]) -> int:
        """Update discovery metadata without resetting editorial decisions."""
        with self.transaction(True) as conn:
            for item in candidates:
                candidate = Candidate(**item)
                url = article_url(candidate.url)
                if url != candidate.url or sha256(url.encode()).hexdigest()[:24] != candidate.id:
                    raise ValueError("Candidate URL and ID do not match")
                if not isinstance(candidate.title, str) or not candidate.title.strip():
                    raise ValueError("Candidate title is required")
                payload = json.dumps(item, sort_keys=True, ensure_ascii=False, allow_nan=False)
                stamp = now()
                conn.execute("""INSERT INTO candidate VALUES (?,?,'new',0,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                    version=candidate.version + CASE WHEN candidate.payload != excluded.payload THEN 1 ELSE 0 END,
                    payload=excluded.payload, last_seen=excluded.last_seen""",
                    (candidate.id, payload, stamp, stamp))
        return len(candidates)

    def list(self, status=None):
        with self.transaction() as conn:
            if status is None:
                rows = conn.execute("SELECT * FROM candidate ORDER BY first_seen DESC,id")
            else:
                rows = conn.execute("SELECT * FROM candidate WHERE status=? ORDER BY first_seen DESC,id", (status,))
            return [self._record(row) for row in rows]

    def decide(self, key: str, status: str, expected_version: int):
        if status not in ("new", "selected", "dismissed"):
            raise ValueError("Invalid candidate status")
        with self.transaction(True) as conn:
            row = conn.execute("SELECT * FROM candidate WHERE id=?", (key,)).fetchone()
            if row is None:
                raise KeyError(key)
            if row["version"] != expected_version:
                raise CandidateConflict("Candidate changed; reload before deciding")
            if row["status"] != status:
                conn.execute("UPDATE candidate SET status=?,version=version+1 WHERE id=?", (status,key))
            return self._record(conn.execute("SELECT * FROM candidate WHERE id=?", (key,)).fetchone())
