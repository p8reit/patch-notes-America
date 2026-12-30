"""TowerDoom qualification only. Never stop or start a Studio service."""
import argparse
import json
from pathlib import Path

from scripts import backup_studio as backup, prepare_studio as prep

SOURCE = "patch-notes-studio-v2-candidate-97f1370"
TARGET = "patch-notes-studio-v2-candidate-33342f7"
IMAGE = "patch-notes-studio-v2:qualification-33342f7"


def stage(cold=False, *, review_update=False, progress=False, evidence=False, long_draft=False, opening=False,
          review_split=False, quotes=False, passages=False):
    quotes = quotes or passages
    review_split = review_split or quotes
    opening = opening or review_split
    long_draft = long_draft or opening
    source_name, target, image_ref = SOURCE, TARGET, IMAGE
    if progress or evidence or long_draft:
        source_name = "patch-notes-studio-v2-candidate-2337bd6"
        revision = "fef2438" if evidence else "3ea422a"
        if long_draft:
            older, = json.loads(prep.docker("inspect", source_name))
            if older["State"]["Status"] != "exited":
                raise ValueError("Candidate 2337bd6 must remain stopped")
            source_name = "patch-notes-studio-v2-candidate-fef2438"
            revision = "e233ce5"
            if opening:
                previous, = json.loads(prep.docker("inspect", source_name))
                if previous["State"]["Status"] != "exited":
                    raise ValueError("Candidate fef2438 must remain stopped")
                source_name = "patch-notes-studio-v2-candidate-e233ce5"
                revision = "5579624"
                if review_split:
                    previous, = json.loads(prep.docker("inspect", source_name))
                    if previous["State"]["Status"] != "exited":
                        raise ValueError("Candidate e233ce5 must remain stopped")
                    source_name = "patch-notes-studio-v2-candidate-5579624"
                    revision = "5d8e584"
        if quotes:
            previous, = json.loads(prep.docker("inspect", source_name))
            if previous["State"]["Status"] != "exited":
                raise ValueError("Candidate 5579624 must remain stopped")
            source_name = "patch-notes-studio-v2-candidate-5d8e584"
            revision = "a32e439"
        if passages:
            previous, = json.loads(prep.docker("inspect", source_name))
            if previous["State"]["Status"] != "exited":
                raise ValueError("Candidate 5d8e584 must remain stopped")
            source_name = "patch-notes-studio-v2-candidate-a32e439"
            revision = "016a676"
        target = f"patch-notes-studio-v2-candidate-{revision}"
        image_ref = f"patch-notes-studio-v2:qualification-{revision}"
        prior, = json.loads(prep.docker("inspect", TARGET))
        if prior["State"]["Status"] != "exited":
            raise ValueError("Candidate 33342f7 must remain stopped")
    elif review_update:
        source_name = TARGET
        target = "patch-notes-studio-v2-candidate-2337bd6"
        image_ref = "patch-notes-studio-v2:qualification-2337bd6"
    if review_update or progress or evidence or long_draft:
        previous, = json.loads(prep.docker("inspect", SOURCE))
        if previous["State"]["Status"] != "exited":
            raise ValueError("Previous candidate must remain stopped")
    root = Path.home() / "repos/patch-notes-v2-acceptance"
    original, source = json.loads(prep.docker("inspect", backup.APP, source_name))
    if original["State"]["Status"] != "exited":
        raise ValueError("Original Studio must remain stopped")
    if source["HostConfig"]["RestartPolicy"]["Name"] != "no":
        raise ValueError("Review candidate restart policy")
    if target in prep.docker("ps", "-a", "--format", "{{.Names}}").decode().splitlines():
        raise ValueError("Target already exists. Inspect it before proceeding.")
    image, = json.loads(prep.docker("image", "inspect", image_ref))
    if not prep.default_process(image["Config"]) or image["Id"] == source["Image"]:
        raise ValueError("Unexpected replacement image")
    snapshot = backup.inspect_app(root, cold, source_name)
    if snapshot["container"] != source["Id"]:
        raise ValueError("Source changed during inspection")
    print(json.dumps(snapshot, indent=2))
    if not cold:
        print("Inspection only. No backup created.")
        return
    folder = backup.backup(root, Path.home() / "patch-notes-backups", source_name)
    prep.prepare(folder, source_name, image["Id"], target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", action="store_true", help="Require stopped source and create a verified backup and stopped candidate")
    updates = parser.add_mutually_exclusive_group()
    updates.add_argument("--passages", action="store_true", help="Stage 016a676 from a32e439")
    updates.add_argument("--quotes", action="store_true", help="Stage a32e439 from 5d8e584")
    updates.add_argument("--review-split", action="store_true", help="Stage 5d8e584 from 5579624")
    updates.add_argument("--opening", action="store_true", help="Stage 5579624 from e233ce5")
    updates.add_argument("--long-draft", action="store_true", help="Stage e233ce5 from fef2438")
    updates.add_argument("--evidence", action="store_true", help="Stage fef2438 from 2337bd6")
    updates.add_argument("--progress", action="store_true", help="Stage 3ea422a from 2337bd6")
    updates.add_argument("--review-update", action="store_true", help="Stage 2337bd6 from 33342f7")
    args = parser.parse_args()
    stage(args.stage, review_update=args.review_update, progress=args.progress, evidence=args.evidence,
          long_draft=args.long_draft, opening=args.opening, review_split=args.review_split, quotes=args.quotes,
          passages=args.passages)
