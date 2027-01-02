"""Persistent candidate evidence cache with bounded batch collection."""
from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3
from threading import Event, Thread
import logging

from app.editorial_article import collect_article
from app.editorial_scheduler import scheduled_time


class EvidenceWorker:
    def __init__(self,path,inbox,collect=collect_article):
        self.path,self.inbox,self.collect = path,inbox,collect
        self.stop = Event()
        with closing(self.connect()) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS evidence_policy (
                id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL)""")
            conn.execute("INSERT OR IGNORE INTO evidence_policy VALUES (1,0)")
            conn.execute("""CREATE TABLE IF NOT EXISTS candidate_evidence (
                candidate TEXT PRIMARY KEY, status TEXT NOT NULL, source TEXT,
                detail TEXT NOT NULL, updated REAL NOT NULL)""")

    def connect(self):
        conn = sqlite3.connect(self.path,timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def enabled(self):
        with closing(self.connect()) as conn:
            return bool(conn.execute("SELECT enabled FROM evidence_policy WHERE id=1").fetchone()[0])

    def configure(self, enabled):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE evidence_policy SET enabled=? WHERE id=1",(int(bool(enabled)),))

    def records(self):
        with closing(self.connect()) as conn:
            return {row["candidate"]:dict(row) for row in conn.execute("SELECT * FROM candidate_evidence")}

    def tick(self,now=None):
        if not self.enabled():
            return False
        stamp = scheduled_time("") if now is None else now
        records = self.records()
        # Only selected candidates are fetched. Selection remains an editorial decision.
        for item in self.inbox.list("selected"):
            key = item["id"]
            if key in records:
                continue
            with closing(self.connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                if not conn.execute("SELECT enabled FROM evidence_policy WHERE id=1").fetchone()[0]:
                    return False
                if not conn.execute("INSERT OR IGNORE INTO candidate_evidence VALUES (?,'running',NULL,'',?)",(key,stamp)).rowcount:
                    continue
            status,source,detail = "completed",None,""
            try:
                source = json.dumps(self.collect(item["payload"],now=datetime.fromtimestamp(stamp,timezone.utc)),ensure_ascii=False)
            except Exception as exc:
                status,detail = "failed",str(exc)[:500]
            with closing(self.connect()) as conn, conn:
                conn.execute("UPDATE candidate_evidence SET status=?,source=?,detail=?,updated=? WHERE candidate=?",
                             (status,source,detail,stamp,key))
            return True
        return False

    def retry(self,key):
        with closing(self.connect()) as conn, conn:
            if not conn.execute("DELETE FROM candidate_evidence WHERE candidate=? AND status IN ('failed','interrupted')",(key,)).rowcount:
                raise ValueError("Only failed or interrupted evidence collection can be retried")

    def start(self):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE candidate_evidence SET status='interrupted' WHERE status='running'")
        def worker():
            while not self.stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logging.getLogger(__name__).exception("Evidence collection tick failed")
                self.stop.wait(30)
        thread = Thread(target=worker,daemon=True,name="editorial-evidence")
        thread.start()
        return thread
