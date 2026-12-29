"""Check TowerDoom mounts, or archive a stopped Studio without starting or stopping it."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile

APP = "patch-notes-studio-v2-app"
ROOTS = ("config", "data", "episodes", "output")


def inspect_app(root, cold, app_name=APP):
    raw = subprocess.check_output(["sudo", "docker", "inspect", app_name])
    app, = json.loads(raw)
    mounts = {m["Destination"]: m for m in app["Mounts"]}
    for name in ROOTS:
        mount = mounts.get("/app/" + name, {})
        if mount.get("Type") != "bind" or mount.get("Source") != str(root / name):
            raise ValueError(f"Unexpected {name} mount. Inspect before continuing.")
    if set(mounts) != {"/app/" + name for name in ROOTS}:
        raise ValueError("Additional mount detected. Review backup scope.")
    state = app["State"]
    if cold and (state["Status"] != "exited" or state["ExitCode"] != 0):
        raise ValueError("Backup requires a cleanly stopped Studio. No services were changed.")
    return dict(container=app["Id"], image=app["Image"], status=state["Status"],
                finished=state["FinishedAt"], starts=state["StartedAt"], root=str(root))


def verify(archive):
    """Read all files and check SQLite, including WAL recovery, on temporary copies."""
    databases = []
    files = set()
    with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
        with tarfile.open(archive, "r:") as bundle:
            for member in bundle:
                path = Path(member.name)
                if not path.parts or path.parts[0] not in ROOTS or ".." in path.parts:
                    raise ValueError(f"Invalid archive path {path}")
                if member.isdir():
                    continue
                if not member.isfile() or path in files:
                    raise ValueError(f"Unsupported or duplicate member {path}")
                files.add(path)
                target = Path(tmp) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(member) as src, target.open("xb") as dest:
                    shutil.copyfileobj(src, dest)
                if path.suffix in {".sqlite3", ".db", ".sqlite"}:
                    databases.append(target)
        for required in ("config/host_profiles.json", "data/editorial/editorial.sqlite3"):
            if Path(required) not in files:
                raise ValueError(f"Missing {required}")
        for db in databases:
            with db.open("rb") as stream:
                if stream.read(16) != b"SQLite format 3\0":
                    raise ValueError(f"Invalid database {db.name}")
            with closing(sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)) as conn:
                if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError(f"Integrity check failed for {db.name}")
    return dict(files=len(files), databases=len(databases))


def backup(root, destination, app_name=APP):
    before = inspect_app(root, True, app_name)
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="studio-", dir=destination))
    print("Private backup directory", folder, flush=True)
    archive = folder / "studio.tar"
    with archive.open("xb") as out:
        subprocess.run(["sudo", "tar", "-C", str(root), "-cf", "-", *ROOTS],
                       stdout=out, check=True)
    with archive.open("rb") as src:
        subprocess.run(["sudo", "tar", "-C", str(root), "-df", "-"], stdin=src, check=True)
    counts = verify(archive)
    if inspect_app(root, True, app_name) != before:
        raise ValueError("Studio changed during backup")
    with archive.open("rb") as src:
        checksum = hashlib.file_digest(src, "sha256").hexdigest()
    (folder / "manifest.json").write_text(json.dumps({**before, **counts}, indent=2))
    (folder / "SHA256SUMS").write_text(f"{checksum}  studio.tar\n")
    print("Verified Studio archive", counts)
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", action="store_true")
    args = parser.parse_args()
    root = Path.home() / "repos/patch-notes-v2-acceptance"
    if args.backup:
        backup(root, Path.home() / "patch-notes-backups")
    else:
        print(json.dumps(inspect_app(root, False), indent=2))
        print("Mount check only. No backup created.")
