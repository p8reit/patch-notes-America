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


def test_context_preserves_evidence_and_prioritizes_disagreements():
    case = fixture()
    case["script"]["transcript"] = (
        "The amber sample was tested. It dissolved in water. "
        "[0123456789abcdef01234567] CO2 was captured. "
        "Thanks for listening. [0123456789abcdef01234567] "
    )
    case["research"] = {"source_excerpts": [
        {"id":"v", "excerpt":"Violet dissolved in water."},
        {"id":"a", "excerpt":"Amber dissolved in water."},
        {"id":"c", "excerpt":"Carbon dioxide was captured."},
        {"id":"noise", "excerpt":"1."}]}
    rows = shadow.extract(case, contextual=True)
    assert rows[1]["refs"][0]["source"] == "source:a"
    assert rows[1]["previous"] == rows[0]["text"]
    assert rows[1]["query"] == "It dissolved in water."
    assert rows[2]["text"].startswith("[") and rows[2]["query"] == "CO2 was captured."
    assert rows[2]["refs"][0]["source"] == "source:c"
    assert rows[3]["route"] == "possible commentary" and not rows[3]["refs"]
    assert rows[4]["route"] == "citation only" and not rows[4]["refs"]
    assert not next(r for r in rows if r["field"] == "cold_open")["previous"]
    rows[2].update(mini=[], guardian=["e3"])
    assert sorted(rows, key=shadow.context.priority)[0] is rows[2]


def test_prior_context_cannot_supply_evidence_by_itself():
    rows = [dict(id=f"p{i}", field="transcript", text=t, context=t)
            for i,t in enumerate(["Amber dissolved in water.", "It costs millions.", "It costs millions."])]
    shadow.context.retrieve(rows, {"e1":dict(source="s",text="Amber dissolved in water.")})
    assert not rows[1]["refs"] and rows[2]["duplicate"] == rows[1]["id"]
