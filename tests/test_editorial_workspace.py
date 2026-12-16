import json
import pytest
from app.editorial_workspace import Workspace


def test_browser_workflow(tmp_path):
    ws = Workspace(tmp_path)
    def action(name, **fields):
        return ws.apply({"token": ws.token, "action": name, **fields})
    key, _ = action("create", title="<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in ws.page(key)
    dossier = {"angle":"Engineering", "sources":[{"id":"s","title":"Report",
               "url":"https://example.org/report","retrieved_on":"2026-12-15"}],
               "claims":[{"id":"c","statement":"A report exists","status":"unverified"}]}
    action("revise", id=key, stage="research", version="0", document=json.dumps(dossier))
    episode, state, _ = ws.store.get(key)
    rev = state.current("research")
    fields = dict(id=key, stage="research", version="1", revision=str(rev.number), digest=rev.digest)
    with pytest.raises(ValueError, match="confirmation"):
        action("approve", **fields)
    action("approve", **fields, confirm="yes")
    assert "Approved" in ws.page(key)
    action("revise", id=key, stage="script", version="2", document='{"transcript":"Hello"}')
    assert "Hello" in ws.page(key)


def test_token_and_release_gate(tmp_path):
    ws = Workspace(tmp_path)
    with pytest.raises(PermissionError):
        ws.apply({"action":"create","title":"test"})
    with pytest.raises(ValueError, match="Release"):
        ws.apply({"token":ws.token,"action":"approve","id":"x","stage":"release"})


def test_browser_preserves_invalid_draft(tmp_path):
    ws = Workspace(tmp_path)
    key, _ = ws.apply({"token":ws.token,"action":"create","title":"Test"})
    page = ws.page(key, "Invalid JSON", {"action":"revise","stage":"research","document":"broken draft"})
    assert "broken draft" in page


def test_run_discovery_now(tmp_path):
    ws = Workspace(tmp_path)
    ws.discovery.configure(False, "02:00", [{"name":"Test","category":"tech","url":"https://example.org/rss"}])
    assert "Run discovery now" in ws.page()
    ws.apply({"token":ws.token,"action":"discovery_now"})
    assert ws.discovery.history()[0]["status"] == "queued"
    assert not ws.discovery.policy()["enabled"]
    with pytest.raises(PermissionError):
        ws.apply({"action":"discovery_now"})
