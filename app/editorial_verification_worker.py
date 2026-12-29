"""Persist verification results for exact script revisions."""
from contextlib import closing
import json
import sqlite3
import logging
from time import monotonic
from app import editorial_progress
from threading import Event, Thread

from app.editorial_verification import verify_episode
from app.editorial_workflow import Stage


class VerificationWorker:
    def __init__(self,path,store,writer):
        self.path,self.store,self.writer=path,store,writer
        self.stop=Event()
        self._live = None
        self.skip_episode=lambda episode_id: False
        with closing(self.connect()) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS verification_policy (id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL)")
            conn.execute("INSERT OR IGNORE INTO verification_policy VALUES (1,0)")
            conn.execute("""CREATE TABLE IF NOT EXISTS verification_job (
                episode TEXT NOT NULL, revision INTEGER NOT NULL, status TEXT NOT NULL,
                report TEXT, detail TEXT NOT NULL, PRIMARY KEY(episode,revision))""")

    def progress(self, episode, revision):
        live = self._live
        if live and live[:2] == (episode, revision):
            _, _, started, updated, fields = live
            now = monotonic()
            return dict(fields, elapsed=int(now-started), sinceUpdate=int(now-updated))

    def connect(self):
        conn=sqlite3.connect(self.path,timeout=10)
        conn.row_factory=sqlite3.Row
        return conn

    def enabled(self):
        with closing(self.connect()) as conn:
            return bool(conn.execute("SELECT enabled FROM verification_policy WHERE id=1").fetchone()[0])

    def configure(self,enabled):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE verification_policy SET enabled=? WHERE id=1",(int(bool(enabled)),))

    def records(self):
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM verification_job ORDER BY rowid DESC")]

    def ready(self,episode_id,revision):
        """Browser readiness requires the exact current revision and a clean report."""
        with closing(self.connect()) as conn:
            row=conn.execute("SELECT * FROM verification_job WHERE episode=? AND revision=?",
                             (episode_id,revision.number)).fetchone()
        if row is None or row["status"]!="reviewed" or not row["report"]:
            return False
        report=json.loads(row["report"])
        return report.get("script_revision")==revision.number and report.get("script_digest")==revision.digest

    def retry(self,episode_id,revision):
        with closing(self.connect()) as conn,conn:
            if not conn.execute("DELETE FROM verification_job WHERE episode=? AND revision=? AND status IN ('failed','interrupted')",
                                (episode_id,revision)).rowcount:
                raise ValueError("Only failed or interrupted reviews can be retried")

    def tick(self):
        if self.writer is None or not self.enabled():
            return False
        for episode,state,_ in self.store.list():
            revision=state.current(Stage.SCRIPT)
            if revision is None or state.approved(Stage.SCRIPT) or self.skip_episode(episode["id"]):
                continue
            with closing(self.connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                if not conn.execute("SELECT enabled FROM verification_policy WHERE id=1").fetchone()[0]:
                    return False
                if not conn.execute("INSERT OR IGNORE INTO verification_job VALUES (?,?,'running',NULL,'')",
                                    (episode["id"],revision.number)).rowcount:
                    continue
            status,report,detail="failed",None,""
            started = monotonic()
            fields = {"stage": "preparing"}

            def update(changes):
                fields.update(changes)
                self._live = (episode["id"], revision.number, started, monotonic(), fields.copy())

            update({})
            token = editorial_progress.observe(update)
            try:
                result=verify_episode(self.store,episode["id"],episode["version"],self.writer,self.writer.model)
                status,report=result["status"],json.dumps(result,ensure_ascii=False)
            except Exception as exc:
                detail=str(exc)[:500]
            finally:
                editorial_progress.reset(token)
                self._live = None
            with closing(self.connect()) as conn, conn:
                conn.execute("UPDATE verification_job SET status=?,report=?,detail=? WHERE episode=? AND revision=?",
                             (status,report,detail,episode["id"],revision.number))
                # Mark the final corrected revision as handled too; do not restart the correction budget.
                if report:
                    final=result["script_revision"]
                    conn.execute("INSERT OR IGNORE INTO verification_job VALUES (?,?,?,?,?)",
                                 (episode["id"],final,status,report,detail))
            return True
        return False

    def start(self):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE verification_job SET status='interrupted' WHERE status='running'")
        def worker():
            while not self.stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logging.getLogger(__name__).exception("Verification tick failed")
                self.stop.wait(30)
        thread = Thread(target=worker,daemon=True,name="editorial-verification")
        thread.start()
        return thread
