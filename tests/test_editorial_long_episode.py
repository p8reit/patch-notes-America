"""Small deterministic checks for the opt-in full-length simulation."""
import asyncio
from io import BytesIO
import subprocess
import wave

import pytest

from app import main
from scripts import simulate_long_episode as simulation


@pytest.mark.parametrize("words", [3500, 4750, 5468, 5500])
def test_exact_frame_budget_after_real_chunking(words):
    hosts = main.parse_hosts('[{"name":"Wade Mercer","voice":"default","tempo":1}]')
    chunks = main.build_episode_speech_chunks(simulation._script(words), hosts, simulation.INTRO)
    assert sum(len(c["text"].split()) for c in chunks) == words
    assert sum(c["section"] == "host_intro" for c in chunks) == 1
    schedule = simulation._schedule(chunks, 1500)
    assert len(schedule) == len(chunks)
    assert sum(n + round(ms * simulation.RATE / 1000) for n, ms in schedule) == 1500 * simulation.RATE


@pytest.mark.parametrize("order", [(1, 0), (0, 0)])
def test_decoded_markers_reject_equal_length_swaps_and_duplicates(tmp_path, order):
    source = tmp_path / "source.wav"
    master = tmp_path / "master.mp3"
    with wave.open(str(source), "wb") as output:
        output.setparams((1, 2, simulation.RATE, 0, "NONE", "not compressed"))
        for index in order:
            with wave.open(BytesIO(simulation._signal(index, simulation.RATE))) as part:
                output.writeframes(part.readframes(part.getnframes()))
    subprocess.run(["ffmpeg", "-v", "error", "-i", source, master], check=True, timeout=15)
    with pytest.raises(ValueError, match="Unexpected audio marker"):
        simulation._check_order(master, [(simulation.RATE, 0)] * 2, tmp_path)


def test_short_worker_smoke(tmp_path, monkeypatch):
    monkeypatch.setattr(simulation, "SECONDS", 8)
    result = asyncio.run(simulation._run(tmp_path, 75))
    assert result["master"]["duration"] == pytest.approx(8, abs=.15)
    assert result["markers_verified"] == result["chunks"] == 3
    assert result["simulated"] is True


def test_quarterly_recovery_preserves_completed_recordings(tmp_path, monkeypatch):
    monkeypatch.setattr(simulation, "SECONDS", 12)
    result = asyncio.run(simulation._run(tmp_path, 114, restart=True))
    assert result["restart_after_chunks"] == [1, 2, 3]
    assert result["preserved_wavs"] == 6
    assert result["markers_verified"] == 4
