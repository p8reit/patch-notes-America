import json
import pytest
from app.editorial_verification import review_script, verify_episode
from app.editorial_store import EditorialStore
from app.editorial_workflow import Stage


def test_ungrounded_finding():
    with pytest.raises(ValueError):
        review_script({},{"transcript":"Actual text"},lambda _:json.dumps({"findings":[{"quote":"Invented","reason":"Unsupported","severity":"blocking"}]}))


def test_correction_preserves_approval_gate(tmp_path):
    store=EditorialStore(tmp_path/"editorial.sqlite3")
    store.initialize()
    key=store.create("Test")[0]["id"]
    _,state,_=store.revise(key,Stage.RESEARCH,{"facts":"A report exists"},0)
    store.approve(key,Stage.RESEARCH,state.current(Stage.RESEARCH),"editor",1)
    draft={"transcript":"Ten reports exist.","cold_open":"Welcome","description":"Report","image_prompt":"Blueprint"}
    store.revise(key,Stage.SCRIPT,draft,2)
    responses=iter([{"findings":[{"quote":"Ten reports","reason":"Unsupported quantity","severity":"blocking"}]},
                    {**draft,"transcript":"A report exists."},{"findings":[]}])
    result=verify_episode(store,key,3,lambda _:json.dumps(next(responses)),"test")
    _,state,payloads=store.get(key)
    assert result["status"]=="reviewed"
    assert result["script_digest"]==state.current(Stage.SCRIPT).digest
    assert payloads["script"]["transcript"]=="A report exists."
    assert not state.approved(Stage.SCRIPT)


def test_correction_limit(tmp_path):
    store=EditorialStore(tmp_path/"editorial.sqlite3")
    store.initialize()
    key=store.create("Test")[0]["id"]
    _,state,_=store.revise(key,Stage.RESEARCH,{"facts":"A report exists"},0)
    store.approve(key,Stage.RESEARCH,state.current(Stage.RESEARCH),"editor",1)
    draft={"transcript":"Ten reports exist.","cold_open":"Welcome","description":"Report","image_prompt":"Blueprint"}
    store.revise(key,Stage.SCRIPT,draft,2)
    finding={"findings":[{"quote":"Ten reports","reason":"Unsupported","severity":"blocking"}]}
    result=verify_episode(store,key,3,lambda _:json.dumps(finding),"test",corrections=0)
    assert result["status"]=="attention"
    assert len(result["passes"])==1
