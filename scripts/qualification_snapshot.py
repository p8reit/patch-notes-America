"""Read only a current editorial revision. No Workspace, writers or queue startup."""
from contextlib import contextmanager, closing
import json
from pathlib import Path
import re
import sqlite3
import sys
from time import time


@contextmanager
def reader(root, name):
    path = root / (name + ".sqlite3")
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(name)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        yield db


def classify(detail):
    # Never propagate free text from stored errors into a report.
    if "Quoted script sentence belongs to another passage" in detail:
        match = re.search(r"not (p[0-9]+);", detail)
        return dict(kind="quotation", passage=match[1] if match else None)
    if "length limit" in detail:
        counts = dict(re.findall(r"(prompt_eval_count|eval_count)=(\d{1,8})\b", detail))
        return dict(kind="length", **{k: int(v) for k, v in counts.items()})
    if "Ollama" in detail:
        match = re.search(r"HTTP ([45]\d\d)", detail)
        return dict(kind="transport", http=int(match[1]) if match else None)
    if "evidence" in detail.lower():
        return dict(kind="evidence")
    return dict(kind="other")


def snapshot(root, episode):
    from app.editorial_store import EditorialStore
    from app.editorial_workflow import Stage

    with reader(root, "editorial") as db:
        row, state, docs = EditorialStore(root / "editorial.sqlite3")._read(db, episode)
        version = row["version"]
    revision = state.current(Stage.SCRIPT)
    if not revision or not state.approved(Stage.RESEARCH):
        raise ValueError("Missing script or approved research")
    with reader(root, "verification") as db:
        job = db.execute("SELECT status,detail FROM verification_job WHERE episode=? AND revision=?",
                         (episode, revision.number)).fetchone()
        verifying = db.execute("SELECT count(*) FROM verification_job WHERE status='running'").fetchone()[0]
    with reader(root, "render") as db:
        auto = db.execute("SELECT enabled FROM render_policy WHERE id=1").fetchone()[0]
    with reader(root, "writing") as db:
        jobs = db.execute("SELECT status,due FROM writing_job WHERE status IN ('running','queued')").fetchall()
    with reader(root, "feedback") as db:
        editing = db.execute("SELECT count(*) FROM feedback_job WHERE status IN ('queued','running')").fetchone()[0]
        feedback = db.execute("SELECT status,detail FROM feedback_job WHERE episode=? AND stage='script' "
                              "ORDER BY rowid DESC LIMIT 3", (episode,)).fetchall()
    # Detect a revision or approval changing between independent database reads.
    with reader(root, "editorial") as db:
        if db.execute("SELECT version FROM editorial_episode WHERE id=?", (episode,)).fetchone()[0] != version:
            raise RuntimeError("Episode changed during snapshot")
    status = job["status"] if job else "pending"
    if status not in ("pending", "running", "failed", "interrupted", "attention", "reviewed"):
        status = "unknown"
    return dict(episode=episode, version=version, verifying=verifying, editing=editing, revision=revision.number, digest=revision.digest,
                research_digest=state.current(Stage.RESEARCH).digest,
                script=docs["script"], research=docs["research"], status=status,
                failure=classify(job["detail"]) if job and job["detail"] else None,
                feedback_failures=[classify(f["detail"]) for f in feedback if f["status"] == "failed"],
                auto_render=bool(auto), approved=state.approved(Stage.SCRIPT),
                scheduled=sum(j["status"] == "queued" for j in jobs),
                writing_busy=any(j["status"] == "running" or j["due"] <= time()+900 for j in jobs))


if __name__ == "__main__":
    # Used only inside a disposable container with one read-only database mount.
    sys.path.insert(0, "/app")
    print(json.dumps(snapshot(Path("/snapshot"), sys.argv[1])))
