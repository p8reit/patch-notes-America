from app.editorial_candidates import CandidateInbox
from app.editorial_discovery import discover
from app.editorial_evidence import EvidenceWorker

def test_selected_evidence(tmp_path):
    inbox = CandidateInbox(tmp_path / "candidates.sqlite3")
    inbox.initialize()
    feeds = [{"name":"Test","category":"tech","url":"https://example.org/rss"}]
    rss = b'<rss><channel><item><title>Report</title><link>https://example.org/report</link></item></channel></rss>'
    inbox.ingest(discover(feeds,lambda _: rss)["candidates"])
    item = inbox.list()[0]
    worker = EvidenceWorker(tmp_path / "evidence.sqlite3",inbox,lambda candidate,now: {"excerpt":"Evidence"})
    worker.configure(True)
    assert not worker.tick(100)
    inbox.decide(item["id"],"selected",item["version"])
    assert worker.tick(100)
    assert worker.records()[item["id"]]["status"] == "completed"
    assert not worker.tick(101)
