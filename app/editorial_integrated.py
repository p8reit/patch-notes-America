"""Explicit opt-in ASGI entry point for the editorial lab and production studio.

Default app.main:app startup is unchanged. Use one process per GPU and
editorial data directory. No new public route or Compose exposure.
"""
import asyncio
from contextlib import asynccontextmanager
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
from threading import Thread

from app import gpu
from app.editorial_shared_gpu import SharedGPUWriter
from app.editorial_workspace import Workspace, handler_for
from app.editorial_render import RenderWorker
from app.editorial_qa_worker import QAWorker
from app.editorial_release import ReleaseManager
from app.editorial_reconcile import find_matches


class EditorialServer(ThreadingHTTPServer):
    # Join local request handlers during shutdown; inference is drained first.
    daemon_threads = False

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(30)
        return sock, address


@asynccontextmanager
async def editorial_runtime(root, port, model, url):
    if not gpu.enabled:
        raise RuntimeError("Integrated editorial mode requires GPU_MODEL_HANDOFF=true")
    if not 1024 <= port <= 65535:
        raise ValueError("Choose an unprivileged editorial lab port")
    writer = SharedGPUWriter(model, url)
    workspace = Workspace(root, writer)
    from app import main
    workspace.render = RenderWorker(root / 'render.sqlite3', workspace,
                                    main.create_generation_job, main.generation_job_status,
                                    main.load_host_profiles, lambda host: main.reference_path(host).is_file(),
                                    asyncio.get_running_loop())
    def canonicalize(script):
        text=main.remove_accidental_transcript_repetition(script["transcript"])
        return main.clean_script(text),main.clean_script(main.remove_intro_episode_overlap(script["cold_open"],text))
    workspace.render.reconcile = lambda request,created: find_matches(main.OUTPUT_DIR,request,created,canonicalize)
    workspace.qa = QAWorker(root / "qa.sqlite3",workspace,main.OUTPUT_DIR,canonicalize)
    workspace.release = ReleaseManager(workspace,main.OUTPUT_DIR)
    workers = (workspace.discovery, workspace.selection, workspace.evidence,
               workspace.research, workspace.queue, workspace.feedback, workspace.preview, workspace.test_episode, workspace.verification, workspace.render, workspace.qa)
    threads = []
    with EditorialServer(("127.0.0.1", port), handler_for(workspace, port)) as server:
        listener = Thread(target=server.serve_forever, daemon=True, name="editorial-http")
        listener.start()
        try:
            for worker in workers:
                threads.append(worker.start())
            yield workspace
        finally:
            for worker in workers:
                worker.stop.set()
            await asyncio.to_thread(server.shutdown)
            await writer.close()
            for thread in threads:
                await asyncio.to_thread(thread.join)
            await asyncio.to_thread(listener.join)
            # server_close joins request threads and must not block the event loop.
            await asyncio.to_thread(server.server_close)


def create_app():
    """Uvicorn factory, deliberately not imported by the normal app entry point."""
    from app import main

    @asynccontextmanager
    async def lifespan(app):
        root = Path(os.getenv("EDITORIAL_DATA_DIR", str(main.DATA_DIR / "editorial")))
        port = int(os.getenv("EDITORIAL_LAB_PORT", "8095"))
        if not gpu.enabled:
            raise RuntimeError("Integrated editorial mode requires GPU_MODEL_HANDOFF=true")
        # Existing recovery ordering is established before editorial admission.
        async with main.studio_lifespan(app):
            async with editorial_runtime(root, port, main.LOCAL_AI_MODEL, main.LOCAL_AI_URL) as workspace:
                app.state.editorial = workspace
                try:
                    yield
                finally:
                    app.state.editorial = None

    from app.story_desk import router
    if not any(getattr(route, "path", None) == "/stories" for route in main.app.routes):
        main.app.include_router(router)
    main.app.router.lifespan_context = lifespan
    return main.app
