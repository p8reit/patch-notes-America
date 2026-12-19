"""Offline 25-minute production exercise. All audio is synthetic test signals."""
import argparse
from array import array
import asyncio
import io
import json
import math
from pathlib import Path
import random
import resource
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
import wave

import httpx

from app import gpu, main
from app.audio_utils import calculate_transition_pause
from app.editorial_audio_qa import digest, probe_audio
from app.editorial_local_writer import load_policy
from app.editorial_script_quality import duration_bounds

RATE = 24000
SECONDS = 25 * 60
INTRO = "This is the opening of a simulated production run."


def _script(words):
    rng = random.Random(25)
    vocabulary = "river street garden signal market station bridge morning train public budget notice year city council report library school town meeting".split()
    body = rng.choices(vocabulary, k=words - len(INTRO.split()))
    # Avoid one-word tails that are too short for an independent marker.
    paragraphs = [body[i:i+35] for i in range(0, len(body), 35)]
    if len(paragraphs) > 1 and len(paragraphs[-1]) < 6:
        paragraphs[-1][:0] = paragraphs[-2][-6:]
        del paragraphs[-2][-6:]
    return "\n\n".join(" ".join(part) + "." for part in paragraphs)


def _schedule(chunks, seconds):
    pauses = [calculate_transition_pause(a, b) for a, b in zip(chunks, chunks[1:])] + [0]
    available = round(seconds * RATE) - sum(round(ms * RATE / 1000) for ms in pauses)
    weights = [len(c["text"].split()) for c in chunks]
    total_words = sum(weights)
    previous = cumulative = 0
    schedule = []
    for weight, pause in zip(weights, pauses):
        cumulative += weight
        end = round(available * cumulative / total_words)
        schedule.append((end - previous, pause))
        previous = end
    if min(n for n, _ in schedule) < RATE // 2:
        raise ValueError("Insufficient time for signal markers with these chunk and pause settings")
    return schedule


def _signal(index, frames):
    # Each segment sweeps through 80 Hz, with a distinct starting frequency.
    base = 220 + 16 * index
    if base + 80 >= 3800:
        raise ValueError("Too many chunks for the marker frequency range")
    scale = math.tau / RATE
    samples = array("h", (int(6000 * math.sin(scale * i * (base + 40 * i / frames)))
                          for i in range(frames)))
    if sys.byteorder != "little":
        samples.byteswap()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        writer.writeframes(samples.tobytes())
    return buffer.getvalue()


def _check_order(master, schedule, directory):
    decoded = directory / "decoded.pcm"
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", master, "-ar", "8000",
                    "-ac", "1", "-f", "s16le", decoded], check=True, timeout=180)
    cursor = 0
    with decoded.open("rb") as stream:
        for index, (frames, pause) in enumerate(schedule):
            # Count positive crossings around the midpoint, independently of job.json.
            stream.seek(2 * (round((cursor + frames / 2) / 3) - 1600))
            samples = array("h")
            samples.fromfile(stream, 3200)
            if sys.byteorder != "little":
                samples.byteswap()
            hz = sum(a <= 0 < b for a, b in zip(samples, samples[1:])) / .4
            if abs(hz - (260 + 16 * index)) > 5:
                raise ValueError(f"Unexpected audio marker in chunk {index + 1}: {hz} Hz")
            cursor += frames + round(pause * RATE / 1000)


async def _run(directory, words, restart=False):
    started = time.monotonic()
    script = _script(words)
    host = {"id": "a" * 32, "name": load_policy()["default_host"], "voice": "default", "tempo": 1}
    hosts = json.dumps([host])
    chunks = main.build_episode_speech_chunks(script, main.parse_hosts(hosts), INTRO)
    expected = [chunk["text"] for chunk in chunks]
    if " ".join(expected).split() != (INTRO + " " + script).split() or len(set(expected)) != len(expected):
        raise ValueError("Fixture text lost, repeated or reordered during chunking")
    schedule = _schedule(chunks, SECONDS)
    spoken = []

    checkpoints = sorted({len(chunks) * n // 4 for n in (1, 2, 3)} - {0}) if restart else []
    reached = asyncio.Queue()
    recovered = []
    preserved = {}

    async def provider(request):
        if request.url.path == main.CHATTERBOX_HEALTH_PATH:
            return httpx.Response(200, json={"ok": True, "synthesis_ready": True})
        index = len(spoken)
        if request.url.path != main.CHATTERBOX_TTS_PATH or json.loads(request.content)["input"] != expected[index]:
            raise ValueError(f"Unexpected provider call at chunk {index + 1}")
        if index in checkpoints and index not in recovered:
            reached.put_nowait(index)
            await asyncio.Future()  # Simulated in-flight request cancelled by shutdown.
        spoken.append(expected[index])
        if index % 20 == 0:
            print(f"Simulating chunk {index + 1}/{len(expected)}", file=sys.stderr, flush=True)
        return httpx.Response(200, content=_signal(index, schedule[index][0]),
                              headers={"content-type": "audio/wav"})

    client = httpx.AsyncClient
    output = directory / "output"
    with (patch.object(main, "OUTPUT_DIR", output), patch.object(gpu, "enabled", False),
          patch.object(main, "AUTO_SOCIAL_CLIPS", False),
          patch.object(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(provider), **kw))):
        await main.start_generation_workers()
        try:
            queued = await main.create_generation_job(
                title="Simulated Hotfix", script=script, hosts_json=hosts, performance_json="",
                image_prompt="", intro_lines=INTRO, intro_overlap=False, intro_music_volume=.25,
                intro_track=None, saved_episode_id="", omit_saved_intro=True)
            for checkpoint in checkpoints:
                # Wake on early job failure too, instead of waiting for an unreachable checkpoint.
                marker = asyncio.create_task(reached.get())
                finished = asyncio.create_task(main.generation_queue.join())
                try:
                    done, _ = await asyncio.wait([marker, finished], timeout=1800,
                                                 return_when=asyncio.FIRST_COMPLETED)
                    if marker not in done or marker.result() != checkpoint:
                        raise RuntimeError(f"Did not reach recovery checkpoint {checkpoint}")
                finally:
                    for task in (marker, finished):
                        task.cancel()
                    await asyncio.gather(marker, finished, return_exceptions=True)
                await main.stop_generation_workers()
                partial = await main.generation_job_status(queued["job_id"])
                if partial["progress"] != {"complete": checkpoint, "total": len(chunks)}:
                    raise ValueError("Incomplete persistent checkpoint")
                for item in partial["chunks"][:checkpoint]:
                    for field in ("output", "normalized_output"):
                        path = output / queued["job_id"] / item[field]
                        if path not in preserved:
                            preserved[path] = digest(path)
                recovered.append(checkpoint)
                print(f"Restarting after {checkpoint} completed chunks", file=sys.stderr, flush=True)
                await main.start_generation_workers()
            await asyncio.wait_for(main.generation_queue.join(), 1800)
            job = await main.generation_job_status(queued["job_id"])
        finally:
            await main.stop_generation_workers()
    if job["status"] != "complete" or spoken != expected:
        raise ValueError(f"Render incomplete: {job.get('error')}")
    root = output / queued["job_id"]
    if list(output.glob("*/job.json")) != [root / "job.json"]:
        raise ValueError("Missing or duplicate episode job")
    if any(digest(path) != expected_hash for path, expected_hash in preserved.items()):
        raise ValueError("Recovery modified a completed WAV")
    master, = root.glob("*.mp3")
    original = digest(master)
    metadata = json.loads((root / "metadata.json").read_text())
    if metadata["utterances"] != job["chunks"] or len(job["timeline"]) != len(schedule):
        raise ValueError("Metadata does not match the completed render")
    cursor = 0
    for chunk, timing, (frames, pause) in zip(job["chunks"], job["timeline"], schedule):
        if (chunk["status"] != "complete" or abs(timing["start"] * RATE - cursor) > 1
                or abs(timing["end"] * RATE - cursor - frames) > 1 or timing["pause_after_ms"] != pause):
            raise ValueError(f"Unexpected timing or incomplete chunk {chunk['number']}")
        cursor += frames + round(pause * RATE / 1000)
    metrics = probe_audio(master)
    if (abs(metrics["duration"] - SECONDS) > .15 or abs(metadata["duration"] - SECONDS) > .01
            or metrics["silences"] or job["audio_qa"]):
        raise ValueError(f"Duration or silence check failed: {metrics}")
    _check_order(master, schedule, directory)
    if digest(master) != original:
        raise ValueError("Master changed during inspection")
    return {"simulated": True, "target_seconds": SECONDS, "sample_rate_hz": RATE, "words": words, "chunks": len(spoken), "markers_verified": len(schedule),
            "restart_after_chunks": recovered, "preserved_wavs": len(preserved),
            "pause_seconds": sum(p for _, p in schedule) / 1000, "master": metrics,
            "mp3_bytes": master.stat().st_size, "elapsed_seconds": round(time.monotonic() - started, 2),
            "python_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}


def main_cli() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--words", type=int, help="Override the host target for reproducible load testing")
    parser.add_argument("--restart", action="store_true", help="Restart audio workers at each quarter")
    args = parser.parse_args()
    policy = load_policy()
    _, low, high = duration_bounds({"host": policy["default_host"], "format": "hotfix",
                                   "target_minutes": 25, "cold_open": "", "transcript": ""}, policy)
    words = (low + high) // 2 if args.words is None else args.words
    if not 2500 <= words <= 5500:
        parser.error("Use 2500–5500 words")
    with tempfile.TemporaryDirectory(prefix="studio-long-") as folder:
        print(json.dumps(asyncio.run(_run(Path(folder), words, args.restart)), indent=2))


if __name__ == "__main__":
    main_cli()
