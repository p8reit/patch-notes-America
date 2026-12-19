"""Offline recovery at editorial boundaries that precede the audio queue."""
import json

import pytest

from app.editorial_workflow import Stage
from app.editorial_workspace import Workspace


class _Interrupted(BaseException):
    """Simulate process exit without running the normal provider error path."""


class _Writer:
    model = "offline"

    def __call__(self, prompt):
        if prompt.startswith("Prepare a draft research"):
            sources = json.loads(prompt.split("INPUT JSON:\n", 1)[1])["sources"]
            return json.dumps({"angle": "Energy", "claims": [
                {"id": "c", "statement": "A report exists.", "status": "unverified"}],
                "sources": [{k: v for k, v in s.items() if k != "excerpt"} for s in sources]})
        return json.dumps({"transcript": "An energy report.", "cold_open": "Welcome.",
                           "description": "Summary", "image_prompt": "Studio"})


@pytest.mark.parametrize("phase", ["discovering", "collecting", "researching", "writing"])
def test_preview_restart_holds_inflight_work(tmp_path, monkeypatch, phase):
    ws = Workspace(tmp_path, _Writer())
    feeds = [{"name": host, "category": "energy", "url": f"https://{host}/rss"}
             for host in ("example.org", "example.com")]
    ws.discovery.configure(False, "02:00", feeds)
    ws.discovery.fetch = lambda url: (
        f"<rss><channel><item><title>National energy storage report released</title>"
        f"<link>{url}/article</link></item></channel></rss>").encode()
    ws.test_episode.collect = lambda c, now: {
        "id": c["id"], "title": c["title"], "url": c["url"],
        "retrieved_on": now.date().isoformat(), "excerpt": "Energy storage report. " * 30}
    update = ws.test_episode.update

    def checkpoint(key, status, **fields):
        update(key, status, **fields)
        if status == phase:
            raise _Interrupted()

    monkeypatch.setattr(ws.test_episode, "update", checkpoint)
    key = ws.test_episode.enqueue("energy", 25)
    with pytest.raises(_Interrupted):
        ws.test_episode.tick()
    before, = ws.test_episode.records()
    assert before["status"] == phase

    recovered = Workspace(tmp_path, _Writer())
    worker = recovered.test_episode
    worker.stop.set()  # Run the startup transition without polling external feeds.
    worker.start().join(5)
    after, = worker.records()
    assert after["id"] == key and after["status"] == "interrupted"
    assert after["research"] == before["research"]
    assert after["result"] is None
    worker.stop.clear()
    assert not worker.tick()
    assert not recovered.store.list()
    if phase == "writing":
        retry = worker.retry_writing(key)
        new, old = worker.records()
        assert retry != key and old == after
        assert new["research"] == before["research"] and new["minutes"] == 25
        assert new["status"] == "queued"
        with pytest.raises(ValueError, match="already"):
            worker.retry_writing(key)
    else:
        with pytest.raises(ValueError, match="saved research"):
            worker.retry_writing(key)


def test_restart_after_draft_commit_does_not_write_twice(tmp_path, monkeypatch):
    ws = Workspace(tmp_path, _Writer())
    key = ws.store.create("Energy")[0]["id"]
    research = {"angle": "Energy", "sources": [
        {"id": "s", "title": "Report", "url": "https://example.org/report", "retrieved_on": "2026-01-01"}],
        "claims": [{"id": "c", "statement": "A report exists.", "status": "unverified"}]}
    _, state, _ = ws.store.revise(key, Stage.RESEARCH, research, 0)
    ws.store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "tester", 1)
    ws.queue.configure(True, range(7), "02:00", 25)
    job = ws.queue.enqueue(key, 2, minutes=25, due=100)
    revise = ws.store.revise

    def commit_then_interrupt(*args, **kwargs):
        revise(*args, **kwargs)
        raise _Interrupted()

    monkeypatch.setattr(ws.store, "revise", commit_then_interrupt)
    with pytest.raises(_Interrupted):
        ws.queue.run_once(now=100)
    original = ws.store.get(key)
    assert original[1].current(Stage.SCRIPT)
    assert not original[1].approved(Stage.SCRIPT)
    resumed = Workspace(tmp_path, _Writer())
    resumed.queue.recover()
    assert resumed.queue.reconcile(now=200) == 0
    assert not resumed.queue.run_once(now=200)
    only, = resumed.queue.list()
    assert only["id"] == job and only["status"] == "interrupted"
    assert resumed.store.get(key) == original
