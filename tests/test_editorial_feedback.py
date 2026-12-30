import json
import pytest
from app.editorial_workspace import Workspace
from app.editorial_workflow import Stage


class Writer:
    model="test"
    def __call__(self,prompt):
        data=json.loads(prompt.split("INPUT JSON:\n",1)[1])
        if "findings" in data:
            return json.dumps({"transcript":"Revised report.","cold_open":"Welcome","description":"Report","image_prompt":"Blueprint"})
        return json.dumps({"findings":[]})


def prepared(tmp_path):
    ws=Workspace(tmp_path,Writer())
    key=ws.store.create("Test")[0]["id"]
    _,state,_=ws.store.revise(key,Stage.RESEARCH,{"facts":"Report"},0)
    ws.store.approve(key,Stage.RESEARCH,state.current(Stage.RESEARCH),"editor",1)
    ws.store.revise(key,Stage.SCRIPT,{"transcript":"Old report.","cold_open":"Welcome","description":"Report","image_prompt":"Blueprint"},2)
    return ws,key


def approval(ws,key):
    ep,state,_=ws.store.get(key)
    rev=state.current(Stage.SCRIPT)
    return dict(token=ws.token,action="approve",id=key,stage="script",version=str(ep["version"]),
                revision=str(rev.number),digest=rev.digest,confirm="yes")


def test_feedback_reverification_and_gate(tmp_path):
    ws,key=prepared(tmp_path)
    ws.verification.configure(True)
    with pytest.raises(ValueError,match="verification"):
        ws.apply(approval(ws,key))
    ws.feedback.enqueue(key,3,Stage.SCRIPT,"Improve introduction")
    with pytest.raises(ValueError,match="feedback"):
        ws.apply(approval(ws,key))
    assert not ws.verification.tick()
    assert ws.feedback.tick()
    ep,state,payload=ws.store.get(key)
    assert payload["script"]["transcript"]=="Revised report."
    assert not state.approved(Stage.SCRIPT)
    assert ws.verification.tick()
    ws.apply(approval(ws,key))
    assert ws.store.get(key)[1].approved(Stage.SCRIPT)


def test_stale_feedback(tmp_path):
    ws,key=prepared(tmp_path)
    ws.feedback.enqueue(key,3,Stage.SCRIPT,"Improve intro")
    ws.store.revise(key,Stage.SCRIPT,{"transcript":"Manual edit"},3)
    assert ws.feedback.tick()
    assert ws.feedback.records(key)[0]["status"]=="stale"
    assert ws.store.get(key)[2]["script"]["transcript"]=="Manual edit"


def test_verification_not_reused_after_edit(tmp_path):
    ws,key=prepared(tmp_path)
    ws.verification.configure(True)
    assert ws.verification.tick()
    ws.store.revise(key,Stage.SCRIPT,{"transcript":"Another revision"},3)
    with pytest.raises(ValueError,match="verification"):
        ws.apply(approval(ws,key))


@pytest.mark.parametrize("truncate", [False, True])
def test_long_feedback_atomic_passage_edits(tmp_path, truncate):
    ws, key = prepared(tmp_path)
    script = dict(ws.store.get(key)[2]["script"], target_minutes=25,
                  transcript="Repeated sentence. Keep this. Repeated sentence.",
                  verification_corrected=True)
    ws.store.revise(key, Stage.SCRIPT, script, 3)

    def structured(prompt, schema):
        assert "edits" in schema["properties"]
        if truncate:
            raise ValueError("Local model output incomplete (length limit, eval_count=8192)")
        return json.dumps({"edits": [{"passage_id": "p3", "replacement": "New ending."}]})

    ws.feedback.writer.structured = structured
    ws.feedback.enqueue(key, 4, Stage.SCRIPT, "Replace the second repetition")
    assert ws.feedback.tick()
    episode, state, data = ws.store.get(key)
    assert not state.approved(Stage.SCRIPT)
    if truncate:
        assert episode["version"] == 4
        assert data["script"] == script
        assert ws.feedback.records(key)[0]["status"] == "failed"
    else:
        assert episode["version"] == 5
        assert data["script"]["transcript"] == "Repeated sentence. Keep this. New ending."
        assert "verification_corrected" not in data["script"]


@pytest.mark.parametrize("reply", [{"cold_open": "word " * 80}, {"cold_open": "*word*"},
                                    {"cold_open": "Question?", "transcript": "Overwrite"}])
def test_opening_rejects_invalid_edits(reply):
    from app.editorial_feedback import revise_long_script
    writer = Writer()
    writer.structured = lambda *_: json.dumps(reply)
    with pytest.raises(ValueError, match="Opening exceeds|Invalid opening"):
        revise_long_script({"claims": [{"status": "supported", "statement": "Claim"}]},
                           dict(host="Wade Mercer", target_minutes=25, cold_open="Hi"),
                           "Revise only the cold opening. Keep it under 80 words.", writer)


def test_feedback_status_redacted(tmp_path):
    import httpx
    ws, key = prepared(tmp_path)

    def reject(*args):
        try:
            httpx.Response(400, request=httpx.Request("POST", "http://private"),
                           text="private").raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ValueError("Local Ollama request failed") from exc

    ws.feedback.writer.structured = reject
    ws.feedback.enqueue(key, 3, Stage.SCRIPT, "Change intro")
    assert ws.feedback.tick()
    assert ws.feedback.records(key)[0]["detail"] == "Local Ollama HTTP 400"
