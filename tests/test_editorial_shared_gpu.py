import asyncio
from contextlib import asynccontextmanager

import pytest

from app import gpu, production_queue
from app.editorial_shared_gpu import SharedGPUWriter


def test_editorial_waits_behind_audio_and_releases_lease(monkeypatch):
    monkeypatch.setattr(gpu, "enabled", True)
    events = []

    @asynccontextmanager
    async def lease(kind, _preset=None):
        events.append("load:" + kind)
        try:
            yield
        finally:
            events.append("unload:" + kind)

    monkeypatch.setattr(gpu, "_model_lease", lease)

    async def exercise():
        writer = SharedGPUWriter("test", "http://ollama:11434/api/chat")
        async def request(prompt):
            assert production_queue.scheduler().snapshot()["active"]["kind"] == "editorial"
            events.append(prompt)
            return "draft"
        monkeypatch.setattr(writer, "request", request)
        async with production_queue.turn("audio"):
            work = asyncio.create_task(asyncio.to_thread(writer, "research"))
            for _ in range(100):
                if production_queue.scheduler().snapshot()["waiting"]:
                    break
                await asyncio.sleep(0.01)
            assert production_queue.scheduler().snapshot()["waiting"][0]["kind"] == "editorial"
            assert not events
        assert await asyncio.wait_for(work, 2) == "draft"
        await writer.close()
        assert not production_queue.scheduler().waiting
        assert events == ["load:planner", "research", "unload:planner"]

    asyncio.run(exercise())


def test_shutdown_drains_and_rejects_new_requests(monkeypatch):
    monkeypatch.setattr(gpu, "enabled", True)
    @asynccontextmanager
    async def lease(kind, _preset=None):
        yield
    monkeypatch.setattr(gpu, "_model_lease", lease)

    async def exercise():
        writer = SharedGPUWriter("test", "http://ollama:11434/api/chat")
        entered, release = asyncio.Event(), asyncio.Event()
        async def request(prompt):
            entered.set()
            await release.wait()
            return "draft"
        monkeypatch.setattr(writer, "request", request)
        work = asyncio.create_task(asyncio.to_thread(writer, "script"))
        await asyncio.wait_for(entered.wait(), 2)
        closing = asyncio.create_task(writer.close())
        await asyncio.sleep(0)
        with pytest.raises(ValueError, match="shutting down"):
            await asyncio.to_thread(writer, "new")
        assert not closing.done()
        release.set()
        assert await asyncio.wait_for(work, 2) == "draft"
        await asyncio.wait_for(closing, 2)

    asyncio.run(exercise())


def test_requires_handoff_and_worker_thread(monkeypatch):
    monkeypatch.setattr(gpu, "enabled", False)
    async def exercise():
        writer = SharedGPUWriter("test", "http://ollama:11434/api/chat")
        with pytest.raises(RuntimeError, match="event loop"):
            writer("invalid")
        with pytest.raises(ValueError, match="GPU_MODEL_HANDOFF"):
            await asyncio.to_thread(writer, "invalid")
        await writer.close()
    asyncio.run(exercise())


def test_structured_request_uses_shared_lease(monkeypatch):
    monkeypatch.setattr(gpu, "enabled", True)
    events = []
    @asynccontextmanager
    async def lease(kind, _preset=None):
        events.append(kind)
        yield
        events.append("released")
    monkeypatch.setattr(gpu, "_model_lease", lease)
    async def exercise():
        writer = SharedGPUWriter("test", "http://ollama:11434/api/chat")
        schema = {"type": "object"}
        async def request(prompt, supplied):
            assert supplied == schema
            assert production_queue.scheduler().snapshot()["active"]["kind"] == "editorial"
            return "{}"
        monkeypatch.setattr(writer, "request", request)
        assert await asyncio.to_thread(writer.structured, "research", schema) == "{}"
        await writer.close()
        assert events == ["planner", "released"]
    asyncio.run(exercise())
