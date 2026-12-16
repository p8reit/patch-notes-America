import asyncio
import pytest
from app.editorial_workspace import Workspace
from app.editorial_workflow import Stage
from app.editorial_render import RenderWorker, prepare_submission

HOST={"id":"a"*32,"name":"Wade Mercer","voice":"wade","reference_audio_path":"voices/ref.wav"}
SCRIPT={"transcript":"The report.","cold_open":"Welcome.","image_prompt":"Blueprint","host":"Wade Mercer"}

def approved(ws):
    key=ws.store.create("Test")[0]["id"]
    _,state,_=ws.store.revise(key,Stage.RESEARCH,{"facts":"Report"},0)
    ws.store.approve(key,Stage.RESEARCH,state.current(Stage.RESEARCH),"editor",1)
    _,state,_=ws.store.revise(key,Stage.SCRIPT,SCRIPT,2)
    ws.store.approve(key,Stage.SCRIPT,state.current(Stage.SCRIPT),"editor",3)
    return key

def test_missing_reference_fails_closed(tmp_path):
    ws=Workspace(tmp_path)
    key=approved(ws)
    with pytest.raises(ValueError,match="reference"):
        prepare_submission(*ws.store.get(key),[HOST],lambda _:False)

def test_submit_once_and_track(tmp_path,monkeypatch):
    ws=Workspace(tmp_path)
    key=approved(ws)
    monkeypatch.setattr(ws.verification,"ready",lambda *_:True)
    calls=[]
    async def exercise():
        async def submit(**kwargs):
            calls.append(kwargs)
            return {"job_id":"job-1"}
        async def status(job):
            return {"status":"complete","progress":{"complete":2,"total":2}}
        worker=RenderWorker(tmp_path/"render.sqlite3",ws,submit,status,lambda:[HOST],lambda _:True,asyncio.get_running_loop())
        assert not await asyncio.to_thread(worker.tick)
        worker.configure(True)
        assert await asyncio.to_thread(worker.tick)
        assert not await asyncio.to_thread(worker.tick)
        await asyncio.to_thread(worker.refresh)
        assert worker.records(key)[0]["status"]=="complete"
        assert calls[0]["script"]==SCRIPT["transcript"]
        assert calls[0]["intro_lines"]==SCRIPT["cold_open"]
        assert len(calls)==1
    asyncio.run(exercise())

def test_uncertain_submission_never_retries(tmp_path,monkeypatch):
    ws=Workspace(tmp_path)
    key=approved(ws)
    monkeypatch.setattr(ws.verification,"ready",lambda *_:True)
    async def exercise():
        async def submit(**kwargs):
            raise RuntimeError("response lost")
        worker=RenderWorker(tmp_path/"render.sqlite3",ws,submit,None,lambda:[HOST],lambda _:True,asyncio.get_running_loop())
        worker.configure(True)
        assert await asyncio.to_thread(worker.tick)
        assert worker.records(key)[0]["status"]=="uncertain"
        assert not await asyncio.to_thread(worker.tick)
    asyncio.run(exercise())
