"""Operator-only discovery and research surface for the integrated Studio."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from app.script_desk import desk_action, desk_state
from app.editorial_research import validate_dossier
from app.editorial_scheduler import EASTERN
from app.editorial_story_candidates import related_pairs
from app.editorial_workflow import Stage
from app.editorial_workspace import Workspace

router = APIRouter(prefix="/stories")
FAILED = {"failed", "interrupted"}
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
           "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
           "Content-Security-Policy": "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"}


def _workspace(request: Request) -> Workspace:
    host = request.headers.get("host", "")
    if (not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", host)
            or request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none")
            or (request.method == "POST" and request.headers.get("origin") != f"{request.url.scheme}://{host}")):
        raise HTTPException(403, "Open Story desk directly from local Studio.")
    ws = getattr(request.app.state, "editorial", None)
    if not ws:
        raise HTTPException(503, "Story desk is starting. Try again shortly.")
    return ws


def _token(ws: Workspace) -> str:
    # Never hand the general lab token to the production UI.
    return hmac.new(ws.token.encode(), b"story-desk-v1", hashlib.sha256).hexdigest()


def _eligible(item: dict, now: datetime) -> bool:
    p = item["payload"]
    try:
        stamp = datetime.fromisoformat(p.get("published_at") or item["first_seen"])
        u = urlsplit(p["url"])
        return bool(item["status"] == "new" and u.scheme == "https" and u.hostname
                    and not (u.username or u.password or u.fragment) and u.port in (None, 443)
                    and now - timedelta(days=14) <= stamp <= now + timedelta(days=1))
    except (ValueError, TypeError):
        return False


def _select(ws: Workspace, data: dict) -> None:
    """Human choice only. Recheck both visible versions under one write lock."""
    ids = [data["anchor"], data["partner"]]
    if not ws.writer or not ws.evidence.enabled() or not ws.research.enabled():
        raise ValueError("Enable evidence and research workers with a local model first.")
    if ids[0] == ids[1] or data["confirmed"] is not True:
        raise ValueError("Confirm that both articles cover the same story.")
    now = datetime.now(timezone.utc)
    with ws.inbox.transaction(True) as conn:
        selected = []
        for key in ids:
            row = conn.execute("SELECT * FROM candidate WHERE id=?", (key,)).fetchone()
            if not row or row["version"] != data["versions"][key] or not _eligible(ws.inbox._record(row), now):
                raise ValueError("This selection changed. Refresh to see current stories.")
            selected.append(ws.inbox._record(row)["payload"])
        if len({urlsplit(p["url"]).hostname for p in selected}) != 2:
            raise ValueError("Choose articles from different websites.")
        if len(selected[0]["title"].strip()) > 500:
            raise ValueError("Lead headline too long. Use the other article as the lead.")
        if any(set(ids).intersection(json.loads(row[0])) for row in conn.execute("SELECT members FROM story_selection_run")):
            raise ValueError("Already selected. Open Research to resume.")
        conn.execute("INSERT INTO story_selection_run(day,anchor,members) VALUES (?,?,?)",
                     (now.astimezone(EASTERN).date().isoformat(), ids[0], json.dumps(ids)))
        conn.executemany("UPDATE candidate SET status='selected',version=version+1 WHERE id=?", [(i,) for i in ids])


def _runs(ws: Workspace) -> list[dict]:
    with ws.inbox.transaction() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM story_selection_run ORDER BY rowid DESC")]


def _research(ws: Workspace, selected: str, items: dict) -> list[dict]:
    jobs = {j["origin"]: j for j in ws.research.history()}
    evidence = ws.evidence.records()
    writing = {j["episode"]:j["status"] for j in ws.queue.list() if j["status"] in ("queued","running")}
    results = []
    for run in _runs(ws):
        key = run["anchor"]
        ids = json.loads(run["members"])
        job = jobs.get("story:" + key, {})
        state = job.get("status", "collecting")
        sources = []
        for i in ids:
            record = evidence.get(i, {})
            source = {"id": i, "status": record.get("status", "queued"),
                      "title": items[i]["payload"]["title"], "url": items[i]["payload"]["url"]}
            if selected == key and record.get("source"):
                source["excerpt"] = json.loads(record["source"])["excerpt"]
            sources.append(source)
        if not job and any(s["status"] in FAILED for s in sources):
            state = "source failed"
        if not job and any(items[i]["status"] != "selected" for i in ids):
            continue
        result = {"id": key, "title": items[key]["payload"]["title"], "status": state}
        if selected == key:
            result["articles"] = sources
        if job.get("episode"):
            episode, workflow, payloads = ws.store.get(job["episode"])
            rev = workflow.current(Stage.RESEARCH)
            if rev:
                feedback = ws.feedback.records(episode["id"])
                pending = any(f["stage"] == "research" and f["status"] in ("queued", "running") for f in feedback)
                approved = workflow.approved(Stage.RESEARCH)
                if approved:
                    result["scriptStatus"] = (
                        "Script approved" if workflow.approved(Stage.SCRIPT) else
                        "Open draft" if workflow.current(Stage.SCRIPT) else
                        "Writing" if writing.get(episode["id"]) == "running" else
                        "Scheduled" if episode["id"] in writing else "Ready to write")
                result["status"] = "revising" if pending else "approved" if approved else "review"
                if selected == key:
                    result.update(episode=episode["id"], version=episode["version"], revision=rev.number,
                                  digest=rev.digest, document=payloads["research"],
                                  feedback=[{k: f[k] for k in ("status", "feedback")} for f in feedback
                                            if f["stage"] == "research"][:5])
        results.append(result)
    return results


def _snapshot(ws: Workspace, selected: str, catalog: bool) -> dict:
    items = {i["id"]: i for i in ws.inbox.list()}
    history = ws.discovery.history()
    last = history[0] if history else {}
    feeds = ws.discovery.policy()["feeds"]
    info = {"token": _token(ws), "research": _research(ws, selected, items),
            "autoWrite": bool(ws.queue.policy()["enabled"]),
            "workers": bool(ws.writer and ws.evidence.enabled() and ws.research.enabled()),
            "auto": bool(ws.selection.policy()["enabled"]), "feeds": len(feeds),
            "scan": {k: last.get(k) for k in ("day", "count", "status")}}
    if last.get("detail"):
        try:
            reports = json.loads(last["detail"])["feeds"]
            info["scan"]["issues"] = [f"{row['source']} ({row['status']})" for row in reports
                                      if row["status"] in ("failed", "empty")]
        except (TypeError, KeyError, ValueError):
            pass  # Older runs can have plain text diagnostics.
    if catalog:
        now = datetime.now(timezone.utc)
        current = [item for item in items.values() if _eligible(item, now)]
        current.sort(key=lambda x: x["payload"].get("published_at") or x["first_seen"], reverse=True)
        info["items"] = [dict(x["payload"], version=x["version"]) for x in current[:1000]]
        info["pairs"] = [[x["id"] for x in p["members"]] for p in related_pairs(current, limit=40)]
    return info


@router.get("")
def page(request: Request) -> FileResponse:
    _workspace(request)
    return FileResponse(Path(__file__).parent / "templates" / "stories.html", headers=HEADERS)


@router.get("/state")
def state(request: Request, selected: str = "", catalog: bool = True) -> JSONResponse:
    ws = _workspace(request)
    if request.headers.get("x-studio") != "stories":
        raise HTTPException(403)
    return JSONResponse(_snapshot(ws, selected, catalog), headers=HEADERS)


@router.post("/action")
def action(request: Request, data: dict) -> JSONResponse:
    ws = _workspace(request)
    if not hmac.compare_digest(request.headers.get("x-story-token", "").encode(), _token(ws).encode()):
        raise HTTPException(403, "Session changed. Refresh before trying again.")
    try:
        with ws.mutation_lock:
            command = data["action"]
            fields = {"token": ws.token, "action": command}
            if command == "select":
                _select(ws, data)
                return JSONResponse({"ok": True}, headers=HEADERS)
            if command == "discovery_now":
                pass
            elif command in ("retry_evidence", "retry_research"):
                run = next(r for r in _runs(ws) if r["anchor"] == data["anchor"])
                if command == "retry_research":
                    fields["origin"] = "story:" + run["anchor"]
                else:
                    if data["id"] not in json.loads(run["members"]):
                        raise ValueError("Choose a source for this story.")
                    fields["id"] = data["id"]
            elif command in ("feedback", "approve"):
                job = next(j for j in ws.research.history() if j["origin"] == "story:" + data["anchor"])
                episode, workflow, payloads = ws.store.get(job["episode"])
                rev = workflow.current(Stage.RESEARCH)
                if (not rev or workflow.approved(Stage.RESEARCH) or episode["version"] != data["version"]
                        or rev.digest != data["digest"] or rev.number != data["revision"]):
                    raise ValueError("Research changed. Refresh and review the current revision.")
                fields.update(id=episode["id"], stage="research", version=str(episode["version"]),
                              digest=rev.digest, revision=str(rev.number))
                if command == "approve":
                    validate_dossier(payloads["research"])
                    if data["confirmed"] is not True:
                        raise ValueError("Confirm this research revision first.")
                    fields["confirm"] = "yes"
                else:
                    fields["feedback"] = data["feedback"]
            else:
                raise ValueError("Unsupported story action.")
            ws.apply(fields)
    except (StopIteration, KeyError, TypeError, AttributeError):
        raise HTTPException(400, "Incomplete request. Refresh and try again.") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return JSONResponse({"ok": True}, headers=HEADERS)


@router.get("/script/{anchor}")
def script_page(request: Request, anchor: str) -> FileResponse:
    _workspace(request)
    return FileResponse(Path(__file__).parent / "templates" / "script.html", headers=HEADERS)


@router.get("/script/{anchor}/state")
def script_state(request: Request, anchor: str, full: bool = True) -> JSONResponse:
    ws = _workspace(request)
    if request.headers.get("x-studio") != "stories":
        raise HTTPException(403)
    try:
        result = desk_state(ws, anchor, full=full)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return JSONResponse(dict(result, token=_token(ws)), headers=HEADERS)


@router.post("/script/{anchor}/action")
def script_action(request: Request, anchor: str, data: dict) -> JSONResponse:
    ws = _workspace(request)
    if not hmac.compare_digest(request.headers.get("x-story-token", "").encode(), _token(ws).encode()):
        raise HTTPException(403, "Session changed. Reload and try again.")
    try:
        desk_action(ws, dict(data, anchor=anchor))
    except (KeyError, TypeError, AttributeError):
        raise HTTPException(400, "Incomplete request. Refresh and try again.") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return JSONResponse({"ok": True}, headers=HEADERS)
