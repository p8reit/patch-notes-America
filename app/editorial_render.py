"""Opt-in handoff of an approved editorial revision to the existing renderer.

Ambiguous submissions are never automatically retried. The renderer owns
its manifests, audio, queue, and recovery; the editorial ledger owns linkage.
"""
import asyncio
from datetime import datetime, timezone
from contextlib import closing
import json
import logging
import re
import sqlite3
from threading import Event, Thread

from app.editorial_workflow import Stage


def prepare_submission(episode, state, payloads, hosts, reference_exists):
    if not state.approved(Stage.RESEARCH) or not state.approved(Stage.SCRIPT):
        raise ValueError("Research and script approval required")
    script = payloads["script"]
    name = script.get("host", "Wade Mercer")
    matches = [host for host in hosts if host.get("name") == name]
    if len(matches) != 1:
        raise ValueError("Approved host must match exactly one configured profile")
    host = matches[0]
    if not host.get("id") or not host.get("voice"):
        raise ValueError("Host voice configuration missing")
    if host.get("reference_audio_path") and not reference_exists(host):
        raise ValueError("Host reference recording missing; refusing fallback")
    for field in ("transcript", "cold_open"):
        if not isinstance(script.get(field), str) or not script[field].strip():
            raise ValueError("Approved script requires transcript and cold open")
    image = script.get("image_prompt", "")
    if not isinstance(image, str) or len(image) > 2000:
        raise ValueError("Invalid artwork prompt")
    return dict(title=episode["title"], script=script["transcript"],
                hosts_json=json.dumps([host]), performance_json="",
                image_prompt=image, intro_lines=script["cold_open"],
                intro_overlap=False, intro_music_volume=0.25, intro_track=None,
                saved_episode_id="", omit_saved_intro=True)


class RenderWorker:
    def __init__(self, path, workspace, submit, status, hosts, reference_exists, loop, reconcile=None):
        self.path, self.workspace = path, workspace
        self.submit, self.status, self.hosts = submit, status, hosts
        self.reference_exists, self.loop = reference_exists, loop
        self.stop = Event()
        self.reconcile = reconcile
        with closing(self.connect()) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS render_policy (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL)")
            conn.execute("INSERT OR IGNORE INTO render_policy VALUES (1,0)")
            conn.execute("""CREATE TABLE IF NOT EXISTS render_link (
                episode TEXT NOT NULL, revision INTEGER NOT NULL, digest TEXT NOT NULL,
                status TEXT NOT NULL, job_id TEXT UNIQUE, detail TEXT NOT NULL,
                PRIMARY KEY(episode,revision))""")

            conn.execute("""CREATE TABLE IF NOT EXISTS render_intent (
                episode TEXT NOT NULL, revision INTEGER NOT NULL,
                request TEXT NOT NULL, created TEXT NOT NULL,
                PRIMARY KEY(episode,revision))""")

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def enabled(self):
        with closing(self.connect()) as conn:
            return bool(conn.execute("SELECT enabled FROM render_policy WHERE id=1").fetchone()[0])

    def configure(self, enabled):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE render_policy SET enabled=? WHERE id=1",(int(bool(enabled)),))

    def records(self, episode_id):
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM render_link WHERE episode=? ORDER BY revision DESC",(episode_id,))]

    def _update(self, episode, revision, status, detail="", job_id=None):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE render_link SET status=?, detail=?, job_id=COALESCE(?,job_id) WHERE episode=? AND revision=?",
                         (status,detail,job_id,episode,revision))

    def tick(self):
        if not self.enabled():
            return False
        # Serialize browser actions against the approval snapshot and admission.
        # Do not hold the browser lock during the asynchronous renderer call.
        with self.workspace.mutation_lock:
            for episode,state,payloads in self.workspace.store.list():
                key=episode["id"]
                revision=state.current(Stage.SCRIPT)
                if revision is None or not state.approved(Stage.SCRIPT) or self.workspace.feedback.pending(key):
                    continue
                if not self.workspace.verification.ready(key,revision):
                    continue
                existing=self.records(key)
                if any(r["revision"]==revision.number or r["status"] in ("submitting","uncertain")
                       for r in existing):
                    continue
                try:
                    request=prepare_submission(episode,state,payloads,self.hosts(),self.reference_exists)
                    status,detail="submitting",""
                except Exception as exc:
                    status,detail="blocked",str(exc)[:500]
                with closing(self.connect()) as conn,conn:
                    conn.execute("BEGIN IMMEDIATE")
                    if not conn.execute("SELECT enabled FROM render_policy WHERE id=1").fetchone()[0]:
                        return False
                    if not conn.execute("INSERT OR IGNORE INTO render_link VALUES (?,?,?,?,NULL,?)",
                                        (key,revision.number,revision.digest,status,detail)).rowcount:
                        continue
                    if status=="submitting":
                        conn.execute("INSERT INTO render_intent VALUES (?,?,?,?)",
                                     (key,revision.number,json.dumps(request,ensure_ascii=False),
                                      datetime.now(timezone.utc).isoformat()))
                break
            else:
                return False
        if status=="blocked":
            return True
        try:
            # The approved snapshot is frozen. A later edit does not authorize
            # publication of this render, nor does it replace its input.
            result=asyncio.run_coroutine_threadsafe(self.submit(**request),self.loop).result()
            job_id=result.get("job_id")
            if not isinstance(job_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]+",job_id):
                raise ValueError("Renderer returned no usable job identifier")
            self._update(key,revision.number,"submitted",job_id=job_id)
        except Exception as exc:
            self._update(key,revision.number,"uncertain",
                         "Inspect existing render jobs before any retry: "+type(exc).__name__)
        return True

    def reconcile_uncertain(self,episode,revision):
        """Only an explicit operator action can adopt a uniquely matching job."""
        if self.reconcile is None:
            raise ValueError("Reconciliation unavailable")
        with closing(self.connect()) as conn:
            link=conn.execute("SELECT * FROM render_link WHERE episode=? AND revision=?",
                              (episode,revision)).fetchone()
            intent=conn.execute("SELECT * FROM render_intent WHERE episode=? AND revision=?",
                                (episode,revision)).fetchone()
        if link is None or link["status"]!="uncertain" or intent is None:
            raise ValueError("Uncertain submission with retained intent required")
        candidates=self.reconcile(json.loads(intent["request"]),intent["created"])
        if len(candidates)!=1:
            raise ValueError(f"Found {len(candidates)} matching jobs; no automatic adoption or retry")
        job=candidates[0]
        if not re.fullmatch(r"[A-Za-z0-9_-]+",job):
            raise ValueError("Invalid production job ID")
        with closing(self.connect()) as conn,conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM render_link WHERE job_id=?",(job,)).fetchone():
                raise ValueError("Production job already linked")
            if not conn.execute("UPDATE render_link SET job_id=?,status='submitted',detail='Operator requested reconciliation' WHERE episode=? AND revision=? AND status='uncertain'",
                                (job,episode,revision)).rowcount:
                raise ValueError("Submission changed during reconciliation")
        return job

    def retry_blocked(self,episode,revision):
        with closing(self.connect()) as conn,conn:
            if not conn.execute("DELETE FROM render_link WHERE episode=? AND revision=? AND status='blocked'",
                                (episode,revision)).rowcount:
                raise ValueError("Only pre-submission validation failures may be retried")

    def refresh(self):
        with closing(self.connect()) as conn:
            rows=[dict(row) for row in conn.execute("SELECT * FROM render_link WHERE job_id IS NOT NULL AND status IN ('submitted','queued','running')")]
        for row in rows:
            try:
                job=asyncio.run_coroutine_threadsafe(self.status(row["job_id"]),self.loop).result()
                status=job.get("status")
                if status not in ("queued","running","complete","completed","failed","cancelled"):
                    continue
                progress=job.get("progress",{})
                detail=f'{progress.get("complete",0)}/{progress.get("total",0)} chunks'
                self._update(row["episode"],row["revision"],status,detail)
            except Exception:
                logging.getLogger(__name__).warning("Render status unavailable for linked job")

    def start(self):
        with closing(self.connect()) as conn,conn:
            conn.execute("UPDATE render_link SET status='uncertain',detail='Interrupted submission: inspect renderer before retry' WHERE status='submitting'")
        def worker():
            while not self.stop.is_set():
                try:
                    self.refresh()
                    if not self.stop.is_set():
                        self.tick()
                except Exception:
                    logging.getLogger(__name__).exception("Editorial render tick failed")
                self.stop.wait(10)
        thread=Thread(target=worker,daemon=True,name="editorial-render")
        thread.start()
        return thread
