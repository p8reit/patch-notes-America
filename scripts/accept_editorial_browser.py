"""Opt-in offline Chromium acceptance for the unpublished editorial release."""
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import json
import shutil
import subprocess
import threading
from types import SimpleNamespace

from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

from app.editorial_audio_qa import digest
from app.editorial_qa_worker import QAWorker
from app.editorial_release import ReleaseManager
from app.editorial_workflow import Stage
from app.editorial_workspace import Workspace, handler_for


@contextmanager
def _serve(ws):
    with ThreadingHTTPServer(("127.0.0.1", 0), None) as server:
        port = server.server_port
        server.RequestHandlerClass = handler_for(ws, port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{port}/"
        finally:
            server.shutdown()
            thread.join(5)


def _render_fixture(output, revision):
    # Supply a completed link with real media and a deliberate silence warning.
    folder = output / "fixture"
    folder.mkdir(parents=True)
    wav = folder / "speech.wav"
    mp3 = folder / "episode.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    r"aevalsrc=0.2*sin(2*PI*220*t)*(lt(t\,1)+gte(t\,3)):s=24000:d=4",
                    wav, mp3], check=True, timeout=20)
    shutil.copyfile(wav, folder / "normalized.wav")
    chunks = [{"number": 1, "status": "complete", "output": wav.name,
               "normalized_output": "normalized.wav"}]
    job = {"id": folder.name, "title": "Review", "status": "complete",
           "chunks": chunks, "intro": {"lines": "Welcome."}}
    metadata = {"episode": folder.name, "title": "Review", "duration": 4, "utterances": chunks}
    (folder / "job.json").write_text(json.dumps(job))
    (folder / "metadata.json").write_text(json.dumps(metadata))
    (folder / "script.txt").write_text("One report exists.")
    (folder / "intro-lines.txt").write_text("Welcome.")
    return {"job_id": folder.name, "revision": revision.number, "digest": revision.digest,
            "status": "complete", "detail": ""}, mp3


def _form(page, action):
    return page.locator(f'form:has(input[name=action][value="{action}"])')


def test_editorial_release(tmp_path):
    def reviewer(prompt):
        return '{"findings":[]}'

    reviewer.model = "offline"
    ws = Workspace(tmp_path / "lab", reviewer)
    key = ws.store.create("Review")[0]["id"]
    _, state, _ = ws.store.revise(key, Stage.RESEARCH, {"facts": "One report exists."}, 0)
    ws.store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "tester", 1)
    draft = {"transcript": "One report exists.", "cold_open": "Welcome.",
             "description": "Report summary", "image_prompt": "Studio"}
    _, state, _ = ws.store.revise(key, Stage.SCRIPT, draft, 2)
    ws.verification.configure(True)
    assert ws.verification.tick()
    links = []
    output = tmp_path / "output"
    ws.render = SimpleNamespace(enabled=lambda: False, records=lambda _: links)
    ws.qa = QAWorker(tmp_path / "qa.sqlite3", ws, output, lambda d: (d["transcript"], d["cold_open"]))
    ws.release = ReleaseManager(ws, output)

    with _serve(ws) as base, sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        except PlaywrightError as exc:
            if "error while loading shared libraries" in str(exc):
                raise RuntimeError(
                    "Missing Chromium system libraries. In your active WSL virtual environment run "
                    "python -m playwright install --with-deps chromium, then rerun the test."
                ) from exc
            raise
        page = browser.new_page()
        page.set_default_timeout(5000)
        url = base + "?episode=" + key
        page.goto(url)
        approve = _form(page, "approve").filter(has_text="Approve script")
        approve.locator("[name=confirm]").check()
        approve.locator("button").click()
        assert ws.store.get(key)[1].approved(Stage.SCRIPT)
        link, mp3 = _render_fixture(output, state.current(Stage.SCRIPT))
        original = digest(mp3)
        links.append(link)
        prepare = _form(page, "prepare_release").locator("button")
        prepare.click()
        expect(page.get_by_text("Successful audio QA required", exact=False)).to_be_visible()
        assert ws.qa.tick()
        page.goto(url)
        prepare.click()
        expect(page.get_by_text("Exact release package", exact=True)).to_be_visible()
        package = json.loads(page.locator("details[open] pre").filter(has_text=original).first.inner_text())
        assert package["qa"]["artifacts"][mp3.name] == original
        release = _form(page, "approve_release")
        release.locator("[name=confirm]").check()
        release.locator("button").click()
        expect(release.locator("[name=warnings]")).to_be_focused()
        assert not ws.release.readiness(key)[0]
        stale = browser.new_page()
        stale.goto(url)
        release.locator("[name=warnings]").check()
        release.locator("button").click()
        expect(page.get_by_text("Approved package; not published", exact=True)).to_be_visible()
        assert ws.release.readiness(key)[0]
        # Replacement after approval must immediately remove readiness.
        saved = mp3.read_bytes()
        mp3.write_bytes(b"substituted media")
        page.reload()
        expect(page.get_by_text("Release artifact changed: episode.mp3", exact=True)).to_be_visible()
        assert not ws.release.readiness(key)[0]
        mp3.write_bytes(saved)
        page.reload()
        assert ws.release.readiness(key)[0]
        edit = _form(page, "revise").filter(has_text="Script JSON")
        edit.locator("textarea").fill(json.dumps({**draft, "transcript": "Updated report."}))
        edit.locator("button").click()
        expect(page.get_by_text("Exact release package", exact=True)).to_have_count(0)
        old = _form(stale, "approve_release")
        old.locator("[name=confirm]").check()
        old.locator("[name=warnings]").check()
        with stale.expect_response(lambda r: r.request.method == "POST") as response:
            old.locator("button").click()
        assert response.value.status == 400
        assert not ws.store.get(key)[1].approved(Stage.SCRIPT)
        assert not ws.release.readiness(key)[0]
        assert digest(mp3) == original
        browser.close()
