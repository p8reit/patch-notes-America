from app.editorial_script_quality import quality_findings
from app.editorial_verification import review_script
from app.editorial_preview import build_preview
import json
import pytest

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
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA, EXPANSION_RESPONSE_SCHEMA
    from app.editorial_workflow import fingerprint
    research = {"angle":"Report","sources":[{"id":"s","title":"Report","url":"https://example.org/r",
                 "retrieved_on":"2026-12-15"}],
                "claims":[{"id":"c","statement":"Report exists","status":"unverified"}]}
    before = " ".join(f"word{i}" for i in range(620))
    close = " ".join(f"word{i}" for i in range(620, 640))
    initial = {"transcript":before + "\n\n" + close,"cold_open":"Welcome.","description":"Report.",
               "image_prompt":"Blueprint"}
    addition = " ".join(f"new{i}" for i in range(309))
    class Writer:
        model = "test"
        corrections = 0
        reviews = 0
        def structured(self, prompt, schema):
            if schema == EXPANSION_RESPONSE_SCHEMA:
                self.corrections += 1
                assert self.reviews == 0, "Repair known duration before model review"
                assert "approximately 309 words" in prompt
                assert "listener question" in prompt
                data = json.loads(prompt.split("INPUT JSON:\n", 1)[1])
                assert data["before"] == before and data["ending"] == close
                return json.dumps({"addition": addition})
            if schema == SCRIPT_RESPONSE_SCHEMA:
                assert not prompt.startswith("Revise"), "Length-only repair must not rewrite the entire draft"
                assert "about 950 total spoken words" in prompt
                assert "922–978 words at 190" in prompt
                assert "Never change speaking speed" in prompt
                return json.dumps(initial)
            self.reviews += 1
            data = json.loads(prompt.split("INPUT JSON:\n", 1)[1])
            assert any("new308" in p["text"] for p in data["passages"].values())
            assert any(close == p["text"] for p in data["passages"].values())
            return '{"findings":[]}'
    writer = Writer()
    result = build_preview("Report",research,writer,5,fingerprint(research))
    assert writer.corrections == 1
    assert writer.reviews == 1
    assert result["script"]["transcript"] == "\n\n".join((before, addition, close))
    assert result["script"]["word_count"] == 950
    assert result["script"]["estimated_runtime_minutes"] == 5.0
    assert all(result["script"][k] == initial[k] for k in ("cold_open", "description", "image_prompt"))
    assert result["review"] == "reviewed"
    assert result["passes"][0]["findings"][0]["severity"] == "blocking"
    assert result["passes"][-1]["findings"] == []
    assert result["passes"][-1]["digest"] == fingerprint(result["script"])


@pytest.mark.parametrize("truncated", [False, True])
def test_no_improvement_in_duration_repair_retains_draft_and_limits_corrections(truncated):
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA, EXPANSION_RESPONSE_SCHEMA, parse_model_response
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
            if schema == EXPANSION_RESPONSE_SCHEMA:
                self.corrections += 1
                data = json.loads(prompt.split("INPUT JSON:\n",1)[1])
                assert data["ending"] == initial["transcript"]
                if self.corrections == 1:
                    assert self.reviews == 0
                if truncated:
                    return parse_model_response(json.dumps({"done": True, "done_reason": "length",
                        "prompt_eval_count": 3000, "eval_count": 1024}))
                return 'invalid JSON'
            if schema == SCRIPT_RESPONSE_SCHEMA:
                assert not prompt.startswith("Revise")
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


def test_measured_rate_overrides_and_legacy_fallback():
    from app.editorial_script_quality import duration_bounds, speaking_rate
    wade = {"host": "Wade Mercer", "target_minutes": 5, "transcript": "word " * 950}
    assert duration_bounds(wade, POLICY) == (950, 922, 978)
    assert duration_bounds(dict(wade, target_minutes=10), POLICY) == (950, 1411, 1909)
    assert duration_bounds(dict(wade, host="Guest"), POLICY) == (950, 595, 805)
    assert speaking_rate({}, POLICY) == 140
    assert speaking_rate({"host": "Guest"}, POLICY) == 140
    calibrated = {**POLICY, "host_words_per_minute": {"Guest": 150}}
    assert speaking_rate({"host": "Guest"}, calibrated) == 150
    assert speaking_rate(wade, calibrated) == 190
    assert speaking_rate(dict(wade, target_minutes=10), POLICY) == 166
    assert speaking_rate(wade, {"host_words_per_minute": {"Wade Mercer": 180}}) == 180
    with pytest.raises(ValueError):
        speaking_rate(wade, {"host_words_per_minute": {"Wade Mercer": 0}})


def test_measured_rate_preserves_duration_and_cold_open_gates():
    doc = {"host": "Wade Mercer", "target_minutes": 5}
    for n in (831, 921, 922, 947, 978, 979):
        doc["transcript"] = " ".join(f"w{i}" for i in range(n))
        assert bool(quality_findings(doc, POLICY)) == (n in (831, 921, 979))
    doc["transcript"] = " ".join(f"w{i}" for i in range(870))
    doc["cold_open"] = " ".join(f"intro{i}" for i in range(80))
    assert "Cold open exceeds 79 words" in quality_findings(doc, POLICY)[0]["reason"]


def test_wade_deep_dive_target_counts_open_once_and_preserves_other_rates():
    from app.editorial_script_quality import duration_bounds, speaking_rate
    plan = {"host": "Wade Mercer", "target_minutes": 25,
            "cold_open": "Two worms.", "transcript": "word " * 5198}
    assert speaking_rate(plan, POLICY) * 25 == 5200
    assert duration_bounds(plan, POLICY) == (5200, 4420, 5980)
    assert speaking_rate(dict(plan, target_minutes=5), POLICY) == 190
    assert speaking_rate(dict(plan, target_minutes=40), POLICY) == 166
    assert speaking_rate(dict(plan, host="Guest"), POLICY) == 140
    assert speaking_rate(plan, {"host_words_per_minute": {"Wade Mercer": 180}}) == 180


def test_spoken_source_tags_and_markdown_are_blockers_without_mutating_text():
    tag = "[0123456789abcdef01234567]"
    draft = {"cold_open": "Can we *make* plastic?", "transcript": f"An **example**. {tag} Again. {tag}"}
    original = draft.copy()
    findings = quality_findings(draft, POLICY)
    assert draft == original
    assert [f["quote"] for f in findings] == ["*make*", tag, "**example**"]
    assert all(f["severity"] == "blocking" for f in findings)
    assert "Found 2 in the narration" in findings[1]["reason"]


def test_numeric_brackets_and_arithmetic_are_not_source_tags():
    assert not quality_findings({"transcript": "See [2025]. Calculate 2 * 3 * 4.",
                                 "description": "[0123456789abcdef01234567]"}, POLICY)
