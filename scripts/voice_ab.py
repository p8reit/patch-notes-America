"""Offline reference comparison. Run through compare-voices.sh."""
import hashlib
import io
import json
import time
import wave
from pathlib import Path

PASSAGES = (
    "Imagine you walk into a lab on Monday morning. There's a note on your desk from a machine that worked through the weekend. It says, I found something interesting.",
    "Now, what do you do first? You could ask for the answer. But I'd want to know which question it asked, and why it thought that question was worth asking.",
    "Welcome to Patch Notes America. I'm Wade Mercer. Today we're looking at a small distinction with big consequences. Finding a pattern and understanding it are two very different skills.",
    "Picture a telescope pointed at the night sky. A computer suggests a better way to arrange the mirrors. On paper, the new design looks terrific. There's just one catch.",
    "Nobody on the team can explain why it works. Would you build it anyway? What would you measure before you trusted what you saw through that telescope?",
    "That's where I'd start. Write down what you expect, invite somebody else to check it, and leave room for the result that makes everyone in the room stop and think.",
)


def compare(engine, output, voices):
    words = len(" ".join(PASSAGES).split())
    report = {"words": words, "passages": PASSAGES, "gap_ms": 250, "samples": {}}
    for voice in voices:
        started = time.monotonic()
        parts = []
        settings = []
        for index, text in enumerate(PASSAGES):
            request = engine.SpeechRequest(input=text, voice=voice, seed=2026 + index)
            settings.append(request.model_dump(exclude={"input", "voice"}))
            with wave.open(io.BytesIO(engine.speech(request).body)) as wav:
                if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 24000):
                    raise ValueError("Expected mono 24 kHz PCM16")
                pcm = wav.readframes(wav.getnframes())
                if not pcm or len(pcm) != 2 * wav.getnframes():
                    raise ValueError("Empty or incomplete audio")
                parts.append(pcm)
        audio = bytes(12000).join(parts)
        seconds = len(audio) / 48000
        with (output / f"{voice}.wav").open("xb") as dest, wave.open(dest, "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", ""))
            wav.writeframes(audio)
        report["samples"][voice] = dict(seconds=round(seconds, 3),
            wpm=round(60 * words / seconds, 1), elapsed=round(time.monotonic() - started, 2),
            settings=settings, reference_sha256=voices[voice])
    with (output / "report.json").open("x") as f:
        json.dump(report, f, indent=2)


if __name__ == "__main__":
    import server
    refs = {name: hashlib.sha256(Path(server.voice_prompt(name)).read_bytes()).hexdigest()
            for name in ("A", "B")}
    if refs["A"] == refs["B"]:
        raise SystemExit("Identical reference files")
    server.run_startup_smoke_test()
    if not server._readiness["synthesis_ready"]:
        raise SystemExit(server._readiness["failure"])
    compare(server, Path("/results"), refs)
