"""Install an auditioned Studio reference on the local Chatterbox bind mount."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from urllib.request import ProxyHandler, build_opener


def digest(path):
    if path.resolve() != path.absolute() or not path.is_file():
        raise ValueError(f"Expected a regular file without symlinks at {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def idle():
    with build_opener(ProxyHandler({})).open(
            "http://127.0.0.1:8083/api/production-queue", timeout=5) as response:
        state = json.load(response)
    if state.get("active", True) is not None or state.get("waiting") != []:
        raise ValueError("Production queue busy or unavailable")


def sync_directory(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def select(studio, service, backup, a, b, action):
    if a == b or not all(re.fullmatch("[0-9a-f]{64}", h) for h in (a, b)):
        raise ValueError("Expected distinct SHA-256 hashes for A and B")
    current = digest(service)
    if digest(studio) != b or current not in (a, b):
        raise ValueError("Reference changed since audition. No replacement attempted.")
    print("Studio B verified. Chatterbox", "B" if current == b else "A")
    if action == "check":
        return
    target = b if action == "install-b" else a
    if current == target:
        print("Already selected. No change.")
        return
    idle()
    backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    if backup.resolve() != backup.absolute() or backup.stat().st_mode & 0o077:
        raise ValueError("Backup directory must be private and free of symlinks")
    original, selected = backup / "A.wav", backup / "B.wav"
    for path, src, expected in ((original, service, a), (selected, studio, b)):
        if not path.exists() and action == "install-b":
            with path.open("xb") as out:
                out.write(src.read_bytes())
                out.flush()
                os.fsync(out.fileno())
        if digest(path) != expected:
            raise ValueError(f"Unexpected backup contents at {path}")
    sync_directory(backup)
    print("Verified both backups in", backup)
    metadata = service.stat()
    with tempfile.NamedTemporaryFile(dir=service.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_bytes((selected if target == b else original).read_bytes())
        with temp.open("rb") as stream:
            os.fchown(stream.fileno(), metadata.st_uid, metadata.st_gid)
            os.fchmod(stream.fileno(), stat.S_IMODE(metadata.st_mode))
            os.fsync(stream.fileno())
        idle()
        if digest(temp) != target or digest(service) != current or digest(studio) != b:
            raise ValueError("Files changed while preparing replacement")
        os.replace(temp, service)
        sync_directory(service.parent)
        if digest(service) != target:
            raise ValueError("Post-install verification failed. Inspect the backups.")
        print("Verified Chatterbox file on host:", target)
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--action", choices=["check", "install-b", "restore-a"], default="check")
    args = parser.parse_args()
    home = Path.home()
    studio = home / "repos/patch-notes-v2-acceptance"
    service = home / "repos/patch-notes-America"
    profiles = json.loads((studio / "config/host_profiles.json").read_text())
    matches = [h["id"] for h in profiles if h["name"] == "Wade Mercer" and h.get("reference_audio_path")]
    if len(matches) != 1 or not re.fullmatch("[0-9a-f]{32}", matches[0]):
        parser.error("Expected one configured Wade Mercer reference")
    rel = Path("data/voices") / matches[0] / "reference.wav"
    select(studio / rel, service / rel, home / "patch-notes-backups" / matches[0] / args.b,
           args.a, args.b, args.action)
