"""Phase 1 tests against disposable databases. No live GPU, network or Studio."""
from contextlib import closing, contextmanager
import json
import os
import sqlite3
import subprocess

import pytest

from app.editorial_feedback import FeedbackQueue
from app.editorial_render import RenderWorker
from app.editorial_scheduler import WritingQueue
from app.editorial_store import EditorialStore
from app.editorial_verification_worker import VerificationWorker
from app.editorial_workflow import Stage
from scripts import studio_qualify as cli, qualification_docker as sandbox
from scripts.qualification_snapshot import snapshot, classify, reader


def sample(root):
    store = EditorialStore(root / "editorial.sqlite3")
    store.initialize()
    episode = store.create("Private headline")[0]["id"]
    research = {"claims": [{"statement": "Private lab result.", "status": "supported", "id": "C1"}]}
    _, state, _ = store.revise(episode, Stage.RESEARCH, research, 0)
    store.approve(episode, Stage.RESEARCH, state.current(Stage.RESEARCH), "human", 1)
    for i in range(3):
        script = dict(target_minutes=25, host="Wade Mercer", cold_open="Opening.",
                      transcript=" ".join(f"Private narration line {n}." for n in range(220)),
                      description=f"Summary {i}.")
        store.revise(episode, Stage.SCRIPT, script, i+2)
    RenderWorker(root/"render.sqlite3", None, None, None, None, None, None)
    WritingQueue(root/"writing.sqlite3", store, None)
    FeedbackQueue(root/"feedback.sqlite3", store, None)
    worker = VerificationWorker(root/"verification.sqlite3", store, None)
    with closing(worker.connect()) as db, db:
        db.execute("INSERT INTO verification_job VALUES (?,4,'failed',NULL,?)",
                   (episode, "Quoted script sentence belongs to another passage, not p146; PRIVATE"))
    return episode


def command(home, *args):
    return subprocess.run([str(cli.ROOT/"studio-qualify"), *args], cwd=home, text=True,
                          env=dict(os.environ, HOME=str(home), PYTHONPATH="/invalid"),
                          capture_output=True, timeout=15)


def test_git_checkout_only(tmp_path):
    result = command(tmp_path, "test")
    assert result.returncode == 0 and result.stdout.count("PASS ") == 9
    assert "PRODUCTION HOLD" in command(tmp_path, "report").stdout
    assert command(tmp_path, "replay-failures", "--fixture", "outside-p146").returncode == 0
    assert command(tmp_path, "replay-failures").returncode != 0


def test_read_only_cli_and_private_case(tmp_path):
    root = tmp_path / "db"
    key = sample(root)
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    with reader(root, "verification") as db, pytest.raises(sqlite3.OperationalError):
        db.execute("DELETE FROM verification_job")
    result = command(tmp_path, "run", "--data-dir", root, "--episode", key)
    assert result.returncode == 0, result.stdout
    assert {p.name: p.read_bytes() for p in root.iterdir()} == before
    path, = tmp_path.rglob("case.json")
    report = path.with_name("report.json").read_text()
    assert "Private narration" not in report + result.stdout and "PRIVATE" not in report
    assert path.stat().st_mode & 0o077 == 0 and path.parent.stat().st_mode & 0o077 == 0
    data = json.loads(report)["diagnostics"]
    assert data["revision"] == 4 and data["selected_batch"] == 2
    assert command(tmp_path, "diagnose", "--case", path).returncode == 0
    assert command(tmp_path, "diagnose", "--case", path, "--batch", "999").returncode == 2
    assert not (root/"missing.sqlite3").exists()
    broken = json.loads(path.read_text())
    broken["script"]["transcript"] = "changed"
    path.write_text(json.dumps(broken))
    assert command(tmp_path, "diagnose", "--case", path).returncode == 2


def test_replay_single_batch_only(tmp_path, monkeypatch):
    case = snapshot(tmp_path, sample(tmp_path))
    report, calls = {}, []

    @contextmanager
    def fake(metrics):
        class Writer:
            def structured(self, prompt, schema):
                packet = json.loads(prompt.split("INPUT JSON:\n")[1])
                calls.append(list(packet["passages"]))
                return '{"findings":[{"passage_id":"p146","kind":"unsupported","severity":"blocking","reason":"Check","evidence_ref":""}]}'
        yield Writer()

    monkeypatch.setattr(sandbox, "cpu_writer", fake)
    request = cli.plan_case(case, None, report)
    assert cli.replay(case, request, report) == 1
    assert calls == [list(request["passages"])] and "p146" in calls[0] and "p1" not in calls[0]
    assert report["replay"]["complete"]
    assert report["replay"]["finding_locations"] == [dict(severity="blocking", matches=["p146"])]
    for field in ("auto_render", "approved", "writing_busy"):
        with pytest.raises(ValueError):
            cli.replay({**case, field: True}, request, report)
    case["failure"] = classify("length limit, prompt_eval_count=11615, eval_count=4769")
    assert cli.plan_case(case, None, report) is None
    assert cli.plan_case(case, 2, report) == request
    case["failure"] = dict(kind="quotation", passage="p1")
    assert cli.plan_case(case, None, report) is None
    assert len(calls) == 1


def test_docker_isolation_and_cleanup(monkeypatch):
    calls = []
    server = "c" * 64
    def docker(*args, **kwargs):
        calls.append(args)
        if args[0] == "ps":
            return "patch-notes-studio-v2-candidate-016a676"
        if args[0] == "inspect":
            if "Mounts" in args[2]:
                return '[{"Type":"volume","Destination":"/root/.ollama","Name":"fixtures"}]'
            return "sha256:" + "a" * 64
        if args[0] == "run":
            assert "--pull=never" in args and "--read-only" in args
            if "-d" in args:
                assert "--network=none" in args
                assert any("volume-subpath=models,readonly" in a for a in args)
                return server
            assert "--network=container:"+server in args and "--mount" not in args
            assert json.loads(kwargs["data"])["options"]["num_gpu"] == 0
            return "HTTP 400"
        assert args == ("stop", "--timeout=10", server)
    monkeypatch.setattr(sandbox, "docker", docker)
    metrics = []
    with pytest.raises(RuntimeError), sandbox.cpu_writer(metrics) as writer:
        writer.structured("private", {})
    assert calls[-1][-1] == server and calls[-1][0] == "stop"
    assert metrics[0]["http"] == 400


def test_missing_source_fails_without_creation(tmp_path):
    missing = tmp_path / "absent"
    result = command(tmp_path, "diagnose", "--data-dir", missing)
    assert result.returncode == 2 and not missing.exists()
    assert "incomplete" in result.stdout


def test_same_prompts_as_normal_batched_review(tmp_path):
    case = snapshot(tmp_path, sample(tmp_path))
    calls = []

    class Capture:
        def structured(self, prompt, schema):
            calls.append((prompt, schema))
            return '{"findings":[]}'

    writer = Capture()
    cli.review.review_script(case["research"], case["script"], writer, batched=True)
    expected = calls.copy()
    calls.clear()
    request = cli.plan_case(case, None, {})
    cli.review.review_planned_batch(writer, request)
    assert len(expected) == 4 and calls == [expected[1]]


def test_truncated_replay_preserves_metrics_and_no_private_output(tmp_path, monkeypatch):
    case = snapshot(tmp_path, sample(tmp_path))
    report = {}

    @contextmanager
    def fail(metrics):
        class Writer:
            def structured(self, prompt, schema):
                metrics.append({"eval_count": 4769})
                raise cli.review.IncompleteModelResponse("length limit, eval_count=4769 PRIVATE")
        yield Writer()

    monkeypatch.setattr(sandbox, "cpu_writer", fail)
    with pytest.raises(cli.review.IncompleteModelResponse):
        cli.replay(case, cli.plan_case(case, 2, report), report)
    assert not report["replay"]["complete"]
    assert report["replay"]["failure"] == {"kind": "length", "eval_count": 4769}
    assert "PRIVATE" not in json.dumps(report)


def test_one_command_snapshot_and_explicit_model_gate(tmp_path):
    root = tmp_path / "db"
    key = sample(root)
    with closing(sqlite3.connect(root/"render.sqlite3")) as db, db:
        db.execute("UPDATE render_policy SET enabled=1")
    result = command(tmp_path, "run", "--data-dir", "db", "--episode", key, "--live")
    assert result.returncode == 2
    assert "automatic rendering enabled" in result.stdout and "Live model replay not run" in result.stdout
    report, = tmp_path.rglob("report.json")
    assert json.loads(report.read_text())["stage"] == "replay"


def test_shadow_snapshot_read_only(tmp_path, monkeypatch, capsys):
    from scripts import studio_shadow
    root = tmp_path / "editorial"
    key = sample(root)
    monkeypatch.setattr(cli, "DEFAULT", root)
    monkeypatch.setattr(cli, "PLASTIC", key)
    monkeypatch.setattr(cli, "STATE", tmp_path / "qualification")
    before = {p.name: p.read_bytes() for p in root.glob("*.sqlite3")}
    assert studio_shadow.main([]) == 0
    out = capsys.readouterr().out
    assert "verification failed" in out and "Plan only" in out
    assert "Private" not in out
    assert before == {p.name: p.read_bytes() for p in root.glob("*.sqlite3")}
