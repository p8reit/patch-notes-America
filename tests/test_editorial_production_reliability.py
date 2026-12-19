"""Offline acceptance across actual editorial, renderer, QA and release stores."""
import asyncio
import json
import shutil
import subprocess

import httpx
import pytest

from app import gpu, main, production_queue
from app.audio_utils import analyze_audio_quality
from app.editorial_audio_qa import digest, inspect_render, probe_audio
from app.editorial_qa_worker import QAWorker
from app.editorial_reconcile import find_matches
from app.editorial_release import ReleaseManager
from app.editorial_render import RenderWorker
from app.editorial_workflow import Stage
from app.editorial_workspace import Workspace


def _generate(path, source):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, str(path)],
                   check=True, timeout=20)
    return path


@pytest.mark.parametrize(("source", "failure"), [
    ("anullsrc=r=24000:cl=mono:d=3", "all-zero audio"),
    ("aevalsrc=2*sin(2*PI*200*t):s=24000:d=3", "excessive clipping"),
    ("sine=frequency=440:sample_rate=24000:duration=6", "highly repetitive blocks"),
])
def test_reject_corrupt_speech_without_modifying_original(tmp_path, source, failure):
    path = _generate(tmp_path / "raw.wav", source)
    original = digest(path)
    metrics = analyze_audio_quality(path)
    assert not metrics["quality_ok"]
    assert failure in metrics["quality_failures"]
    assert digest(path) == original


def test_master_gap_and_duration(tmp_path):
    path = _generate(tmp_path / "gap.mp3",
                     "aevalsrc=0.2*sin(2*PI*220*t)*(lt(t\\,1)+gte(t\\,3)):s=24000:d=4")
    original = digest(path)
    metrics = probe_audio(path)
    assert metrics["duration"] == pytest.approx(4, abs=.15)
    assert metrics["silences"] == pytest.approx([2], abs=.05)
    assert digest(path) == original


def _canonical(script):
    text = main.remove_accidental_transcript_repetition(script["transcript"])
    intro = main.remove_intro_episode_overlap(script["cold_open"], text)
    return main.clean_script(text), main.clean_script(intro)


def _approved(root):
    def review(prompt):
        return '{"findings":[]}'

    review.model = "offline"
    ws = Workspace(root, review)
    key = ws.store.create("Acceptance")[0]["id"]
    _, state, _ = ws.store.revise(key, Stage.RESEARCH, {"facts": "One report exists."}, 0)
    ws.store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "tester", 1)
    draft = {"cold_open": "Welcome.", "transcript": "One report exists.",
             "description": "Report summary", "image_prompt": "Studio"}
    _, state, _ = ws.store.revise(key, Stage.SCRIPT, draft, 2)
    ws.verification.configure(True)
    assert ws.verification.tick()
    revision = state.current(Stage.SCRIPT)
    assert ws.verification.ready(key, revision), ws.verification.records()
    ws.store.approve(key, Stage.SCRIPT, revision, "tester", 3)
    return ws, key, revision


def _check_damaged_copies(tmp_path, workspace, key, job, master):
    link, = workspace.render.records(key)
    expected = json.loads((master.parent / "metadata.json").read_text())["duration"]
    for issue, seconds in (("silent", expected), ("duration", 1)):
        copied = tmp_path / issue
        shutil.copytree(master.parent, copied / job, ignore=shutil.ignore_patterns("*.mp3"))
        damaged = _generate(copied / job / master.name, f"anullsrc=r=24000:cl=mono:d={seconds}")
        before = digest(damaged)
        with pytest.raises(ValueError, match=issue):
            inspect_render(copied, link, *workspace.store.get(key), _canonical)
        assert digest(damaged) == before


class _PowerLoss(BaseException):
    """Interrupt after durable admission without running the normal error handler."""


def test_restart_reconcile_and_release(tmp_path, monkeypatch):
    output = tmp_path / "output"
    lab = tmp_path / "lab"
    monkeypatch.setattr(main, "OUTPUT_DIR", output)
    monkeypatch.setattr(gpu, "enabled", False)
    monkeypatch.setattr(main, "AUTO_SOCIAL_CLIPS", False)
    hosts = main.parse_hosts(json.dumps([{"id": "a" * 32, "name": "Wade Mercer",
                                          "voice": "default", "tempo": 1}]))
    wav = _generate(tmp_path / "tone.wav", "aevalsrc=0.15*sin(2*PI*(180*t+35*t*t)):d=3")
    spoken = []

    interrupted = asyncio.Event()

    async def provider(request):
        if request.url.path == main.CHATTERBOX_HEALTH_PATH:
            return httpx.Response(200, json={"ok": True, "synthesis_ready": True})
        assert request.url.path == main.CHATTERBOX_TTS_PATH
        text = json.loads(request.content)["input"]
        if text == "One report exists." and not interrupted.is_set():
            interrupted.set()
            await asyncio.Future()  # Shutdown cancels this in-flight speech request.
        spoken.append(text)
        return httpx.Response(200, content=wav.read_bytes(), headers={"content-type": "audio/wav"})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(provider), **kw))
    ws, key, revision = _approved(lab)
    accepted = []

    async def submit(**fields):
        result = await main.create_generation_job(**fields)
        accepted.append(result["job_id"])
        raise _PowerLoss()

    async def exercise():
        def worker(workspace):
            return RenderWorker(lab / "render.sqlite3", workspace, submit, main.generation_job_status,
                                lambda: hosts, lambda _: True, asyncio.get_running_loop(),
                                lambda req, created: find_matches(output, req, created, _canonical))

        first = worker(ws)
        first.configure(True)
        # Simulate power loss before any consumer dequeues the accepted job.
        monkeypatch.setattr(main, "generation_queue", production_queue.JobQueue("audio"))
        try:
            with pytest.raises(_PowerLoss):
                await asyncio.to_thread(first.tick)
            assert first.records(key)[0]["status"] == "submitting"
        finally:
            await main.stop_generation_workers()

        resumed = Workspace(lab)
        resumed.render = worker(resumed)
        # Run startup recovery, then drive individual ticks deterministically.
        resumed.render.stop.set()
        resumed.render.start().join(5)
        assert resumed.render.records(key)[0]["status"] == "uncertain"
        assert not await asyncio.to_thread(resumed.render.tick)
        # Only the operator can adopt a unique match. An inconclusive search
        # must leave the original intent available without another submission.
        for candidates in ([], [accepted[0], "other-job"]):
            with monkeypatch.context() as patch:
                patch.setattr(resumed.render, "reconcile", lambda *_: candidates)
                with pytest.raises(ValueError, match="matching jobs"):
                    resumed.render.reconcile_uncertain(key, revision.number)
            assert resumed.render.records(key)[0]["status"] == "uncertain"
            assert not await asyncio.to_thread(resumed.render.tick)
        job = resumed.render.reconcile_uncertain(key, revision.number)
        assert accepted == [job]
        with pytest.raises(ValueError, match="Uncertain submission"):
            resumed.render.reconcile_uncertain(key, revision.number)
        await main.start_generation_workers()
        try:
            await asyncio.wait_for(interrupted.wait(), 15)
        finally:
            await main.stop_generation_workers()
        partial = await main.generation_job_status(job)
        assert partial["progress"] == {"complete": 1, "total": 2}
        intro = output / job / partial["chunks"][0]["output"]
        saved_intro = digest(intro)
        assert not await asyncio.to_thread(resumed.render.tick)
        await main.start_generation_workers()
        try:
            await asyncio.wait_for(main.generation_queue.join(), 30)
            assert digest(intro) == saved_intro
            await asyncio.to_thread(resumed.render.refresh)
            assert resumed.render.records(key)[0]["status"] == "complete", await main.generation_job_status(job)
            assert not await asyncio.to_thread(resumed.render.tick)
        finally:
            await main.stop_generation_workers()
        return resumed, job

    resumed, job = asyncio.run(exercise())
    assert accepted == [job]
    assert list(output.glob("*/job.json")) == [output / job / "job.json"]
    assert spoken == ["Welcome.", "One report exists."]
    master, = (output / job).glob("*.mp3")
    originals = {p: digest(p) for p in (output / job).rglob("*") if p.is_file()}
    _check_damaged_copies(tmp_path, resumed, key, job, master)
    resumed.qa = QAWorker(lab / "qa.sqlite3", resumed, output, _canonical)
    resumed.release = ReleaseManager(resumed, output)
    with pytest.raises(ValueError, match="audio QA"):
        resumed.release.prepare(key, 4)
    assert resumed.qa.tick()
    report, = resumed.qa.records(key)
    assert report["status"] == "reviewed", report["detail"]
    ep, state, data = resumed.release.prepare(key, 4)
    assert data["release"]["qa"]["artifacts"][master.name] == originals[master]
    assert not resumed.release.readiness(key)[0]
    ep, _, _ = resumed.release.approve(key, ep["version"], state.current(Stage.RELEASE), "tester", True)
    assert resumed.release.readiness(key)[0]
    assert all(digest(p) == value for p, value in originals.items())
    changed = {**data["script"], "transcript": "A different report."}
    edited, state, _ = resumed.store.revise(key, Stage.SCRIPT, changed, ep["version"])
    assert not state.approved(Stage.SCRIPT)
    assert not resumed.verification.ready(key, state.current(Stage.SCRIPT))
    assert not resumed.release.readiness(key)[0]
    assert state.current(Stage.RELEASE) is None
    assert not resumed.render.tick()
    with pytest.raises(ValueError, match="stale revision"):
        resumed.store.approve(key, Stage.SCRIPT, revision, "tester", edited["version"])
    # Reverting to identical words still needs fresh verification and approval.
    _, state, _ = resumed.store.revise(key, Stage.SCRIPT, data["script"], edited["version"])
    reverted = state.current(Stage.SCRIPT)
    assert reverted.digest == revision.digest and reverted.number != revision.number
    assert not state.approved(Stage.SCRIPT)
    assert not resumed.verification.ready(key, reverted)
    assert not resumed.release.readiness(key)[0]
    assert not resumed.render.tick()
    assert accepted == [job]
