"""Story desk integration with local feeds and a deterministic writer."""
import json

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient

from app.editorial_workspace import Workspace
from app.story_desk import router


class Writer:
    model = "test"

    def __call__(self, prompt):
        packet = json.loads(prompt.split("INPUT JSON:\n", 1)[1])
        sources = packet["sources"]
        return json.dumps({
            "angle": "Revised angle" if "editor_feedback" in packet else "What changes for the harbor?",
            "sources": [{k: v for k, v in s.items() if k != "excerpt"} for s in sources],
            "claims": [{"id": "c1", "statement": "The harbor will reopen.", "status": "supported",
                        "evidence": [{"source_id": s["id"], "relation": "supports",
                                      "note": "Harbor reopening confirmed."} for s in sources]}],
        })


def build(tmp_path):
    ws = Workspace(tmp_path, Writer())
    feeds = [{"name": name, "category": "Local", "url": f"https://{host}/rss"}
             for name, host in [("Bay Journal", "example.org"), ("The Coast", "example.com")]]
    ws.discovery.configure(False, "07:00", feeds)

    def fetch(url):
        title = ("Portland harbor repairs clear the way for fishing boats" if "org" in url
                 else "Fishing boats return to Portland harbor after repairs")
        return f"<rss><channel><item><title>{title}</title><link>{url}/article</link></item></channel></rss>".encode()

    ws.discovery.fetch = fetch
    ws.evidence.configure(True)
    ws.research.configure(True)
    ws.evidence.collect = lambda c, now: {
        "id": c["id"], "title": c["title"], "url": c["url"],
        "retrieved_on": now.date().isoformat(), "excerpt": "The harbor will reopen.",
    }
    app = FastAPI()
    app.state.editorial = ws
    app.mount("/static", StaticFiles(directory="app/static"))
    app.include_router(router)
    return app, ws


def session(tmp_path):
    app, ws = build(tmp_path)
    client = TestClient(app, base_url="http://localhost:8083")
    client.headers.update({"X-Studio": "stories", "Origin": "http://localhost:8083"})
    state = client.get("/stories/state").json()
    client.headers["X-Story-Token"] = state["token"]
    return client, ws


def test_operator_boundary(tmp_path):
    c, ws = session(tmp_path)
    assert c.get("/stories").status_code == 200
    assert c.get("/stories/state", headers={"host":"remote.test"}).status_code == 403
    assert c.get("/stories/state", headers={"sec-fetch-site":"cross-site"}).status_code == 403
    for headers in ({"origin":"http://localhost:8084"}, {"x-story-token":ws.token}):
        assert c.post("/stories/action", json={"action":"discovery_now"}, headers=headers).status_code == 403
    assert c.post("/stories/action", json={"action":"approve_release"}).status_code == 409
    assert ws.discovery.history() == []


def test_research_path(tmp_path):
    c, ws = session(tmp_path)
    def post(**fields):
        return c.post("/stories/action", json=fields)
    assert post(action="discovery_now").is_success
    assert post(action="discovery_now").status_code == 409
    ws.discovery.tick()
    data = c.get("/stories/state").json()
    a,b = data["items"]
    assert data["pairs"] and not ws.discovery.policy()["enabled"]
    pair = dict(action="select", anchor=a["id"], partner=b["id"], confirmed=True,
                versions={i["id"]: 0 for i in (a,b)})
    assert post(**dict(pair, confirmed=False)).status_code == 409
    assert post(**dict(pair, partner=a["id"])).status_code == 409
    assert post(**dict(pair, versions={a["id"]:2})).status_code == 409
    assert post(**pair).is_success
    assert post(**pair).status_code == 409
    def read():
        return c.get("/stories/state", params={"selected":a["id"]}).json()["research"][0]
    assert read()["status"] == "collecting"
    collect = ws.evidence.collect
    ws.evidence.collect = lambda *args, **kw: 1/0
    assert ws.evidence.tick()
    failed = next(x for x in read()["articles"] if x["status"]=="failed")
    ws.evidence.collect = collect
    assert post(action="retry_evidence", anchor=a["id"], id=failed["id"]).is_success
    assert ws.evidence.tick() and ws.evidence.tick() and ws.research.tick()
    result = read()
    assert result["status"] == "review", result
    assert len(ws.store.list()) == 1
    def review(r):
        return dict(anchor=a["id"], **{k:r[k] for k in ("version","revision","digest")})
    stale = review(result)
    assert post(action="approve", **stale, confirmed=False).status_code == 409
    assert post(action="feedback", **stale, feedback="Clarify the timeline").is_success
    assert post(action="approve", **stale, confirmed=True).status_code == 409
    assert ws.feedback.tick()
    assert read()["revision"] == 2
    assert post(action="approve", **stale, confirmed=True).status_code == 409
    current = review(read())
    assert post(action="approve", **current, confirmed=True).is_success
    assert post(action="approve", **current, confirmed=True).status_code == 409
    assert read()["status"]=="approved"
    assert set(ws.store.list()[0][2]) == {"research"}
