"""Prepare a stopped qualification container for TowerDoom. Never start services."""
import argparse
import json
from pathlib import Path
import subprocess

from scripts.backup_studio import APP, ROOTS, inspect_app

IMAGE = "patch-notes-studio-v2:qualification-97f1370"
NAME = "patch-notes-studio-v2-candidate-97f1370"
NETWORK = "patch-notes-america_default"
PORTS = {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8083"}]}
COMMAND = ["uvicorn", "app.editorial_integrated:create_app", "--factory", "--host",
           "0.0.0.0", "--port", "8080", "--workers", "1"]


def docker(*args, data=None):
    return subprocess.check_output(["sudo", "docker", *args], input=data)


def mounts(container):
    # Docker reports an implicit rw as either "" or "rw".
    return sorted((m["Type"], m["Source"], m["Destination"], m["RW"],
                   m.get("Propagation"), m.get("Mode") or "rw") for m in container["Mounts"])


def default_process(config):
    """Docker may omit unset process fields from inspect JSON."""
    return (isinstance(config, dict)
            and config.get("Entrypoint") in (None, [], "")
            and config.get("User") in (None, ""))


def plan(old, root, image, name=NAME):
    cfg = old["Config"]
    host = old["HostConfig"]
    if (old["State"]["Status"] != "exited" or old["State"]["ExitCode"] != 0
            or cfg["Cmd"] != COMMAND or not default_process(cfg)
            or host["PortBindings"] != PORTS or host["NetworkMode"] != NETWORK
            or host.get("ExtraHosts") or host.get("DeviceRequests") or host.get("Privileged")):
        raise ValueError("Unexpected runtime configuration. Keep the original stopped.")
    expected = {(str(root / key), "/app/" + key) for key in ROOTS}
    if {(m["Source"], m["Destination"]) for m in old["Mounts"]
            if m["Type"] == "bind" and m["RW"]} != expected or len(old["Mounts"]) != 4:
        raise ValueError("Unexpected storage layout")
    env = cfg["Env"]
    if any("\n" in item or "\r" in item or "=" not in item for item in env):
        raise ValueError("Cannot preserve environment safely")
    values = dict(item.split("=", 1) for item in env)
    if values.get("GPU_MODEL_HANDOFF", "").lower() != "true":
        raise ValueError("GPU handoff must remain enabled")
    if values.get("EDITORIAL_DATA_DIR", "/app/data/editorial") != "/app/data/editorial":
        raise ValueError("Editorial directory differs from rehearsal")
    args = ["create", "--name", name, "--restart=no", "--network", NETWORK,
            "--publish", "127.0.0.1:8083:8080", "--env-file", "/dev/stdin"]
    for source, dest in sorted(expected):
        args.extend(["--mount", f"type=bind,src={source},dst={dest}"])
    return args + [image, *COMMAND], ("\n".join(env) + "\n").encode()


def prepare(folder, source=APP, image_ref=IMAGE, name=NAME):
    root = Path.home() / "repos/patch-notes-v2-acceptance"
    manifest = json.loads((folder / "manifest.json").read_text())
    snapshot = inspect_app(root, True, source)
    if any(manifest.get(k) != v for k, v in snapshot.items()):
        raise ValueError("Stopped application differs from the backup")
    old, = json.loads(docker("inspect", source))
    image, = json.loads(docker("image", "inspect", image_ref))
    args, data = plan(old, root, image["Id"], name)
    if not default_process(image.get("Config")):
        raise ValueError("Unexpected candidate image configuration")
    subprocess.run(["sudo", "docker", "run", "--rm", "-i", "--network", "none", "--mount",
           f"type=bind,src={folder.resolve()},dst=/backup,readonly", image["Id"], "python", "-"],
           input=Path(__file__).with_name("rehearse_studio.py").read_bytes(), check=True)
    with (folder / "studio.tar").open("rb") as archive:
        subprocess.run(["sudo", "tar", "-C", str(root), "-df", "-"],
                       stdin=archive, check=True)
    if inspect_app(root, True, source) != snapshot:
        raise ValueError("Application state changed during rehearsal")
    container = docker(*args, data=data).decode().strip()
    new, = json.loads(docker("inspect", container))
    if mounts(new) != mounts(old):
        raise ValueError("Mount settings differ. Leave the candidate stopped.")
    if (new["State"]["Status"] != "created" or new["Image"] != image["Id"]
            or not default_process(new.get("Config"))
            or new["Config"]["Cmd"] != COMMAND or new["HostConfig"]["PortBindings"] != PORTS
            or new["HostConfig"]["NetworkMode"] != NETWORK
            or not set(old["Config"]["Env"]).issubset(new["Config"]["Env"])):
        raise ValueError("Candidate does not match. Leave it stopped.")
    print(f"Verified stopped candidate {name}. Original remains stopped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    prepare(parser.parse_args().backup)
