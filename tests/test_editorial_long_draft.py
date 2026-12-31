import json

import pytest

from app import editorial_verification as verification
from app.editorial_local_writer import EXPANSION_RESPONSE_SCHEMA, IncompleteModelResponse
from app.editorial_store import Conflict, EditorialStore
from app.editorial_workflow import Stage


def episode(tmp_path, monkeypatch, words):
    monkeypatch.setattr(verification, "load_policy", lambda: {"estimated_words_per_minute": 208})
    store = EditorialStore(tmp_path / "editorial.sqlite3")
    store.initialize()
    key = store.create("Qualification")[0]["id"]
    claims = [{"id": str(i), "statement": f"Topic {i}", "status": "supported"} for i in range(8)]
    _, state, _ = store.revise(key, Stage.RESEARCH, {"claims": claims}, 0)
    store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "editor", 1)
    draft = {"target_minutes": 25, "host": "Wade Mercer", "format": "hotfix",
             "cold_open": "Hello.", "description": "Summary.", "image_prompt": "Lab",
             "transcript": " ".join(f"start{i}" for i in range(words-2)) + ".\n\nGoodbye."}
    store.revise(key, Stage.SCRIPT, draft, 2)
    return store, key


class Writer:
    def __init__(self):
        self.additions = 0
        self.batches = []

    def structured(self, prompt, schema):
        data = json.loads(prompt.split("INPUT JSON:\n")[1])
        if schema == EXPANSION_RESPONSE_SCHEMA:
            self.additions += 1
            assert 0 < data["words"] <= 320
            text = " ".join(f"section{self.additions}word{i}" for i in range(data["words"]))
            return json.dumps({"addition": text + "."})
        assert schema["required"] == ["findings"]
        self.batches.append(data["passages"])
        return '{"findings":[]}'


@pytest.mark.parametrize("words", [240, 1296])
def test_qualifying_draft_repaired_and_reviewed(tmp_path, monkeypatch, words):
    store, key = episode(tmp_path, monkeypatch, words)
    writer = Writer()
    report = verification.verify_episode(store, key, 3, writer, "local")
    _, state, docs = store.get(key)
    script = docs["script"]
    assert report["status"] == "reviewed"
    assert report["script_digest"] == state.current(Stage.SCRIPT).digest
    assert state.approved(Stage.RESEARCH) and not state.approved(Stage.SCRIPT)
    assert script["word_count"] == 5200 and script["estimated_runtime_minutes"] == 25
    assert script["transcript"].startswith("start0 ") and script["transcript"].endswith("Goodbye.")
    assert writer.additions <= 24 and len(writer.batches) > 2
    assert {k: p for batch in writer.batches[:-1] for k, p in batch.items()} == verification.script_passages(script)


@pytest.mark.parametrize("failure", ["truncated", "transport", "empty", "repeat", "short", "race"])
def test_incomplete_repair_never_commits_partial_output(tmp_path, monkeypatch, failure):
    store, key = episode(tmp_path, monkeypatch, 240)
    original = store.get(key)
    writer = Writer()
    respond = writer.structured

    def fail(prompt, schema):
        if failure == "short":
            writer.additions += 1
            return json.dumps({"addition": f"tiny{writer.additions}"})
        if failure == "repeat":
            return '{"addition":"Same text."}'
        if failure == "empty":
            return '{"addition":""}'
        if writer.additions == 2 and failure == "truncated":
            raise IncompleteModelResponse("length limit")
        if writer.batches:
            if failure == "transport":
                raise ValueError("Local Ollama request failed")
            if failure == "race" and len(writer.batches) == 1:
                store.revise(key, Stage.SCRIPT, {"transcript": "Human edit"}, 3)
        return respond(prompt, schema)

    writer.structured = fail
    with pytest.raises(Conflict if failure == "race" else ValueError):
        verification.verify_episode(store, key, 3, writer, "local")
    if failure == "race":
        assert store.get(key)[2]["script"]["transcript"] == "Human edit"
    else:
        assert store.get(key) == original
    if failure == "short":
        assert writer.additions == 24


def test_late_blocker_follows_corrected_revision(tmp_path, monkeypatch):
    from app.editorial_verification_worker import VerificationWorker

    store, key = episode(tmp_path, monkeypatch, 1296)
    writer = Writer()
    writer.model = "local"
    respond = writer.structured

    def review(prompt, schema):
        result = respond(prompt, schema)
        if len(writer.batches) == 2:
            return json.dumps({"findings": [{
                "passage_id": next(iter(writer.batches[-1])), "reason": "Missing attribution",
                "severity": "blocking", "kind": "policy", "evidence_ref": ""}]})
        return result

    writer.structured = review
    worker = VerificationWorker(tmp_path / "verification.sqlite3", store, writer)
    worker.configure(True)
    assert worker.tick()
    _, state, _ = store.get(key)
    revision = state.current(Stage.SCRIPT)
    assert revision.number == 3
    assert not worker.ready(key, revision)
    assert not worker.tick()
    assert {r["status"] for r in worker.records()} == {"attention"}


def test_transport_diagnostics_do_not_expose_request(tmp_path, monkeypatch):
    store, key = episode(tmp_path, monkeypatch, 240)

    class Offline:
        def structured(self, prompt, schema):
            raise ValueError("Local Ollama request failed") from TimeoutError("sensitive URL")

    with pytest.raises(ValueError, match="Expansion: local Ollama TimeoutError") as failure:
        verification.verify_episode(store, key, 3, Offline(), "local")
    assert "sensitive" not in str(failure.value)
    assert store.get(key)[0]["version"] == 3


def test_batched_review_keeps_numeric_evidence_checks():
    research = {"source_excerpts": [{"excerpt": "The reported award was $100."}]}
    script = {"transcript": ("Background. " * 700) + "The award was $500."}
    writer = Writer()
    findings = verification.review_script(research, script, writer, batched=True)
    assert len(writer.batches) > 2
    assert sum("Dollar amount $500" in f["reason"] for f in findings) == 1


@pytest.mark.parametrize("rejected", ["duplicate", "oversized", "original"])
def test_retry_fourth_passage_only(tmp_path, monkeypatch, rejected):
    store, key = episode(tmp_path, monkeypatch, 1051)
    writer = Writer()
    respond = writer.structured
    calls = []
    accepted = []

    def generate(prompt, schema):
        if schema == EXPANSION_RESPONSE_SCHEMA:
            data = json.loads(prompt.split("INPUT JSON:\n")[1])
            calls.append(data)
            if len(calls) == 4:
                text = {"duplicate": accepted[0],
                        "oversized": "unwanted " * 401, "original": "Goodbye."}[rejected]
                return json.dumps({"addition": text})
            if len(calls) == 5:
                assert "Previous proposal rejected" in prompt
                assert data["words"] < calls[3]["words"]
                assert data["focus"] != calls[3]["focus"]
                assert data["already_covered"] == calls[3]["already_covered"]
            result = respond(prompt, schema)
            accepted.append(json.loads(result)["addition"])
            return result
        return respond(prompt, schema)

    writer.structured = generate
    verification.verify_episode(store, key, 3, writer, "local")
    row, state, docs = store.get(key)
    assert row["version"] == 4 and len(calls) <= 24
    assert docs["script"]["word_count"] == 5200
    text = docs["script"]["transcript"]
    assert text.count("section1word0 ") == 1 and "unwanted" not in text
    assert text.count("Goodbye.") == 1
    assert state.approved(Stage.RESEARCH) and not state.approved(Stage.SCRIPT)


@pytest.mark.parametrize("bad,reason", [
    ("oversize " * 401, "oversized addition"),
    ("Goodbye.", "repeated original narration"),
    ("A *primary* ingredient.", "Markdown emphasis"),
    ("[0135bb72d1bc828a64dbee69] Source.", "source ID"),
    ("See https://example.org", "web address"),
    ("same text", "repeated accepted passage 1"),
])
def test_bounded_rejections_keep_saved_draft(tmp_path, monkeypatch, bad, reason):
    store, key = episode(tmp_path, monkeypatch, 1051)
    original = store.get(key)
    writer = Writer()

    def reject(prompt, schema):
        writer.additions += 1
        return json.dumps({"addition": bad})

    writer.structured = reject
    with pytest.raises(ValueError, match=reason + ".*after 3 attempts"):
        verification.verify_episode(store, key, 3, writer, "local")
    assert writer.additions == (4 if bad == "same text" else 3)
    assert store.get(key) == original


def test_retry_never_exceeds_overall_request_budget(tmp_path, monkeypatch):
    store, key = episode(tmp_path, monkeypatch, 1051)
    original = store.get(key)
    writer = Writer()

    def short_then_duplicate(prompt, schema):
        writer.additions += 1
        return json.dumps({"addition": f"tiny{min(writer.additions, 23)}"})

    writer.structured = short_then_duplicate
    with pytest.raises(ValueError, match="passage 24: repeated accepted passage 23"):
        verification.verify_episode(store, key, 3, writer, "local")
    assert writer.additions == 24
    assert store.get(key) == original


@pytest.mark.parametrize("bad", [None, "outside", "quote", "evidence"])
def test_ambiguous_quote_rechecks_both_halves_with_context(bad):
    quote = "This exact sentence is repeated across several parts of the narration."
    script = {"transcript": "An unrelated first statement. " + " ".join([quote] * 3)}
    calls = []

    class Reviewer:
        def structured(self, prompt, schema):
            data = json.loads(prompt.split("INPUT JSON:\n")[1])
            assert list(data["passages"]) == ["p1", "p2", "p3", "p4"]
            ids = schema["properties"]["findings"]["items"]["properties"]["passage_id"]["enum"]
            calls.append(ids)
            item = dict(passage_id=ids[0], kind="unsupported", severity="blocking",
                        evidence_ref="", reason="Check " + ids[0])
            if len(calls) <= 2 or (len(calls) == 3 and bad == "quote"):
                item["reason"] = f'The script says "{quote}"'
            if len(calls) == 4 and bad == "outside":
                item["passage_id"] = "p1"
            if len(calls) == 4 and bad == "evidence":
                item["evidence_ref"] = "invented"
            return json.dumps({"findings": [item]})

    if bad:
        with pytest.raises(verification.InvalidVerificationResponse):
            verification.review_script({}, script, Reviewer(), batched=True)
        assert len(calls) == (3 if bad == "quote" else 4)
    else:
        result = verification.review_script({}, script, Reviewer(), batched=True)
        assert calls[2:] == [["p1", "p2"], ["p3", "p4"]]
        assert [f["reason"] for f in result[:2]] == ["Check p1", "Check p3"]


def test_long_review_reports_counts_without_narration(tmp_path, monkeypatch):
    from app import editorial_progress

    store, key = episode(tmp_path, monkeypatch, 1051)
    events = []
    token = editorial_progress.observe(events.append)
    try:
        verification.verify_episode(store, key, 3, Writer(), "local")
    finally:
        editorial_progress.reset(token)
    assert events[0]["stage"] == "expanding"
    assert events[0]["accepted"] == 0
    expanded = next(e for e in events if e["stage"] == "expanded")
    assert expanded["words"] > events[0]["words"]
    batches = [e for e in events if e.get("stage") == "review"]
    assert [e["batch"] for e in batches] == list(range(1, batches[0]["batches"] + 1))
    assert batches[-1]["edges"] and events[-1]["stage"] == "finalizing"
    assert all(isinstance(v, int) for e in events for k, v in e.items() if k != "stage")


def test_expansion_overlap():
    from app.editorial_long_draft import _rejection

    words = [f"term{i}" for i in range(80)]
    original = " ".join(words)
    edited = " ".join("changed" if i % 10 == 0 else w for i, w in enumerate(words))
    assert "near duplicate" in _rejection(edited, "", "", [original])
    assert "reused" in _rejection("New opening. " + original.upper(), "", original, [])
    assert "within" in _rejection(original + " " + original, "", "", [])
    intro = "Have you ever wondered about this process?"
    assert "cold open" in _rejection("Again. " + intro, intro, "", [])
    assert not _rejection(" ".join(words[:8]) + " is worth revisiting.", "", original, [])


def test_expansion_rotates_focus_after_plan(tmp_path, monkeypatch):
    store, key = episode(tmp_path, monkeypatch, 1051)
    writer = Writer()
    focuses = []

    def generate(prompt, schema):
        focuses.append(json.loads(prompt.split("INPUT JSON:\n")[1])["focus"])
        return json.dumps({"addition": f"tiny{len(focuses)}"})

    writer.structured = generate
    with pytest.raises(ValueError, match="still short"):
        verification.verify_episode(store, key, 3, writer, "local")
    assert focuses[13:16] == ["Topic 0", "Topic 1", "Topic 2"]


def test_opening_isolated_and_reviewed(tmp_path, monkeypatch):
    from app.editorial_local_writer import request_payload
    from app.editorial_verification import verify_episode

    store, key = episode(tmp_path, monkeypatch, 1051)
    original = store.get(key)[2]["script"]
    writer = Writer()
    writer.model = "test"
    review = writer.structured
    from app.editorial_feedback import revise_from_feedback

    def opening(prompt, schema):
        assert schema["required"] == ["cold_open"]
        assert "start0" not in prompt and "Topic 0" in prompt
        assert request_payload("test", 16384, prompt, schema)["options"]["num_predict"] == 512
        return json.dumps({"cold_open": "What changed?"})

    writer.structured = opening
    revise_from_feedback(store, key, 3, Stage.SCRIPT,
                         "Revise only the cold opening. Keep it under 80 words.", writer)
    writer.structured = review
    result = verify_episode(store, key, 4, writer, "test")
    ep, state, data = store.get(key)
    assert ep["version"] == 4 and not state.approved(Stage.SCRIPT)
    assert data["script"]["transcript"] == original["transcript"]
    assert data["script"]["cold_open"] == "What changed?"
    assert result["status"] == "attention" and writer.batches and not writer.additions


@pytest.mark.parametrize("failure", ["recover", "persistent", "not completed"])
def test_batched_review_token_limit(failure):
    script = {"transcript": "First sentence. Second sentence. Third sentence. Fourth sentence."}
    research = {"claims": [{"id": "C1", "status": "supported", "statement": "Known fact."}]}
    original = verification.script_passages(script)
    calls = []

    class Reviewer:
        def structured(self, prompt, schema):
            data = json.loads(prompt.split("INPUT JSON:\n")[1])
            targets = data["passages"]
            assert {**targets, **data.get("surrounding_passages", {})} == original
            assert data["evidence"] == verification.evidence_passages(research)
            ids = schema["properties"]["findings"]["items"]["anyOf"][0]["properties"]["passage_id"]["enum"]
            assert ids == list(targets)
            calls.append(ids)
            if failure == "not completed":
                raise IncompleteModelResponse("not completed")
            if len(ids) > 1 or (failure == "persistent" and ids == ["p4"]):
                raise IncompleteModelResponse("Local model output incomplete (length limit, "
                                              "prompt_eval_count=11615, eval_count=4769)")
            return json.dumps({"findings": [dict(passage_id=ids[0], kind="unsupported",
                               severity="blocking", evidence_ref="", reason="Check " + ids[0])]})

    if failure == "recover":
        result = verification.review_script(research, script, Reviewer(), batched=True)
        assert [f["reason"] for f in result[:4]] == ["Check " + k for k in original]
    else:
        with pytest.raises(IncompleteModelResponse):
            verification.review_script(research, script, Reviewer(), batched=True)
    assert len(calls) == (1 if failure == "not completed" else 7)


@pytest.mark.parametrize("bad", [None, "quote", "outside", "evidence"])
def test_revision_four_duplicate_occurrences_rechecked_independently(bad):
    quote = "This exact sentence is repeated across several parts of the narration."
    passages = {f"p{i}": dict(field="transcript", text=quote if i in (279, 287)
                             else f"Distinct observation {i}.") for i in range(278, 300)}
    script = {"transcript": " ".join(p["text"] for p in passages.values())}
    calls = []

    class Reviewer:
        def structured(self, prompt, schema):
            data = json.loads(prompt.split("INPUT JSON:\n")[1])
            if schema["required"] == ["p278"]:
                assert bad == "quote"
                return json.dumps({"p278": [dict(kind="unsupported", severity="blocking",
                                   evidence_ref="", reason=f'The script says "{quote}"')]})
            ids = schema["properties"]["findings"]["items"]["properties"]["passage_id"]["enum"]
            calls.append(ids)
            assert {**data["passages"], **data.get("surrounding_passages", {})} == passages
            if 4 <= len(calls) <= 7:
                assert list(data["passages"]) == ids
            item = dict(passage_id=ids[0], kind="unsupported", severity="blocking",
                        evidence_ref="", reason="Check " + ids[0])
            if len(calls) <= 3 or (bad == "quote" and len(calls) == 4):
                item["reason"] = f'The script says "{quote}"'
            if len(calls) == 5 and bad == "outside":
                item["passage_id"] = "p287"
            if len(calls) == 6 and bad == "evidence":
                item["evidence_ref"] = "unknown"
            return json.dumps({"findings": [item]})

    def review():
        return verification._review_batch(Reviewer(), "", {}, {}, passages, {}, {}, script,
                                          False, [], {}, batched=True)

    if bad:
        with pytest.raises(verification.InvalidVerificationResponse):
            review()
        assert len(calls) == {"quote": 4, "outside": 5, "evidence": 6}[bad]
    else:
        result = review()
        assert calls[3:6] == [["p278"], ["p279"], ["p287"]]
        assert sorted(k for group in calls[3:] for k in group) == sorted(passages)
        assert [f["reason"] for f in result] == [
            "Check p278", "Check p279", "Check p287", "Check p280", "Check p289"]
        assert all(f["severity"] == "blocking" for f in result)


@pytest.mark.parametrize("bad", [None, "missing", "extra", "id", "quote", "evidence", "duplicate"])
def test_misquote_outside_group_requires_fixed_slots(bad):
    quote = "An adjacent passage explains what the researchers did in a separate experiment."
    passages = {f"p{i}": dict(field="transcript", text=f"Research observation {i}.")
                for i in range(146, 164)}
    passages["p155"]["text"] = quote
    script = {"transcript": " ".join(p["text"] for p in passages.values())}
    calls = []

    class Reviewer:
        def structured(self, prompt, schema):
            data = json.loads(prompt.split("INPUT JSON:\n")[1])
            item = dict(kind="unsupported", severity="blocking", evidence_ref="", reason="Unsupported")
            if "findings" in schema["properties"]:
                ids = schema["properties"]["findings"]["items"]["anyOf"][0]["properties"]["passage_id"]["enum"]
                if ids[0] == "p146":
                    item["reason"] = f'The script says "{quote}"'
                return json.dumps({"findings": [dict(item, passage_id=ids[0])]})
            ids = schema["required"]
            calls.extend(ids)
            assert list(data["passages"]) == ids
            assert {**data["passages"], **data["surrounding_passages"]} == passages
            assert "passage_id" not in json.dumps(schema)
            assert "passage_id" not in prompt
            slots = {key: [] for key in ids}
            slots[ids[0]] = [item]
            if bad == "missing":
                del slots[ids[-1]]
            if bad == "extra":
                slots["p155"] = []
            if bad == "id":
                item["passage_id"] = "p155"
            if bad == "quote":
                item["reason"] = f'The script says "{quote}"'
            if bad == "evidence":
                item.update(kind="contradiction", evidence_ref="")
            if bad == "duplicate":
                return '{"p146":[],' + json.dumps(slots)[1:]
            return json.dumps(slots)

    def run():
        return verification._review_batch(Reviewer(), verification.FINDING_FORMAT, {}, {}, passages,
                                          {"e1": {"text": "A fact.", "source": "C1"}},
                                          {}, script, False, [], {}, batched=True)

    if bad:
        with pytest.raises(verification.InvalidVerificationResponse):
            run()
    else:
        result = run()
        assert calls == list(passages)[:9]
        assert [f["quote"] for f in result] == [passages[k]["text"] for k in ("p146", "p154", "p155")]
        assert all(f["severity"] == "blocking" for f in result)


@pytest.mark.parametrize("bad", [
    "Opening. And that’s it for this Hotfix. Another topic follows. Thanks for listening.",
    "Welcome to Hotfix. An update. Welcome back to Hotfix. A second opening.",
    "Spoken text. [0123456789abcdef01234567] Another sentence.",
    "A laboratory found the samples stable in dry air during the initial measurements. " * 2,
])
def test_integrity_stops_before_expansion_or_gpu(tmp_path, monkeypatch, bad):
    store, key = episode(tmp_path, monkeypatch, 240)
    ep, _, docs = store.get(key)
    store.revise(key, Stage.SCRIPT, dict(docs["script"], transcript=bad), ep["version"])
    original = store.get(key)
    writer = Writer()
    report = verification.verify_episode(store, key, original[0]["version"], writer, "local")
    assert report["status"] == "attention"
    assert all(f["quote"] in bad and f["severity"] == "blocking" for f in report["passes"][0]["findings"])
    assert not writer.additions and not writer.batches
    assert store.get(key) == original


def test_expansion_keeps_whole_signoff_together(tmp_path, monkeypatch):
    from app.editorial_integrity import structure
    from app.editorial_long_draft import _rejection
    store, key = episode(tmp_path, monkeypatch, 240)
    ep, _, docs = store.get(key)
    signoff = "And that’s it for this Hotfix.\n\nThanks for listening."
    text = docs["script"]["transcript"].replace("Goodbye.", signoff)
    assert not structure(text)
    store.revise(key, Stage.SCRIPT, dict(docs["script"], transcript=text), ep["version"])
    verification.verify_episode(store, key, store.get(key)[0]["version"], Writer(), "local")
    assert store.get(key)[2]["script"]["transcript"].endswith(signoff)
    for text in ("Welcome back to Hotfix.", "And that’s it for this Hotfix.", "Thanks for listening."):
        assert "sign-off" in _rejection(text, "", "", [])
