"""Inspect a private Studio archive inside the candidate image, without lifespan startup."""
from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tarfile
import tempfile
from time import time


def check_writing(workspace):
    """Run only on the disposable restore. Never start the writing worker."""
    from types import SimpleNamespace
    from app.editorial_scheduler import WritingQueue

    queue = WritingQueue(workspace.queue.path, workspace.store, SimpleNamespace(model="simulation"))
    def scheduled():
        with queue.transaction() as conn:
            return [tuple(row) for row in conn.execute(
                "SELECT * FROM writing_job WHERE status IN ('queued','running') ORDER BY id")]

    before = scheduled()
    new = queue.reconcile()
    with queue.transaction() as conn:
        pending = conn.execute("SELECT count(*) FROM writing_job WHERE status='running' OR "
                               "(status='queued' AND due<=?)", (time() + 900,)).fetchone()[0]
    print(f"Writing jobs active or due soon: {pending}, newly eligible on startup: {new}")
    if pending or new or scheduled() != before:
        raise ValueError("Review scheduled writing before starting Studio")


def rehearse(folder, root):
    archive = folder / "studio.tar"
    manifest = json.loads((folder / "manifest.json").read_text())
    with archive.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    if (folder / "SHA256SUMS").read_text().strip() != f"{sha}  studio.tar":
        raise ValueError("Archive checksum mismatch")
    groups = Counter()
    total = 0
    with tarfile.open(archive, "r:") as bundle:
        for member in bundle:
            path = Path(member.name)
            if (not path.parts or path.parts[0] not in {"config","data","episodes","output"}
                    or ".." in path.parts or not (member.isdir() or member.isfile())):
                raise ValueError("Unexpected archive entry")
            if member.isdir():
                continue
            total += 1
            if path.suffix in {".sqlite3", ".db", ".sqlite"}:
                group = path.parts[0]
                if path.parts[:2] == ("data", "editorial"):
                    group = "data/editorial (direct)" if len(path.parts) == 3 else "data/editorial (nested)"
                groups[group] += 1
            if path.parts[0] == "output" and path.name != "job.json":
                continue
            dest = root / path
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with bundle.extractfile(member) as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)
    if (total, sum(groups.values())) != (manifest["files"], manifest["databases"]):
        raise ValueError("Archive counts differ from backup manifest")
    editorial = root / "data/editorial"
    for name in ("editorial", "render", "writing", "candidates"):
        if not (editorial / f"{name}.sqlite3").is_file():
            raise ValueError(f"Missing {name} database")
    with closing(sqlite3.connect(editorial / "render.sqlite3")) as db:
        enabled, = db.execute("SELECT enabled FROM render_policy WHERE id=1").fetchone()
        pending = db.execute("SELECT count(*) FROM render_link WHERE status IN "
                             "('submitting','submitted','running','queued','uncertain')").fetchone()[0]
    jobs = [json.loads(p.read_text())["status"] for p in (root / "output").glob("*/job.json")]
    resume = sum(s in ("queued", "running") for s in jobs)
    print(json.dumps(dict(database_groups=groups, job_counts=Counter(jobs),
                          automatic_render=bool(enabled), pending_links=pending,
                          resumable_jobs=resume), indent=2))
    if enabled or pending or resume:
        raise ValueError("Keep Studio stopped. Review render policy and pending work.")
    for name in ("feedback", "verification"):
        with closing(sqlite3.connect((editorial / f"{name}.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute(f"SELECT 1 FROM {name}_job WHERE status IN ('running','queued')").fetchone():
                raise ValueError(f"Review outstanding {name} work before starting Studio")
    for key in ("data", "output", "config", "episodes"):
        os.environ[key.upper() + "_DIR"] = str(root / key)
    from app.editorial_integrated import create_app
    from app.editorial_workspace import Workspace
    from fastapi.testclient import TestClient

    app = create_app()
    app.state.editorial = Workspace(editorial)
    # Entering TestClient as a context manager would start production workers.
    client = TestClient(app, base_url="http://127.0.0.1:8083")
    try:
        for route in ("/stories", "/stories/state", "/pause-reviews"):
            response = client.get(route, headers={"x-studio": "stories"})
            response.raise_for_status()
            if route == "/stories/state":
                print("Scheduled writing enabled:", response.json()["autoWrite"])
    finally:
        client.close()
    check_writing(app.state.editorial)
    print("Offline rehearsal passed. No production workers started.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        rehearse(Path("/backup"), Path(tmp))
