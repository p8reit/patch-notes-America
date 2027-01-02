import sqlite3
import pytest

from app.editorial_store import EditorialStore, Conflict
from app.editorial_workflow import Stage


@pytest.fixture
def store(tmp_path):
    result = EditorialStore(tmp_path / "editorial.sqlite3")
    result.initialize()
    return result


def test_persistence_and_history(store):
    episode, _, _ = store.create("Hotfix")
    key = episode["id"]
    episode, state, _ = store.revise(key, Stage.RESEARCH, {"facts": ["one"]}, 0)
    episode, state, _ = store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "Randy", 1)
    reopened = EditorialStore(store.path)
    reopened.initialize()
    assert reopened.get(key)[1].approved(Stage.RESEARCH)
    assert reopened.get(key)[2] == {"research": {"facts": ["one"]}}
    assert len(reopened.history(key)) == 2
    assert len(reopened.list()) == 1


def test_conflict_rolls_back(store):
    key = store.create("Hotfix")[0]["id"]
    store.revise(key, Stage.RESEARCH, {"a": 1}, 0)
    with pytest.raises(Conflict):
        store.revise(key, Stage.RESEARCH, {"a": 2}, 0)
    assert len(store.history(key)) == 1


def test_invalidation_preserves_audit_history(store):
    key = store.create("Hotfix")[0]["id"]
    _, state, _ = store.revise(key, Stage.RESEARCH, {"a": 1}, 0)
    store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "Randy", 1)
    store.revise(key, Stage.SCRIPT, {"script": "hello"}, 2)
    _, state, payloads = store.revise(key, Stage.RESEARCH, {"a": 2}, 3)
    assert not state.approved(Stage.RESEARCH)
    assert "script" not in payloads
    assert len(store.history(key)) == 4


def test_invalid_transition_is_atomic(store):
    key = store.create("Hotfix")[0]["id"]
    with pytest.raises(ValueError):
        store.revise(key, Stage.RELEASE, {"audio": "x"}, 0)
    assert store.get(key)[0]["version"] == 0
    assert store.history(key) == []


def test_unknown_schema_fails_closed(tmp_path):
    path = tmp_path / "future.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version=99")
    with pytest.raises(RuntimeError):
        EditorialStore(path).initialize()
