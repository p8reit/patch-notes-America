"""Read-only point-in-time check inside the running TowerDoom Studio container."""
import json
import sqlite3
from time import time
from datetime import datetime, timezone
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.request import urlopen

TABLES = {
    "verification": "verification_job", "research": "research_job",
    "writing": "writing_job", "render": "render_link", "qa": "qa_report",
    "evidence": "candidate_evidence", "feedback": "feedback_job",
    "preview": "preview_job", "test-episode": "test_episode",
    "discovery": "discovery_run",
}
BUSY = ("running", "queued", "submitted", "submitting", "uncertain",
        "discovering", "collecting", "researching", "writing")


@contextmanager
def worker_reader(root, name):
    path = root / f"{name}.sqlite3"
    if path.is_symlink():
        raise ValueError("Unexpected worker database link")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        yield db


def benchmark_idle(root):
    work = inspect_workers(root, quiet=True)
    with worker_reader(root, "render") as db:
        policy = db.execute("SELECT enabled FROM render_policy WHERE id=1").fetchone()
    return not work and policy == (0,)


def inspect_workers(root, *, quiet=False):
    busy = []
    placeholders = ",".join("?" for _ in BUSY)
    for name, table in TABLES.items():
        with worker_reader(root, name) as db:
            if name == "writing":
                for status, due in db.execute(
                        "SELECT status, due FROM writing_job WHERE status IN ('queued','running')"):
                    if status == "queued" and due > time() + 900:
                        if not quiet:
                            print("Scheduled writing preserved", datetime.fromtimestamp(due, timezone.utc))
                    else:
                        busy.append((table, status, due))
                continue
            fields = {"verification": "episode, revision", "feedback": "episode, stage"}.get(name)
            group = "" if fields else " GROUP BY status"
            fields = fields or "count(*)"
            for row in db.execute(f"SELECT status, {fields} FROM {table} "
                                  f"WHERE status IN ({placeholders}){group}", BUSY):
                busy.append((table, *row))
    return busy


def check(root, queue):
    busy = inspect_workers(root)
    print("Editorial work", busy)
    if queue["active"] is not None or queue["waiting"] != [] or busy:
        raise SystemExit("Work outstanding. Leave Studio running.")
    print("Studio idle at this check. Workers can still accept new work.")


if __name__ == "__main__":
    with urlopen("http://127.0.0.1:8080/api/production-queue", timeout=5) as response:
        check(Path("/app/data/editorial"), json.load(response))
