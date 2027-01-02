from dataclasses import asdict
import pytest
from app.editorial_candidates import CandidateInbox, CandidateConflict
from app.editorial_discovery import parse_feed


def test_inbox_persists_decisions(tmp_path):
    db = CandidateInbox(tmp_path / "inbox.sqlite3")
    db.initialize()
    item = asdict(parse_feed(b'<rss><channel><item><title>News</title><link>https://example.org/a</link></item></channel></rss>', "Example", "tech")[0])
    db.ingest([item])
    result = db.decide(item["id"], "dismissed", 0)
    assert result["version"] == 1
    db.ingest([item])
    reopened = CandidateInbox(db.path)
    reopened.initialize()
    assert reopened.list("dismissed")[0]["version"] == 1
    with pytest.raises(CandidateConflict):
        reopened.decide(item["id"], "selected", 0)
    item["title"] = "Updated headline"
    reopened.ingest([item])
    assert reopened.list("dismissed")[0]["version"] == 2


def test_invalid_id_rolls_back(tmp_path):
    db = CandidateInbox(tmp_path / "inbox.sqlite3")
    db.initialize()
    item = asdict(parse_feed(b'<rss><channel><item><title>News</title><link>https://example.org/a</link></item></channel></rss>', "Example", "tech")[0])
    with pytest.raises(ValueError):
        db.ingest([item, {**item, "id": "bad"}])
    assert db.list() == []
