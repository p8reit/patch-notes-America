"""Plan or inspect saved 5/25-minute Hotfix previews without submitting work."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from app.editorial_local_writer import load_policy
from app.editorial_research_prompt import parse_research_response
from app.editorial_script_quality import duration_bounds, quality_findings
from app.editorial_workflow import fingerprint


def target(minutes, policy):
    """Center the synthetic draft in the host's inclusive Hotfix word range."""
    script = {"host": policy["default_host"], "format": "hotfix", "target_minutes": minutes,
              "cold_open": "", "transcript": ""}
    _, low, high = duration_bounds(script, policy)
    return {"minutes": minutes, "target_words": (low + high) // 2, "range": [low, high]}


def plan(policy):
    """Derive the effective pace from Studio's host-specific duration checks."""
    targets = [target(minutes, policy) for minutes in (5, 25)]
    rates = [item["target_words"] / item["minutes"] for item in targets]
    return {"host": policy["default_host"], "wpm": rates[0] if rates[0] == rates[1] else rates,
            "targets": targets, "policy_digest": fingerprint(policy)}


def inspect_preview(row, minutes, policy):
    """Return mechanical checks only. A reviewer still evaluates the evidence."""
    if not row or row["status"] != "completed" or row["minutes"] != minutes:
        raise ValueError(f"Require a completed {minutes}-minute preview")
    research = json.loads(row["research"])
    excerpts = research["source_excerpts"]
    parse_research_response(row["research"], excerpts)
    urls = {s["id"]: s["url"] for s in research["sources"]}
    hosts = {urlsplit(s["url"]).hostname for s in excerpts
             if urls.get(s["id"]) == s["url"] and s["excerpt"].strip()}
    if len(hosts) < 2:
        raise ValueError("Require saved evidence from two source hosts")
    package = json.loads(row["result"])
    script = package["script"]
    generation = script["generation"]
    evidence = fingerprint(research)
    if package["research_digest"] != evidence or generation["research_digest"] != evidence:
        raise ValueError("Research changed")
    if (script["target_minutes"] != minutes or script["format"] != "hotfix"
            or script["host"] != policy["default_host"] or generation["policy_version"] != policy["version"]):
        raise ValueError("Script target, host, format or policy differs")
    if any(not script[k].strip() for k in ("cold_open", "transcript", "description", "image_prompt")):
        raise ValueError("Incomplete script")
    passes = package["passes"]
    if not passes or passes[-1]["digest"] != fingerprint(script):
        raise ValueError("Missing or stale final review")
    findings = passes[-1]["findings"]
    if (package["review"] != "reviewed" or not isinstance(findings, list)
            or any(item["severity"] != "advisory" for item in findings)):
        raise ValueError("Unresolved or invalid final findings")
    words, low, high = duration_bounds(script, policy)
    opening = script["cold_open"].casefold().split()
    if script["transcript"].casefold().split()[:len(opening)] == opening:
        raise ValueError("Cold open repeated at the start of the transcript")
    if words != script["word_count"]:
        raise ValueError(f"Measured {words} spoken words but saved count is {script['word_count']}")
    if not low <= words <= high:
        raise ValueError(f"{script['host']} has {words} words, expected {low}–{high} for {minutes} minutes")
    issues = quality_findings(script, policy)
    if issues:
        raise ValueError(f"Deterministic quality check failed: {issues[0]['reason']}")
    return {"job": row["id"], "minutes": minutes, "spoken_words": words,
            "estimated_minutes": round(words * minutes / ((low + high) // 2), 2),
            "model": generation["model"], "research_digest": evidence,
            "script_digest": fingerprint(script), "passes": len(passes), "advisories": len(findings)}


def inspect_saved(path, short, long, policy):
    """Read existing rows only, never instantiate a worker or create a database."""
    results = []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for key, minutes in [(short, 5), (long, 25)]:
            if key is None:
                continue
            row = db.execute("SELECT * FROM test_episode WHERE id=?", (key,)).fetchone()
            results.append(inspect_preview(row, minutes, policy))

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--short")
    parser.add_argument("--long")
    args = parser.parse_args()
    if bool(args.database) != bool(args.short) or (args.long and not args.short):
        parser.error("Supply --database and --short together before adding --long")
    policy = load_policy()
    report = plan(policy)
    if args.database:
        try:
            previews = inspect_saved(args.database, args.short, args.long, policy)
            report["previews"] = previews
            if args.long:
                report["same_research"] = previews[0]["research_digest"] == previews[1]["research_digest"]
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, sqlite3.Error) as exc:
            parser.error(f"Benchmark held ({exc})")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
