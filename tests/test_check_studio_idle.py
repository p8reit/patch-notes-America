import sqlite3
from contextlib import closing

import pytest

from scripts.check_studio_idle import TABLES, check, inspect_workers


def test_idle_check(tmp_path):
    idle = {"active": None, "waiting": []}
    with pytest.raises(sqlite3.OperationalError):
        check(tmp_path, idle)
    assert not list(tmp_path.iterdir())
    for name, table in TABLES.items():
        with closing(sqlite3.connect(tmp_path / f"{name}.sqlite3")) as db:
            db.execute(f"CREATE TABLE {table}(status, episode, revision)")
    check(tmp_path, idle)
    for queue in (dict(idle, active="job"), dict(idle, waiting=["job"])):
        with pytest.raises(SystemExit):
            check(tmp_path, queue)
    for name, status in (("verification", "running"), ("test-episode", "collecting")):
        with closing(sqlite3.connect(tmp_path / f"{name}.sqlite3")) as db, db:
            db.execute(f"INSERT INTO {TABLES[name]} VALUES (?, 'other', 2)", (status,))
    assert inspect_workers(tmp_path) == [("verification_job", "running", "other", 2),
                                        ("test_episode", "collecting", 1)]
    with pytest.raises(SystemExit):
        check(tmp_path, idle)


def test_workspace_schema(tmp_path):
    from app.editorial_workspace import Workspace
    from app.editorial_render import RenderWorker
    from app.editorial_qa_worker import QAWorker

    workspace = Workspace(tmp_path)
    RenderWorker(tmp_path / "render.sqlite3", workspace, None, None, None, None, None)
    QAWorker(tmp_path / "qa.sqlite3", workspace, tmp_path, None)
    assert inspect_workers(tmp_path) == []
