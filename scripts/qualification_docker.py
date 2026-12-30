"""Optional local Docker adapters. No production exec, network access or GPU leases."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import subprocess
from time import monotonic

from app.editorial_local_writer import request_payload, parse_model_response

USE_SUDO = False
SOCKET = "unix:///var/run/docker.sock"
OLLAMA = "patch-notes-america-ollama-1"
MODEL = "gemma3:12b"
LOCKDOWN = ["--pull=never", "--runtime=runc", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--env", "NVIDIA_VISIBLE_DEVICES=void"]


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
def cpu_writer(metrics):
    image = studio_image()
    model_image = docker("inspect", "--format", "{{.Image}}", OLLAMA)
    mounts = json.loads(docker("inspect", "--format", "{{json .Mounts}}", OLLAMA))
    volume, = [m["Name"] for m in mounts if m["Type"] == "volume" and m["Destination"] == "/root/.ollama"]
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", volume) or not re.fullmatch("sha256:[0-9a-f]{64}", model_image):
        raise RuntimeError("Unexpected Ollama storage")
    server = docker("run", "--rm", "-d", *LOCKDOWN, "--network=none", "--cpus=2",
                    "--memory=16g", "--memory-swap=16g", "--tmpfs=/tmp:exec",
                    "--tmpfs=/root/.ollama", "--env=OLLAMA_MODELS=/models",
                    "--env=OLLAMA_HOST=127.0.0.1:11434", "--env=OLLAMA_NO_CLOUD=1",
                    "--env=OLLAMA_NOPRUNE=1", "--mount",
                    f"type=volume,src={volume},dst=/models,volume-subpath=models,readonly,volume-nocopy",
                    "--entrypoint=/bin/ollama", model_image, "serve")
    if not re.fullmatch("[0-9a-f]{64}", server):
        raise RuntimeError("Unexpected replay container ID")
    try:
        yield ReplayWriter(server, image, metrics)
    finally:
        docker("stop", "--timeout=10", server)
