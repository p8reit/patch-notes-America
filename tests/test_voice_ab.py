import io
import json
import subprocess
import wave
from types import SimpleNamespace

import pytest

from scripts.voice_ab import compare, PASSAGES


class FakeEngine:
    def __init__(self, rate=24000):
        self.calls = []
        stream = io.BytesIO()
        with wave.open(stream, "wb") as wav:
            wav.setparams((1, 2, rate, 0, "NONE", ""))
            wav.writeframes(bytes(rate * 2))
        self.body = stream.getvalue()

    def SpeechRequest(self, input, voice, seed):
        self.calls.append((voice, input, seed))
        return SimpleNamespace(model_dump=lambda **kw: {"seed": seed})

    def speech(self, request):
        return self


def test_matched_reference_comparison(tmp_path):
    engine = FakeEngine()
    refs = {"A": "first", "B": "second"}
    compare(engine, tmp_path, refs)
    assert engine.calls == [(v, p, 2026+i) for v in refs for i, p in enumerate(PASSAGES)]
    assert max(map(len, PASSAGES)) <= 300
    report = json.loads((tmp_path / "report.json").read_text())
    for v in refs:
        assert report["samples"][v]["seconds"] == 7.25
        assert report["samples"][v]["reference_sha256"] == refs[v]
        with wave.open(str(tmp_path / f"{v}.wav")) as wav:
            assert wav.getnframes() == 174000
    with pytest.raises(FileExistsError):
        compare(engine, tmp_path, refs)


def test_wrong_format_and_no_implicit_render(tmp_path):
    with pytest.raises(ValueError, match="PCM16"):
        compare(FakeEngine(16000), tmp_path, {"A": "first"})
    assert not list(tmp_path.iterdir())
    assert subprocess.run(["bash", "scripts/compare-voices.sh"]).returncode == 2
