import pytest
from app.editorial_candidates import CandidateInbox
from app.editorial_discovery_worker import DiscoveryWorker
from app.editorial_scheduler import scheduled_time

FEEDS = [{"name":"Test","category":"engineering","url":"https://example.org/rss"}]
RSS = b'<rss><channel><item><title>Report</title><link>https://example.org/report</link></item></channel></rss>'


def test_daily_discovery(tmp_path):
    inbox = CandidateInbox(tmp_path / "candidates.sqlite3")
    inbox.initialize()
    worker = DiscoveryWorker(tmp_path / "discovery.sqlite3", inbox, lambda _: RSS)
    now = scheduled_time("2026-12-15T03:00")
    assert not worker.tick(now)
    worker.configure(True,"02:00",FEEDS)
    assert not worker.tick(scheduled_time("2026-12-15T01:00"))
    assert worker.tick(now)
    assert len(inbox.list()) == 1
    assert worker.history()[0]["status"] == "completed"
    reopened = DiscoveryWorker(worker.path,inbox,lambda _: RSS)
    assert not reopened.tick(now)
    assert reopened.tick(scheduled_time("2026-12-16T03:00"))
    assert len(inbox.list()) == 1


def test_partial_failure(tmp_path):
    inbox = CandidateInbox(tmp_path / "candidates.sqlite3")
    inbox.initialize()
    def fetch(url):
        if url.endswith("bad"):
            raise OSError("offline")
        return RSS
    worker = DiscoveryWorker(tmp_path / "discovery.sqlite3",inbox,fetch)
    worker.configure(True,"02:00",FEEDS + [{"name":"Bad","category":"tech","url":"https://example.org/bad"}])
    worker.tick(scheduled_time("2026-12-15T03:00"))
    assert worker.history()[0]["status"] == "partial"
    assert len(inbox.list()) == 1


def test_invalid_feed(tmp_path):
    inbox = CandidateInbox(tmp_path / "candidates.sqlite3")
    inbox.initialize()
    worker = DiscoveryWorker(tmp_path / "discovery.sqlite3",inbox)
    with pytest.raises(ValueError):
        worker.configure(True,"02:00",[{"name":"Bad","category":"tech","url":"http://localhost/rss"}])


def test_manual_discovery_preserves_daily_schedule(tmp_path):
    inbox = CandidateInbox(tmp_path / "candidates.sqlite3")
    inbox.initialize()
    worker = DiscoveryWorker(tmp_path / "discovery.sqlite3", inbox, lambda _: RSS)
    with pytest.raises(ValueError, match="Configure"):
        worker.request_now()
    worker.configure(False, "02:00", FEEDS)
    key = worker.request_now()
    with pytest.raises(ValueError, match="already"):
        worker.request_now()
    reopened = DiscoveryWorker(worker.path, inbox, lambda _: RSS)
    now = scheduled_time("2026-12-15T03:00")
    assert reopened.tick(now)
    assert any(r["day"] == key and r["status"] == "completed" for r in reopened.history())
    assert not reopened.tick(now)
    reopened.configure(True, "02:00", FEEDS)
    assert reopened.tick(now)
    assert not reopened.tick(now)
    assert len(inbox.list()) == 1


def test_feed_health_persisted_and_reopened(tmp_path):
    import json
    inbox = CandidateInbox(tmp_path/"candidates.sqlite3")
    inbox.initialize()
    worker = DiscoveryWorker(tmp_path/"discovery.sqlite3",inbox,lambda _: RSS)
    worker.configure(False,"02:00",FEEDS)
    worker.request_now()
    assert worker.tick()
    reopened = DiscoveryWorker(worker.path,inbox)
    report = json.loads(reopened.history()[0]["detail"])
    assert report["feeds"][0]["status"] == "ok"
    assert report["feeds"][0]["added"] == 1
