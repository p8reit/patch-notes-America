"""Read-only point-in-time check inside the running TowerDoom Studio container."""
import json
import sqlite3
from contextlib import closing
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


def inspect_workers(root):
    busy = []
    placeholders = ",".join("?" for _ in BUSY)
    for name, table in TABLES.items():
        uri = (root / f"{name}.sqlite3").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            fields = "episode, revision" if name == "verification" else "count(*)"
            group = "" if name == "verification" else " GROUP BY status"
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
