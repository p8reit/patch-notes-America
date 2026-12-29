import json
import sqlite3
import subprocess

import pytest

from scripts import backup_studio as tool


def test_cold_backup_and_database_verification(tmp_path, monkeypatch):
    root = tmp_path / "studio"
    for name in tool.ROOTS:
        (root / name).mkdir(parents=True)
    (root / "config/host_profiles.json").write_text("[]")
    db = root / "data/editorial/editorial.sqlite3"
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE example (name TEXT)")
    conn.close()
    (root / "output/example.wav").write_bytes(b"original")
    info = {"Id":"original", "Image":"image", "State":{"Status":"running", "ExitCode":0,
            "FinishedAt":"end", "StartedAt":"start"}, "Mounts":[
        {"Destination":"/app/"+name, "Source":str(root/name), "Type":"bind"} for name in tool.ROOTS]}
    monkeypatch.setattr(subprocess, "check_output", lambda cmd: json.dumps([info]))
    run = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: run(cmd[1:], **kw))
    dest = tmp_path / "copies"
    with pytest.raises(ValueError, match="stopped"):
        tool.backup(root, dest)
    assert not dest.exists()
    info["State"]["Status"] = "exited"
    tool.backup(root, dest)
    folder, = dest.iterdir()
    run(["sha256sum", "-c", "SHA256SUMS"], cwd=folder, check=True)
    assert json.loads((folder / "manifest.json").read_text())["databases"] == 1
    db.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="Invalid database"):
        tool.backup(root, dest)
    assert len(list(dest.glob("*/SHA256SUMS"))) == 1
    info["Mounts"].pop()
    with pytest.raises(ValueError, match="mount"):
        tool.inspect_app(root, False)
