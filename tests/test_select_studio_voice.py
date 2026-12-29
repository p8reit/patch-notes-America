import pytest

from scripts import select_studio_voice as voice


def test_roundtrip_and_unchanged_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "idle", lambda: None)
    studio, service, backup = (tmp_path / n for n in ("studio", "service", "backup"))
    studio.write_bytes(b"new")
    service.write_bytes(b"old")
    args = studio, service, backup, voice.digest(service), voice.digest(studio)
    voice.select(*args, "check")
    assert not backup.exists()
    voice.select(*args, "install-b")
    inode = service.stat().st_ino
    voice.select(*args, "install-b")
    assert inode == service.stat().st_ino and service.read_bytes() == b"new"
    voice.select(*args, "restore-a")
    assert service.read_bytes() == (backup / "A.wav").read_bytes() == b"old"
    assert studio.read_bytes() == (backup / "B.wav").read_bytes() == b"new"


def test_changed_file_and_queue_block_install(tmp_path, monkeypatch):
    studio, service, backup = (tmp_path / n for n in ("studio", "service", "backup"))
    studio.write_bytes(b"new")
    service.write_bytes(b"old")
    args = studio, service, backup, voice.digest(service), voice.digest(studio)
    def busy():
        raise ValueError("busy")
    monkeypatch.setattr(voice, "idle", busy)
    with pytest.raises(ValueError, match="busy"):
        voice.select(*args, "install-b")
    assert service.read_bytes() == b"old" and not backup.exists()
    service.write_bytes(b"other")
    with pytest.raises(ValueError, match="changed"):
        voice.select(*args, "install-b")
    assert service.read_bytes() == b"other"
