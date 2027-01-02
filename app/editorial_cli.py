"""Local operator interface for the editorial workflow (no network exposure)."""
import argparse
import getpass
import json
from pathlib import Path
import sys

from app.editorial_research import validate_dossier, review_summary
from app.editorial_store import EditorialStore, snapshot
from app.editorial_workflow import Revision, Stage


def read_document(path):
    with Path(path).open(encoding="utf-8") as handle:
        document = json.load(handle)
    if not isinstance(document, dict) or not document:
        raise ValueError("Expected a nonempty JSON object")
    return document


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--db", required=True, type=Path, help="Dedicated editorial SQLite file")
    commands = root.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("title")
    commands.add_parser("list")
    for command in ("show", "history"):
        commands.add_parser(command).add_argument("episode")
    revise = commands.add_parser("revise")
    revise.add_argument("episode")
    revise.add_argument("stage", choices=["research", "script"])
    revise.add_argument("document")
    revise.add_argument("--version", required=True, type=int)
    approve = commands.add_parser("approve")
    approve.add_argument("episode")
    approve.add_argument("stage", choices=["research", "script"])
    approve.add_argument("--version", required=True, type=int)
    approve.add_argument("--revision", required=True, type=int)
    approve.add_argument("--digest", required=True)
    return root


def run(args, *, confirm=input, output=print):
    store = EditorialStore(args.db)
    store.initialize()
    if args.command == "create":
        result = snapshot(store.create(args.title))
    elif args.command == "list":
        result = [{k: v for k, v in snapshot(record).items() if k != "payloads"}
                  for record in store.list()]
    elif args.command == "show":
        result = snapshot(store.get(args.episode))
        if "research" in result["payloads"]:
            result["research_summary"] = review_summary(result["payloads"]["research"])
    elif args.command == "history":
        result = store.history(args.episode)
    elif args.command == "revise":
        document = read_document(args.document)
        stage = Stage(args.stage)
        if stage == Stage.RESEARCH:
            validate_dossier(document)
        elif not isinstance(document.get("transcript"), str) or not document["transcript"].strip():
            raise ValueError("Script revision must contain a nonempty transcript")
        result = snapshot(store.revise(args.episode, stage, document, args.version))
    elif args.command == "approve":
        episode, state, payloads = store.get(args.episode)
        stage = Stage(args.stage)
        expected = Revision(stage, args.digest, args.revision)
        if episode["version"] != args.version or state.current(stage) != expected:
            raise ValueError("Stale review; inspect the current revision first")
        output(json.dumps(payloads[stage.value], indent=2, ensure_ascii=False))
        output(f"Episode: {episode['title']} | {stage.value} revision {expected.number}")
        output(f"SHA-256: {expected.digest}")
        if confirm("Type APPROVE to approve this exact revision: ") != "APPROVE":
            raise ValueError("Approval cancelled")
        result = snapshot(store.approve(args.episode, stage, expected,
                                        getpass.getuser(), args.version))
    else:
        raise ValueError("Unknown command")
    output(json.dumps(result, indent=2, ensure_ascii=False))
    return result


def main():
    args = parser().parse_args()
    try:
        run(args)
    except (ValueError, KeyError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
