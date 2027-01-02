"""SQLite editorial records, independent of legacy episode and render files."""
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from app.editorial_workflow import EditorialWorkflow, Stage, Revision, Approval


class Conflict(ValueError):
    """The caller reviewed an older version of the episode."""


def now():
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
CREATE TABLE IF NOT EXISTS editorial_episode (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS editorial_event (
    episode_id TEXT NOT NULL REFERENCES editorial_episode(id),
    version INTEGER NOT NULL, kind TEXT NOT NULL, stage TEXT NOT NULL,
    payload TEXT NOT NULL, reviewer TEXT, created_at TEXT NOT NULL,
    PRIMARY KEY (episode_id, version)
);
"""


class EditorialStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def _connection(self, write=False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self):
        with self._connection(write=True) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise RuntimeError("Unsupported editorial database version")
            if version == 0:
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute("PRAGMA user_version=1")

            conn.execute("""CREATE TABLE IF NOT EXISTS editorial_origin (
                origin TEXT PRIMARY KEY, episode_id TEXT NOT NULL UNIQUE
                    REFERENCES editorial_episode(id))""")

    def create_from_origin(self, origin, title):
        """Atomically bind a stable discovery identity to one episode."""
        title = title.strip()
        if not origin or len(origin) > 200 or not title or len(title) > 500:
            raise ValueError("Valid origin and title required")
        with self._connection(write=True) as conn:
            existing = conn.execute("SELECT episode_id FROM editorial_origin WHERE origin=?", (origin,)).fetchone()
            if existing:
                return self._read(conn, existing["episode_id"])
            episode_id = uuid4().hex
            conn.execute("INSERT INTO editorial_episode(id,title,created_at) VALUES (?,?,?)",
                         (episode_id,title,now()))
            conn.execute("INSERT INTO editorial_origin VALUES (?,?)",(origin,episode_id))
            return self._read(conn,episode_id)

    def origin_for(self, episode_id):
        """Read a stable source identity without creating or changing an episode."""
        with self._connection() as conn:
            row = conn.execute("SELECT origin FROM editorial_origin WHERE episode_id=?",
                               (episode_id,)).fetchone()
            return row["origin"] if row else None

    def create(self, title):
        title = title.strip()
        if not title or len(title) > 500:
            raise ValueError("Title must contain 1–500 characters")
        episode_id = uuid4().hex
        with self._connection(write=True) as conn:
            conn.execute("INSERT INTO editorial_episode(id,title,created_at) VALUES (?,?,?)",
                         (episode_id, title, now()))
            return self._read(conn, episode_id)

    def _read(self, conn, episode_id):
        episode = conn.execute("SELECT * FROM editorial_episode WHERE id=?", (episode_id,)).fetchone()
        if episode is None:
            raise KeyError(episode_id)
        events = conn.execute(
            "SELECT * FROM editorial_event WHERE episode_id=? ORDER BY version", (episode_id,)
        ).fetchall()
        state = EditorialWorkflow()
        payloads = {}
        for event in events:
            stage = Stage(event["stage"])
            payload = json.loads(event["payload"])
            if event["kind"] == "revision":
                state = state.revise(stage, payload)
                payloads = {r.stage.value: payloads[r.stage.value] for r in state.revisions
                            if r.stage != stage}
                payloads[stage.value] = payload
            elif event["kind"] == "approval":
                expected = Revision(stage, payload["digest"], payload["number"])
                state = state.approve(stage, expected, event["reviewer"])
            else:
                raise RuntimeError("Unknown editorial event")
        return dict(episode), state, payloads

    def get(self, episode_id):
        with self._connection() as conn:
            return self._read(conn, episode_id)

    def list(self):
        with self._connection() as conn:
            ids = conn.execute("SELECT id FROM editorial_episode ORDER BY created_at DESC").fetchall()
            return [self._read(conn, row["id"]) for row in ids]

    def history(self, episode_id):
        with self._connection() as conn:
            self._read(conn, episode_id)
            return [dict(row) for row in conn.execute(
                "SELECT * FROM editorial_event WHERE episode_id=? ORDER BY version", (episode_id,)
            )]

    def _append(self, conn, episode, kind, stage, payload, reviewer=None):
        version = episode["version"] + 1
        conn.execute("INSERT INTO editorial_event VALUES (?,?,?,?,?,?,?)",
                     (episode["id"], version, kind, stage.value,
                      json.dumps(payload, ensure_ascii=False, allow_nan=False), reviewer, now()))
        conn.execute("UPDATE editorial_episode SET version=? WHERE id=?", (version, episode["id"]))

    def revise(self, episode_id, stage, payload, expected_version):
        with self._connection(write=True) as conn:
            episode, state, _ = self._read(conn, episode_id)
            if episode["version"] != expected_version:
                raise Conflict("Episode changed; reload before editing")
            if state.revise(stage, payload) is not state:
                self._append(conn, episode, "revision", stage, payload)
            return self._read(conn, episode_id)

    def approve(self, episode_id, stage, expected, reviewer, expected_version):
        with self._connection(write=True) as conn:
            episode, state, _ = self._read(conn, episode_id)
            if episode["version"] != expected_version:
                raise Conflict("Episode changed; reload before approving")
            if state.approve(stage, expected, reviewer) is not state:
                self._append(conn, episode, "approval", stage,
                             {"digest": expected.digest, "number": expected.number}, reviewer.strip())
            return self._read(conn, episode_id)


def snapshot(record):
    episode, state, payloads = record
    return {**episode, "revisions": [asdict(r) for r in state.revisions],
            "approvals": [asdict(a) for a in state.approvals],
            "payloads": payloads, "next_review": state.next_review,
            "release_approved": state.release_approved}
