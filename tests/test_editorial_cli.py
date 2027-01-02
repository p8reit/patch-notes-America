import json
import pytest

from app.editorial_cli import parser, run


def test_operator_journey(tmp_path):
    database = tmp_path / "workflow.sqlite3"
    def call(*args, confirm=lambda _: "APPROVE"):
        return run(parser().parse_args(["--db", str(database), *args]),
                   confirm=confirm, output=lambda _: None)

    episode = call("create", "Engineering Hotfix")
    key = episode["id"]
    document = tmp_path / "research.json"
    document.write_text(json.dumps({
        "angle": "Review engineering evidence",
        "sources": [{"id": "s", "title": "Report", "url": "https://example.org/report",
                     "retrieved_on": "2026-12-15"}],
        "claims": [{"id": "c", "statement": "A report exists", "status": "unverified"}]
    }))
    result = call("revise", key, "research", str(document), "--version", "0")
    revision = result["revisions"][0]
    approval = ("approve", key, "research", "--version", "1",
                "--revision", str(revision["number"]), "--digest", revision["digest"])
    with pytest.raises(ValueError, match="cancelled"):
        call(*approval, confirm=lambda _: "NO")
    assert call("show", key)["version"] == 1
    result = call(*approval)
    assert result["next_review"] == "script"
    document.write_text(json.dumps({"transcript": "Welcome to Patch Notes America."}))
    result = call("revise", key, "script", str(document), "--version", "2")
    assert result["next_review"] == "script"
    assert len(call("history", key)) == 3


def test_release_cannot_be_approved_via_cli():
    with pytest.raises(SystemExit):
        parser().parse_args(["--db", "test.sqlite3", "approve", "x", "release",
                             "--version", "1", "--revision", "1", "--digest", "x"])
