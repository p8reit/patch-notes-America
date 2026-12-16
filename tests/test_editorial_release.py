import json
from types import SimpleNamespace
import pytest
from app.editorial_workspace import Workspace
from app.editorial_workflow import Stage
from app.editorial_release import ReleaseManager
from app.editorial_audio_qa import digest


def prepared(tmp_path):
    ws=Workspace(tmp_path/"lab")
    key=ws.store.create("Test")[0]["id"]
    _,state,_=ws.store.revise(key,Stage.RESEARCH,{"facts":"Test"},0)
    ws.store.approve(key,Stage.RESEARCH,state.current(Stage.RESEARCH),"editor",1)
    _,state,_=ws.store.revise(key,Stage.SCRIPT,{"transcript":"Report","description":"Episode description"},2)
    _,state,_=ws.store.approve(key,Stage.SCRIPT,state.current(Stage.SCRIPT),"editor",3)
    revision=state.current(Stage.SCRIPT)
    root=tmp_path/"job-1"
    root.mkdir()
    artifacts={}
    for name in ("job.json","metadata.json","script.txt","test.mp3"):
        path=root/name
        path.write_text(name)
        artifacts[name]=digest(path)
    report={"status":"reviewed","job_id":"job-1","revision":revision.number,
            "script_digest":revision.digest,"audio":"test.mp3","artifacts":artifacts,"warnings":["Listen for gaps"]}
    ws.render=SimpleNamespace(records=lambda _: [{"revision":revision.number,"digest":revision.digest,"status":"complete","job_id":"job-1"}])
    ws.qa=SimpleNamespace(records=lambda _: [{"revision":revision.number,"job_id":"job-1","status":"reviewed","report":json.dumps(report)}])
    ws.verification.ready=lambda *_:True
    ws.release=ReleaseManager(ws,tmp_path)
    return ws,key,root


def test_release_requires_acknowledgement_and_fresh_hashes(tmp_path):
    ws,key,root=prepared(tmp_path)
    ep,state,_=ws.release.prepare(key,4)
    rev=state.current(Stage.RELEASE)
    with pytest.raises(ValueError,match="warnings"):
        ws.release.approve(key,ep["version"],rev,"editor",False)
    ws.release.approve(key,ep["version"],rev,"editor",True)
    assert ws.release.readiness(key)[0]
    (root/"test.mp3").write_text("changed")
    assert not ws.release.readiness(key)[0]


def test_changed_artifact_blocks_approval(tmp_path):
    ws,key,root=prepared(tmp_path)
    ep,state,_=ws.release.prepare(key,4)
    (root/"test.mp3").write_text("changed")
    with pytest.raises(ValueError,match="changed"):
        ws.release.approve(key,ep["version"],state.current(Stage.RELEASE),"editor",True)
    assert not ws.store.get(key)[1].release_approved


def test_new_script_invalidates_release(tmp_path):
    ws,key,_=prepared(tmp_path)
    ep,state,_=ws.release.prepare(key,4)
    ws.release.approve(key,ep["version"],state.current(Stage.RELEASE),"editor",True)
    ws.store.revise(key,Stage.SCRIPT,{"transcript":"Changed"},ep["version"]+1)
    assert not ws.release.readiness(key)[0]
    assert ws.store.get(key)[1].current(Stage.RELEASE) is None
