import json
import pytest
from app.editorial_workspace import Workspace
from app.editorial_workflow import Stage
from app.editorial_store import Conflict


class Writer:
    model = "test"
    def __call__(self, prompt):
        if "Audit" in prompt:
            return json.dumps({"findings": []})
        return json.dumps({"transcript":"A report exists.", "cold_open":"Welcome.",
                           "description":"Report.", "image_prompt":"Blueprint"})


def prepared(tmp_path):
    ws = Workspace(tmp_path, Writer())
    key = ws.store.create("Test")[0]["id"]
    dossier = {"angle":"Test","sources":[{"id":"s","title":"Report","url":"https://example.org/report","retrieved_on":"2026-12-15"}],
               "claims":[{"id":"c","statement":"Report exists","status":"unverified"}]}
    ws.store.revise(key, Stage.RESEARCH, dossier, 0)
    return ws, key


def test_preview_never_approves_or_creates_production_script(tmp_path):
    ws, key = prepared(tmp_path)
    fields = dict(token=ws.token, action="preview_script", id=key, version="1", minutes="5")
    ws.apply(fields)
    with pytest.raises(ValueError, match="already"):
        ws.apply(fields)
    assert ws.preview.tick()
    job = ws.preview.records(key)[0]
    assert job["status"] == "completed", job["detail"]
    assert json.loads(job["result"])["review"] == "reviewed"
    episode, state, payloads = ws.store.get(key)
    assert episode["version"] == 1
    assert not state.approved(Stage.RESEARCH)
    assert state.current(Stage.SCRIPT) is None
    assert "Preview script and consistency findings" in ws.page(key)


def test_preview_stale_after_research_change(tmp_path):
    ws, key = prepared(tmp_path)
    ws.preview.enqueue(key, 1, 5)
    dossier = ws.store.get(key)[2]["research"]
    ws.store.revise(key, Stage.RESEARCH, {**dossier,"angle":"Changed"}, 1)
    assert ws.preview.tick()
    job = ws.preview.records(key)[0]
    assert job["status"] == "stale"
    assert job["result"] is None
    with pytest.raises(Conflict):
        ws.preview.enqueue(key, 1, 5)
