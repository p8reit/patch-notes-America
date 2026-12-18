import json
import pytest

from app.editorial_local_writer import LocalWriter, generate_script, generate_research
from app.editorial_store import EditorialStore, Conflict
from app.editorial_workflow import Stage


def test_local_only():
    with pytest.raises(ValueError, match="loopback"):
        LocalWriter("model", "https://example.org/api/chat")


def test_research_to_script(tmp_path):
    store = EditorialStore(tmp_path / "editorial.sqlite3")
    store.initialize()
    key = store.create("Engineering")[0]["id"]
    sources = [{"id":"s","title":"Report","url":"https://example.org/report",
                "retrieved_on":"2026-12-15","excerpt":"A report exists."}]
    dossier = {"angle":"Engineering","sources":[{k:v for k,v in sources[0].items() if k!="excerpt"}],
               "claims":[{"id":"c","statement":"A report exists","status":"unverified"}]}
    with pytest.raises(ValueError, match="Approve"):
        generate_script(store, key, 0, lambda _: "", "local")
    _, state, payloads = generate_research(store, key, 0, sources, lambda _: json.dumps(dossier), "local")
    assert payloads["research"]["source_excerpts"] == sources
    store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "operator", 1)
    script = {"transcript":"Welcome to Patch Notes America.", "cold_open":"A report.",
              "description":"An engineering episode.", "image_prompt":"A blueprint"}
    _, state, payloads = generate_script(store, key, 2, lambda _: json.dumps(script), "local")
    assert payloads["script"]["transcript"] == script["transcript"]
    assert not state.approved(Stage.SCRIPT)
    assert payloads["script"]["generation"]["research_digest"] == state.current(Stage.RESEARCH).digest


def test_concurrent_edit_rejects_result(tmp_path):
    store = EditorialStore(tmp_path / "editorial.sqlite3")
    store.initialize()
    key = store.create("Test")[0]["id"]
    sources = [{"id":"s","title":"Report","url":"https://example.org/report",
                "retrieved_on":"2026-12-15","excerpt":"A report."}]
    dossier = {"angle":"Test","sources":[{k:v for k,v in sources[0].items() if k!="excerpt"}],
               "claims":[{"id":"c","statement":"Report","status":"unverified"}]}
    def writer(_):
        store.revise(key, Stage.RESEARCH, {"manual":"edit"}, 0)
        return json.dumps(dossier)
    with pytest.raises(Conflict):
        generate_research(store, key, 0, sources, writer, "local")
    assert store.get(key)[2]["research"] == {"manual":"edit"}


def test_structured_script_and_review(tmp_path):
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA
    from app.editorial_verification import review_script, correct_script, review_schema
    store = EditorialStore(tmp_path / "editorial.sqlite3")
    store.initialize()
    key = store.create("Test")[0]["id"]
    dossier = {"angle":"Test","sources":[{"id":"s","title":"Report","url":"https://example.org/report","retrieved_on":"2026-12-15"}],
               "claims":[{"id":"c","statement":"Report","status":"unverified"}]}
    _, state, _ = store.revise(key, Stage.RESEARCH, dossier, 0)
    store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "operator", 1)
    script = {"transcript":"A report exists.", "cold_open":"Welcome.", "description":"Report.", "image_prompt":"Blueprint"}
    class Writer:
        def structured(self, prompt, schema):
            if schema == SCRIPT_RESPONSE_SCHEMA:
                return json.dumps(script)
            data = json.loads(prompt.split("INPUT JSON:\n",1)[1])
            assert schema == review_schema(data["passages"], data["evidence"])
            return json.dumps({"findings":[{"passage_id":"p1","reason":"Check source","severity":"advisory",
                                            "kind":"unsupported","evidence_ref":""}]})
    writer = Writer()
    _, state, payloads = generate_script(store, key, 2, writer, "local")
    assert not state.approved(Stage.SCRIPT)
    assert review_script(dossier, payloads["script"], writer)[0]["severity"] == "blocking"
    assert correct_script(dossier, payloads["script"], [], writer)["transcript"] == script["transcript"]
    script["transcript"] = ""
    with pytest.raises(ValueError, match="Correction"):
        correct_script(dossier, payloads["script"], [], writer)
