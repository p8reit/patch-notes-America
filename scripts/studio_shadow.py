"""Private read-only comparison on the saved plastic script. Never issue a verification report."""
import argparse
from collections import Counter
import fcntl
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

from app import editorial_verification as review
from app.editorial_integrity import inventory, integrity_findings
from scripts import qualification_context as context
from scripts import qualification_claims as claims, qualification_reconstruct as draft
from app.editorial_workflow import fingerprint
from scripts import qualification_checkers as checks, qualification_docker as docker
from scripts import studio_benchmark as runner, studio_qualify as cli

REVISIONS = {"mini": "96eafd01cee2d16cf81aaa2fb226b14f422a37b3",
             "guardian": "b3421eda4ba6fc9f9a71121d7e62de08827469a4"}
STOP = set("the and for are was were this that with from have has had will can not but they their "
           "its our what about into here just there these those how who when why you your".split())


def terms(text):
    return {t for t in re.findall(r"\w+", text.casefold()) if (len(t) >= 3 or any(c.isdigit() for c in t))
            and t not in STOP}


def extract(case, contextual=False, combined=False):
    if combined:
        return claims.combine(extract(case), extract(case, True))
    passages = review.script_passages(case["script"])
    passages_to_check = review.claim_passages(passages)
    evidence = review.evidence_passages(case["research"])
    if contextual:
        rows = [dict(id=pid, field=c["field"], text=c["text"],
                     context=passages[c.get("parent", pid)]["text"]) for pid, c in passages_to_check.items()]
        context.retrieve(rows, evidence)
        return rows
    leads = review.evidence_matches(passages_to_check, evidence)
    index = {eid: terms(e["text"]) for eid, e in evidence.items()}
    counts = Counter(t for tokens in index.values() for t in tokens)
    rows = []
    for pid, claim in passages_to_check.items():
        tokens = terms(claim["text"])
        def weight(eid):
            overlap = tokens & index[eid]
            return sum(1 / counts[t] for t in sorted(overlap))
        ranked = sorted(index, key=lambda eid: (-weight(eid), int(eid[1:])))
        candidates = dict.fromkeys([*leads.get(pid, []), *(e for e in ranked if tokens & index[e])])
        refs = []
        seen = set()
        for eid in candidates:
            snippet = evidence[eid]
            if snippet["text"] not in seen:
                refs.append(dict(id=eid, **snippet))
                seen.add(snippet["text"])
            if len(refs) == 2:
                break
        rows.append(dict(id=pid, field=claim["field"], text=claim["text"],
                         context=passages[claim.get("parent", pid)]["text"], refs=refs))
    return rows


def select(rows, digest):
    eligible = [r for r in rows if claims.eligible(r)]
    flags = [r for r in eligible if not r["mini"]]
    passes = sorted((r for r in eligible if r["mini"]),
                    key=lambda r: fingerprint([digest, r["id"]]))
    audit = passes[:math.ceil(len(passes)/10)]
    return flags + audit + [r for r in passes[len(audit):] if claims.risks(r)]


def load(args):
    case = cli.read_source(args)
    info = {}
    cli.plan_case(case, None, info)
    if case["episode"] != cli.PLASTIC or case["revision"] != 4:
        raise runner.Pause("Expected plastic revision 4. Inspect the current revision with diagnose.")
    if case["auto_render"] or case["verifying"] or case["editing"] or case["writing_busy"] or case["status"] == "running":
        raise runner.Pause("Studio busy or automatic rendering enabled. Leave it running.")
    return case, info["diagnostics"]


def save(folder, state):
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as out:
        json.dump(state, out)
    os.replace(out.name, folder / "shadow.json")


def evaluate(folder, state, check):
    rows = state["rows"]
    for name in ("mini", "guardian"):
        targets = rows if name == "mini" else select(rows, state["identity"]["digest"])
        pending = [r for r in targets if claims.eligible(r) and name not in r]
        size = 32 if state["identity"].get("combined") else 64
        for start in range(0, len(pending), size):
            chunk = pending[start:start+size]
            check()
            print(f"{name} checking {len(chunk)} clauses, {len(pending)-start} remaining", flush=True)
            pairs = [(ref["text"], row.get("query", row["text"])) for row in chunk for ref in row["refs"]]
            result = checks.measure(name, runner, inputs=pairs, revision=REVISIONS[name])
            answers = iter(result.pop("answers"))
            for row in chunk:
                row[name] = [ref["id"] for ref in row["refs"] if next(answers)]
            state["batches"].append(dict(checker=name, **result))
            save(folder, state)
    check()


def summary(state):
    rows = state["rows"]
    checked = [r for r in rows if "mini" in r]
    audited = [r for r in checked if "guardian" in r]
    return (f"Shadow only | PRODUCTION HOLD | clauses {len(rows)} | no evidence match "
            f"{sum(not r['refs'] for r in rows)} | MiniCheck evaluated {len(checked)} | "
            f"flagged {sum(not r['mini'] for r in checked)} | Granite evaluated {len(audited)} | "
            f"verdict disagreements {sum(bool(r['mini']) != bool(r['guardian']) for r in audited)} | "
            f"source disagreements {sum(bool(r['mini'] and r['guardian']) and not set(r['mini']).intersection(r['guardian']) for r in audited)}")


LEGACY_WRITER = "4c258106162940c9fd715e0cce569c716313c9ed"
LENGTH_WRITER = "ba8f149287259bdc7580f248ea13ea957eccf1ba"
FACT_WRITER = "d1572214d7dce9a2aa70e79b43b5c24fcf429352"
FORMAT_WRITER = "ee5eb5a00c21f1ac8f6d7d6b012cc6c611e2c0de"


def carry_sections(state, identity):
    """Copy only the supported accepted prefix for revalidation in a new run."""
    source = state["identity"]["commit"]
    titles = [s["title"] for s in state.get("sections", [])]
    expected = ["Cold open", "Opening"] if source in (FACT_WRITER, FORMAT_WRITER) else ["Cold open"]
    if (not identity["reconstruct"] or source not in (LEGACY_WRITER, LENGTH_WRITER, FACT_WRITER, FORMAT_WRITER)
            or state["identity"] != dict(identity, commit=source)
            or state["finished"] or state["rows"] or state["batches"] or "candidate" in state
            or "writer" not in state or titles != expected):
        raise runner.Pause("Changed or completed run. Start a fresh shadow check.")
    return dict(identity=identity, rows=[], batches=[], finished=False, writer=state["writer"],
                sections=state["sections"], sections_commit=source)


def main(argv):
    parser = argparse.ArgumentParser(prog="studio-qualify shadow", description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--combined", action="store_true", help="Audit revision 4 with both evidence methods")
    mode.add_argument("--reconstruct", action="store_true", help="Build and audit a separate private 25-minute candidate")
    mode.add_argument("--contextual", action="store_true", help="Run the separate Phase 3B retrieval experiment")
    parser.add_argument("--live", action="store_true", help="Run isolated GPU checkers on private pairs")
    parser.add_argument("--sudo-docker", action="store_true")
    parser.add_argument("--resume", type=Path)
    parser.set_defaults(episode=cli.PLASTIC, data_dir=None, case=None)
    args = parser.parse_args(argv)
    combined = args.combined or args.reconstruct
    docker.USE_SUDO = args.sudo_docker
    root = cli.STATE
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        parser.error("Use a private qualification directory")
    lock = (root / "benchmark.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.error("A benchmark is running")
    try:
        case, diag = load(args)
        identity = dict(commit=cli.git("rev-parse", "HEAD"), models=REVISIONS, contextual=args.contextual,
                        combined=combined, reconstruct=args.reconstruct,
                        **{k: case[k] for k in ("episode", "revision", "version", "digest", "research_digest")})
        print(f"Plastic revision 4 | verification {case['status']} | {diag['words']} words | "
              f"mechanical blockers {diag['mechanical_blockers']}", flush=True)
        rows = extract(case, args.contextual, combined)
        if args.reconstruct:
            plan = draft.outline(case["research"])
            print("Private candidate outline", [(p["title"], len(p["refs"])) for p in plan])
        if args.contextual or combined:
            stats = inventory(review.script_passages(case["script"]))
            issues = integrity_findings(case["script"], review.load_policy())
            print("Integrity", stats, "| preflight blockers", len(issues))
            print("Review routes", dict(Counter(r["route"] for r in rows)))
            if issues:
                print("Studio verification would stop. Explicit shadow runs are diagnostic only.")
        if not rows or not any(claims.eligible(row) for row in rows):
            raise runner.Pause("No claim/evidence pairs. Review the approved research manually.")
        if not args.live:
            if args.resume:
                parser.error("Use --live for resume")
            print(f"Plan only | revision 4 | clauses {len(rows)} | candidate pairs {sum(len(r['refs']) for r in rows if claims.eligible(r))} | "
                  f"unmatched {sum(not r['refs'] for r in rows)} | PRODUCTION HOLD")
            return 0
        if args.resume:
            folder = args.resume.resolve()
            if folder.parent != root.resolve() or not folder.name.startswith("shadow-"):
                parser.error("Use the printed private shadow directory")
            state = json.loads((folder/"shadow.json").read_text())
            if state["identity"] != identity and args.reconstruct:
                state = carry_sections(state, identity)
                folder = Path(tempfile.mkdtemp(prefix="shadow-", dir=root))
                save(folder, state)
                print("Copied accepted sections for revalidation. Original checkpoint preserved.")
            elif state["identity"] != identity or state["finished"]:
                parser.error("Changed or completed run. Start a fresh shadow check.")
        else:
            folder = Path(tempfile.mkdtemp(prefix="shadow-", dir=root))
            state = dict(identity=identity, rows=[], batches=[], finished=False)
            save(folder, state)
        print("Private shadow directory", folder, flush=True)

        def unchanged():
            current, _ = load(args)
            if any(current[k] != identity[k] for k in ("episode", "revision", "version", "digest", "research_digest")):
                raise runner.Pause("Revision or research changed. Start a new shadow run.")

        if args.reconstruct:
            unchanged()
            if "candidate" not in state:
                with draft.generator(state) as write:
                    draft.compose(case, state, write, unchanged, lambda: save(folder, state))
            candidate = state["candidate"]
            if fingerprint(candidate["script"]) != candidate["digest"]:
                parser.error("Candidate changed. Start a new run.")
            print("Private candidate", candidate["words"], "words | estimated minutes", candidate["estimated_minutes"])
            rows = extract(dict(case, script=candidate["script"]), combined=True)
            if not any(claims.eligible(r) for r in rows):
                raise runner.Pause("No candidate evidence pairs. Review the draft manually.")
            text = candidate["script"]["cold_open"] + "\n\n" + candidate["script"]["transcript"]
            (folder / "candidate.txt").write_text(text, encoding="utf-8")
        if state["rows"] and [{k:v for k,v in r.items() if k not in REVISIONS} for r in state["rows"]] != rows:
            parser.error("Changed shadow inputs. Start a fresh run.")
        if not state["rows"]:
            state["rows"] = rows
            save(folder, state)
        evaluate(folder, state, unchanged)
        if combined:
            state["assessment"] = claims.aggregate(state["rows"])
            print("Parent clauses", state["assessment"])
        template = Path(__file__).with_name("shadow_review.html").read_text()
        if args.reconstruct:
            template = template.replace("Plastic · Revision 4", "Plastic · Private candidate")
            template = template.replace("plastic-r4-labels", "plastic-candidate-labels")
        if combined:
            template = template.replace("Judge each clause", "Detail checks list literal matches only. Inspect attribution, scope and units independently. Judge each clause")
        display = sorted(state["rows"], key=lambda r: (not claims.risks(r), context.priority(r))) if args.contextual or combined else state["rows"]
        data = json.dumps(display).replace("<", "\\u003c")
        with (folder / "review.html").open("x") as out:
            out.write(template.replace("RUN_DIGEST", fingerprint(display)).replace("/*ROWS*/", data))
        state["finished"] = True
        save(folder, state)
        print(summary(state))
        print("Inspect review.html privately. Human review required. No Studio records changed.")
        return 0
    except runner.Pause as exc:
        print("Paused.", exc)
    except subprocess.CalledProcessError as exc:
        print(runner.process_failure(exc))
    except (Exception, KeyboardInterrupt) as exc:
        print(f"Shadow paused ({type(exc).__name__}). Check diagnose, model revisions and Docker access.")
    return 2
