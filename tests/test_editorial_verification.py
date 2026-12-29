import json
import pytest
from app.editorial_verification import review_script, verify_episode
from app.editorial_store import EditorialStore
from app.editorial_workflow import Stage


def finding(**overrides):
    return {"passage_id":"p1","reason":"Check number","severity":"blocking",
            "kind":"unsupported","evidence_ref":"", **overrides}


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
    from app.editorial_verification import review_schema
    script = {"transcript":"An exact number: 83.3 million. Second sentence.",
              "cold_open":"Welcome.", "description":"Summary."}
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            data = json.loads(prompt.split("INPUT JSON:\n",1)[1])
            assert schema == review_schema(data["passages"], data["evidence"])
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


@pytest.mark.parametrize("ref, source, quote", [
    ("e1", "source:s", "The reported quantity was 83.3 million units."),
    ("e2", "claim:c", "There were 83.3 million units."),
])
def test_contradiction_must_anchor_both_script_and_evidence(ref, source, quote):
    class Writer:
        def structured(self, prompt, schema):
            assert "Equivalent numerical expressions are not contradictions" in prompt
            assert "description is a summary, not spoken narration" in prompt
            assert "Software independently checks word count" in prompt
            data = json.loads(prompt.split("INPUT JSON:\n",1)[1])
            assert data["evidence"][ref] == {"source": source, "text": quote}
            assert "excerpt" not in data["research"]["source_excerpts"][0]
            ordinary, conflict = schema["properties"]["findings"]["items"]["anyOf"]
            fields = ordinary["properties"]
            assert "contradiction" not in fields["kind"]["enum"]
            assert conflict["properties"]["kind"]["enum"] == ["contradiction"]
            assert conflict["properties"]["evidence_ref"]["enum"] == ["e1", "e2"]
            assert "evidence_ref" in conflict["required"]
            assert fields["evidence_ref"]["enum"] == ["", "e1", "e2"]
            assert "evidence_quote" not in fields
            return json.dumps({"findings":[finding(kind="contradiction", severity="advisory",
                evidence_ref=ref)]})
    result = review_script(RESEARCH, {"transcript":"There were 90 million units."}, Writer())
    assert result == [{"quote":"There were 90 million units.",
                       "reason":f"Check number [Evidence {ref} ({source}): {quote}]", "severity":"blocking"}]


@pytest.mark.parametrize("ref", ["source:s", "e999", "e3", ""])
def test_unsubstantiated_contradiction_fails_closed(ref):
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            return json.dumps({"findings":[finding(kind="contradiction",
                evidence_ref=ref)]})
    writer = Writer()
    with pytest.raises(ValueError, match="supplied evidence passage ID"):
        review_script(RESEARCH, {"transcript":"There were 90 million units."}, writer)
    assert writer.calls == 2


def test_identical_evidence_phrase_cannot_be_used_as_a_contradiction():
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            return json.dumps({"findings":[finding(kind="contradiction",
                evidence_ref="e2")]})
    writer = Writer()
    with pytest.raises(ValueError, match="already present"):
        review_script(RESEARCH, {"transcript":"There were 83.3 million units."}, writer)
    assert writer.calls == 2


@pytest.mark.parametrize("kind, severity", [
    ("unsupported", "blocking"), ("policy", "blocking"), ("style", "advisory"),
])
def test_valid_context_does_not_invalidate_non_contradiction_findings(kind, severity):
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            return json.dumps({"findings":[finding(kind=kind, severity="advisory", evidence_ref="e1")]})
    writer = Writer()
    result = review_script(RESEARCH, {"transcript":"There were 90 million units."}, writer)
    assert writer.calls == 1
    assert result == [{"quote":"There were 90 million units.", "severity":severity,
                       "reason":"Check number [Context e1 (source:s): The reported quantity was 83.3 million units.]"}]


def test_unknown_context_still_fails_closed():
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            return json.dumps({"findings":[finding(evidence_ref="e999")]})
    writer = Writer()
    with pytest.raises(ValueError, match="Unknown verification context"):
        review_script(RESEARCH, {"transcript":"There were 90 million units."}, writer)
    assert writer.calls == 2


def test_invalid_correction_retains_blocking_preview_but_fails_production():
    from app.editorial_verification import review_and_correct, InvalidCorrectionResponse
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA
    from app.editorial_workflow import fingerprint
    script = {"transcript":"There were 90 million units.", "cold_open":"Welcome.",
              "description":"Report.", "image_prompt":"Blueprint"}
    class Writer:
        def structured(self, prompt, schema):
            if schema == SCRIPT_RESPONSE_SCHEMA:
                return 'not JSON'
            return json.dumps({"findings":[finding(kind="unsupported")]})
    result, passes = review_and_correct(RESEARCH, script, Writer(), preview=True)
    assert result == script and passes[-1]["digest"] == fingerprint(script)
    assert passes[-1]["findings"][0]["severity"] == "blocking"
    with pytest.raises(InvalidCorrectionResponse):
        review_and_correct(RESEARCH, script, Writer(), preview=False)


@pytest.mark.parametrize("failure_stage", ["review", "correction"])
def test_truncated_inference_preserves_preview_without_approval(failure_stage):
    from app.editorial_verification import review_and_correct
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA, IncompleteModelResponse, parse_model_response
    from app.editorial_workflow import fingerprint
    script = {"transcript":"There were 90 million units.", "cold_open":"Welcome.",
              "description":"Report.", "image_prompt":"Blueprint"}
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            if failure_stage == "review" or schema == SCRIPT_RESPONSE_SCHEMA:
                return parse_model_response(json.dumps({"done":True,"done_reason":"length",
                    "eval_count":8192}))
            return json.dumps({"findings":[finding(kind="unsupported")]})
    writer = Writer()
    result, passes = review_and_correct(RESEARCH, script, writer, preview=True)
    assert result == script and passes[-1]["digest"] == fingerprint(script)
    assert writer.calls == (1 if failure_stage == "review" else 2)
    assert passes[-1]["findings"][0]["severity"] == "blocking"
    if failure_stage == "review":
        assert "Verification incomplete" in passes[-1]["findings"][0]["reason"]
        assert "eval_count=8192" in passes[-1]["findings"][0]["reason"]
    with pytest.raises(IncompleteModelResponse):
        review_and_correct(RESEARCH, script, Writer(), preview=False)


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
                    evidence_ref="e1"))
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


def test_numbered_evidence_retains_exact_source_text_and_excludes_uncertain_claims():
    from app.editorial_verification import evidence_passages
    original = {"source_excerpts":[{"id":"s","excerpt":"First sentence. Next sentence. " + "x"*1200}],
                "claims": RESEARCH["claims"]}
    saved = json.dumps(original)
    evidence = evidence_passages(original)
    assert list(evidence) == [f"e{n}" for n in range(1, 7)]
    for entry in evidence.values():
        assert 0 < len(entry["text"]) <= 500
        if entry["source"] == "source:s":
            assert entry["text"] in original["source_excerpts"][0]["excerpt"]
        else:
            assert entry["source"] == "claim:c"
            assert entry["text"] == RESEARCH["claims"][0]["statement"]
    assert json.dumps(original) == saved


def test_persistently_invalid_structured_preview_is_retained_but_blocked():
    from app.editorial_verification import review_and_correct, InvalidVerificationResponse
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA
    from app.editorial_workflow import fingerprint
    script = {"transcript":"There were 90 million units.", "cold_open":"Welcome.",
              "description":"Report.", "image_prompt":"Blueprint", "target_minutes":5}
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            assert schema != SCRIPT_RESPONSE_SCHEMA, "Invalid review must never drive a rewrite"
            self.calls += 1
            return json.dumps({"findings":[finding(kind="contradiction", evidence_ref="e999")]})
    writer = Writer()
    result, reports = review_and_correct(RESEARCH, script, writer, preview=True)
    assert result == script
    assert writer.calls == 2
    assert reports[-1]["digest"] == fingerprint(script)
    assert reports[-1]["findings"][0]["severity"] == "blocking"
    assert "Verification incomplete after two attempts" in reports[-1]["findings"][0]["reason"]
    assert any("Spoken word count" in f["reason"] for f in reports[-1]["findings"])
    with pytest.raises(InvalidVerificationResponse):
        review_and_correct(RESEARCH, script, Writer(), preview=False)


def test_explicit_year_presence_uses_evidence_not_metadata_or_uncertain_claims():
    from app.editorial_verification import evidence_year_findings

    research = {
        "source_excerpts": [{"id": "s", "excerpt": "The ruling was issued in 2024.",
                             "retrieved_on": "2026-12-18"}],
        "claims": [{"id": "c", "status": "supported", "statement": "The report was released in 2023."},
                   {"id": "u", "status": "uncertain", "statement": "It was a 1978 law."}],
    }
    script = {
        "transcript": ("The 1978 law was amended. The 2024 ruling followed. "
                       "A report came in 2023. The dispute resurfaced in 2026. "
                       "There were 1900 units. They invested in 2000 devices."),
        "cold_open": "The 1978 law matters.",
        "description": "The 2024 ruling.",
    }
    findings = evidence_year_findings(research, script)
    assert [f["quote"] for f in findings] == [
        "The 1978 law was amended.", "The dispute resurfaced in 2026."]
    assert all(f["severity"] == "blocking" for f in findings)
    assert evidence_year_findings({"claims": research["claims"]}, script) == []


@pytest.mark.parametrize("truncated", [False, True])
def test_absent_explicit_year_blocks_even_if_model_omits_it(truncated):
    from app.editorial_verification import review_and_correct
    from app.editorial_local_writer import parse_model_response

    class Writer:
        def structured(self, prompt, schema):
            assert "Check the entire surrounding passage sequence" in prompt
            assert "Do not conflate separate proceedings" in prompt
            assert "the chronology agrees" in prompt
            assert "a more precise figure is supported if it appears" in prompt
            if truncated:
                return parse_model_response(json.dumps({"done": True, "done_reason": "length"}))
            return '{"findings":[]}'

    script = {"transcript": "The 1978 law was relevant."}
    draft, passes = review_and_correct(RESEARCH, script, Writer(), corrections=0, preview=True)
    assert draft == script
    assert any(f["severity"] == "blocking" and "Explicit year 1978" in f["reason"]
               for f in passes[-1]["findings"])


def preview_script(count=700):
    transcript = "Supported introduction. Unsupported detail. The 1978 law was disputed. Supported ending."
    transcript += "\n\n" + " ".join(f"word{i}" for i in range(count - len(transcript.split()) - 1))
    return {"transcript": transcript, "cold_open": "Welcome.", "description": "Report.",
            "image_prompt": "Blueprint", "target_minutes": 5, "word_count": count,
            "generation": {"model": "test", "research_digest": "original"}}


def test_targeted_preview_correction_preserves_unaffected_text_and_requires_final_review():
    from app.editorial_verification import review_and_correct
    from app.editorial_workflow import fingerprint

    script = preview_script()
    original = json.dumps(script)

    class Writer:
        reviews = 0
        edits = 0
        def structured(self, prompt, schema):
            data = json.loads(prompt.split("INPUT JSON:\n", 1)[1])
            if schema.get("required") == ["edits"]:
                self.edits += 1
                assert list(data["targets"]) == ["p2", "p3"]
                fields = schema["properties"]["edits"]["items"]["properties"]
                assert fields["passage_id"]["enum"] == ["p2", "p3"]
                assert "net change -105 to +105" in prompt
                assert "Omit an edit if the finding is false" in prompt
                return json.dumps({"edits": [
                    {"passage_id": "p2", "replacement": "Supported detail."},
                    {"passage_id": "p3", "replacement": "The law was disputed."},
                ]})
            self.reviews += 1
            if self.reviews == 1:
                return json.dumps({"findings": [
                    finding(passage_id="p2", reason="Unsupported detail"),
                    finding(passage_id="p1", reason="Optional transition", kind="style", severity="advisory")
                ]})
            assert data["passages"]["p2"]["text"] == "Supported detail."
            assert data["passages"]["p3"]["text"] == "The law was disputed."
            return '{"findings":[]}'

    writer = Writer()
    revised, reports = review_and_correct(RESEARCH, script, writer, preview=True)
    assert writer.edits == 1 and writer.reviews == 2
    assert json.dumps(script) == original
    expected = script["transcript"].replace("Unsupported detail.", "Supported detail.").replace("The 1978 law", "The law")
    assert revised["transcript"] == expected
    assert revised["word_count"] == 699
    assert revised["generation"] == script["generation"]
    assert all(revised[k] == script[k] for k in ("cold_open", "description", "image_prompt"))
    assert reports[0]["digest"] == fingerprint(script)
    assert reports[-1] == {"digest": fingerprint(revised), "findings": []}


@pytest.mark.parametrize("edits", [
    [{"passage_id": "p999", "replacement": "Invented."}],
    [{"passage_id": "p2", "replacement": "New."}, {"passage_id": "p2", "replacement": "Again."}],
    [{"passage_id": "p1", "replacement": "Unauthorized edit."}],
    [{"passage_id": "p2", "replacement": "word " * 151}],
    [{"passage_id": "p2", "replacement": "New.", "field": "description"}],
])
def test_targeted_preview_rejects_invalid_edit_atomically(edits):
    from app.editorial_verification import apply_passage_edits, correction_targets, InvalidCorrectionResponse

    script = preview_script()
    saved = json.dumps(script)
    targets = correction_targets(script, [{"quote": "Unsupported detail.", "reason": "Check", "severity": "blocking"}])
    with pytest.raises(InvalidCorrectionResponse):
        apply_passage_edits(script, targets, json.dumps({"edits": edits}))
    assert json.dumps(script) == saved


def test_ambiguous_anchor_is_not_rewritten_and_remains_blocked():
    from app.editorial_verification import review_and_correct

    script = preview_script()
    script["description"] = "Unsupported detail."
    class Writer:
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            assert schema.get("required") != ["edits"], "Ambiguous target must not be edited"
            # No source excerpts, so only this ambiguous blocker exists.
            return json.dumps({"findings": [finding(passage_id="p2")]})

    writer = Writer()
    revised, reports = review_and_correct({}, script, writer, preview=True)
    assert writer.calls == 1 and revised == script
    assert reports[-1]["findings"][0]["severity"] == "blocking"


@pytest.mark.parametrize("mode", ["truncated", "declined", "duration"])
def test_targeted_preview_retains_last_reviewed_draft(mode):
    from app.editorial_verification import review_and_correct
    from app.editorial_local_writer import parse_model_response
    from app.editorial_workflow import fingerprint

    script = preview_script(595)
    class Writer:
        edits = 0
        reviews = 0
        def structured(self, prompt, schema):
            if schema.get("required") == ["edits"]:
                self.edits += 1
                if mode == "truncated":
                    return parse_model_response(json.dumps({"done": True, "done_reason": "length",
                                                            "eval_count": 2048}))
                if mode == "declined":
                    return '{"edits":[]}'
                return '{"edits":[{"passage_id":"p2","replacement":""}]}'
            self.reviews += 1
            return json.dumps({"findings": [finding(passage_id="p2")]})

    writer = Writer()
    revised, reports = review_and_correct({}, script, writer, preview=True)
    assert revised == script
    assert writer.reviews == 1
    assert writer.edits == (2 if mode == "duration" else 1)
    assert reports[-1]["digest"] == fingerprint(script)
    assert reports[-1]["findings"][0]["severity"] == "blocking"


def test_targeted_preview_rejects_deleting_required_field():
    from app.editorial_verification import apply_passage_edits, correction_targets, InvalidCorrectionResponse

    script = preview_script()
    targets = correction_targets(script, [{"quote": "Welcome.", "reason": "Check", "severity": "blocking"}])
    key = next(iter(targets))
    with pytest.raises(InvalidCorrectionResponse, match="required script field"):
        apply_passage_edits(script, targets, json.dumps({"edits": [
            {"passage_id": key, "replacement": ""}
        ]}))


def test_targeted_preview_skips_chunk_cutting_across_word():
    from app.editorial_verification import correction_targets, script_passages

    script = {"transcript": "x" * 1800 + "y" * 50}
    quote = script_passages(script)["p2"]["text"]
    assert not correction_targets(script, [{"quote": quote, "reason": "Check", "severity": "blocking"}])


def test_matched_role_and_amount_are_leads_not_proof():
    research = {"source_excerpts": [{"id": "s", "excerpt":
        "Facebook\nA spokesperson for the board denied the 83.3 million figure."}]}

    class Writer:
        def structured(self, prompt, schema):
            data = json.loads(prompt.split("INPUT JSON:\n")[1])
            assert data["lexical_matches"] == {"p1": ["e2"], "p2": ["e2"]}
            assert "same role suffices" in prompt
            assert "opening narration and cold open together" in prompt
            return json.dumps({"findings": [finding(kind="contradiction", severity="advisory",
                evidence_ref="e2", reason="Confirmed reverses denied")]})

    result = review_script(research, {"transcript":
        "A spokesperson for the board confirmed it. They reported 83.3 million."}, Writer())
    assert result[0]["severity"] == "blocking"
    assert "denied" in result[0]["reason"]


def test_navigation_citation_requires_fresh_review_and_preserves_real_blocker():
    class Writer:
        calls = 0

        def structured(self, prompt, schema):
            self.calls += 1
            if self.calls == 1:
                return json.dumps({"findings": [finding(kind="contradiction", evidence_ref="e1")]})
            assert "Navigation label" in prompt
            return json.dumps({"findings": [finding(kind="unsupported", severity="advisory",
                reason="No support for this amount")]})

    writer = Writer()
    result = review_script({"source_excerpts": [{"id": "s", "excerpt": "Facebook"}]},
                           {"transcript": "They spent 23 million."}, writer)
    assert writer.calls == 2
    assert result[0]["severity"] == "blocking"


@pytest.mark.parametrize("source, ref, verdict, retained", [
    ("The panel approved 83.3 million.", "e1", True, False),
    ("The factory spent 83.3 million.", "e1", True, True),
    ("The panel approved 83 million.", "e1", True, True),
    ("The panel approved 83.3 billion.", "e1", True, True),
    ("The panel did not approve 83.3 million.", "e1", True, True),
    ("The panel approved 83.3 million.", "e999", True, True),
    ("The panel approved 83.3 million.", "e1", False, True),
    ("The panel approved 83.3 million.", "e1", None, True),
])
def test_preview_recheck_requires_positive_grounded_verdict(source, ref, verdict, retained):
    class Writer:
        def structured(self, prompt, schema):
            if schema["required"] == ["checks"]:
                if verdict is None:
                    return '{"checks":[]}'
                return json.dumps({"checks": [{"id": "0", "refs": [ref],
                    "fully_supported": verdict, "reason": "Compared the vote and amount."}]})
            return json.dumps({"findings": [finding(), finding(kind="policy", reason="Missing CTA")]})

    research = {"source_excerpts": [{"id": "s", "excerpt": source}]}
    script = {"transcript": "The panel approved 83.3 million."}
    result = review_script(research, script, Writer(), preview=True)
    assert ("Check number" in [f["reason"] for f in result]) == retained
    assert result[-1]["reason"] == "Missing CTA"
    assert len(review_script(research, script, Writer())) == 2


@pytest.mark.parametrize("wrong", [
    finding(kind="contradiction", evidence_ref="e1", reason="The vote was in 2022, not 2023."),
    finding(reason="The passage states, 'The commission subsequently published the final tally.'"),
    finding(reason="The script states, 'The commission subsequently published the final tally.'"),
    finding(reason="The script states 'The commission subsequently published the final tally.'"),
])
def test_misdirected_objection_retries_and_retains_real_date_conflict(wrong):
    class Writer:
        calls = 0

        def structured(self, prompt, schema):
            self.calls += 1
            if self.calls == 2 and wrong["kind"] == "contradiction":
                assert "Undated citation e1" in prompt
                assert "year conflict for p1" in prompt
                assert "dated leads ['e2']" in prompt
            return json.dumps({"findings": [wrong if self.calls == 1 else finding(
                kind="contradiction", evidence_ref="e2", reason="The vote was in 2022, not 2023.")]})

    writer = Writer()
    result = review_script({"source_excerpts": [{"id": "s", "excerpt":
        "The vote was final. The vote took place in 2022."}]},
        {"transcript": "The vote was in 2023. The commission subsequently published the final tally."},
        writer)
    assert writer.calls == 2
    assert result[0]["severity"] == "blocking"
    assert "[Evidence e2" in result[0]["reason"]


def test_preview_rejects_patch_introducing_repeated_narration():
    from app.editorial_verification import review_and_correct

    class Writer:
        def structured(self, prompt, schema):
            if schema.get("required") == ["edits"]:
                return json.dumps({"edits": [{"passage_id": "p2", "replacement":
                    " ".join(f"word{i}" for i in range(15))}]})
            return json.dumps({"findings": [finding(passage_id="p2")]})

    original = preview_script()
    revised, reports = review_and_correct({}, original, Writer(), preview=True)
    assert revised == original
    assert len(reports) == 1
    assert reports[0]["findings"][0]["severity"] == "blocking"


@pytest.mark.parametrize("text", [
    'She said “We voted; they objected and the board agreed.”',
    'If the panel agrees and the court approves, the order takes effect.',
    'The order (signed; still under appeal) remains in effect.',
])
def test_claim_boundaries_preserve_scope(text):
    from app.editorial_verification import claim_passages, script_passages
    passages = script_passages({"transcript": text})
    assert claim_passages(passages) == passages


@pytest.mark.parametrize("mode", ["supported", "missing", "wrong_ref", "denied", "duplicate"])
def test_claim_review_requires_every_clause_and_preserves_patch_target(mode):
    from app.editorial_verification import correction_targets
    sentence = "The jury awarded damages in 2023; the court rejected his appeal in 2024."
    script = {"transcript": sentence}
    research = {"source_excerpts": [{"id": "s", "excerpt":
        "The jury awarded damages in 2023. The court rejected his appeal in 2024."}]}

    class Writer:
        def structured(self, prompt, schema):
            data = json.loads(prompt.split("INPUT JSON:\n")[1])
            if schema["required"] == ["findings"]:
                assert data["claim_context"] == {"p1": sentence}
                assert list(data["passages"]) == ["p1c1", "p1c2"]
                assert data["lexical_matches"] == {"p1c1": ["e1"], "p1c2": ["e2"]}
                return json.dumps({"findings": [finding(passage_id="p1c2")]})
            assert all(case["context"] == sentence for case in data.values())
            checks = [{"id": key, "reason": "Compared event and date.",
                       "refs": list(case["sources"]), "fully_supported": True}
                      for key, case in data.items()]
            if mode == "missing":
                checks.pop(0)
            if mode == "wrong_ref":
                checks[0]["refs"] = ["e2"]
            if mode == "denied":
                checks[0]["fully_supported"] = False
            if mode == "duplicate":
                checks[0] = checks[1]
            return json.dumps({"checks": checks})

    result = review_script(research, script, Writer(), preview=True)
    if mode == "supported":
        assert result == []
    else:
        assert result[0]["severity"] == "blocking"
        assert result[0]["quote"] == "the court rejected his appeal in 2024."
        assert correction_targets(script, result)["p1"]["text"] == sentence


def test_claim_contradiction_and_absent_year_cannot_be_cleared():
    class Writer:
        def structured(self, prompt, schema):
            assert schema["required"] == ["findings"]
            return json.dumps({"findings": [finding(passage_id="p1c2", kind="contradiction",
                evidence_ref="e1", reason="The appeal was in 2024.", severity="advisory")]})

    result = review_script({"source_excerpts": [{"id": "s", "excerpt": "He appealed in 2024."}]},
                           {"transcript": "The jury voted; he appealed in 2025."}, Writer(), preview=True)
    assert len(result) == 2
    assert all(f["severity"] == "blocking" for f in result)
    assert "Explicit year 2025" in result[1]["reason"]


def test_shared_speaker_claims_and_noun_lists():
    from app.editorial_verification import claim_passages, script_passages
    text = ('A spokesperson described a “long and difficult process,” and said it ended. '
            'They discussed costs, staffing, and a former manager working abroad. '
            'The bill passed and the mayor signed it.')
    claims = claim_passages(script_passages({"transcript": text}))
    assert list(claims) == ["p1c1", "p1c2", "p2", "p3c1", "p3c2"]
    assert claims["p1c2"]["text"] == "and said it ended."
    assert claims["p1c2"]["parent"] == "p1"
    assert claims["p3c2"]["text"] == "and the mayor signed it."


def test_preview_reading_groups_keep_repeated_sentences_and_fields_separate():
    from app.editorial_verification import claim_passages, reading_groups, script_passages
    doc = {"transcript": "He spoke while he was president. That was the claim.\n\n"
           "That was the claim. So if the motion succeeds, he may leave and the court may adjourn.",
           "cold_open": "That was the claim.", "description": "That was the claim."}
    passages = claim_passages(script_passages(doc))
    assert reading_groups(doc, passages) == [["p1", "p2"], ["p3", "p4"], ["p5"], ["p6"]]
    assert passages["p1"]["text"] == "He spoke while he was president."
    assert passages["p4"]["text"].endswith("and the court may adjourn.")


@pytest.mark.parametrize("kind", ["unsupported", "contradiction", "policy"])
def test_context_never_excuses_unsupported_consequence_or_false_attribution(kind):
    script = {"transcript": "The panel may release funds. That is the mayor’s position.\n\n"
              "The hearing continues."}
    research = {"source_excerpts": [{"id": "s", "excerpt": "The panel may hold a hearing."}]}

    class Writer:
        def structured(self, prompt, schema):
            data = json.loads(prompt.split("INPUT JSON:\n")[1])
            if schema["required"] == ["checks"]:
                assert data["0"]["context"] == "The panel may release funds. That is the mayor’s position."
                return json.dumps({"checks": [{"id": "0", "reason": "No funding decision.",
                    "fully_supported": False, "refs": ["e1"]}]})
            assert data["paragraphs"] == [["p1", "p2"], ["p3"]]
            assert data["SCRIPT"] == [
                "transcript: [p1] The panel may release funds. [p2] That is the mayor’s position.",
                "transcript: [p3] The hearing continues.",
            ]
            assert data["evidence"]["e1"]["text"] == "The panel may hold a hearing."
            assert "premise AND the proposed consequence" in prompt
            return json.dumps({"findings": [finding(kind=kind, evidence_ref="e1",
                severity="advisory", reason="Source only mentions a hearing.")]})

    result = review_script(research, script, Writer(), preview=True)
    assert result[0]["severity"] == "blocking"
    assert result[0]["quote"] == "The panel may release funds."


def test_clean_model_cannot_waive_calendar_year_and_dollar_errors():
    class Writer:
        def structured(self, prompt, schema):
            return '{"findings":[]}'

    research = {"source_excerpts": [{"id": "s", "excerpt": "On March 3, 2026 the cost was $5m."}],
                "claims": [{"status": "uncertain", "statement": "In 1982 it was $900 million."}]}
    result = review_script(research, {"transcript": "On March 3, 1982 the cost was $900 million."},
                           Writer(), preview=True)
    assert len(result) == 2 and all(f["severity"] == "blocking" for f in result)
    assert "1982" in result[0]["reason"] and "$900 million" in result[1]["reason"]


@pytest.mark.parametrize("amount", ["$5,000,000", "$5 million", "5 million dollars", "$5.0M"])
def test_equivalent_money_scales_and_real_conflicts(amount):
    from app.editorial_verification import evidence_number_findings
    research = {"source_excerpts": [{"excerpt": "Total $5m."}]}
    assert not evidence_number_findings(research, {"transcript": f"Total {amount}."})
    assert evidence_number_findings(research, {"description": "Total $5 billion."})


@pytest.mark.parametrize("amount", ["three hours", "3 hours", "3-hour", "180 minutes"])
def test_unrelated_duration_statistic_blocks_even_when_model_returns_clean(amount):
    from app.editorial_verification import evidence_number_findings
    research = {"source_excerpts": [{"id": "s", "excerpt": "A glossary added three entries."}],
                "claims": [{"status": "uncertain", "statement": "Use averages three hours."}]}
    doc = {"cold_open": f"A study reported {amount} of use.", "transcript": "The glossary expanded."}

    class Writer:
        def structured(self, prompt, schema):
            return '{"findings":[]}'

    findings = review_script(research, doc, Writer(), preview=True)
    assert len(findings) == 1 and findings[0]["severity"] == "blocking"
    assert findings[0]["quote"] == doc["cold_open"]
    research["source_excerpts"][0]["excerpt"] += " It measured 180 minutes of use."
    assert evidence_number_findings(research, doc) == []


def test_no_contradiction_option_without_evidence():
    from app.editorial_verification import review_schema
    fields = review_schema({"p1": {}}, {})["properties"]["findings"]["items"]["properties"]
    assert fields["evidence_ref"]["enum"] == [""]
    assert "contradiction" not in fields["kind"]["enum"]


def test_retry_requires_real_source_for_contradiction():
    class Reviewer:
        calls = 0

        def structured(self, prompt, schema):
            self.calls += 1
            branches = schema["properties"]["findings"]["items"]["anyOf"]
            assert all("p1" in branch["properties"]["passage_id"]["enum"] for branch in branches)
            ref = "" if self.calls == 1 else "e1"
            return json.dumps({"findings": [finding(kind="contradiction", evidence_ref=ref)]})

    reviewer = Reviewer()
    result = review_script(RESEARCH, {"transcript": "There were 90 million units."},
                           reviewer, batched=True)
    assert reviewer.calls == 2 and result[0]["severity"] == "blocking"
    assert "[Evidence e1" in result[0]["reason"]
