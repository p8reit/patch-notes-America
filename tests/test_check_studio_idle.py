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
            extra = {"writing": ", due", "feedback": ", stage"}.get(name, "")
            db.execute(f"CREATE TABLE {table}(status, episode, revision{extra})")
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


def test_future_writing_does_not_hide_active_feedback(tmp_path, monkeypatch):
    from app.editorial_workspace import Workspace
    from app.editorial_render import RenderWorker
    from app.editorial_qa_worker import QAWorker

    ws = Workspace(tmp_path)
    RenderWorker(tmp_path / "render.sqlite3", ws, None, None, None, None, None)
    QAWorker(tmp_path / "qa.sqlite3", ws, tmp_path, None)
    monkeypatch.setattr("scripts.check_studio_idle.time", lambda: 100)
    with ws.queue.transaction() as conn:
        conn.execute("INSERT INTO writing_job VALUES ('w','chips',2,'local',25,1001,'queued','')")
    before = ws.queue.list()
    assert inspect_workers(tmp_path) == []
    assert ws.queue.list() == before
    with closing(ws.feedback.connect()) as conn, conn:
        conn.execute("INSERT INTO feedback_job VALUES ('f','plastic',3,'script','private','running','')")
    assert inspect_workers(tmp_path) == [("feedback_job", "running", "plastic", "script")]
    with ws.queue.transaction() as conn:
        conn.execute("UPDATE writing_job SET due=1000")
    assert ("writing_job", "queued", 1000) in inspect_workers(tmp_path)
