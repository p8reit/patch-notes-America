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


def test_structured_review_maps_exact_passages_and_retries():
    from app.editorial_verification import PASSAGE_FINDINGS_SCHEMA
    script = {"transcript":"An exact number: 83.3 million. Second sentence.",
              "cold_open":"Welcome.", "description":"Summary."}
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            assert schema == PASSAGE_FINDINGS_SCHEMA
            data = json.loads(prompt.split("INPUT JSON:\n",1)[1])
            assert data["passages"]["p1"]["text"] == "An exact number: 83.3 million."
            if self.calls == 2:
                assert "previous response was invalid" in prompt
            return json.dumps({"findings":[{"passage_id":"p999" if self.calls == 1 else "p1",
                  "reason":"Check number", "severity":"blocking"}]})
    writer = Writer()
    findings = review_script({}, script, writer, preview=True)
    assert writer.calls == 2
    assert findings == [{"quote":"An exact number: 83.3 million.",
                         "reason":"Check number", "severity":"blocking"}]


@pytest.mark.parametrize("finding", [
    {"passage_id":"p999","reason":"Check","severity":"blocking"},
    {"passage_id":"p1","reason":" ","severity":"blocking"},
    {"passage_id":"p1","reason":"Check","severity":"unknown"},
])
def test_structured_review_persistent_invalid_findings_fail(finding):
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            return json.dumps({"findings":[finding]})
    writer = Writer()
    with pytest.raises(ValueError, match="verification"):
        review_script({}, {"transcript":"Actual text."}, writer)
    assert writer.calls == 2


def test_passages_are_exact_bounded_substrings():
    from app.editorial_verification import script_passages
    script = {"transcript":"First sentence.\nSecond sentence! " + "x"*4000,
              "cold_open":"Welcome.", "description":"Summary."}
    passages = script_passages(script)
    assert len(passages) == 7
    for passage in passages.values():
        assert 0 < len(passage["text"]) <= 1800
        assert passage["text"] in script[passage["field"]]
