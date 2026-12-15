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
