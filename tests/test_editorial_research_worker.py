import json
from app.editorial_candidates import CandidateInbox
from app.editorial_discovery import discover
from app.editorial_story_selection import StorySelection
from app.editorial_evidence import EvidenceWorker
from app.editorial_store import EditorialStore
from app.editorial_research_worker import ResearchWorker
from app.editorial_workflow import Stage


def test_origin_idempotent(tmp_path):
    store = EditorialStore(tmp_path/"editorial.sqlite3")
    store.initialize()
    first = store.create_from_origin("story:abc","Original")[0]
    second = store.create_from_origin("story:abc","Changed")[0]
    assert first == second
    assert len(store.list()) == 1


def test_automatic_research(tmp_path):
    inbox = CandidateInbox(tmp_path/"candidates.sqlite3")
    inbox.initialize()
    feeds = [{"name":host,"category":"energy","url":f"https://{host}/rss"} for host in ("example.org","example.com")]
    def fetch(url):
        return f"<rss><channel><item><title>National energy storage report released</title><link>{url}/article</link></item></channel></rss>".encode()
    inbox.ingest(discover(feeds,fetch)["candidates"])
    selection = StorySelection(inbox)
    selection.configure(True,1,2)
    assert selection.tick() == 1
    def collect(candidate,now):
        return {"id":candidate["id"],"title":candidate["title"],"url":candidate["url"],
                "retrieved_on":now.date().isoformat(),"excerpt":"Source evidence"}
    evidence = EvidenceWorker(tmp_path/"evidence.sqlite3",inbox,collect)
    evidence.configure(True)
    store = EditorialStore(tmp_path/"editorial.sqlite3")
    store.initialize()
    class Writer:
        model = "test"
        def __call__(self,prompt):
            sources = json.loads(prompt.split("INPUT JSON:\n",1)[1])["sources"]
            return json.dumps({"angle":"Energy","sources":[{k:v for k,v in s.items() if k!="excerpt"} for s in sources],
                "claims":[{"id":"c","statement":"A report exists","status":"unverified"}]})
    worker = ResearchWorker(tmp_path/"research.sqlite3",inbox,evidence,store,Writer())
    worker.configure(True)
    assert not worker.tick()
    assert evidence.tick()
    assert not worker.tick()
    assert evidence.tick()
    assert worker.tick()
    episode,state,payloads = store.list()[0]
    assert len(payloads["research"]["source_excerpts"]) == 2
    assert not state.approved(Stage.RESEARCH)
    assert worker.history()[0]["status"] == "completed"
    assert not worker.tick()
    assert len(store.list()) == 1
