"""Collect source differences from the local Studio checkout. Never push or deploy."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import zipfile

BASE = "3b100cfa8b56865a9e508a18d4708a6e5f4d7a4c"
ROOT = Path(__file__).resolve().parents[1]
ALLOWED = re.compile(
    r"(?:app|tests|scripts)/[\w./-]+\.(?:py|html|css|js|mjs|sh)|"
    r"config/editorial-policy\.json|requirements\.txt|Dockerfile|docker-compose(?:\.[\w-]+)?\.yml"
)
SECRET = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-|ghp_|github_pat_)[a-zA-Z0-9_-]{20,}|"
    rb"(?i:(?:api_key|password|access_token|secret_key)\s*[:=]\s*[\"'][^\r\n\"']{8,}[\"'])"
)


def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(root), *args])


def collect(source: Path) -> tuple[dict, dict[str, bytes]]:
    source = source.resolve(strict=True)
    if Path(git(source, "rev-parse", "--show-toplevel").decode().strip()).resolve() != source:
        raise ValueError("Choose the Studio repository root")
    if git(source, "ls-files", "-u"):
        raise ValueError("Unresolved merge in source checkout. Choose the primary Studio checkout.")
    for name in ("app/story_desk.py", "app/templates/stories.html"):
        if not (source / name).is_file():
            raise ValueError(f"Missing {name}. Choose the checkout containing Story Desk.")
    baseline = {}
    for entry in git(ROOT, "ls-tree", "-rz", BASE).split(b"\0"):
        if entry:
            meta, name = entry.split(b"\t", 1)
            if ALLOWED.fullmatch(name.decode()):
                baseline[name.decode()] = meta.split()[2].decode()
    names = set(git(source, "ls-files", "-z", "--cached", "--others",
                    "--exclude-standard").decode().split("\0"))
    files = {}
    deleted = []
    for name in sorted(set(baseline) | names):
        if not ALLOWED.fullmatch(name) or any(p.startswith(".") for p in Path(name).parts):
            continue
        path = source / name
        if path.resolve() != path:
            raise ValueError(f"Refusing symlink: {name}")
        if not path.exists():
            if name in baseline:
                deleted.append(name)
            continue
        if not path.is_file() or path.stat().st_size > 2_000_000:
            raise ValueError(f"Unexpected source file: {name}")
        data = path.read_bytes()
        oid = subprocess.check_output(["git", "hash-object", "--stdin"], input=data).decode().strip()
        if baseline.get(name) == oid:
            continue
        data.decode("utf-8")
        if b"\0" in data or SECRET.search(data) or any(
                line.startswith((b"<<<<<<< ", b">>>>>>> ")) for line in data.splitlines()):
            raise ValueError(f"Inspect possible credential, binary or conflict in {name}. No export written.")
        files[name] = data
    if "app/story_desk.py" not in files or "app/templates/stories.html" not in files:
        raise ValueError("Story Desk files ignored or missing. Inspect git status.")
    manifest = {"base": BASE, "source_head": git(source, "rev-parse", "HEAD").decode().strip(),
                "changed_or_added": list(files), "deleted": deleted}
    return manifest, files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.source.resolve()):
        parser.error("Choose an output outside the source checkout")
    manifest, files = collect(args.source)
    with zipfile.ZipFile(args.output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
        for name, data in files.items():
            archive.writestr(name, data)
    print(json.dumps(manifest, indent=2))
    print(f"Review before sharing: {args.output.resolve()}")


if __name__ == "__main__":
    main()
