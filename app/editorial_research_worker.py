"""Automatically prepare unapproved dossiers from selected story evidence."""
from contextlib import closing
import json
import logging
import sqlite3
from threading import Event, Thread
from urllib.parse import urlsplit

from app.editorial_local_writer import generate_research
from app.editorial_workflow import Stage


class ResearchWorker:
    def __init__(self,path,inbox,evidence,store,writer):
        self.path,self.inbox,self.evidence,self.store,self.writer = path,inbox,evidence,store,writer
        self.stop = Event()
        with closing(self.connect()) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS research_policy (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL)")
            conn.execute("INSERT OR IGNORE INTO research_policy VALUES (1,0)")
            conn.execute("""CREATE TABLE IF NOT EXISTS research_job (
                origin TEXT PRIMARY KEY, episode TEXT NOT NULL, status TEXT NOT NULL,
                detail TEXT NOT NULL)""")

    def connect(self):
        conn = sqlite3.connect(self.path,timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def enabled(self):
        with closing(self.connect()) as conn:
            return bool(conn.execute("SELECT enabled FROM research_policy WHERE id=1").fetchone()[0])

    def configure(self,enabled):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE research_policy SET enabled=? WHERE id=1",(int(bool(enabled)),))

    def history(self):
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM research_job ORDER BY rowid DESC")]

    def tick(self):
        if self.writer is None or not self.enabled():
            return False
        evidence = self.evidence.records()
        with self.inbox.transaction() as conn:
            groups = [dict(row) for row in conn.execute("SELECT * FROM story_selection_run ORDER BY day,anchor")]
            candidates = {row["id"]:self.inbox._record(row) for row in conn.execute("SELECT * FROM candidate")}
        existing = {row["origin"] for row in self.history()}
        for group in groups:
            origin = "story:" + group["anchor"]
            if origin in existing:
                continue
            ids = json.loads(group["members"])
            if any(key not in candidates or candidates[key]["status"]!="selected" for key in ids):
                continue
            records = [evidence.get(key) for key in ids]
            if any(row is None or row["status"]=="running" for row in records):
                continue
            sources = [json.loads(row["source"]) for row in records if row["status"]=="completed" and row["source"]]
            # Bound prompt size and prefer distinct hostnames, not a claim of independence.
            distinct = {}
            for source in sources:
                distinct.setdefault(urlsplit(source["url"]).hostname,source)
            if len(distinct)<2:
                continue
            sources = list(distinct.values())[:4]
            episode,state,_ = self.store.create_from_origin(origin,candidates[group["anchor"]]["payload"]["title"])
            with closing(self.connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                if not conn.execute("SELECT enabled FROM research_policy WHERE id=1").fetchone()[0]:
                    return False
                if not conn.execute("INSERT OR IGNORE INTO research_job VALUES (?,?,'running','')",(origin,episode["id"])).rowcount:
                    continue
            status,detail = "completed",""
            try:
                if state.current(Stage.RESEARCH) is None:
                    generate_research(self.store,episode["id"],episode["version"],sources,self.writer,self.writer.model)
                else:
                    detail = "Existing research preserved"
            except Exception as exc:
                status,detail = "failed",str(exc)[:500]
            with closing(self.connect()) as conn, conn:
                conn.execute("UPDATE research_job SET status=?,detail=? WHERE origin=?",(status,detail,origin))
            return True
        return False

    def retry(self,origin):
        with closing(self.connect()) as conn, conn:
            if not conn.execute("DELETE FROM research_job WHERE origin=? AND status IN ('failed','interrupted')",(origin,)).rowcount:
                raise ValueError("Only failed or interrupted research can be retried")

    def start(self):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE research_job SET status='interrupted' WHERE status='running'")
        def worker():
            while not self.stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logging.getLogger(__name__).exception("Research tick failed")
                self.stop.wait(30)
        thread = Thread(target=worker,daemon=True,name="editorial-research")
        thread.start()
        return thread
