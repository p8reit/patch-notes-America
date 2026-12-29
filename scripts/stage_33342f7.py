"""TowerDoom qualification only. Never stop or start a Studio service."""
import argparse
import json
from pathlib import Path

from scripts import backup_studio as backup, prepare_studio as prep

SOURCE = "patch-notes-studio-v2-candidate-97f1370"
TARGET = "patch-notes-studio-v2-candidate-33342f7"
IMAGE = "patch-notes-studio-v2:qualification-33342f7"


def stage(cold=False):
    root = Path.home() / "repos/patch-notes-v2-acceptance"
    original, source = json.loads(prep.docker("inspect", backup.APP, SOURCE))
    if original["State"]["Status"] != "exited":
        raise ValueError("Original Studio must remain stopped")
    if source["HostConfig"]["RestartPolicy"]["Name"] != "no":
        raise ValueError("Review candidate restart policy")
    if TARGET in prep.docker("ps", "-a", "--format", "{{.Names}}").decode().splitlines():
        raise ValueError("Target already exists. Inspect it before proceeding.")
    image, = json.loads(prep.docker("image", "inspect", IMAGE))
    if not prep.default_process(image["Config"]) or image["Id"] == source["Image"]:
        raise ValueError("Unexpected replacement image")
    snapshot = backup.inspect_app(root, cold, SOURCE)
    if snapshot["container"] != source["Id"]:
        raise ValueError("Source changed during inspection")
    print(json.dumps(snapshot, indent=2))
    if not cold:
        print("Inspection only. No backup created.")
        return
    folder = backup.backup(root, Path.home() / "patch-notes-backups", SOURCE)
    prep.prepare(folder, SOURCE, image["Id"], TARGET)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", action="store_true", help="Require stopped source and create a verified backup and stopped candidate")
    stage(parser.parse_args().stage)
