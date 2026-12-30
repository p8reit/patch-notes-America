"""Writing and approval through Story desk with real workers and isolated stores."""
import json
from runpy import run_path

from app.editorial_workflow import Stage


def draft():
    return dict(cold_open="The fishing boats are coming home.",
                transcript="Wade Mercer here. Follow Patch Notes America.\n\nThe harbor gates will reopen.",
                description="A look at the harbor.", image_prompt="Boats at sunrise")


class ScriptWriter:
    model = "test"
    blocked = False
    fail = False

    def __call__(self, prompt):
        packet = json.loads(prompt.split("INPUT JSON:\n", 1)[1])
        if "findings" in packet:
            result = dict(packet["script"])
            if "editor_feedback" in packet["findings"][0]:
                result["cold_open"] = "Remember the first boat you ever saw?"
            return json.dumps(result)
        if "script" in packet:
            if self.fail:
                raise ValueError("Offline")
            return json.dumps({"findings": [{"quote": "harbor", "reason": "Check the opening date.",
                               "severity": "blocking" if self.blocked else "advisory"}]})
        return json.dumps(draft())


def prepare(tmp_path, approve=True):
    c, ws = run_path("tests/test_story_desk.py")["session"](tmp_path)
    ws.discovery.request_now()
    ws.discovery.tick()
    articles = c.get("/stories/state").json()["items"]
    a, b = [s["id"] for s in articles]
    assert c.post("/stories/action", json=dict(action="select", anchor=a, partner=b, confirmed=True,
                  versions={a:0,b:0})).is_success
    assert ws.evidence.tick() and ws.evidence.tick() and ws.research.tick()
    d = c.get("/stories/state", params={"selected":a}).json()["research"][0]
    if approve:
        assert c.post("/stories/action", json=dict(action="approve", anchor=a, version=d["version"],
            confirmed=True, revision=d["revision"], digest=d["digest"])).is_success
    writer = ScriptWriter()
    ws.queue.writer = ws.verification.writer = ws.feedback.writer = writer
    ws.verification.configure(True)
    return c, ws, "/stories/script/"+a


def post(c, path, d, action, **extra):
    args = {k:d[k] for k in ("version","research","revision","digest")}
    return c.post(path+"/action", json={**args,"action":action,**extra})


def test_no_script_before_research_or_unknown_origin(tmp_path):
    c, ws, path = prepare(tmp_path, False)
    assert c.get(path+"/state").status_code == 409
    assert c.get("/stories/script/unknown/state").status_code == 409
    assert c.post(path+"/action",json={"action":"write","minutes":25}).status_code == 409
    assert not ws.queue.list()


def test_revision_controls(tmp_path):
    c, ws, path = prepare(tmp_path)
    def read():
        return c.get(path+"/state").json()
    d = read()
    ws.queue.configure(True,[0,2,4],"04:00",25)
    assert ws.queue.reconcile() == 1
    original = read()["writing"]["id"]
    assert post(c,path,d,"write",minutes=25).is_success
    assert read()["writing"]["id"] == original and len(ws.queue.list())==1
    assert ws.queue.run_once()
    first = read()
    assert first["script"] == draft()
    def approve(state, confirmed=True):
        return post(c,path,state,"approve",confirmed=confirmed,autoRender=False)
    assert approve(first).status_code == 409
    ws.verification.writer.blocked = True
    assert ws.verification.tick()
    blocked = read()
    assert blocked["check"]["status"]=="attention",blocked["check"]
    assert approve(blocked).status_code == 409
    assert post(c,path,blocked,"save",script=dict(draft(),transcript="The harbor will reopen.")).is_success
    ws.verification.writer.fail = True
    ws.verification.tick()
    failed=read()
    assert failed["check"]["status"]=="failed"
    assert approve(failed).status_code==409
    ws.verification.writer.blocked = ws.verification.writer.fail = False
    assert post(c,path,failed,"retry").is_success
    assert ws.verification.tick()
    clean=read()
    assert clean["check"]["status"]=="reviewed"
    assert clean["changes"][0]["before"]==draft()["transcript"]
    assert approve(clean,False).status_code==409
    assert post(c,path,clean,"feedback",feedback="Open with a question").is_success
    assert approve(clean).status_code==409
    assert ws.feedback.tick()
    assert ws.verification.tick()
    revised=read()
    assert revised["script"]["cold_open"].startswith("Remember")
    assert approve(clean).status_code==409
    assert post(c,path,revised,"approve",confirmed=True,autoRender=True).status_code==409
    assert post(c,path,revised,"render").status_code==409
    assert approve(revised).is_success
    assert approve(revised).status_code==409
    assert read()["approved"]
    assert ws.store.list()[0][1].approved(Stage.SCRIPT)
    assert not ws.store.list()[0][1].approved(Stage.RELEASE)


def test_cancel_and_manual(tmp_path):
    c,ws,path=prepare(tmp_path)
    read=lambda: c.get(path+"/state").json()
    d=read()
    assert post(c,path,d,"write",minutes=5).is_success
    assert post(c,path,d,"save",script=draft(),minutes=5).status_code==409
    assert post(c,path,d,"cancel",job=read()["writing"]["id"]).is_success
    assert post(c,path,d,"save",minutes=5,script=dict(draft(),host="spoof",word_count=1)).is_success
    saved=ws.store.list()[0][2]["script"]
    assert saved["host"]==d["host"] and saved["word_count"]==len((draft()["cold_open"]+" "+draft()["transcript"]).split())
    assert saved["generation"]["research_digest"]==d["research"]


def test_live_review_is_scoped_and_cleared(tmp_path):
    c, ws, path = prepare(tmp_path)
    state = path + "/state"
    assert post(c, path, c.get(state).json(), "write", minutes=25).is_success
    assert ws.queue.run_once()
    saved = c.get(state).json()
    snapshots = []

    class LiveWriter(ScriptWriter):
        def __call__(self, prompt):
            check = c.get(state + "?full=false").json()["check"]
            assert check["status"] == "running"
            snapshots.append(check["progress"])
            assert ws.verification.progress("other", saved["revision"]) is None
            assert ws.verification.progress(saved["episode"], saved["revision"]+1) is None
            return super().__call__(prompt)

    ws.verification.writer = LiveWriter()
    assert ws.verification.tick()
    assert snapshots[0]["stage"] == "review"
    assert snapshots[0]["elapsed"] >= snapshots[0]["sinceUpdate"] >= 0
    assert ws.verification.progress(saved["episode"], saved["revision"]) is None
    assert "progress" not in c.get(state).json()["check"]


def test_failure_explains_missing_evidence_without_exposing_exception(tmp_path):
    c, ws, path = prepare(tmp_path)
    url = path + "/state"
    assert post(c, path, c.get(url).json(), "write", minutes=25).is_success
    assert ws.queue.run_once()

    class InvalidReview(ScriptWriter):
        def __call__(self, prompt):
            raise ValueError("Verification contradiction requires a supplied evidence passage ID PRIVATE")

    ws.verification.writer = InvalidReview()
    assert ws.verification.tick()
    state = c.get(url).json()
    assert "valid source passage" in state["check"]["reason"]
    assert "PRIVATE" not in json.dumps(state)
    assert post(c, path, state, "approve", confirmed=True, autoRender=False).status_code == 409


def test_feedback_http_status_only(tmp_path, monkeypatch):
    client, ws, path = prepare(tmp_path)
    row = dict(stage="script", status="failed", feedback="Improve", detail="Local Ollama HTTP 400")
    monkeypatch.setattr(ws.feedback, "records", lambda key: [row])
    assert client.get(path+"/state").json()["feedbackFailure"] == row["detail"]
    row["detail"] += " private response"
    assert client.get(path+"/state").json()["feedbackFailure"] == ""


def test_length_failure_stays_blocked(tmp_path):
    from app.editorial_local_writer import IncompleteModelResponse
    c, ws, path = prepare(tmp_path)
    url = path + "/state"
    assert post(c, path, c.get(url).json(), "write", minutes=25).is_success
    assert ws.queue.run_once()

    class Truncated(ScriptWriter):
        def __call__(self, prompt):
            raise IncompleteModelResponse("Local model output incomplete (length limit, PRIVATE)")

    ws.verification.writer = Truncated()
    assert ws.verification.tick()
    state = c.get(url).json()
    assert "token limit" in state["check"]["reason"]
    assert "PRIVATE" not in json.dumps(state)
    assert post(c, path, state, "approve", confirmed=True, autoRender=False).status_code == 409
