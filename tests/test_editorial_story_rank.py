from datetime import datetime, timezone
from app.editorial_story_rank import rank_stories, similar
from app.editorial_story_selection import StorySelection
from app.editorial_candidates import CandidateInbox
from app.editorial_discovery import discover

def test_similarity():
    assert similar("Agency publishes national energy storage report","National energy storage report published")
    assert not similar("Agency publishes national energy storage report","Local school opens new library")

def test_publication_verb_variants():
    assert similar("Agency releases national energy storage report",
                   "National energy storage report released")
    assert similar("Agency announces national energy storage report",
                   "National energy storage report announced")
    assert not similar("Agency publishes national energy storage report",
                       "Agency published local school library report")
    assert not similar("Agency releases national energy storage report",
                       "Agency released regional hospital staffing report")


def test_selection_persists(tmp_path):
    inbox = CandidateInbox(tmp_path / "candidates.sqlite3")
    inbox.initialize()
    now = datetime.now(timezone.utc)
    feeds = [{"name":host,"category":"energy","url":f"https://{host}/rss"} for host in ("example.org","example.com")]
    def fetch(url):
        return f"<rss><channel><item><title>National energy storage report released</title><link>{url}/article</link></item></channel></rss>".encode()
    inbox.ingest(discover(feeds,fetch,now=now)["candidates"])
    selection = StorySelection(inbox)
    assert selection.tick() == 0
    selection.configure(True,1,2)
    assert selection.tick() == 1
    assert len(inbox.list("selected")) == 2
    assert StorySelection(inbox).tick() == 0

def test_single_domain_not_corroboration(tmp_path):
    inbox = CandidateInbox(tmp_path / "candidates.sqlite3")
    inbox.initialize()
    feeds = [{"name":"One","category":"energy","url":"https://example.org/rss"}]
    inbox.ingest(discover(feeds,lambda _: b"<rss><channel><item><title>National energy storage report released</title><link>https://example.org/article</link></item></channel></rss>")["candidates"])
    selection = StorySelection(inbox)
    selection.configure(True,3,2)
    assert selection.tick() == 0


def test_cross_category_requires_stronger_match():
    from app.editorial_story_rank import cross_category_match
    assert cross_category_match("National energy storage report released",
                                "National energy storage report releases")
    assert not cross_category_match("Agency releases national energy storage report",
                                    "National energy storage report")
    now = datetime.now(timezone.utc)
    feeds = [{"name":"Energy","category":"energy","url":"https://example.org/rss"},
             {"name":"Business","category":"business","url":"https://example.com/rss"}]
    def fetch(url):
        return f"<rss><channel><item><title>National energy storage report released</title><link>{url}/article</link></item></channel></rss>".encode()
    items = [{"id":c["id"],"payload":c,"first_seen":now.isoformat()} for c in discover(feeds,fetch,now=now)["candidates"]]
    groups = rank_stories(items, now)
    assert len(groups) == 1
    assert groups[0]["domains"] == 2
    assert groups[0]["categories"] == ["business","energy"]
