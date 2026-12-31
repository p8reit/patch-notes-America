"""Local Docker adapters. Separate networkless model process, CPU unless opted in."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from time import monotonic

from scripts.check_studio_idle import benchmark_idle
from app.editorial_local_writer import request_payload, parse_model_response

USE_SUDO = False
SOCKET = "unix:///var/run/docker.sock"
OLLAMA = "patch-notes-america-ollama-1"
MODEL = "gemma3:12b"
ISOLATION = ["--pull=never", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges"]
LOCKDOWN = [*ISOLATION, "--runtime=runc", "--env", "NVIDIA_VISIBLE_DEVICES=void"]


def docker(*args, data=None, timeout=30):
    cmd = (["sudo", "-n"] if USE_SUDO else []) + ["docker", "--host", SOCKET, *args]
    result = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout)
    if result.returncode and b"permission denied" in result.stderr.lower() and args[0] == "ps":
        raise PermissionError("Docker socket")
    result.check_returncode()
    return result.stdout.decode().strip()


def studio_image():
    names = docker("ps", "--filter", "name=patch-notes-studio-v2", "--format", "{{.Names}}").splitlines()
    if len(names) != 1 or not re.fullmatch(r"patch-notes-studio-v2-candidate-[a-f0-9]{7,40}", names[0]):
        raise RuntimeError("Expected exactly one running candidate")
    image = docker("inspect", "--format", "{{.Image}}", names[0])
    if not re.fullmatch("sha256:[0-9a-f]{64}", image):
        raise RuntimeError("Invalid Studio image")
    return image


def mounted_snapshot(root, episode):
    source = Path(__file__).with_name("qualification_snapshot.py").read_bytes()
    return json.loads(docker("run", "--rm", "-i", *LOCKDOWN, "--network=none",
        "--mount", f"type=bind,src={root},dst=/snapshot,readonly", "--entrypoint=python",
        studio_image(), "-I", "-S", "-B", "-", episode, data=source))


# Only this client shares the network namespace of the disposable CPU server.
# The server has no external interface. Neither container has production data.
CLIENT = """
import sys, time, urllib.request, urllib.error
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
url = 'http://127.0.0.1:11434/api/'
for attempt in range(30):
    try:
        with opener.open(url+'version', timeout=2):
            break
    except OSError:
        time.sleep(1)
else:
    sys.exit(2)
req = urllib.request.Request(url+'chat', data=sys.stdin.buffer.read(),
                             headers={'Content-Type':'application/json'})
try:
    with opener.open(req, timeout=900) as response:
        sys.stdout.buffer.write(response.read(2000001))
except urllib.error.HTTPError as exc:
    print('HTTP', exc.code)
"""


class ReplayWriter:
    def __init__(self, server, image, metrics):
        self.server, self.image, self.metrics = server, image, metrics

    def structured(self, prompt, schema):
        if len(self.metrics) >= 16:
            raise RuntimeError("Replay call budget exhausted")
        start = monotonic()
        payload = request_payload(MODEL, 16384, prompt, schema)
        payload["options"].update(num_gpu=0, num_thread=2)
        record = {"call": len(self.metrics)+1}
        self.metrics.append(record)
        try:
            raw = docker("run", "--rm", "-i", *LOCKDOWN, "--network=container:"+self.server,
                         "--entrypoint=python", self.image, "-I", "-S", "-B", "-c", CLIENT,
                         data=json.dumps(payload).encode(), timeout=990)
            if re.fullmatch(r"HTTP [45]\d\d", raw):
                record["http"] = int(raw[-3:])
                raise RuntimeError("Ollama HTTP failure")
            if len(raw.encode()) > 2_000_000:
                raise ValueError("Model response too large")
            result = json.loads(raw)
            for key in ("prompt_eval_count", "eval_count", "eval_duration"):
                if type(result.get(key)) is int:
                    record[key] = result[key]
            return parse_model_response(raw.encode())
        finally:
            record["seconds"] = round(monotonic()-start, 2)


@contextmanager
def isolated_server(*, gpu=False):
    image = studio_image()
    model_image = docker("inspect", "--format", "{{.Image}}", OLLAMA)
    mounts = json.loads(docker("inspect", "--format", "{{json .Mounts}}", OLLAMA))
    volume, = [m["Name"] for m in mounts if m["Type"] == "volume" and m["Destination"] == "/root/.ollama"]
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", volume) or not re.fullmatch("sha256:[0-9a-f]{64}", model_image):
        raise RuntimeError("Unexpected Ollama storage")
    runtime = [*ISOLATION, "--gpus=device=0"] if gpu else LOCKDOWN
    server = docker("run", "--rm", "-d", *runtime, "--network=none", "--cpus=2",
                    "--memory=16g", "--memory-swap=16g", "--tmpfs=/tmp:exec",
                    "--tmpfs=/root/.ollama", "--env=OLLAMA_MODELS=/models",
                    "--env=OLLAMA_HOST=127.0.0.1:11434", "--env=OLLAMA_NO_CLOUD=1",
                    "--env=OLLAMA_MAX_LOADED_MODELS=1", "--env=OLLAMA_NOPRUNE=1", "--mount",
                    f"type=volume,src={volume},dst=/models,volume-subpath=models,readonly,volume-nocopy",
                    "--entrypoint=/bin/ollama", model_image, "serve")
    if not re.fullmatch("[0-9a-f]{64}", server):
        raise RuntimeError("Unexpected replay container ID")
    try:
        yield server, image, model_image
    finally:
        try:
            docker("stop", "--timeout=10", server)
        except subprocess.CalledProcessError as exc:
            if b"No such container" not in (exc.stderr or b""):
                raise


@contextmanager
def cpu_writer(metrics):
    with isolated_server() as (server, image, _):
        yield ReplayWriter(server, image, metrics)


# Runs inside the isolated Ollama network namespace. Never send benchmark
# requests through the production endpoint or return arbitrary server logs.
BENCH_CLIENT = """
import json, sys, time, http.client

def fetch(path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=600 if body else 3)
    try:
        conn.request("POST" if body else "GET", "/api/"+path, body, {"Content-Type":"application/json"})
        res = conn.getresponse()
        data = res.read(2000001)
        if res.status != 200:
            return {"http":res.status}
        if len(data) > 2000000:
            raise ValueError("response too large")
        return json.loads(data)
    finally:
        conn.close()

payload = sys.stdin.buffer.read()
if not payload:
    for attempt in range(30):
        try:
            version = fetch("version")["version"]
            break
        except OSError:
            time.sleep(1)
    else:
        sys.exit(2)
    tags = fetch("tags")["models"]
    print(json.dumps({"version":version,"models":{m["name"]:m["digest"] for m in tags}}))
else:
    answer = fetch("chat", payload)
    loaded = fetch("ps")["models"]
    print(json.dumps({"answer":answer,"loaded":loaded}))
"""


def benchmark_client(server, image, payload=None):
    body = json.dumps(payload).encode() if payload else b""
    return json.loads(docker("run", "--rm", "-i", *LOCKDOWN, "--network=container:"+server,
                             "--entrypoint=python", image, "-I", "-S", "-B", "-c", BENCH_CLIENT,
                             data=body, timeout=650))


def idle_check(image, root):
    # Like diagnose, prefer the WSL operator's read-only view. Dropped Docker
    # capabilities can hide files under an operator-private directory.
    try:
        return benchmark_idle(root)
    except sqlite3.OperationalError as exc:
        # Python 3.10 exposes only the message.
        if (getattr(exc, "sqlite_errorcode", None) != getattr(sqlite3, "SQLITE_CANTOPEN", 14)
                and str(exc) != "unable to open database file"):
            raise
    except PermissionError:
        pass
    source = "__name__ = 'idle_probe'\n" + Path(__file__).with_name("check_studio_idle.py").read_text()
    source += "\nprint('idle' if benchmark_idle(Path('/snapshot')) else 'busy')\n"
    return docker("run", "--rm", "-i", *LOCKDOWN, "--network=none",
                  "--mount", f"type=bind,src={root},dst=/snapshot,readonly",
                  "--entrypoint=python", image, "-I", "-S", "-B", "-", data=source.encode()) == "idle"
