import pytest

from scripts import prepare_studio as prep
from scripts.rehearse_studio import check_writing


def test_stopped_candidate_plan(tmp_path):
    old = {"State": {"Status": "exited", "ExitCode": 0},
           "Config": {"Cmd": prep.COMMAND, "Entrypoint": None, "User": "",
                      "Env": ["GPU_MODEL_HANDOFF=true", "LOCAL_SETTING=private"]},
           "HostConfig": {"PortBindings": prep.PORTS, "NetworkMode": prep.NETWORK},
           "Mounts": [{"Source": str(tmp_path / key), "Destination": "/app/" + key,
                       "Type": "bind", "RW": True} for key in prep.ROOTS]}
    args, data = prep.plan(old, tmp_path, "image-id")
    assert args[0] == "create" and "--restart=no" in args
    assert args.count("--mount") == 4 and "127.0.0.1:8083:8080" in args
    assert "private" not in str(args) and b"LOCAL_SETTING=private" in data
    old["State"]["Status"] = "running"
    with pytest.raises(ValueError):
        prep.plan(old, tmp_path, "image-id")
    old["State"]["Status"] = "exited"
    old["Mounts"].pop()
    with pytest.raises(ValueError):
        prep.plan(old, tmp_path, "image-id")


def test_enabled_policy_can_admit_unwritten_research(tmp_path, monkeypatch):
    from app.editorial_workspace import Workspace
    from app.editorial_workflow import Stage

    ws = Workspace(tmp_path)
    ws.queue.configure(True, [0, 2, 4], "04:00", 25)
    monkeypatch.setattr("scripts.rehearse_studio.time", lambda: 0)
    check_writing(ws)
    key = ws.store.create("Test")[0]["id"]
    _, state, _ = ws.store.revise(key, Stage.RESEARCH, {"claims": []}, 0)
    ws.store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "editor", 1)
    with pytest.raises(ValueError, match="scheduled writing"):
        check_writing(ws)
    before = ws.queue.list()
    check_writing(ws)
    assert ws.queue.list() == before
    with ws.queue.transaction() as conn:
        conn.execute("UPDATE writing_job SET due=900")
    with pytest.raises(ValueError, match="scheduled writing"):
        check_writing(ws)


def test_docker_mount_spelling():
    entry = dict(Type="bind", Source="/a", Destination="/b", RW=True, Mode="rw")
    expected = prep.mounts({"Mounts": [entry]})
    assert prep.mounts({"Mounts": [dict(entry, Mode="")]}) == expected
    assert prep.mounts({"Mounts": [dict(entry, RW=False)]}) != expected


@pytest.mark.parametrize("config", [
    {}, {"User": ""}, {"Entrypoint": None}, {"Entrypoint": [], "User": ""},
])
def test_unset_docker_process_fields(config):
    assert prep.default_process(config)


@pytest.mark.parametrize("config", [
    None, {"Entrypoint": ["/custom"]}, {"User": "1000"}, {"Entrypoint": False},
])
def test_nondefault_or_invalid_process_fields(config):
    assert not prep.default_process(config)


def test_prepare_with_omitted_image_fields(tmp_path, monkeypatch):
    import json

    (tmp_path / "manifest.json").write_text('{"container":"old"}')
    (tmp_path / "studio.tar").touch()
    monkeypatch.setattr(prep, "inspect_app", lambda *_: {"container": "old"})
    monkeypatch.setattr(prep, "plan", lambda *_: (["create"], b""))
    monkeypatch.setattr(prep.subprocess, "run", lambda *a, **kw: None)
    inspect = {"Config": {"Env": [], "Cmd": prep.COMMAND}, "Mounts": [],
               "State": {"Status": "created"}, "Image": "image-id",
               "HostConfig": {"PortBindings": prep.PORTS, "NetworkMode": prep.NETWORK}}
    calls = []

    def docker(*args, data=None):
        calls.append(args[0])
        if args[0] == "image":
            return json.dumps([{"Config": {"User": ""}, "Id": "image-id"}])
        if args[0] == "create":
            return b"new"
        return json.dumps([inspect])

    monkeypatch.setattr(prep, "docker", docker)
    prep.prepare(tmp_path)
    assert calls == ["inspect", "image", "create", "inspect"]


def test_stage_current_candidate(monkeypatch, tmp_path):
    from scripts import stage_33342f7 as step

    calls = []
    old = {"State": {"Status": "exited"}}
    current = {"Id": "current", "Image": "old", "HostConfig": {"RestartPolicy": {"Name": "no"}}}
    def docker(*args):
        import json
        return {("inspect", step.backup.APP, step.SOURCE): json.dumps([old, current]),
                ("ps", "-a", "--format", "{{.Names}}"): b"",
                ("image", "inspect", step.IMAGE): '[{"Id":"new","Config":{}}]'}[args]

    monkeypatch.setattr(prep, "docker", docker)
    monkeypatch.setattr(step.backup, "inspect_app", lambda root, cold, name: {"container": "current" if name == step.SOURCE else "wrong"})
    monkeypatch.setattr(step.backup, "backup", lambda root, dest, name: calls.append(name) or tmp_path)
    monkeypatch.setattr(prep, "prepare", lambda *args: calls.append(args))
    step.stage()
    assert calls == []
    step.stage(True)
    assert calls == [step.SOURCE, (tmp_path, step.SOURCE, "new", step.TARGET)]
    old["State"]["Status"] = "running"
    with pytest.raises(ValueError, match="remain stopped"):
        step.stage(True)


def test_review_update_targets_running_generation(monkeypatch, tmp_path):
    from scripts import stage_33342f7 as step

    responses = {
        ("inspect", step.SOURCE): '[{"State":{"Status":"exited"}}]',
        ("inspect", step.backup.APP, step.TARGET): (
            '[{"State":{"Status":"exited"}},{"Id":"current","Image":"old",'
            '"HostConfig":{"RestartPolicy":{"Name":"no"}}}]'),
        ("ps", "-a", "--format", "{{.Names}}"): b"",
        ("image", "inspect", "patch-notes-studio-v2:qualification-2337bd6"):
            '[{"Id":"replacement","Config":{}}]',
    }
    calls = []
    monkeypatch.setattr(prep, "docker", lambda *args: responses[args])
    monkeypatch.setattr(step.backup, "inspect_app", lambda *args: {"container": "current"})
    monkeypatch.setattr(step.backup, "backup", lambda root, dest, name: calls.append(name) or tmp_path)
    monkeypatch.setattr(prep, "prepare", lambda *args: calls.append(args))
    step.stage(True, review_update=True)
    assert calls == [step.TARGET, (tmp_path, step.TARGET, "replacement",
                                   "patch-notes-studio-v2-candidate-2337bd6")]
    responses["inspect", step.SOURCE] = '[{"State":{"Status":"running"}}]'
    with pytest.raises(ValueError, match="Previous candidate"):
        step.stage(True, review_update=True)

    responses["inspect", step.SOURCE] = '[{"State":{"Status":"exited"}}]'
    responses["inspect", step.TARGET] = '[{"State":{"Status":"running"}}]'
    with pytest.raises(ValueError, match="33342f7"):
        step.stage(True, progress=True)
    responses["inspect", step.TARGET] = '[{"State":{"Status":"exited"}}]'
    current = "patch-notes-studio-v2-candidate-2337bd6"
    responses["inspect", step.backup.APP, current] = responses["inspect", step.backup.APP, step.TARGET]
    responses["image", "inspect", "patch-notes-studio-v2:qualification-3ea422a"] = (
        '[{"Id":"progress","Config":{}}]')
    step.stage(True, progress=True)
    assert calls[-2:] == [current, (tmp_path, current, "progress",
                                    "patch-notes-studio-v2-candidate-3ea422a")]
    responses["image", "inspect", "patch-notes-studio-v2:qualification-fef2438"] = (
        '[{"Id":"evidence","Config":{}}]')
    step.stage(True, evidence=True)
    assert calls[-2:] == [current, (tmp_path, current, "evidence",
                                    "patch-notes-studio-v2-candidate-fef2438")]

    responses["inspect", current] = '[{"State":{"Status":"running"}}]'
    with pytest.raises(ValueError, match="2337bd6"):
        step.stage(True, long_draft=True)
    responses["inspect", current] = '[{"State":{"Status":"exited"}}]'
    source = "patch-notes-studio-v2-candidate-fef2438"
    responses["inspect", step.backup.APP, source] = responses["inspect", step.backup.APP, current]
    responses["image", "inspect", "patch-notes-studio-v2:qualification-e233ce5"] = (
        '[{"Id":"longdraft","Config":{}}]')
    calls.clear()
    step.stage(long_draft=True)
    assert calls == []
    step.stage(True, long_draft=True)
    assert calls == [source, (tmp_path, source, "longdraft",
                              "patch-notes-studio-v2-candidate-e233ce5")]

    responses["inspect", source] = '[{"State":{"Status":"running"}}]'
    with pytest.raises(ValueError, match="fef2438"):
        step.stage(True, opening=True)
    responses["inspect", source] = '[{"State":{"Status":"exited"}}]'
    active = "patch-notes-studio-v2-candidate-e233ce5"
    responses["inspect", step.backup.APP, active] = responses["inspect", step.backup.APP, current]
    responses["image", "inspect", "patch-notes-studio-v2:qualification-5579624"] = (
        '[{"Id":"opening","Config":{}}]')
    calls.clear()
    step.stage(opening=True)
    assert calls == []
    step.stage(True, opening=True)
    assert calls == [active, (tmp_path, active, "opening",
                              "patch-notes-studio-v2-candidate-5579624")]

    responses["inspect", active] = '[{"State":{"Status":"running"}}]'
    with pytest.raises(ValueError, match="e233ce5"):
        step.stage(True, review_split=True)
    responses["inspect", active] = '[{"State":{"Status":"exited"}}]'
    opening = "patch-notes-studio-v2-candidate-5579624"
    responses["inspect", step.backup.APP, opening] = responses["inspect", step.backup.APP, current]
    responses["image", "inspect", "patch-notes-studio-v2:qualification-5d8e584"] = (
        '[{"Id":"split","Config":{}}]')
    calls.clear()
    step.stage(review_split=True)
    assert calls == []
    step.stage(True, review_split=True)
    assert calls == [opening, (tmp_path, opening, "split",
                              "patch-notes-studio-v2-candidate-5d8e584")]

    responses["inspect", opening] = '[{"State":{"Status":"running"}}]'
    with pytest.raises(ValueError, match="5579624"):
        step.stage(True, quotes=True)
    responses["inspect", opening] = '[{"State":{"Status":"exited"}}]'
    split = "patch-notes-studio-v2-candidate-5d8e584"
    responses["inspect", step.backup.APP, split] = responses["inspect", step.backup.APP, current]
    responses["image", "inspect", "patch-notes-studio-v2:qualification-a32e439"] = (
        '[{"Id":"quotes","Config":{}}]')
    calls.clear()
    step.stage(quotes=True)
    assert calls == []
    step.stage(True, quotes=True)
    assert calls == [split, (tmp_path, split, "quotes",
                             "patch-notes-studio-v2-candidate-a32e439")]

    responses["inspect", split] = '[{"State":{"Status":"running"}}]'
    with pytest.raises(ValueError, match="5d8e584"):
        step.stage(True, passages=True)
    responses["inspect", split] = '[{"State":{"Status":"exited"}}]'
    quotes = "patch-notes-studio-v2-candidate-a32e439"
    responses["inspect", step.backup.APP, quotes] = responses["inspect", step.backup.APP, current]
    responses["image", "inspect", "patch-notes-studio-v2:qualification-016a676"] = (
        '[{"Id":"passages","Config":{}}]')
    calls.clear()
    step.stage(passages=True)
    assert calls == []
    step.stage(True, passages=True)
    assert calls == [quotes, (tmp_path, quotes, "passages",
                              "patch-notes-studio-v2-candidate-016a676")]
