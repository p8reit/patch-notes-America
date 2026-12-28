from pathlib import Path
import subprocess


def test_stage_refuses_existing_directory_and_unpinned_branch(tmp_path):
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts/stage-studio-v2.sh"
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    sentinel = tmp_path / "keep"
    sentinel.write_text("original")
    for ref, target in [(revision, tmp_path), ("main", tmp_path / "unused")]:
        result = subprocess.run(["bash", script, ref, target], cwd=tmp_path)
        assert result.returncode != 0
        assert list(tmp_path.iterdir()) == [sentinel]
        assert sentinel.read_text() == "original"
