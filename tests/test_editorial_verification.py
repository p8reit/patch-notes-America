import json
import pytest
from app.editorial_verification import review_script, verify_episode
from app.editorial_store import EditorialStore
from app.editorial_workflow import Stage


def finding(**overrides):
    return {"passage_id":"p1","reason":"Check number","severity":"blocking",
            "kind":"unsupported","evidence_ref":"","evidence_quote":"", **overrides}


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
            return json.dumps({"findings":[finding(passage_id="p999" if self.calls == 1 else "p1")]})
    writer = Writer()
    findings = review_script({}, script, writer, preview=True)
    assert writer.calls == 2
    assert findings == [{"quote":"An exact number: 83.3 million.",
                         "reason":"Check number", "severity":"blocking"}]


@pytest.mark.parametrize("finding", [
    finding(passage_id="p999"),
    finding(reason=" "),
    finding(severity="unknown"),
    finding(kind="unknown"),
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


def test_passage_initials_titles_and_decimals():
    from app.editorial_verification import script_passages
    text = "Dr. E. Jean Smith reported 83.3 million units. The report is available."
    passages = script_passages({"transcript": text})
    assert passages["p1"]["text"] == "Dr. E. Jean Smith reported 83.3 million units."
    assert passages["p2"]["text"] == "The report is available."


RESEARCH = {
    "source_excerpts": [{"id":"s","excerpt":"The reported quantity was 83.3 million units."}],
    "claims": [{"id":"c","status":"supported","statement":"There were 83.3 million units."},
               {"id":"u","status":"uncertain","statement":"There were 90 million units."}],
}


@pytest.mark.parametrize("ref, quote", [
    ("source:s", "83.3 million units"),
    ("claim:c", "83.3 million units"),
])
def test_contradiction_must_anchor_both_script_and_evidence(ref, quote):
    class Writer:
        def structured(self, prompt, schema):
            assert "Equivalent numerical expressions are not contradictions" in prompt
            assert "description is a summary, not spoken narration" in prompt
            assert "Software independently checks word count" in prompt
            return json.dumps({"findings":[finding(kind="contradiction", severity="advisory",
                evidence_ref=ref, evidence_quote=quote)]})
    result = review_script(RESEARCH, {"transcript":"There were 90 million units."}, Writer())
    assert result == [{"quote":"There were 90 million units.",
                       "reason":f"Check number [Evidence {ref}: {quote}]", "severity":"blocking"}]


@pytest.mark.parametrize("ref, quote", [
    ("source:s", "5.6 million"),
    ("source:missing", "83.3 million units"),
    ("claim:u", "90 million units"),
    ("source:s", ""),
])
def test_unsubstantiated_contradiction_fails_closed(ref, quote):
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            return json.dumps({"findings":[finding(kind="contradiction",
                evidence_ref=ref, evidence_quote=quote)]})
    writer = Writer()
    with pytest.raises(ValueError, match="exact supplied evidence"):
        review_script(RESEARCH, {"transcript":"There were 90 million units."}, writer)
    assert writer.calls == 2


def test_identical_evidence_phrase_cannot_be_used_as_a_contradiction():
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            return json.dumps({"findings":[finding(kind="contradiction",
                evidence_ref="source:s", evidence_quote="83.3 million units")]})
    writer = Writer()
    with pytest.raises(ValueError, match="already present"):
        review_script(RESEARCH, {"transcript":"There were 83.3 million units."}, writer)
    assert writer.calls == 2


def test_optional_style_is_advisory_but_only_blockers_drive_correction():
    from app.editorial_verification import review_and_correct
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA
    from app.editorial_workflow import fingerprint
    script = {"transcript":"There were 90 million units.", "cold_open":"Welcome.",
              "description":"Report.", "image_prompt":"Blueprint"}
    class Writer:
        corrected = False
        def structured(self, prompt, schema):
            if schema == SCRIPT_RESPONSE_SCHEMA:
                data = json.loads(prompt.split("INPUT JSON:\n",1)[1])
                assert len(data["findings"]) == 1
                assert data["findings"][0]["severity"] == "blocking"
                self.corrected = True
                return json.dumps({**script, "transcript":"There were 83.3 million units."})
            results = [finding(kind="style", severity="advisory", reason="Optional smoother transition")]
            if not self.corrected:
                results.append(finding(kind="contradiction", severity="advisory",
                    evidence_ref="source:s", evidence_quote="83.3 million units"))
            return json.dumps({"findings":results})
    writer = Writer()
    result, reports = review_and_correct(RESEARCH, script, writer, preview=True)
    assert writer.corrected
    assert reports[0]["findings"][0]["severity"] == "advisory"
    assert reports[-1]["findings"][0]["severity"] == "advisory"
    assert all(f["severity"] != "blocking" for f in reports[-1]["findings"])
    assert reports[-1]["digest"] == fingerprint(result)


def test_reject_shorter_out_of_range_corrections_without_losing_reviewed_draft():
    from app.editorial_verification import review_and_correct
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA
    from app.editorial_workflow import fingerprint
    initial = {"transcript":" ".join(f"word{i}" for i in range(583)), "cold_open":"Welcome.",
               "description":"Report.", "image_prompt":"Blueprint", "target_minutes":5}
    class Writer:
        corrections = 0
        reviews = 0
        def structured(self, prompt, schema):
            if schema == SCRIPT_RESPONSE_SCHEMA:
                self.corrections += 1
                assert "Return 595–805 combined spoken words" in prompt
                return json.dumps({**initial, "transcript":"Too short."})
            self.reviews += 1
            return '{"findings":[]}'
    writer = Writer()
    result, reports = review_and_correct({}, initial, writer)
    assert writer.corrections == 2
    assert writer.reviews == 1
    assert result == initial
    assert reports[-1]["digest"] == fingerprint(initial)
    assert any(f["severity"] == "blocking" for f in reports[-1]["findings"])
