"""Phase 2 uses disposable data and simulated inference in CI."""
import json
from pathlib import Path
import subprocess
import os
import pytest

from scripts import qualification_benchmark as b
from scripts import studio_benchmark as runner
from scripts import qualification_docker as docker


def measured(payload, call):
    raw = runner.simulate(payload, call)
    # Give Llama the shorter simulated inference time.
    call.update(seconds=4, prompt_eval_count=1024, eval_count=150, peak_mib=8000, vram_bytes=1024,
                eval_duration=2_000_000_000 if payload["model"] == b.MODELS[0] else 1_000_000_000,
                prompt_eval_duration=500_000_000)
    return raw


@pytest.mark.parametrize("profile,expected", [("screen", 2), ("tune", 16), ("grid", 56)])
def test_comparable_corpus_and_resumption(profile, expected):
    rows = []
    for setting in b.sequence(profile, rows):
        rows.append(b.trial(setting, measured, lambda _: None))
    assert len(rows) == expected
    assert len({tuple(row["settings"].values()) for row in rows}) == expected
    assert all(row["correct"] == 24 and row["complete"] for row in rows)
    assert all(sum(c["count"] for c in r["calls"]) == 24 for r in rows)
    for split in (0, 1, len(rows)//2, len(rows)-1, len(rows)):
        partial = rows[:split]
        for setting in b.sequence(profile, partial):
            assert setting == rows[len(partial)]["settings"]
            partial.append(rows[len(partial)])
        assert partial == rows
    if profile != "screen":
        for model in b.MODELS:
            for key, values in (("context", b.CONTEXTS), ("batch", b.BATCHES),
                                ("temperature", b.TEMPERATURES)):
                assert {r["settings"][key] for r in rows if r["settings"]["model"] == model} == set(values)


def test_failures_are_not_fast_wins():
    outcomes = []
    for answer in (b'{"done":true,"done_reason":"length"}', b'invalid'):
        def fail(payload, call):
            call["seconds"] = 0.01
            return answer
        row = b.trial(b.config(b.MODELS[0]), fail, lambda calls: None)
        assert row["failures"] == 1 and not row["complete"]
        outcomes.append(row)
    complete = b.trial(b.config(b.MODELS[0]), measured, lambda _: None)
    assert min([*outcomes, complete], key=b.rank) is complete


def test_grading_uses_exact_ids_and_grounded_evidence():
    packet = next(b.packets(4))
    rows = [dict(kind="contradiction", severity="blocking", reason="Different quantity",
                 passage_id="p2", evidence_ref="e1"),
            dict(kind="unsupported", severity="blocking", reason="Extra", passage_id="p4", evidence_ref="")]
    assert b.score(json.dumps({"findings": rows}), packet) == dict(
        missed=["p3"], false_positives=["p4"], wrong_evidence_or_kind=["p2"])
    rows[0]["evidence_ref"] = "e999"
    with pytest.raises(ValueError):
        b.score(json.dumps({"findings": rows}), packet)


def test_recommendation_requires_live_confirmed_quality():
    rows = []
    for setting in b.sequence("tune", rows):
        rows.append(b.trial(setting, measured, lambda _: None))
    report = dict(mode="gpu", finished=True, profile="tune", trials=rows)
    assert b.recommend(report)["configuration"]["model"] == "llama3.1:8b"
    for mode in ("simulation", "cpu"):
        assert b.recommend(dict(report, mode=mode)) is None
    assert b.recommend(dict(report, finished=False)) is None
    rows[-1]["correct"] = 23
    assert b.recommend(report)["configuration"]["model"] == "gemma3:12b"
    repeat = next(r for r in rows if r["settings"]["seed"] == 73)
    repeat["calls"][0]["vram_bytes"] = 0
    assert b.recommend(report) is None


def test_checkpoint_restart_and_busy_guard(tmp_path):
    report = dict(mode="cpu", profile="screen", trials=[], finished=False)
    def pause():
        if report["trials"]:
            raise runner.Pause("busy")
    with pytest.raises(runner.Pause):
        runner.run_trials(tmp_path, report, measured, pause)
    saved = json.loads((tmp_path/"report.json").read_text())
    assert len(saved["trials"]) == 1
    runner.run_trials(tmp_path, saved, measured, lambda: None)
    assert len(saved["trials"]) == 2
    assert saved["trials"][0] == report["trials"][0]


def test_cli_simulation_is_offline_and_unranked(tmp_path):
    exe = Path(__file__).resolve().parents[1]/"studio-qualify"
    result = subprocess.run([exe, "benchmark"], cwd=tmp_path, env=dict(os.environ, HOME=str(tmp_path)),
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0
    assert "SIMULATION ONLY" in result.stdout and "No GPU configuration recommended" in result.stdout
    path, = tmp_path.rglob("report.json")
    data = json.loads(path.read_text())
    assert data["finished"] and not data["recommendation"]
    assert "narration" not in path.read_text()
    assert path.stat().st_mode & 0o077 == 0


def test_queue_or_scheduled_work_prevents_model_start(monkeypatch):
    monkeypatch.setattr(docker, "studio_image", lambda: "image")
    monkeypatch.setattr(runner, "queue_idle", lambda: True)
    monkeypatch.setattr(docker, "idle_check", lambda *_: False)
    monkeypatch.setattr(docker, "isolated_server", lambda **kwargs: pytest.fail("inference admitted"))
    with pytest.raises(runner.Pause, match="busy"):
        runner.live(None, {"mode":"gpu"})


def test_model_identity_context_and_cpu_fallback(monkeypatch):
    monkeypatch.setattr(runner, "queue_idle", lambda: True)
    monkeypatch.setattr(runner, "gpu_sample", lambda: dict(used=9000, utilization=50))
    model = b.MODELS[0]
    info = dict(name=model, digest="verified", size=100, size_vram=0, context_length=8192)
    monkeypatch.setattr(docker, "benchmark_client", lambda *_: dict(answer={}, loaded=[info]))
    payload = dict(model=model, options=dict(num_ctx=16384))
    def run():
        return runner.measured_request("server", "image", True, {model:"verified"}, payload, {})
    with pytest.raises(runner.Pause, match="placement"):
        run()
    info.update(size_vram=80)
    with pytest.raises(runner.Pause, match="context"):
        run()
    info.update(context_length=16384, digest="unexpected")
    with pytest.raises(runner.Pause, match="identity"):
        run()


def test_revision_four_context_lower_bound():
    limits = b.revision_four_limits()
    assert [r["fits_prompt"] for r in limits] == [False, True, True]
    assert [r["remaining_after_observed_tokens"] for r in limits] == [-8192, -4096, 0]
    assert all(r["ruled_out_for_unsplit_request"] for r in limits)


def test_busy_gpu_prevents_launch(monkeypatch):
    monkeypatch.setattr(docker, "studio_image", lambda: "image")
    monkeypatch.setattr(runner, "ready", lambda image: None)
    monkeypatch.setattr(runner, "gpu_sample", lambda: dict(
        name="GPU", driver="test", total_mib=12288, utilization=70))
    monkeypatch.setattr(docker, "isolated_server", lambda **kwargs: pytest.fail("started"))
    with pytest.raises(runner.Pause, match="GPU is busy"):
        runner.live(None, {"mode": "gpu"})


@pytest.mark.parametrize("command,error,expected", [
    (["nvidia-smi"], b"", "GPU telemetry"),
    (["docker", "run", "--network=none"], b"sqlite3.OperationalError", "idle check"),
    (["docker", "inspect", docker.OLLAMA], b"", "volume inspection"),
    (["docker", "run", "--entrypoint=/bin/ollama"], b"invalid mount", "Ollama startup"),
    (["docker", "run", docker.BENCH_CLIENT], b"", "did not become ready"),
])
def test_safe_process_error(command, error, expected):
    exc = subprocess.CalledProcessError(2, command + ["PRIVATE"], stderr=error + b" PRIVATE")
    message = runner.process_failure(exc)
    assert expected in message and "exit 2" in message
    assert "PRIVATE" not in message


def test_only_empty_paused_checkpoint_can_restart_on_new_commit(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "STATE", tmp_path)
    monkeypatch.setattr(runner, "git", lambda *_: "new")
    def fail(*_):
        raise subprocess.CalledProcessError(125, ["docker", "run", "--entrypoint=/bin/ollama"],
                                            stderr=b"nvidia PRIVATE")
    monkeypatch.setattr(runner, "live", fail)
    args = ["--live", "--device", "gpu"]
    assert runner.main(args) == 2
    original, = tmp_path.glob("*/report.json")
    data = json.loads(original.read_text())
    assert "NVIDIA" in data["pause"] and "PRIVATE" not in original.read_text()
    monkeypatch.setattr(runner, "git", lambda *_: "newer")
    args.extend(["--resume", str(original.parent)])
    assert runner.main(args) == 2
    assert len(list(tmp_path.glob("*/report.json"))) == 2
    assert json.loads(original.read_text()) == data
    for update in (dict(in_progress={}), dict(trials=[{}]), dict(mode="cpu"), dict(finished=True)):
        original.write_text(json.dumps(dict(data, **update)))
        with pytest.raises(SystemExit):
            runner.main(args)


def test_docker_permission_hint(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "STATE", tmp_path)
    def denied(*_):
        raise PermissionError("Docker socket")
    monkeypatch.setattr(runner, "live", denied)
    assert runner.main(["--live", "--device", "gpu"]) == 2
    saved, = tmp_path.glob("*/report.json")
    assert "--sudo-docker" in json.loads(saved.read_text())["pause"]


def test_private_worker_directory_checked_locally(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    from scripts.check_studio_idle import TABLES, worker_reader

    monkeypatch.setattr(docker, "docker", lambda *a, **kw: pytest.fail("unexpected fallback"))
    for name, table in TABLES.items():
        with closing(sqlite3.connect(tmp_path / f"{name}.sqlite3")) as db:
            db.execute(f"CREATE TABLE {table}(status, episode, revision, stage, due)")
    render = tmp_path / "render.sqlite3"
    with closing(sqlite3.connect(render)) as db:
        db.executescript("CREATE TABLE render_policy(id, enabled); INSERT INTO render_policy VALUES(1,0)")
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    assert docker.idle_check("image", tmp_path)
    with worker_reader(tmp_path, "verification") as db, pytest.raises(sqlite3.OperationalError):
        db.execute("DELETE FROM verification_job")
    assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}
    for name, table in TABLES.items():
        with closing(sqlite3.connect(tmp_path / f"{name}.sqlite3")) as db:
            db.executescript(f"INSERT INTO {table}(status) VALUES('running')")
            assert not docker.idle_check("image", tmp_path)
            db.executescript(f"DELETE FROM {table}")
    with closing(sqlite3.connect(render)) as db:
        for sql in ("UPDATE render_policy SET enabled=1", "DELETE FROM render_policy"):
            db.executescript(sql)
            assert not docker.idle_check("image", tmp_path)
        db.executescript("DROP TABLE render_policy")
        with pytest.raises(sqlite3.OperationalError):
            docker.idle_check("image", tmp_path)


@pytest.mark.parametrize("result,idle", [("idle", True), ("busy", False), ("", False)])
def test_inaccessible_host_uses_locked_down_probe(tmp_path, monkeypatch, result, idle):
    def probe(*args, data):
        assert "--network=none" in args and "--cap-drop=ALL" in args
        assert f"type=bind,src={tmp_path},dst=/snapshot,readonly" in args
        assert b"benchmark_idle(Path('/snapshot'))" in data
        return result
    monkeypatch.setattr(docker, "docker", probe)
    assert docker.idle_check("image", tmp_path) is idle
    assert not list(tmp_path.iterdir())


def test_paired_calibration_and_resume():
    rows = []
    for setting in b.sequence("calibrate", rows):
        rows.append(b.trial(setting, measured, lambda _: None))
    assert len(rows) == 8
    assert all(r["correct"] == 24 and r["complete"] for r in rows)
    for model in b.MODELS:
        settings = [r["settings"] for r in rows if r["settings"]["model"] == model]
        assert [s["method"] for s in settings] == ["baseline", "classify", "classify", "baseline"]
        for seed in (41, 73):
            assert [dict(s, method=None) for s in settings if s["seed"] == seed] == [
                dict(b.config(model, 12288, 0.4, 8, seed), method=None)] * 2
    assert list(b.sequence("calibrate", rows[:3])) == [r["settings"] for r in rows[3:]]
    report = dict(mode="gpu", finished=True, profile="calibrate", trials=rows)
    assert b.recommend(report) is None
    assert runner.summary(report).count("correct=48/48") == 4
    assert "correct=48/48" not in runner.summary(dict(report, mode="simulation"))
    assert b.workload_digest("calibrate") != b.workload_digest()


def test_classification_errors_and_strict_coverage():
    control = next(b.packets(4))
    packet = b.classification_packet(control)
    assert packet[0].split("INPUT JSON:")[1] == control[0].split("INPUT JSON:")[1]
    assert packet[1]["required"] == list(packet[2])
    rows = {k: dict(verdict="supported", evidence_ref=ref) for k, (_, ref) in packet[-1].items()}
    rows["p1"].update(verdict="unsupported", evidence_ref="")
    rows["p2"].update(verdict="contradiction", evidence_ref=rows["p3"]["evidence_ref"])
    rows["p4"]["evidence_ref"] = ""
    assert b.score_classifications(json.dumps(rows), packet) == dict(
        missed=["p3"], false_positives=["p1"], wrong_evidence_or_kind=["p2", "p4"])
    for invalid in ({}, dict(rows, p5={}), dict(rows, p2=dict(rows["p2"], evidence_ref="e99")),
                    dict(rows, p1=dict(rows["p1"], verdict="maybe")), dict(rows, p3=None)):
        with pytest.raises(ValueError):
            b.score_classifications(json.dumps(invalid), packet)
    with pytest.raises(ValueError, match="Duplicate"):
        b.score_classifications('{"p1":{},' + json.dumps(rows)[1:], packet)


def test_rank_penalizes_flagging_every_passage():
    base = b.trial(b.config(b.MODELS[0]), measured, lambda _: None)
    alarm = dict(base, correct=12, false_positives=12)
    better = dict(base, correct=16, missed=3, false_positives=5)
    fewer_misses = dict(base, correct=16, missed=1, false_positives=7)
    assert b.rank(fewer_misses) < b.rank(better) < b.rank(alarm)
