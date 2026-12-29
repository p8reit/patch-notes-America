import hashlib
import json
import sqlite3
import tarfile

import pytest

from scripts.rehearse_studio import rehearse


@pytest.mark.parametrize("enabled,status", [(1, "complete"), (0, "running")])
def test_rehearsal_blocks_automatic_work(tmp_path, enabled, status):
    root = tmp_path / "source"
    directory = root / "data/editorial"
    directory.mkdir(parents=True)
    for name in ("editorial", "writing", "candidates"):
        (directory / f"{name}.sqlite3").touch()
    conn = sqlite3.connect(directory / "render.sqlite3")
    conn.execute("CREATE TABLE render_policy(id INTEGER, enabled INTEGER)")
    conn.execute("CREATE TABLE render_link(status TEXT)")
    conn.execute("INSERT INTO render_policy VALUES(1,?)", (enabled,))
    conn.commit()
    conn.close()
    job = root / "output/test/job.json"
    job.parent.mkdir(parents=True)
    job.write_text(json.dumps({"status":status}))
    archive = tmp_path / "studio.tar"
    with tarfile.open(archive, "w") as tar:
        for key in ("data", "output"):
            tar.add(root / key, arcname=key)
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    (tmp_path / "manifest.json").write_text('{"files":5,"databases":4}')
    (tmp_path / "SHA256SUMS").write_text(f"{sha}  studio.tar")
    with pytest.raises(ValueError, match="Keep Studio stopped"):
        rehearse(tmp_path, tmp_path / "copy")
    archive.write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        rehearse(tmp_path, tmp_path / "second")
