"""Durable non-production script previews, never editorial revisions or approvals."""
from contextlib import closing
import json
import logging
import sqlite3
from threading import Event, Thread
from uuid import uuid4

from app.editorial_local_writer import draft_script, load_policy, IncompleteModelResponse
from app.editorial_research import validate_dossier
from app.editorial_script_quality import duration_bounds, duration_gap, quality_findings
from app.editorial_store import Conflict
from app.editorial_verification import (MAX_CORRECTIONS, InvalidCorrectionResponse,
                                        correct_script, expand_preview, review_and_correct)
from app.editorial_workflow import Stage, fingerprint


def build_preview(title, research, writer, minutes, digest):
    """Generate and review in memory without granting any approval."""
    try:
        script = draft_script(title, research, writer, writer.model, minutes, digest, preview=True)
    except IncompleteModelResponse as exc:
        raise IncompleteModelResponse(f"Initial writing: {exc}") from exc
    policy = load_policy()
    reports = []
    remaining = MAX_CORRECTIONS
    gap = duration_gap(script, policy)
    if gap and callable(getattr(writer, "structured", None)):
        # Repair measurable length before spending a model call auditing a draft
        # already known to be out of range. Share the existing correction budget.
        remaining -= 1
        findings = quality_findings(script, policy)
        actual, lower, _ = duration_bounds(script, policy)
        try:
            revised = (expand_preview(research, script, writer, policy) if actual < lower
                       else correct_script(research, script, findings, writer, preview=True))
        except (InvalidCorrectionResponse, IncompleteModelResponse) as exc:
            logging.getLogger(__name__).warning("Invalid duration repair; retaining initial preview: %s", exc)
        else:
            if duration_gap(revised, policy) < gap:
                reports.append({"digest": fingerprint(script), "findings": findings})
                script = revised
            else:
                logging.getLogger(__name__).warning("Duration repair did not improve the preview word count")
    script, reviewed = review_and_correct(research, script, writer, corrections=remaining, preview=True)
    reports.extend(reviewed)
    return {"research_digest": digest, "script": script,
            "review": "attention" if any(f["severity"] == "blocking" for f in reports[-1]["findings"]) else "reviewed",
            "passes": reports}


class PreviewWorker:
    def __init__(self, path, store, writer):
        self.path, self.store, self.writer = path, store, writer
        self.stop = Event()
        with closing(self.connect()) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS preview_job (
                id TEXT PRIMARY KEY, episode TEXT NOT NULL, version INTEGER NOT NULL,
                research_digest TEXT NOT NULL, minutes INTEGER NOT NULL,
                status TEXT NOT NULL, detail TEXT NOT NULL, result TEXT)""")
            conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS preview_active
                ON preview_job(episode) WHERE status IN ('queued','running')""")

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def records(self, episode):
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM preview_job WHERE episode=? ORDER BY rowid DESC", (episode,))]

    def enqueue(self, key, version, minutes):
        if self.writer is None:
            raise ValueError("Configure a local model first")
        if not 2 <= minutes <= 60:
            raise ValueError("Target must be 2–60 minutes")
        episode, state, payloads = self.store.get(key)
        revision = state.current(Stage.RESEARCH)
        if episode["version"] != version or revision is None:
            raise Conflict("Reload a current research dossier")
        validate_dossier(payloads["research"])
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM preview_job WHERE episode=? AND status IN ('queued','running')", (key,)).fetchone():
                raise ValueError("Preview already queued or running")
            job = uuid4().hex
            conn.execute("INSERT INTO preview_job VALUES (?,?,?,?,?,'queued','',NULL)",
                         (job, key, version, revision.digest, minutes))
        return job

    def tick(self):
        if self.writer is None:
            return False
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM preview_job WHERE status='running'").fetchone():
                return False
            row = conn.execute("SELECT * FROM preview_job WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
            if row is None:
                return False
            job = dict(row)
            conn.execute("UPDATE preview_job SET status='running' WHERE id=?", (job["id"],))
        status, detail, result = "completed", "", None
        try:
            episode, state, payloads = self.store.get(job["episode"])
            revision = state.current(Stage.RESEARCH)
            if episode["version"] != job["version"] or revision is None or revision.digest != job["research_digest"]:
                raise Conflict("Research changed before preview")
            research = payloads["research"]
            package = build_preview(episode["title"], research, self.writer, job["minutes"], revision.digest)
            current, latest, _ = self.store.get(job["episode"])
            if current["version"] != job["version"] or latest.current(Stage.RESEARCH) != revision:
                raise Conflict("Episode changed during preview")
            result = json.dumps(package, ensure_ascii=False)
        except Conflict as exc:
            status, detail = "stale", str(exc)
        except Exception as exc:
            status, detail = "failed", str(exc)[:500]
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE preview_job SET status=?,detail=?,result=? WHERE id=?",
                         (status, detail, result, job["id"]))
        return True

    def start(self):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE preview_job SET status='interrupted' WHERE status='running'")
        def worker():
            while not self.stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logging.getLogger(__name__).exception("Preview tick failed")
                self.stop.wait(2)
        thread = Thread(target=worker, daemon=True, name="editorial-preview")
        thread.start()
        return thread
