"""Phase 1 qualification CLI. No production mutations, model calls only by opt-in."""
import argparse
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from app import editorial_progress, editorial_verification as review
from app.editorial_script_quality import quality_findings
from app.editorial_workflow import fingerprint
from scripts import qualification_docker as sandbox
from scripts.qualification_snapshot import classify, snapshot
from scripts.qualification_cases import CASES, regressions

DEFAULT = Path.home() / "repos/patch-notes-v2-acceptance/data/editorial"
STATE = Path.home() / ".local/state/patch-notes-qualification"
PLASTIC = "d949ad663357421a8dcff3688577f73d"
ACTIONS = {
    "source": "Check the editorial path and read permissions. For Docker use sudo -v and --sudo-docker.",
    "plan": "Check the saved digests, revision and batch selection. No complete review was issued.",
    "replay": "Inspect call counts and status. Check local images, model storage and available RAM.",
    "fixtures": "Review failed fixture names. Keep this build out of production.",
}


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True,
                                   stderr=subprocess.DEVNULL).strip()


def save(path, data):
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, indent=2)
        out.write("\n")


def read_source(args):
    if args.case:
        if args.case.is_symlink() or not args.case.is_file():
            raise ValueError("Expected a local case file")
        return json.loads(args.case.read_text())
    root = (args.data_dir or DEFAULT).absolute()
    try:
        return snapshot(root, args.episode)
    except (OSError, sqlite3.OperationalError):
        if args.data_dir or not args.sudo_docker:
            raise
        return sandbox.mounted_snapshot(root, args.episode)


def safe_failure(failure):
    # Only fixed labels and numeric metadata may enter shareable diagnostics.
    if not failure:
        return {}
    if failure["kind"] not in ("quotation", "length", "transport", "evidence", "other"):
        raise ValueError("Unexpected failure classification")
    result = {"kind": failure["kind"]}
    if re.fullmatch(r"p[0-9]+", failure.get("passage") or ""):
        result["passage"] = failure["passage"]
    for key in ("eval_count", "prompt_eval_count", "http"):
        if type(failure.get(key)) is int:
            result[key] = failure[key]
    return result


def plan_case(case, batch, report):
    script, research = case["script"], case["research"]
    if (fingerprint(script) != case["digest"] or fingerprint(research) != case["research_digest"]
            or not re.fullmatch("[a-f0-9]{32}", case["episode"])):
        raise ValueError("Fixture inputs changed")
    plan = review.review_plan(research, script)
    indexes = [list(request["passages"]) for request in plan]
    if case["status"] not in ("pending", "running", "failed", "attention", "interrupted", "reviewed", "unknown"):
        raise ValueError("Unknown verification status")
    if any(type(case[k]) is not bool for k in ("auto_render", "approved", "writing_busy")):
        raise ValueError("Invalid safety flags")
    failure = safe_failure(case.get("failure"))
    passage = failure.get("passage")
    matches = [i for i, ids in enumerate(indexes, 1) if passage in ids]
    if batch is None and len(matches) == 1:
        batch = matches[0]
    if batch is not None and not 1 <= batch <= len(plan):
        raise ValueError("Invalid batch")
    report["diagnostics"] = {
        "episode": case["episode"], "revision": int(case["revision"]),
        "script_digest": case["digest"], "research_digest": case["research_digest"],
        "verification": case["status"], "failure": failure,
        "feedback_failures": [safe_failure(f) for f in case["feedback_failures"]], "automatic_render": case["auto_render"],
        "script_approved": case["approved"], "scheduled": int(case["scheduled"]),
        "writing_busy": case["writing_busy"], "verifying": int(case["verifying"]), "editing": int(case["editing"]),
        "policy_digest": fingerprint(plan[0]["policy"]),
        "batch_digest": fingerprint(plan[batch-1]) if batch else None,
        "words": len(script["transcript"].split()) + len(script["cold_open"].split()),
        "mechanical_blockers": len(quality_findings(script, plan[0]["policy"])),
        "batches": [{"batch": i, "first": ids[0], "last": ids[-1], "count": len(ids),
                     "edges": len(plan) > 1 and i == len(plan)} for i, ids in enumerate(indexes, 1)],
        "matching_batches": matches, "selected_batch": batch,
    }
    return plan[batch-1] if batch else None


def replay(case, request, report):
    if (case["status"] not in ("failed", "interrupted", "attention") or not request
            or case["auto_render"] or case["approved"] or case["writing_busy"]
            or case["verifying"] or case["editing"]):
        raise ValueError("Ineligible replay")
    metrics = []
    result = report["replay"] = dict(model=sandbox.MODEL, device="CPU", calls=metrics, complete=False)
    events = result["events"] = []

    def observe(update):
        events.append({k: v for k, v in update.items() if type(v) in (bool, int)})

    token = editorial_progress.observe(observe)
    try:
        with sandbox.cpu_writer(metrics) as writer:
            findings = review.review_planned_batch(writer, request)
    except (review.InvalidVerificationResponse, review.IncompleteModelResponse) as exc:
        result["failure"] = classify(str(exc))
        raise
    finally:
        editorial_progress.reset(token)
    result["finding_locations"] = [
        dict(severity=f["severity"], matches=[key for key, row in request["passages"].items()
                                              if row["text"] == f["quote"]])
        for f in findings
    ]
    result.update(complete=True, blocking=sum(f["severity"] == "blocking" for f in findings),
                  advisory=sum(f["severity"] == "advisory" for f in findings))
    # A local batch result is never a valid Studio report for the whole script.
    return result["blocking"]


def summarize(report):
    lines = ["Studio qualification | PRODUCTION HOLD", f"Git {report['commit']}   {report['command']}"]
    for row in report.get("checks", []):
        lines.append(f"{row['status'].upper():4}  {row['case']}")
    lines.append("Source: " + report["source"])
    if "diagnostics" in report:
        d = report["diagnostics"]
        lines.extend([f"Active reviews {d['verifying']} | Pending edits {d['editing']} | Writing busy {d['writing_busy']}",
                      f"Recent feedback failures {d['feedback_failures']}",
                      f"Revision {d['revision']} | {d['verification']} | {d['words']} spoken words",
                      f"Mechanical blockers {d['mechanical_blockers']} | Scheduled writes {d['scheduled']}",
                      f"Auto-render {d['automatic_render']} | Script approval {d['script_approved']}",
                      f"Failure {d['failure']} | Matching batches {d['matching_batches']}",
                      f"Selected batch {d['selected_batch']} of {len(d['batches'])}"])
        if not d["selected_batch"]:
            lines.append("No unique batch. Use the batch map in report.json and --batch N.")
    if "replay" in report:
        r = report["replay"]
        lines.append(f"CPU replay: {len(r['calls'])} calls, complete={r['complete']}, "
                     f"blockers={r.get('blocking', 'unknown')}")
        if r.get("failure"):
            lines.append(f"Replay failure {r['failure']}")
        if r["calls"]:
            lines.append(f"Last model call {r['calls'][-1]}")
    else:
        lines.append("Live model replay not run.")
    if report.get("diagnostics", {}).get("automatic_render"):
        lines.append("WARNING automatic rendering enabled. Replay disabled. Do not approve.")
    if "error" in report:
        lines.extend([report["error"], ACTIONS[report["stage"]]])
    lines.append(f"Harness {report['result']} | {report['seconds']}s | No release authorization.")
    return "\n".join(lines)


def execute(args, folder):
    start = monotonic()
    report = dict(command=args.command, commit=git("rev-parse", "HEAD"),
                  dirty=bool(git("status", "--porcelain")), source="not requested",
                  production="hold", time=datetime.now(timezone.utc).isoformat())
    code = 0
    try:
        if args.command in ("test", "run") or args.fixture:
            report["stage"] = "fixtures"
            report["checks"] = regressions([args.fixture] if args.fixture else CASES)
            if any(row["status"] != "pass" for row in report["checks"]):
                code = 1
                report["error"] = "Fixture regression"
        if args.command != "test" and not args.fixture:
            report["stage"] = "source"
            if (args.command == "run" and not args.data_dir and not args.case and not args.sudo_docker
                    and not DEFAULT.exists() and not args.live and args.episode == PLASTIC):
                report["source"] = "unavailable; fixture checks only"
            else:
                case = read_source(args)
                report["source"] = "private case" if args.case else "read-only Studio snapshot"
                report["stage"] = "plan"
                request = plan_case(case, args.batch, report)
                if not args.case:
                    save(folder / "case.json", case)
                if args.live and not code:
                    if not request:
                        raise ValueError("No unique batch")
                    report["stage"] = "replay"
                    if replay(case, request, report):
                        code = 3
    except Exception as exc:
        report["error"] = f"{report['stage']} failed ({type(exc).__name__})"
        if isinstance(exc, subprocess.CalledProcessError):
            report["error"] += " Docker exit " + str(exc.returncode)
        elif report["stage"] == "replay" and isinstance(exc, ValueError) and "replay" not in report:
            report["error"] += " Check draft eligibility, worker activity and render settings."
        code = 2
    report.update(result={0:"passed", 1:"failed", 2:"incomplete", 3:"batch blocked"}[code],
                  seconds=round(monotonic()-start, 2), exit_code=code)
    text = summarize(report)
    save(folder / "report.json", report)
    (folder / "report.txt").write_text(text + "\n")
    print(text)
    print("Private run directory:", folder)
    return code


def main():
    if sys.argv[1:2] == ["shadow"]:
        from scripts.studio_shadow import main as shadow
        return shadow(sys.argv[2:])
    if sys.argv[1:2] == ["benchmark"]:
        from scripts.studio_benchmark import main as benchmark
        return benchmark(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__, epilog="See ./studio-qualify benchmark --help or ./studio-qualify shadow --help")
    parser.add_argument("command", choices=["run", "test", "diagnose", "replay-failures", "report"],
                        nargs="?", default="run")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--data-dir", type=Path, help="Read-only editorial database directory")
    source.add_argument("--case", type=Path, help="Use a private saved case instead of Studio")
    parser.add_argument("--episode", default=PLASTIC, help="Episode ID (default recyclable plastic)")
    parser.add_argument("--batch", type=int, help="One-based batch number for replay")
    parser.add_argument("--fixture", choices=CASES, help="Run one deterministic regression")
    parser.add_argument("--live", action="store_true", help="Run one selected batch on isolated local CPU Ollama")
    parser.add_argument("--sudo-docker", action="store_true", help="Use cached sudo credentials for local Docker")
    args = parser.parse_args()
    if not re.fullmatch("[a-f0-9]{32}", args.episode):
        parser.error("Expected a 32-character lowercase hexadecimal episode ID")
    if args.case and args.episode != PLASTIC:
        parser.error("Choose a case or an episode")
    if args.command in ("test", "report") and (args.data_dir or args.case or args.batch or args.sudo_docker):
        parser.error("This command does not accept a Studio source")
    if args.live and (args.command not in ("run", "replay-failures") or args.fixture):
        parser.error("--live requires run or replay-failures without --fixture")
    if args.command == "replay-failures" and not (args.live or args.fixture):
        parser.error("Select --fixture NAME for simulation or --live for private CPU replay")
    if args.fixture and (args.data_dir or args.case or args.batch or args.command in ("diagnose", "report")):
        parser.error("Cannot combine a synthetic fixture with saved data")
    logging.disable(logging.WARNING)
    if args.command == "report":
        paths = sorted(STATE.glob("*/report.txt"), key=lambda p: p.stat().st_mtime_ns)
        if not paths:
            parser.error("No reports yet. Run ./studio-qualify run")
        print(paths[-1].read_text(), end="")
        print("Private run directory:", paths[-1].parent)
        return 0
    sandbox.USE_SUDO = args.sudo_docker
    STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    if STATE.is_symlink() or STATE.stat().st_uid != os.getuid() or STATE.stat().st_mode & 0o077:
        parser.error("Qualification state directory must be private and owned by the operator")
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=STATE))
    return execute(args, folder)


if __name__ == "__main__":
    sys.exit(main())
