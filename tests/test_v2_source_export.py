import subprocess
from pathlib import Path

import pytest

from scripts.export_v2_source import collect, git


def checkout(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in ("app/story_desk.py", "app/templates/stories.html", ".env", "config/host_profiles.json",
                 "data/editorial.sqlite3", "output/audio.wav", "episodes/saved/show.json"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("example")
    git(tmp_path, "add", "app/story_desk.py")
    git(tmp_path, "-c", "user.name=Fixture", "-c", "user.email=test@example.org", "commit", "-qm", "fixture")
    return tmp_path


def test_export_keeps_worktree_and_index(tmp_path):
    root = checkout(tmp_path)
    (root / "app/story_desk.py").write_text("edited")
    before = git(root, "status", "--porcelain")
    info, files = collect(root)
    assert set(files) == {"app/story_desk.py", "app/templates/stories.html"}
    assert files["app/story_desk.py"] == b"edited"
    assert "app/main.py" in info["deleted"]
    assert git(root, "status", "--porcelain") == before


def test_export_refuses_symlinks_and_credentials(tmp_path):
    root = checkout(tmp_path)
    path = root / "app/local.py"
    path.symlink_to(root / ".env")
    with pytest.raises(ValueError, match="symlink"):
        collect(root)
    path.unlink()
    path.write_text("password = 'test-only-example'")
    with pytest.raises(ValueError, match="credential"):
        collect(root)
