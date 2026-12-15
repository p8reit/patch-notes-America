import json
import pytest
from app.editorial_scheduler import WritingQueue, scheduled_time
from app.editorial_store import EditorialStore
from app.editorial_workflow import Stage


class Writer:
    model = "test"
    def __call__(self, prompt):
        return json.dumps(dict(transcript="Hello",cold_open="Welcome",description="Test",image_prompt="Blueprint"))


@pytest.fixture
def ready(tmp_path):
    store = EditorialStore(tmp_path / "editorial.sqlite3")
    store.initialize()
    key = store.create("Test")[0]["id"]
    doc = {"angle":"Test","sources":[{"id":"s","title":"Report","url":"https://example.org/report","retrieved_on":"2026-12-15"}],
           "claims":[{"id":"c","statement":"A report","status":"unverified"}]}
    _, state, _ = store.revise(key, Stage.RESEARCH, doc, 0)
    store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "operator", 1)
    return store,key,WritingQueue(tmp_path / "jobs.sqlite3",store,Writer())


def test_scheduled_generation(ready):
    store,key,queue = ready
    job = queue.enqueue(key,2,due=100)
    assert not queue.run_once(now=99)
    assert queue.run_once(now=100)
    assert queue.list()[0]["status"] == "completed"
    assert store.get(key)[2]["script"]["transcript"] == "Hello"
    assert not store.get(key)[1].approved(Stage.SCRIPT)


def test_duplicate_reschedule_and_cancel(ready):
    store,key,queue = ready
    job = queue.enqueue(key,2,due=100)
    assert queue.enqueue(key,2,due=200) == job
    assert len(queue.list()) == 1
    assert not queue.run_once(now=100)
    queue.cancel(job)
    assert not queue.run_once(now=200)


def test_stale_job(ready):
    store,key,queue = ready
    queue.enqueue(key,2,due=100)
    store.revise(key,Stage.RESEARCH,{"changed":True},2)
    queue.run_once(now=100)
    assert queue.list()[0]["status"] == "stale"


def test_dst():
    assert scheduled_time("2026-12-15T04:00") == 1797325200
    with pytest.raises(ValueError):
        scheduled_time("2026-03-08T02:30")
    with pytest.raises(ValueError):
        scheduled_time("2026-11-01T01:30")

def test_automatic_policy_and_deduplication(ready):
    store,key,queue = ready
    now = scheduled_time("2026-12-15T03:00")
    assert queue.reconcile(now) == 0
    queue.configure(True,[0,2,4],"04:00",25)
    assert queue.reconcile(now) == 1
    job = queue.list()[0]
    assert job["due"] == scheduled_time("2026-12-16T04:00")
    assert queue.reconcile(now) == 0
    queue.cancel(job["id"])
    assert queue.reconcile(now) == 0


def test_policy_after_window(ready):
    store,key,queue = ready
    queue.configure(True,[1],"04:00",25)
    now = scheduled_time("2026-12-15T08:00")
    assert queue.reconcile(now) == 1
    assert queue.list()[0]["due"] == now
    assert queue.run_once(now)
    assert queue.reconcile(now) == 0


def test_policy_preserves_manual_job(ready):
    store,key,queue = ready
    queue.enqueue(key,2,due=123)
    queue.configure(True,[1],"04:00",25)
    assert queue.reconcile(scheduled_time("2026-12-15T08:00")) == 0
    assert queue.list()[0]["due"] == 123
