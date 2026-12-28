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
