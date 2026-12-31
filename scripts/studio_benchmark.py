"""CLI orchestration for bounded local model comparisons."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import http.client
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event, Thread
from time import monotonic

from scripts import qualification_checkers as checkers
from scripts import qualification_benchmark as bench
from scripts import qualification_docker as docker
from scripts.studio_qualify import DEFAULT, STATE, git


class Pause(RuntimeError):
    """Only fixed operator messages from this module may be displayed."""


def queue_idle():
    connection = http.client.HTTPConnection("127.0.0.1", 8083, timeout=4)
    try:
        connection.request("GET", "/api/production-queue")
        response = connection.getresponse()
        if response.status != 200:
            return False
        state = json.loads(response.read(100000))
        return state["active"] is None and state["waiting"] == []
    finally:
        connection.close()


def gpu_sample():
    command = ["nvidia-smi", "--id=0", "--query-gpu=name,driver_version,memory.total,memory.used,utilization.gpu",
               "--format=csv,noheader,nounits"]
    line = subprocess.check_output(command, text=True, stderr=subprocess.DEVNULL, timeout=5)
    name, driver, total, used, util = map(str.strip, line.strip().split(","))
    return dict(name=name, driver=driver, total_mib=int(total), used=int(used), utilization=int(util))


def ready(image):
    if not queue_idle() or not docker.idle_check(image, DEFAULT) or not queue_idle():
        raise Pause("Studio busy, scheduled work near, or automatic rendering enabled. Leave Studio running.")


@contextmanager
def watch(server, record, gpu):
    # Sampling is independent of Ollama's reported per-model allocation.
    stop = Event()
    errors = []
    samples = []

    def monitor():
        while not stop.wait(1):
            try:
                if not queue_idle():
                    raise Pause("Studio requested the device. The benchmark yielded.")
                if gpu:
                    samples.append(gpu_sample())
            except Exception as exc:
                errors.append(exc)
                # Only the disposable server may be interrupted.
                try:
                    docker.docker("kill", server, timeout=10)
                except subprocess.SubprocessError:
                    pass
                return

    thread = Thread(target=monitor, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
        if errors:
            raise Pause("Queue or device monitoring interrupted. Recheck Studio before resuming.")
        if gpu:
            samples.append(gpu_sample())
            record.update(peak_mib=max(s["used"] for s in samples),
                          peak_utilization=max(s["utilization"] for s in samples))


def measured_request(server, image, gpu, models, payload, call):
    if not queue_idle():
        raise Pause("Studio has work waiting.")
    if not gpu:
        payload["options"].update(num_gpu=0, num_thread=2)
    start = monotonic()
    with watch(server, call, gpu):
        response = docker.benchmark_client(server, image, payload)
    call["seconds"] = round(monotonic()-start, 3)
    answer = response["answer"]
    if "http" in answer:
        call["http"] = int(answer["http"])
        return b""
    name = payload["model"]
    active = [m for m in response["loaded"] if m["name"] == name]
    if len(active) != 1 or active[0].get("digest") != models[name]:
        raise Pause("Could not verify the model identity from the isolated server.")
    model = active[0]
    call["vram_bytes"] = int(model["size_vram"])
    call["resident_bytes"] = int(model["size"])
    if not 0 <= call["vram_bytes"] <= call["resident_bytes"] or not call["resident_bytes"]:
        raise Pause("Invalid model memory counters.")
    if gpu != (call["vram_bytes"] > 0):
        raise Pause("Model placement does not match the requested device.")
    call["context_length"] = model.get("context_length")
    if call["context_length"] not in (None, payload["options"]["num_ctx"]):
        raise Pause("Ollama used a different context size.")
    for key in ("eval_count", "eval_duration", "prompt_eval_count", "prompt_eval_duration",
                "total_duration", "load_duration"):
        if type(answer.get(key)) is int and answer[key] >= 0:
            call[key] = answer[key]
    return json.dumps(answer).encode()


def simulate(payload, call):
    # Perfect labels exercise the pipeline only, never model selection.
    packet = json.loads(payload["messages"][-1]["content"].split("INPUT JSON:\n")[1])
    rows = []
    answers = {}
    for key in packet["passages"]:
        source, _, label = bench.CORPUS[int(key[1:])-1]
        ref = next(k for k, v in packet["evidence"].items() if v["text"] == source)
        answers[key] = dict(verdict="supported" if label == "clean" else label,
                            evidence_ref="" if label == "unsupported" else ref)
        if label == "clean":
            continue
        rows.append(dict(passage_id=key, severity="blocking", reason="Synthetic test finding",
                         kind=label, evidence_ref=ref if label == "contradiction" else ""))
    call["seconds"] = 0
    result = dict(findings=rows) if "findings" in payload["format"]["properties"] else answers
    return json.dumps(dict(done=True, message=dict(content=json.dumps(result)))).encode()


def line(row):
    s = row["settings"]
    method = s["method"] + " " if "method" in s else ""
    return (f"{method}{s['model']} ctx={s['context']} temp={s['temperature']} batch={s['batch']} seed={s['seed']} "
            f"correct={row['correct']}/24 missed={row['missed']} false={row['false_positives']} "
            f"wrong={row['wrong_evidence_or_kind']} failed={row['failures']} "
            f"tokens={row['input_tokens']}/{row['output_tokens']} time={row['wall_seconds']}s tok/s={row['tokens_per_second']} peakMiB={row['peak_mib']}")


def summary(report):
    if report["profile"] in checkers.PROFILES:
        return checkers.summary(report)
    title = "SIMULATION ONLY" if report["mode"] == "simulation" else report["mode"].upper()
    output = [f"Verification benchmark | {title} | {report['profile']} | PRODUCTION HOLD",
              f"Completed trials {len(report['trials'])} | Finished {report['finished']}"]
    if "host" in report:
        output.append("Device " + report["host"]["device"]["name"])
    for model in bench.MODELS:
        rows = [r for r in report["trials"] if r["settings"]["model"] == model]
        complete = [r for r in rows if r["complete"]]
        if rows:
            output.append(f"{model} completed {len(complete)}/{len(rows)}")
        if report["profile"] == "calibrate":
            if len(complete) == 4 and report["mode"] != "simulation":
                for method in ("baseline", "classify"):
                    pair = [r for r in complete if r["settings"]["method"] == method]
                    totals = {k: sum(r[k] for r in pair) for k in
                              ("correct", "missed", "false_positives", "wrong_evidence_or_kind")}
                    output.append(f"{model} {method} correct={totals['correct']}/48 "
                                  f"missed={totals['missed']} false={totals['false_positives']} "
                                  f"wrong={totals['wrong_evidence_or_kind']}")
        elif complete and report["mode"] != "simulation":
            output.append("Best observed: " + line(min(complete, key=bench.rank)))
    output.extend(line(row) for row in sorted(report["trials"], key=bench.rank))
    if report.get("pause"):
        output.append(report["pause"])
    if report.get("recommendation"):
        output.append("Short-batch candidate for human review: " + json.dumps(report["recommendation"]))
    else:
        output.append("No GPU configuration recommended.")
    output.append("Revision 4 used 11,615 prompt + 4,769 output tokens and still truncated. "
                  "No tested context clears that unsplit request. Validate split batches separately.")
    output.append("No production settings changed.")
    return "\n".join(output)


def persist(folder, report):
    for name, data in (("report.json", json.dumps(report, indent=2)), ("report.txt", summary(report))):
        with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as stream:
            stream.write(data+"\n")
        os.replace(stream.name, folder / name)


def run_trials(folder, report, request, guard):
    def checkpoint(calls):
        report["in_progress"]["calls"] = calls
        persist(folder, report)

    for settings in bench.sequence(report["profile"], report["trials"]):
        guard()
        print("Testing", *settings.values(), flush=True)
        report["in_progress"] = dict(settings=settings, calls=[])
        persist(folder, report)
        row = bench.trial(settings, request, checkpoint)
        report["trials"].append(row)
        del report["in_progress"]
        persist(folder, report)
        print(line(row), flush=True)


def live(folder, report):
    gpu = report["mode"] == "gpu"
    image = docker.studio_image()
    ready(image)
    device = {"name": "CPU"}
    if gpu:
        sample = gpu_sample()
        device = {k: sample[k] for k in ("name", "driver", "total_mib")}
        if sample["utilization"] > 10:
            raise Pause("GPU is busy. Leave existing workloads running.")
        report["baseline_mib"] = sample["used"]
    with docker.isolated_server(gpu=gpu) as (server, client, engine):
        tags = docker.benchmark_client(server, client)
        if not all(re.fullmatch(r"(?:sha256:)?[a-f0-9]{64}", tags["models"].get(name, "")) for name in bench.MODELS):
            raise Pause("Both local model tags must be installed. No models were downloaded.")
        models = {m: tags["models"][m] for m in bench.MODELS}
        identity = dict(device=device, models=models, ollama=tags["version"], image=engine)
        if report.get("host", identity) != identity:
            raise Pause("Model, engine or device differs from checkpoint. Start a new run.")
        report["host"] = identity
        def request(payload, call):
            return measured_request(server, client, gpu, models, payload, call)
        run_trials(folder, report, request, lambda: ready(client))


def process_failure(exc):
    """Classify known commands without copying arguments, stderr or model data."""
    args = exc.cmd if isinstance(exc.cmd, (list, tuple)) else []
    if "exec" in args and any("checker" in arg for arg in args):
        step = "offline checker inference"
    elif any(arg.startswith("studio-checker-") for arg in args):
        step = "checker image startup"
    elif "nvidia-smi" in args:
        step = "GPU telemetry"
    elif "ps" in args:
        step = "Studio container discovery"
    elif "inspect" in args:
        step = "Ollama image or volume inspection" if docker.OLLAMA in args else "Studio image inspection"
    elif "stop" in args:
        step = "disposable server cleanup"
    elif "--entrypoint=/bin/ollama" in args:
        step = "isolated Ollama startup"
    elif docker.BENCH_CLIENT in args:
        step = "isolated Ollama API client"
    elif "--network=none" in args:
        step = "read-only Studio idle check"
    else:
        step = "benchmark subprocess"
    error = (exc.stderr or b"").lower()
    hints = (
        (b"sudo:", "Refresh sudo credentials with sudo -v."),
        (b"permission denied", "Check Docker socket and mount permissions."),
        (b"no such container", "Check the container is still running."),
        (b"is not running", "Check whether the isolated server exited during startup."),
        (b"no such image", "Check locally installed Docker images."),
        (b"volume-subpath", "Check Docker support for volume-subpath and the models directory."),
        (b"invalid mount", "Check Docker volume and read-only bind mount paths."),
        (b"nvidia", "Check the NVIDIA container runtime and GPU access."),
        (b"capabilities: [[gpu]]", "Check Docker GPU support."),
        (b"sqlite3.", "Check read-only editorial database availability and schema."),
        (b"connectionrefusederror", "The isolated Ollama API refused the connection."),
        (b"timeout", "The isolated API timed out."),
        (b"memory", "Check Docker memory limits and available RAM."),
    )
    default = ("The isolated API did not become ready." if docker.BENCH_CLIENT in args
               and exc.returncode == 2 else "Check local Docker and device availability.")
    hint = next((msg for marker, msg in hints if marker in error), default)
    return f"Paused during {step} (exit {exc.returncode}). {hint}"


def main(argv):
    parser = argparse.ArgumentParser(prog="studio-qualify benchmark", description=__doc__)
    parser.add_argument("--profile", choices=("screen", "tune", "grid", "calibrate", *checkers.PROFILES), default="tune")
    parser.add_argument("--live", action="store_true", help="Measure the local models instead of simulating")
    parser.add_argument("--device", choices=("cpu", "gpu"))
    parser.add_argument("--sudo-docker", action="store_true")
    parser.add_argument("--resume", type=Path, help="Resume an interrupted private benchmark directory")
    args = parser.parse_args(argv)
    if args.live != bool(args.device):
        parser.error("Use both --live and --device cpu|gpu for measurements")
    specialized = args.profile in checkers.PROFILES
    if specialized and args.device == "cpu":
        parser.error("Specialized live checks require --device gpu")
    docker.USE_SUDO = args.sudo_docker
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if STATE.is_symlink() or STATE.stat().st_uid != os.getuid() or STATE.stat().st_mode & 0o077:
        parser.error("Use a private operator-owned qualification directory")
    lock = (STATE / "benchmark.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.error("A benchmark is already running")
    identity = dict(commit=git("rev-parse", "HEAD"), workload=checkers.digest() if specialized else bench.workload_digest(args.profile),
                    profile=args.profile, mode=args.device or "simulation")
    if args.resume:
        folder = args.resume.resolve()
        if folder.parent != STATE.resolve() or not folder.name.startswith("benchmark-"):
            parser.error("Use the private benchmark directory printed by the previous run")
        report = json.loads((folder/"report.json").read_text())
        if report["finished"] or any(report.get(k) != val for k, val in identity.items() if k != "commit"):
            parser.error("Completed run or changed inputs. Start a new benchmark.")
        if report.get("commit") != identity["commit"]:
            if report.get("trials") != [] or "in_progress" in report or "pause" not in report:
                parser.error("Code changed after trials started. Start a new benchmark.")
            print("Code changed before trial one. Preserving the paused report and starting fresh.")
            args.resume = None
        else:
            report.pop("pause", None)
    if not args.resume:
        folder = Path(tempfile.mkdtemp(prefix="benchmark-", dir=STATE))
        report = dict(**identity, started=datetime.now(timezone.utc).isoformat(),
                      revision_four_limits=bench.revision_four_limits(),
                      trials=[], finished=False, production="hold")
    print("Benchmark directory:", folder, flush=True)
    persist(folder, report)
    try:
        if specialized:
            checkers.run(folder, report, sys.modules[__name__])
        elif args.live:
            live(folder, report)
        else:
            print("SIMULATION ONLY. Synthetic answers, no performance measurements.")
            run_trials(folder, report, simulate, lambda: None)
        report["finished"] = True
        report["recommendation"] = None if specialized else bench.recommend(report)
    except PermissionError as exc:
        report["pause"] = ("Paused during Studio container discovery. Check Docker socket access and --sudo-docker."
                           if exc.args == ("Docker socket",) else "Paused. Check local file and command permissions.")
    except subprocess.CalledProcessError as exc:
        report["pause"] = process_failure(exc)
    except (Exception, KeyboardInterrupt) as exc:
        report["pause"] = (str(exc) if isinstance(exc, Pause) else
                           f"Paused ({type(exc).__name__}). Check Docker access, idle Studio and model availability.")
    persist(folder, report)
    print(summary(report))
    if not report["finished"]:
        return 2
    return 0 if all(row["complete"] for row in report["trials"]) else 1
