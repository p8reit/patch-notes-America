"""Persist read-only QA reports for completed production links."""
from contextlib import closing
import json
import logging
import sqlite3
from threading import Event,Thread

from app.editorial_audio_qa import inspect_render


class QAWorker:
    def __init__(self,path,workspace,output,canonicalize,inspect=inspect_render):
        self.path,self.workspace,self.output=path,workspace,output
        self.canonicalize,self.inspect=canonicalize,inspect
        self.stop=Event()
        with closing(self.connect()) as conn,conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS qa_report (
                episode TEXT NOT NULL, revision INTEGER NOT NULL, job_id TEXT NOT NULL,
                status TEXT NOT NULL, report TEXT, detail TEXT NOT NULL,
                PRIMARY KEY(episode,revision,job_id))""")

    def connect(self):
        conn=sqlite3.connect(self.path,timeout=10)
        conn.row_factory=sqlite3.Row
        return conn

    def records(self,episode):
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM qa_report WHERE episode=? ORDER BY revision DESC",(episode,))]

    def tick(self):
        for episode,state,payloads in self.workspace.store.list():
            for link in self.workspace.render.records(episode["id"]):
                if link["status"]!="complete" or not link["job_id"]:
                    continue
                key=(episode["id"],link["revision"],link["job_id"])
                with closing(self.connect()) as conn,conn:
                    if not conn.execute("INSERT OR IGNORE INTO qa_report VALUES (?,?,?,'running',NULL,'')",key).rowcount:
                        continue
                status,report,detail="failed",None,""
                try:
                    result=self.inspect(self.output,link,episode,state,payloads,self.canonicalize)
                    status,report=result["status"],json.dumps(result,ensure_ascii=False,allow_nan=False)
                except Exception as exc:
                    detail=str(exc)[:500]
                with closing(self.connect()) as conn,conn:
                    conn.execute("UPDATE qa_report SET status=?,report=?,detail=? WHERE episode=? AND revision=? AND job_id=?",
                                 (status,report,detail,*key))
                return True
        return False

    def retry(self,episode,revision,job):
        with closing(self.connect()) as conn,conn:
            if not conn.execute("DELETE FROM qa_report WHERE episode=? AND revision=? AND job_id=? AND status IN ('failed','interrupted')",
                                (episode,revision,job)).rowcount:
                raise ValueError("Only failed or interrupted QA can be retried")

    def start(self):
        with closing(self.connect()) as conn,conn:
            conn.execute("UPDATE qa_report SET status='interrupted' WHERE status='running'")
        def worker():
            while not self.stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logging.getLogger(__name__).exception("Editorial audio QA tick failed")
                self.stop.wait(10)
        thread=Thread(target=worker,daemon=True,name="editorial-audio-qa")
        thread.start()
        return thread
