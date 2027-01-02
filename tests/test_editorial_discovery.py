from datetime import datetime, timezone
import pytest

from app.editorial_discovery import parse_feed, discover
from app.editorial_feed_fetch import public_addresses

RSS = b"""<rss><channel><item><title>Engineering news</title>
<link>https://example.org/article#top</link><description>New report</description>
<pubDate>Tue, 15 Dec 2026 12:00:00 GMT</pubDate></item></channel></rss>"""


def test_rss():
    candidate = parse_feed(RSS, "Example", "engineering")[0]
    assert candidate.url == "https://example.org/article"
    assert candidate.published_at == "2026-12-15T12:00:00+00:00"


def test_atom():
    raw = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>News</title><link href="https://example.org/news"/><published>2026-12-15T10:00:00Z</published></entry></feed>'
    assert parse_feed(raw, "Example", "science")[0].title == "News"


def test_reject_entities():
    with pytest.raises(ValueError, match="DTD"):
        parse_feed(b'<!DOCTYPE rss [<!ENTITY x "test">]><rss/>', "x", "x")


def test_discovery_deduplication_and_error():
    feeds = [{"url": url, "name": url, "category": "engineering"} for url in ["a", "b", "bad"]]
    def fetch(url):
        if url == "bad":
            raise OSError("offline")
        return RSS
    result = discover(feeds, fetch, now=datetime(2026, 12, 15, 15, tzinfo=timezone.utc))
    assert len(result["candidates"]) == 1
    assert result["errors"] == [{"source": "bad", "error": "offline"}]


def test_old_items_excluded():
    feeds = [{"url": "a", "name": "a", "category": "engineering"}]
    assert not discover(feeds, lambda _: RSS,
                        now=datetime(2027, 1, 15, tzinfo=timezone.utc))["candidates"]


def test_private_dns_rejected(monkeypatch):
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **kw: [(2, 1, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError, match="public"):
        public_addresses("example.org")


def test_feed_health_distinguishes_empty_duplicate_and_failed():
    feeds = [{"url":url,"name":url,"category":"engineering"} for url in ["a","b","empty","bad"]]
    def fetch(url):
        if url == "bad":
            raise OSError("offline")
        if url == "empty":
            return b"<rss><channel/></rss>"
        return RSS
    result = discover(feeds,fetch,now=datetime(2026,12,15,15,tzinfo=timezone.utc))
    reports = result["feed_health"]
    assert [r["status"] for r in reports] == ["ok","ok","empty","failed"]
    assert [r["eligible"] for r in reports] == [1,1,0,0]
    assert [r["added"] for r in reports] == [1,0,0,0]
    assert reports[-1]["detail"] == "offline"
    assert result["errors"] == [{"source":"bad","error":"offline"}]
