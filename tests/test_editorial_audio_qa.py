import json
import wave
import pytest
from app.editorial_audio_qa import inspect_render
from app.editorial_store import EditorialStore
from app.editorial_workflow import Stage


def fixture(tmp_path):
    store=EditorialStore(tmp_path/"editorial.sqlite3")
    store.initialize()
    key=store.create("Test")[0]["id"]
    _,state,_=store.revise(key,Stage.RESEARCH,{"facts":"Test"},0)
    store.approve(key,Stage.RESEARCH,state.current(Stage.RESEARCH),"editor",1)
    _,state,_=store.revise(key,Stage.SCRIPT,{"transcript":"Report.","cold_open":"Welcome."},2)
    episode,state,payloads=store.approve(key,Stage.SCRIPT,state.current(Stage.SCRIPT),"editor",3)
    rev=state.current(Stage.SCRIPT)
    root=tmp_path/"job-1"
    root.mkdir()
    for name in ("raw.wav","normalized.wav"):
        with wave.open(str(root/name),"wb") as wav:
            wav.setparams((1,2,24000,0,"NONE","not compressed"))
            wav.writeframes(b"\x01\x00"*240)
    chunks=[{"number":1,"status":"complete","output":"raw.wav","normalized_output":"normalized.wav"}]
    (root/"job.json").write_text(json.dumps({"id":"job-1","status":"complete","title":"Test","chunks":chunks,"intro":{"lines":"Welcome."}}))
    (root/"metadata.json").write_text(json.dumps({"episode":"job-1","title":"Test","duration":1,"utterances":chunks}))
    (root/"script.txt").write_text("Report.")
    (root/"intro-lines.txt").write_text("Welcome.")
    (root/"test.mp3").write_bytes(b"fixture")
    link={"job_id":"job-1","revision":rev.number,"digest":rev.digest}
    return link,episode,state,payloads


def probe(_):
    return {"duration":1,"mean_db":-18,"peak_db":-2,"silences":[]}


def canonicalize(doc):
    return doc["transcript"],doc["cold_open"]


def test_qa_hashes_artifacts(tmp_path):
    args=fixture(tmp_path)
    report=inspect_render(tmp_path,*args,canonicalize,probe)
    assert report["status"]=="reviewed"
    assert report["chunk_count"]==1
    assert len(report["artifacts"]["test.mp3"])==64


def test_qa_rejects_changed_text(tmp_path):
    args=fixture(tmp_path)
    (tmp_path/"job-1/script.txt").write_text("Different.")
    with pytest.raises(ValueError,match="transcript"):
        inspect_render(tmp_path,*args,canonicalize,probe)


def test_qa_rejects_duration_mismatch(tmp_path):
    args=fixture(tmp_path)
    with pytest.raises(ValueError,match="duration"):
        inspect_render(tmp_path,*args,canonicalize,lambda p:{**probe(p),"duration":10})


def test_qa_rejects_missing_chunk(tmp_path):
    args=fixture(tmp_path)
    (tmp_path/"job-1/normalized.wav").unlink()
    with pytest.raises(ValueError,match="artifact"):
        inspect_render(tmp_path,*args,canonicalize,probe)
