from contextlib import nullcontext
import json
import subprocess
import pytest

from scripts import checker_worker as worker
from scripts import qualification_checkers as checks
from scripts import studio_benchmark as runner


def test_polarity_and_invalid_predictions():
    assert worker.guardian_support("<score> no </score>")
    assert not worker.guardian_support("<think></think> <score>Yes</score>")
    for bad in ("no", "<score>yes</score><score>no</score>", "<score>maybe</score>"):
        with pytest.raises(ValueError):
            worker.guardian_support(bad)
    assert not worker.mini_support(0.5)
    assert worker.mini_support(0.51)
    for value in (float("nan"), -1, 2):
        with pytest.raises(ValueError):
            worker.mini_support(value)


def test_scores_distinguish_source_confusion_and_binary_misses():
    cases = list(checks.cases())
    assert len(cases) == 72 and len(checks.pairs()) == 144
    assert all(source != other for _, _, source, other, _ in cases)
    answers = [v for _, label, *_ in cases for v in (label == "clean", False)]
    answers[:6] = [False, True, True, False, False, True]
    answers[6] = False
    result = checks.score(answers)
    assert result["baseline"] == dict(n=24, supported=12, false_alarms=1, missed=2,
                                      wrong_source=2, exact=20)
    assert result["challenge"]["exact"] == 48
    for bad in (answers[:-1], answers + [True], [1] * 144):
        with pytest.raises(ValueError):
            checks.score(bad)


def test_simulation_and_no_cpu(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "STATE", tmp_path)
    monkeypatch.setattr(checks, "measure", lambda *_: pytest.fail("live inference"))
    assert runner.main(["--profile", "checkers"]) == 0
    report = json.loads(next(tmp_path.glob("*/report.json")).read_text())
    assert report["finished"] and report["recommendation"] is None
    assert len(report["trials"]) == 2
    assert "SIMULATION ONLY" in runner.summary(report)
    with pytest.raises(SystemExit):
        runner.main(["--profile", "checkers", "--live", "--device", "cpu"])


@pytest.mark.parametrize("fail", [False, True])
def test_disposable_checker_isolation_and_cleanup(monkeypatch, fail):
    commands = []
    def invoke(*args, **kwargs):
        commands.append(args)
        if args[0] == "run":
            assert {"--network=none", "--pull=never", "--read-only", "--cap-drop=ALL"} <= set(args)
            assert "--mount" not in args
            return "a"*64
        if args[0] == "exec":
            spec = json.loads(kwargs["data"])
            assert set(spec) == {"pairs", "model"} and len(spec["pairs"]) == 144
            if fail:
                raise subprocess.CalledProcessError(1, args)
            return json.dumps(dict(identity=dict(model=spec["model"]), allocated_mib=100,
                                   answers=[False]*144, seconds=72))
    monkeypatch.setattr(checks.docker, "docker", invoke)
    monkeypatch.setattr(checks.docker, "studio_image", lambda: "studio")
    monkeypatch.setattr(runner, "ready", lambda *_: None)
    monkeypatch.setattr(runner, "watch", lambda *_: nullcontext())
    monkeypatch.setattr(runner, "gpu_sample", lambda: dict(utilization=0))
    if fail:
        with pytest.raises(subprocess.CalledProcessError):
            checks.measure("mini", runner)
    else:
        assert checks.measure("mini", runner)["seconds_per_100_claims"] == 100
    assert commands[-1] == ("rm", "-f", "a"*64)
    monkeypatch.setattr(runner, "gpu_sample", lambda: dict(utilization=80))
    with pytest.raises(runner.Pause):
        checks.measure("mini", runner)
    assert len(commands) == 3
