"""Durable local writing queue. No production render integration."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone, timedelta
import logging
from pathlib import Path
import sqlite3
from threading import Event, Thread
from zoneinfo import ZoneInfo
from uuid import uuid4

from app.editorial_local_writer import generate_script
from app.editorial_workflow import Stage
from app.editorial_store import Conflict

EASTERN = ZoneInfo("America/New_York")


def scheduled_time(value: str) -> float:
    """Empty means now; reject ambiguous or nonexistent Eastern wall times."""
    if not value:
        return datetime.now(timezone.utc).timestamp()
    naive = datetime.fromisoformat(value)
    if naive.tzinfo is not None:
        raise ValueError("Enter an Eastern local date and time")
    candidates = set()
    for fold in (0, 1):
        local = naive.replace(tzinfo=EASTERN, fold=fold)
        stamp = local.timestamp()
        if datetime.fromtimestamp(stamp, EASTERN).replace(tzinfo=None) == naive:
            candidates.add(stamp)
    if len(candidates) != 1:
        raise ValueError("Choose an unambiguous Eastern time outside the DST transition")
    return candidates.pop()


def next_window(now: float, weekdays: str, clock: str) -> float:
    """Next allowed Eastern start, or now if today's window has opened.

    DST transition times that cannot be resolved are skipped.
    """
    local = datetime.fromtimestamp(now, EASTERN)
    days = {int(day) for day in weekdays.split(",")}
    for offset in range(8):
        day = local.date() + timedelta(days=offset)
        if day.weekday() not in days:
            continue
        try:
            due = scheduled_time(f"{day.isoformat()}T{clock}")
        except ValueError:
            continue
        return max(now, due)
    raise ValueError("No valid writing window in the next eight days")


class WritingQueue:
    def __init__(self, path: Path, store, writer):
        self.path, self.store, self.writer = Path(path), store, writer
        self.stop = Event()
        self.thread = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS writing_job (
                id TEXT PRIMARY KEY, episode TEXT NOT NULL, version INTEGER NOT NULL,
                model TEXT NOT NULL, minutes INTEGER NOT NULL, due REAL NOT NULL,
                status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
            )""")
            conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_active_job
                ON writing_job(episode) WHERE status IN ('queued','running')""")

            conn.execute("""CREATE TABLE IF NOT EXISTS writing_policy (
                id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL,
                weekdays TEXT NOT NULL, clock TEXT NOT NULL, minutes INTEGER NOT NULL
            )""")
            conn.execute("INSERT OR IGNORE INTO writing_policy VALUES (1,0,'0,2,4','04:00',25)")

    def policy(self):
        with self.transaction() as conn:
            return dict(conn.execute("SELECT * FROM writing_policy WHERE id=1").fetchone())

    def configure(self, enabled, weekdays, clock, minutes):
        days = sorted(set(int(day) for day in weekdays))
        if not days or any(day not in range(7) for day in days):
            raise ValueError("Select valid weekdays")
        parsed = datetime.strptime(clock, "%H:%M")
        if not 2 <= minutes <= 60:
            raise ValueError("Target must be 2–60 minutes")
        with self.transaction() as conn:
            conn.execute("UPDATE writing_policy SET enabled=?,weekdays=?,clock=?,minutes=? WHERE id=1",
                         (int(bool(enabled)), ",".join(map(str,days)), parsed.strftime("%H:%M"), minutes))

    def reconcile(self, now=None):
        """Queue each approved, unwritten episode once per editorial version.

        Existing manual jobs, cancellations and failures are never overridden.
        """
        if self.writer is None:
            return 0
        policy = self.policy()
        if not policy["enabled"]:
            return 0
        instant = scheduled_time("") if now is None else now
        due = next_window(instant, policy["weekdays"], policy["clock"])
        count = 0
        for episode, state, _ in self.store.list():
            if not state.approved(Stage.RESEARCH) or state.current(Stage.SCRIPT) is not None:
                continue
            with self.transaction() as conn:
                # Read the policy again to avoid admitting jobs after disable.
                current = dict(conn.execute("SELECT * FROM writing_policy WHERE id=1").fetchone())
                if current != policy:
                    return count
                existing = conn.execute("""SELECT 1 FROM writing_job WHERE episode=?
                    AND (version=? OR status IN ('queued','running'))""",
                    (episode["id"], episode["version"])).fetchone()
                if existing:
                    continue
                conn.execute("INSERT INTO writing_job VALUES (?,?,?,?,?,?,'queued','')",
                    (uuid4().hex,episode["id"],episode["version"],self.writer.model,policy["minutes"],due))
                count += 1
        return count

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def enqueue(self, episode_id, version, minutes=25, due=None):
        if self.writer is None:
            raise ValueError("Configure a local writer first")
        if not 2 <= minutes <= 60:
            raise ValueError("Target must be 2–60 minutes")
        episode, state, _ = self.store.get(episode_id)
        if episode["version"] != version or not state.approved(Stage.RESEARCH):
            raise Conflict("Research approval or episode revision changed")
        with self.transaction() as conn:
            existing = conn.execute("SELECT * FROM writing_job WHERE episode=? AND status IN ('queued','running')",
                                    (episode_id,)).fetchone()
            if existing:
                if existing["status"] == "running":
                    raise ValueError("A writing job is already running")
                conn.execute("UPDATE writing_job SET version=?,model=?,minutes=?,due=? WHERE id=?",
                             (version,self.writer.model,minutes,due if due is not None else scheduled_time(""),existing["id"]))
                return existing["id"]
            key = uuid4().hex
            conn.execute("INSERT INTO writing_job VALUES (?,?,?,?,?,?,'queued','')",
                         (key,episode_id,version,self.writer.model,minutes,due if due is not None else scheduled_time("")))
            return key

    def list(self):
        with self.transaction() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM writing_job ORDER BY due DESC,id")]

    def cancel(self, key):
        with self.transaction() as conn:
            if not conn.execute("UPDATE writing_job SET status='cancelled' WHERE id=? AND status='queued'",(key,)).rowcount:
                raise ValueError("Only queued jobs can be cancelled")

    def run_once(self, now=None):
        if self.writer is None:
            return False
        with self.transaction() as conn:
            if conn.execute("SELECT 1 FROM writing_job WHERE status='running'").fetchone():
                return False
            row = conn.execute("SELECT * FROM writing_job WHERE status='queued' AND due<=? ORDER BY due,id LIMIT 1",
                               (scheduled_time("") if now is None else now,)).fetchone()
            if row is None:
                return False
            job = dict(row)
            conn.execute("UPDATE writing_job SET status='running' WHERE id=?",(job["id"],))
        status, detail = "completed", ""
        try:
            if job["model"] != self.writer.model:
                raise ValueError("Configured model changed; schedule again")
            generate_script(self.store, job["episode"], job["version"], self.writer, job["model"], job["minutes"])
        except Conflict as exc:
            status, detail = "stale", str(exc)
        except Exception as exc:
            status, detail = "failed", str(exc)[:500]
        with self.transaction() as conn:
            conn.execute("UPDATE writing_job SET status=?,detail=? WHERE id=?",(status,detail,job["id"]))
        return True

    def recover(self):
        # A crash may occur after saving a script but before recording completion.
        # Never automatically rerun an interrupted job and overwrite the result.
        with self.transaction() as conn:
            conn.execute("UPDATE writing_job SET status='interrupted',detail='Inspect episode before rescheduling' WHERE status='running'")

    def start(self):
        self.recover()
        def worker():
            while not self.stop.is_set():
                try:
                    self.reconcile()
                    self.run_once()
                except Exception:
                    logging.getLogger(__name__).exception("Editorial scheduler tick failed")
                self.stop.wait(2)
        self.thread = Thread(target=worker, daemon=True, name="editorial-writing")
        self.thread.start()
        return self.thread
