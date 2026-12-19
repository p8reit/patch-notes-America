"""Exercise actual preview construction at both durations without inference."""
import json
import sqlite3

import pytest

from app.editorial_local_writer import load_policy
from app.editorial_preview import build_preview
from app.editorial_workflow import fingerprint
from scripts.editorial_benchmark import inspect_preview, inspect_saved, plan, target


def _row(minutes):
    policy = load_policy()
    sources = [{"id": host, "title": "Report", "url": f"https://{host}/report",
                "retrieved_on": "2026-01-01"} for host in ("example.org", "example.com")]
    research = {"angle": "Report", "sources": sources,
                "source_excerpts": [dict(s, excerpt="One report exists.") for s in sources],
                "claims": [{"id": "c", "statement": "One report exists.", "status": "unverified"}]}

    def writer(prompt):
        if prompt.startswith("Audit"):
            return '{"findings":[]}'
        words = target(minutes, policy)["target_words"]
        return json.dumps({"cold_open": "Welcome.", "description": "Report", "image_prompt": "Studio",
                           "transcript": " ".join(f"word{i}" for i in range(words - 1))})

    writer.model = "offline"
    package = build_preview("Report", research, writer, minutes, fingerprint(research))
    return {"id": str(minutes), "status": "completed", "minutes": minutes,
            "research": json.dumps(research), "result": json.dumps(package)}


def test_saved_preview_pair_is_read_only(tmp_path):
    path = tmp_path / "test-episode.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE test_episode(id, status, minutes, research, result)")
        db.executemany("INSERT INTO test_episode VALUES(:id,:status,:minutes,:research,:result)",
                       [_row(5), _row(25)])
    db.close()
    before = path.read_bytes()
    policy = load_policy()
    results = inspect_saved(path, "5", "25", policy)
    assert [r["spoken_words"] for r in results] == [p["target_words"] for p in plan(policy)["targets"]]
    assert results[0]["research_digest"] == results[1]["research_digest"]
    assert path.read_bytes() == before


@pytest.mark.parametrize("fault", ["research", "script", "blocking", "duration", "duplicate", "opening", "unfinished"])
def test_benchmark_holds_bad_previews(fault):
    row = _row(25)
    package = json.loads(row["result"])
    script, final = package["script"], package["passes"][-1]
    if fault == "research":
        package["research_digest"] = "old"
    elif fault == "script":
        script["description"] = "Changed after review."
    elif fault == "blocking":
        final["findings"] = [{"severity": "blocking", "reason": "Verification incomplete"}]
    elif fault == "opening":
        script["transcript"] = script["cold_open"] + " " + script["transcript"].split(" ", 1)[1]
        final["digest"] = fingerprint(script)
    elif fault in ("duration", "duplicate"):
        script["transcript"] = "Short." if fault == "duration" else "same " * (script["word_count"] - 1)
        script["word_count"] = 1 + len(script["transcript"].split())
        final["digest"] = fingerprint(script)
    else:
        row["status"] = "writing"
    row["result"] = json.dumps(package)
    with pytest.raises(ValueError):
        inspect_preview(row, 25, load_policy())


def test_host_duration_overrides_global_rate(monkeypatch):
    from scripts import editorial_benchmark as benchmark

    def host_bounds(script, policy):
        if script.get("host") == "Wade Mercer" and script.get("format") == "hotfix":
            low, high = {5: (922, 978), 25: (4608, 4892)}[script["target_minutes"]]
            return len((script["cold_open"] + " " + script["transcript"]).split()), low, high
        return 0, 595, 805

    monkeypatch.setattr(benchmark, "duration_bounds", host_bounds)
    policy = dict(load_policy(), default_host="Wade Mercer", estimated_words_per_minute=140)
    report = plan(policy)
    assert report["wpm"] == 190
    assert report["targets"][0] == {"minutes": 5, "target_words": 950, "range": [922, 978]}
    assert report["targets"][1]["target_words"] == 4750
