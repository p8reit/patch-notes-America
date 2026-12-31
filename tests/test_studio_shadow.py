import json

import pytest

from scripts import studio_shadow as shadow
from scripts.studio_shadow import cli, runner
from scripts.studio_qualify import fingerprint


def fixture():
    script = dict(target_minutes=25, host="Wade Mercer", cold_open="Welcome.",
                  transcript="Private lab results showed growth; and the analyst said growth slowed. "
                             "Quantum frogs. Private lab </script><img src=x>.",
                  description="Private lab results.")
    research = dict(source_excerpts=[dict(id="s", excerpt="Private lab results showed growth.")],
                    claims=[dict(id="a", status="supported", statement="Growth slowed."),
                            dict(id="b", status="pending", statement="Quantum frogs.")])
    return dict(episode=cli.PLASTIC, revision=4, version=7, script=script, research=research,
                digest=fingerprint(script), research_digest=fingerprint(research), status="failed",
                approved=False, writing_busy=False, auto_render=False, editing=0, verifying=0,
                scheduled=0, feedback_failures=[], failure=dict(kind="transport"))


def test_retrieval_manual_gaps_and_audit():
    rows = shadow.extract(fixture())
    assert rows[0]["id"] == "p1c1" and rows[0]["refs"][0]["source"] == "source:s"
    assert rows[1]["context"] == rows[0]["context"]
    assert not next(r for r in rows if r["text"] == "Quantum frogs.")["refs"]
    assert not any(e["source"] == "claim:b" for r in rows for e in r["refs"])
    assert {r["field"] for r in rows} == {"cold_open", "transcript", "description"}
    many = [dict(id=str(i), refs=[1], mini=[1] if i else []) for i in range(22)]
    sample = shadow.select(many, "digest")
    assert sample == shadow.select(many[::-1], "digest")
    assert len(sample) == 4 and sample[0] == many[0]


@pytest.mark.parametrize("changes", [dict(revision=5),dict(verifying=1),dict(editing=1),
                                    dict(auto_render=True),dict(digest="changed")])
def test_unsafe_snapshot_never_reaches_checker(monkeypatch, tmp_path, changes):
    monkeypatch.setattr(cli, "STATE", tmp_path)
    monkeypatch.setattr(cli, "read_source", lambda _: dict(fixture(), **changes))
    monkeypatch.setattr(shadow.checks, "measure", lambda *a, **kw: pytest.fail("inference"))
    assert shadow.main(["--live"]) == 2


def test_private_page_and_resume(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "STATE", tmp_path)
    monkeypatch.setattr(cli, "read_source", lambda _: fixture())
    calls = []
    def measure(name, runner, *, inputs, revision):
        assert revision == shadow.REVISIONS[name]
        calls.append(name)
        if len(calls) == 2:
            raise runner.Pause("busy")
        return dict(answers=[False]*len(inputs))
    monkeypatch.setattr(shadow.checks, "measure", measure)
    assert shadow.main([]) == 0 and not calls
    assert shadow.main(["--live"]) == 2
    folder, = tmp_path.glob("shadow-*")
    assert not (folder/"review.html").exists()
    assert shadow.main(["--live","--resume",str(folder)]) == 0
    assert calls == ["mini","guardian","guardian"]
    assert "Private lab" not in capsys.readouterr().out
    assert "</script><img" not in (folder/"review.html").read_text()
    assert json.loads((folder/"shadow.json").read_text())["finished"]
    with pytest.raises(SystemExit):
        shadow.main(["--live","--resume",str(folder)])


def test_revision_changed_during_inference(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "STATE", tmp_path)
    case = fixture()
    monkeypatch.setattr(cli, "read_source", lambda _: case)
    def measure(name, runner, *, inputs, revision):
        case["version"] += 1
        return dict(answers=[True]*len(inputs))
    monkeypatch.setattr(shadow.checks, "measure", measure)
    assert shadow.main(["--live"]) == 2
    assert not list(tmp_path.glob("*/review.html"))
