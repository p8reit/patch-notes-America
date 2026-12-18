from app.editorial_script_quality import quality_findings
from app.editorial_verification import review_script
from app.editorial_preview import build_preview
import json

POLICY = {"estimated_words_per_minute": 140, "cold_open_max_seconds": 25}


def test_detect_live_failure_patterns():
    intro = "Welcome back to Hotfix with Wade Mercer and today we have an interesting report."
    cta = "If you want to hear all our episodes you can visit hotfix.com today."
    script = {"cold_open":intro, "transcript":f"{intro} {cta} More context. {cta}",
              "description":"Report.", "target_minutes":5}
    findings = quality_findings(script, POLICY)
    reasons = [f["reason"] for f in findings]
    assert any("Spoken word count" in r for r in reasons)
    assert any("Cold open repeats" in r for r in reasons)
    assert any("repeated verbatim" in r for r in reasons)
    assert any("web addresses" in r for r in reasons)
    assert all(f["severity"] == "blocking" for f in findings)
    assert all(any(f["quote"] in script[k] for k in ("transcript","cold_open","description")) for f in findings)


def test_good_length_and_no_repetition():
    script = {"cold_open":"A short introduction.", "transcript":" ".join(f"word{i}" for i in range(697)),
              "description":"A report.", "target_minutes":5}
    assert quality_findings(script, POLICY) == []
    script["cold_open"] = " ".join(f"intro{i}" for i in range(59))
    assert any("Cold open exceeds" in f["reason"] for f in quality_findings(script, POLICY))


def test_structured_advisory_is_not_a_waiver():
    class Writer:
        def structured(self, prompt, schema):
            return json.dumps({"findings":[{"passage_id":"p1","reason":"Unsupported inference",
                                           "severity":"advisory","kind":"unsupported",
                                           "evidence_ref":""}]})
    result = review_script({}, {"transcript":"A specific sentence."}, Writer())
    assert result == [{"quote":"A specific sentence.", "reason":"Unsupported inference","severity":"blocking"}]


def test_clean_model_review_cannot_waive_length_failure():
    class Writer:
        def structured(self, prompt, schema):
            return '{"findings":[]}'
    result = review_script({}, {"transcript":"Far too short.","target_minutes":5}, Writer())
    assert len(result) == 1 and result[0]["severity"] == "blocking"


def test_preview_correction_runs_and_still_requires_clean_final_review():
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA
    from app.editorial_workflow import fingerprint
    research = {"angle":"Report","sources":[{"id":"s","title":"Report","url":"https://example.org/r",
                 "retrieved_on":"2026-12-15"}],
                "claims":[{"id":"c","statement":"Report exists","status":"unverified"}]}
    initial = {"transcript":" ".join(f"word{i}" for i in range(520)),"cold_open":"Welcome.","description":"Report.",
               "image_prompt":"Blueprint"}
    fixed = {**initial,"transcript":" ".join(f"word{i}" for i in range(699))}
    class Writer:
        model = "test"
        corrections = 0
        reviews = 0
        def structured(self, prompt, schema):
            if schema == SCRIPT_RESPONSE_SCHEMA:
                if prompt.startswith("Revise"):
                    self.corrections += 1
                    assert self.reviews == 0, "Repair known duration before model review"
                    assert "Add approximately 179 net new spoken words" in prompt
                    return json.dumps(fixed)
                return json.dumps(initial)
            self.reviews += 1
            data = json.loads(prompt.split("INPUT JSON:\n", 1)[1])
            assert any("word698" in p["text"] for p in data["passages"].values())
            return '{"findings":[]}'
    writer = Writer()
    result = build_preview("Report",research,writer,5,fingerprint(research))
    assert writer.corrections == 1
    assert writer.reviews == 1
    assert result["review"] == "reviewed"
    assert result["passes"][0]["findings"][0]["severity"] == "blocking"
    assert result["passes"][-1]["findings"] == []
    assert result["passes"][-1]["digest"] == fingerprint(result["script"])


def test_no_improvement_in_duration_repair_retains_draft_and_limits_corrections():
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA
    from app.editorial_workflow import fingerprint
    research = {"angle":"Report","sources":[{"id":"s","title":"Report","url":"https://example.org/r",
                 "retrieved_on":"2026-12-15"}],
                "claims":[{"id":"c","statement":"Report exists","status":"unverified"}]}
    initial = {"transcript":" ".join(f"word{i}" for i in range(520)), "cold_open":"Welcome.",
               "description":"Report.", "image_prompt":"Blueprint"}
    class Writer:
        model = "test"
        corrections = 0
        reviews = 0
        def structured(self, prompt, schema):
            if schema == SCRIPT_RESPONSE_SCHEMA:
                if prompt.startswith("Revise"):
                    self.corrections += 1
                    data = json.loads(prompt.split("INPUT JSON:\n",1)[1])
                    assert data["script"]["transcript"] == initial["transcript"]
                    if self.corrections == 1:
                        assert self.reviews == 0
                        return 'invalid JSON'
                    return json.dumps({**initial, "transcript":"Far too short."})
                return json.dumps(initial)
            self.reviews += 1
            return '{"findings":[]}'
    writer = Writer()
    result = build_preview("Report", research, writer, 5, fingerprint(research))
    assert writer.corrections == 2 and writer.reviews == 1
    assert result["script"]["transcript"] == initial["transcript"]
    assert result["review"] == "attention"
    assert result["passes"][-1]["digest"] == fingerprint(result["script"])
    assert any("Spoken word count 521" in f["reason"] for f in result["passes"][-1]["findings"])


def test_duration_boundaries():
    for count in (594, 595, 805, 806):
        script = {"cold_open":"Welcome.", "transcript":" ".join(f"word{i}" for i in range(count-1)),
                  "description":"Report.", "target_minutes":5}
        assert bool(quality_findings(script, POLICY)) == (count in (594, 806))
