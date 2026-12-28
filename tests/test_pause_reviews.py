from io import BytesIO
from threading import Event

import pytest
from fastapi import FastAPI
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient

from app.pause_reviews import PauseReviews, FRAME, RATE, compact_pcm, interior_pauses, ffmpeg, identity

quiet = FRAME.pack(0, 0)
speech = FRAME.pack(0, 5000) * 100 + FRAME.pack(-6000, 0) * 100


def test_strict_boundary_both_channels_edges_and_multiple_joins():
    edge = quiet * (3 * RATE)
    fixed = edge + speech + quiet * (2 * RATE) + speech
    middle = speech * 300
    stream = BytesIO(fixed + quiet * (2 * RATE + 1) + middle + edge + speech + edge)
    pauses = list(interior_pauses(stream))
    assert len(pauses) == 2
    keep = quiet * (7 * RATE // 10)
    compact_pcm(stream, pauses)
    assert stream.getvalue() == fixed + keep + middle + keep + speech + edge


@pytest.mark.parametrize("seconds", [1, 3])
def test_completed_only_cache_and_download(tmp_path, seconds):
    reviews = PauseReviews(tmp_path / "output", tmp_path / "data")
    folder = reviews.output / "episode"
    folder.mkdir(parents=True)
    source = folder / "test.mp3"
    pcm = tmp_path / "input.pcm"
    pcm.write_bytes(speech * 100 + quiet * (RATE * seconds) + speech * 100)
    ffmpeg("-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", pcm, source)
    original = source.read_bytes()
    job = folder / "job.json"
    job.write_text('{"status":"running"}')
    reviews.scan(Event())
    assert not reviews.root.exists()
    job.write_text('{"status":"complete"}')
    reviews.scan(Event())
    key = identity(source)
    assert reviews.result(key)["count"] == int(seconds > 2)
    stamp = (reviews.root / (key + ".json")).stat().st_mtime_ns
    PauseReviews(reviews.output, tmp_path / "data").scan(Event())
    assert (reviews.root / (key + ".json")).stat().st_mtime_ns == stamp
    app = FastAPI()
    app.include_router(reviews.router(Jinja2Templates(directory="app/templates")))
    client = TestClient(app)
    assert "Download original" in client.get("/pause-reviews").text
    response = client.get("/pause-reviews/episode/audio?download=true")
    if seconds > 2:
        assert "pause-edit.mp3" in response.headers["content-disposition"]
        assert reviews.result(key)["removed"] == pytest.approx(2.3, abs=.05)
        (reviews.root / (key + ".mp3")).unlink()
        assert not reviews.result(key)
        reviews.scan(Event())
        assert reviews.result(key)
    else:
        assert response.status_code == 404
    assert source.read_bytes() == original


def test_failed_decode_isolated(tmp_path):
    worker = PauseReviews(tmp_path, tmp_path / "data")
    folder = tmp_path / "bad"
    folder.mkdir()
    (folder / "metadata.json").write_text('{"duration":3}')
    source = folder / "original.mp3"
    source.write_bytes(b"invalid")
    worker.scan(Event())
    assert not worker.result(identity(source))
    assert source.read_bytes() == b"invalid"


def test_default_download_follows_current_edit_and_preserves_original(tmp_path, monkeypatch):
    from app import main

    monkeypatch.setattr(main, "OUTPUT_DIR", tmp_path)
    reviews = PauseReviews(tmp_path, tmp_path / "data")
    monkeypatch.setattr(main, "pause_reviews", reviews)
    folder = tmp_path / "episode"
    folder.mkdir()
    source = folder / "story.mp3"
    source.write_bytes(b"master")
    manifest = folder / "job.json"
    manifest.write_text('{"status":"complete"}')
    client = TestClient(main.app)
    url = "/api/episodes/episode/download"
    assert client.get(url).content == b"master"
    reviews.root.mkdir(parents=True)
    key = identity(source)
    edit = reviews.root / (key + ".mp3")
    edit.write_bytes(b"cleaned")
    marker = reviews.root / (key + ".json")
    marker.write_text('{"count":0}')
    assert client.get(url).content == b"master"
    marker.write_text('{"count":1,"removed":3}')
    response = client.get(url)
    assert response.content == b"cleaned"
    assert "story-cleaned.mp3" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"
    assert client.get(url + "?original=true").content == b"master"
    assert client.get(url, headers={"Range":"bytes=0-2"}).content == b"cle"
    manifest.write_text('{"status":"cancelled"}')
    assert client.get(url).content == b"master"
    manifest.write_text('{"status":"complete"}')
    edit.unlink()
    assert client.get(url).content == b"master"
    edit.write_bytes(b"cleaned")
    source.write_bytes(b"new master")
    assert client.get(url).content == b"new master"
    assert client.get("/api/episodes/missing/download").status_code == 404
    assert client.get("/").text.count('?original=true">Download Original') == 2
