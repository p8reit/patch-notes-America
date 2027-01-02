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


def test_combined_provenance_and_detail_review():
    c = shadow.claims
    ref = dict(source="s", id="e1", text="Cost matters.")
    old = dict(id="p1", text="Cost is the biggest issue and it is 25 percent higher.",
               refs=[ref], field="transcript", context="Cost", mini=["e1"])
    new = dict(old, query=old["text"], route="claim candidate",
               refs=[dict(ref, id="e2", source="other"), dict(ref, id="e3", text="25 years.")])
    rows = c.combine([old], [new])
    parent = rows[0]
    assert len(rows) == 3 and len(parent["refs"]) == 2 and "mini" not in parent
    assert [x["id"] for x in parent["refs"][0]["provenance"]] == ["e1", "e2"]
    for row in rows:
        row["mini"] = ["e1"]
    assert c.aggregate(rows) == {"detail review": 1}
    assert "comparison" in c.risks(parent) and len(c.risks(parent)) == 2
    assert len(shadow.select(rows, "seed")) == 3
    rows[-1]["mini"] = []
    assert c.aggregate(rows) == {"flagged": 1}
    with pytest.raises(ValueError):
        c.combine([old], [dict(new, text="changed")])
    assert c.atoms("If cost is important and it is high.") == []
    assert c.atoms('Jones says “Cost matters here.”') == ["Cost matters here."]


@pytest.mark.parametrize("legacy", [None, shadow.LEGACY_WRITER, shadow.LENGTH_WRITER, shadow.FACT_WRITER, shadow.FORMAT_WRITER])
def test_private_reconstruction_checkpoint(monkeypatch, tmp_path, capsys, legacy):
    import re
    from contextlib import nullcontext
    case = fixture()
    draft = shadow.draft
    case["research"] = dict(source_excerpts=[
        dict(id=str(i), excerpt=words+" growth evidence for this subject.")
        for i, (_, words, _) in enumerate(draft.OUTLINE)])
    case["research_digest"] = fingerprint(case["research"])
    monkeypatch.setattr(cli, "STATE", tmp_path)
    monkeypatch.setattr(cli, "read_source", lambda _: case)
    calls = []
    pause_at = 2 if legacy in (shadow.FACT_WRITER, shadow.FORMAT_WRITER) else 1

    def write(prompt, schema):
        data = json.loads(prompt.split("INPUT JSON:\n")[1])
        section = data["section"]
        if len(calls) == pause_at and not getattr(write, "paused", False):
            write.paused = True
            raise runner.Pause("test pause")
        assert "Private lab" not in prompt
        goal = int(re.search(r"only this (\d+)-word", prompt)[1])
        if section["title"] == "Opening":
            assert goal == 208
            if not getattr(write, "short", False):
                write.short = True
                return dict(text="private " * 100, facts=[{}])
            if not getattr(write, "duplicate", False):
                assert "Got 100 words" in prompt and "add about 108" in prompt
                assert data["revision_text"].split() == ["private"] * 100
                write.duplicate = True
                return dict(text="recycling " + " ".join(f"unique{j}word" for j in range(goal-1)),
                            facts=[dict(point=data["covered"][0], source=section["refs"][0])])
            assert "Fact 1 repeats covered point 1" in prompt
            assert data["conflicting_point"] == data["covered"][0]
            assert data["revision_text"].startswith("recycling unique")
        else:
            assert "conflicting_point" not in data
        i = len(calls)
        assert schema["properties"]["facts"]["maxItems"] == 10
        assert all(isinstance(v, str) for v in data["evidence"].values())
        if section["title"] == "History" and legacy == shadow.FORMAT_WRITER:
            if not getattr(write, "unknown", False):
                write.unknown = True
                return dict(text="Private [e99999].", facts=[{}])
            assert "revision_text" not in data and "Redraft from the evidence" in prompt
        elif section["title"] == "History":
            if not getattr(write, "quote", False):
                write.quote = True
                return dict(text="“sample quote”", facts=[{}])
            assert "Paraphrase quoted speech" in prompt
            if not getattr(write, "overflow", False):
                write.overflow = True
                return dict(text="another draft", facts=[{}]*11)
            assert "Got 11 facts" in prompt and "near character" not in prompt
        calls.append(section["title"])
        term = draft.OUTLINE[i][1].split()[0]
        text = term+" "+" ".join(f"private{i}word{j}" for j in range(goal-1))+"."
        if section["title"] == "History" and legacy == shadow.FORMAT_WRITER:
            text = text[:-1] + " [" + section["refs"][0] + "]."
        return dict(text=text, facts=[dict(point=term+f" private{i}word0 evidence", source=section["refs"][0])])

    monkeypatch.setattr(draft, "generator", lambda _: nullcontext(write))
    monkeypatch.setattr(shadow.checks, "measure", lambda *a, inputs, **kw: dict(answers=[True]*len(inputs)))
    args = ["--reconstruct"]
    assert shadow.main(args) == 0 and not calls
    args.append("--live")
    assert shadow.main(args) == 2
    folder, = tmp_path.glob("shadow-*")
    assert len(json.loads((folder/"shadow.json").read_text())["sections"]) == pause_at
    if legacy:
        previous = json.loads((folder/"shadow.json").read_text())
        previous["identity"]["commit"] = legacy
        monkeypatch.setattr(cli, "git", lambda *args: "new-version")
        previous["writer"] = {"model": "fixture"}
        shadow.save(folder, previous)
        original = (folder/"shadow.json").read_bytes()
    assert shadow.main(args+["--resume", str(folder)]) == 0
    if legacy:
        assert (folder/"shadow.json").read_bytes() == original
        folder, = set(tmp_path.glob("shadow-*")) - {folder}
    state = json.loads((folder/"shadow.json").read_text())
    assert "private0word0" not in json.dumps(state["rejections"])
    assert state["candidate"]["words"] == 5200
    assert state["finished"] and state["assessment"] and len(calls) == len(draft.OUTLINE)
    if legacy == shadow.FORMAT_WRITER:
        history = state["sections"][2]
        assert history["citations"][0]["sources"] == [history["facts"][0]["source"]]
        assert "[" in history["original_text"] and "[" not in (folder/"candidate.txt").read_text()
    assert "private0word0" in (folder/"candidate.txt").read_text()
    assert "private0word0" not in capsys.readouterr().out
    assert fingerprint(case["script"]) == case["digest"]


@pytest.mark.parametrize("text,source", [
    ("Plastic costs 42 dollars today.", "e1"),
    ("Plastic costs more than ever.", "e3"),
    ("Plastic [e1] costs more today.", "e1"),
    ("Unrelated words appear here instead.", "e1"),
])
def test_section_rejects_invalid_ledger_or_speech(text, source):
    with pytest.raises(ValueError):
        shadow.draft.validate(dict(text=text, facts=[dict(point="Plastic costs more", source=source)]),
                              dict(title="Scale", refs=["e1"]), [],
                              {"e1": dict(text="Plastic costs more to make.")}, 5)


def test_cold_open_transfer_requires_same_inputs_and_no_other_work():
    identity = dict(reconstruct=True, commit="new", research_digest="current")
    old = dict(identity=dict(identity, commit=shadow.LEGACY_WRITER), finished=False,
               sections=[dict(title="Cold open")], writer={}, rows=[], batches=[])
    for changed in [dict(finished=True), dict(rows=[{}]), dict(candidate={}),
                    dict(sections=old["sections"]*2), dict(identity=dict(old["identity"], research_digest="old"))]:
        with pytest.raises(runner.Pause):
            shadow.carry_sections(dict(old, **changed), identity)


def test_long_opening_reports_actual_length_and_direction():
    with pytest.raises(ValueError, match="Got 300 words.*cut about 92"):
        shadow.draft.validate(dict(text="word " * 300, facts=[{}]), {}, [], {}, 208)


def test_duplicate_within_section_is_distinct_from_prior_section():
    fact = dict(point="Plastic absorbs water", source="e1")
    with pytest.raises(shadow.draft.DuplicateFact, match="Fact 2 repeats another fact") as error:
        shadow.draft.validate(dict(text="Plastic absorbs water in humidity.",
                                   facts=[fact, dict(fact, point="PLASTIC  absorbs water")]),
                              dict(title="Water", refs=["e1"]), [],
                              {"e1": dict(text="Plastic absorbs water.")}, 5)
    assert "water" not in str(error.value)


def test_all_format_errors_are_reported_without_content():
    issues = shadow.draft.format_issues('**Private** [e123] “secret”', [])
    assert len(issues) == 5
    assert "Got 0 facts" in issues[0]
    assert all("near character" in issue for issue in issues[1:])
    assert not any(word in str(issues) for word in ("Private", "secret", "e123"))


def citation_section(text, refs=("e1", "e2")):
    facts = [dict(point="Plastic absorbs water", source="e1"),
             dict(point="Water affects plastic", source="e2")]
    return shadow.draft.prepare_section(
        dict(text=text, facts=facts), dict(title="Water", refs=refs), [],
        {k: dict(text="Plastic can absorb water.") for k in ("e1", "e2", "e3")}, 5)


def test_citation_provenance_and_spoken_validation():
    raw = "Plastic absorbs water [e1, e2] in humidity [e1]."
    section = citation_section(raw)
    assert section["text"] == "Plastic absorbs water in humidity."
    assert section["original_text"] == raw
    assert section["citations"] == [dict(offset=raw.index("["), sources=["e1", "e2"]),
                                    dict(offset=raw.rindex("["), sources=["e1"])]
    with pytest.raises(ValueError, match="numbers absent"):
        citation_section("Plastic absorbs water in 2001 [e1].")
    with pytest.raises(ValueError, match="Got 4 words"):
        citation_section("Plastic absorbs water today [e1].")


@pytest.mark.parametrize("marker", ["[e3]", "[e1, e3]", "[e99]", "[stage]", "[e1](url)", "e1", "[e1][e2]"])
def test_unknown_or_ambiguous_citations_still_block(marker):
    with pytest.raises(ValueError):
        citation_section(f"Plastic absorbs water in humidity {marker}.", ("e1", "e2", "e3"))
