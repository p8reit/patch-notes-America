"""Script editing for reviewed Story desk episodes. No render or release commands."""
from __future__ import annotations

from difflib import SequenceMatcher
import json
import re

from app.editorial_local_writer import load_policy
from app.editorial_script_quality import speaking_rate
from app.editorial_workflow import Stage
from app.editorial_workspace import Workspace

FIELDS = ("cold_open", "transcript", "description", "image_prompt")
ACTIVE = {"running", "queued"}


def _resolve(ws: Workspace, anchor: str) -> tuple:
    job = next((item for item in ws.research.history()
                if item["origin"] == "story:" + anchor and item["status"] == "completed"), None)
    if not job or ws.store.origin_for(job["episode"]) != "story:" + anchor:
        raise ValueError("Open a completed story from Research.")
    episode, workflow, payloads = ws.store.get(job["episode"])
    if not workflow.approved(Stage.RESEARCH):
        raise ValueError("Review and approve the current research in Story desk first.")
    return episode, workflow, payloads


def _changes(ws: Workspace, key: str, version: int) -> list:
    scripts = []
    for event in ws.store.history(key):
        if event["version"] > version or event["kind"] != "revision":
            continue
        if event["stage"] == "research":
            scripts.clear()
        elif event["stage"] == "script":
            scripts.append(json.loads(event["payload"]))
    if len(scripts) < 2:
        return []
    changes = []
    for name in FIELDS:
        old, new = (s.get(name, "").splitlines() for s in scripts[-2:])
        for tag, a, b, c, d in SequenceMatcher(None, old, new).get_opcodes():
            if tag != "equal":
                changes.append({"field": name, "before": "\n".join(old[a:b]), "after": "\n".join(new[c:d])})
    return changes


def _review(ws: Workspace, key: str, rev, research_digest: str) -> dict:
    if not rev:
        return {"status": "none"}
    row = next((r for r in ws.verification.records()
                if r["episode"] == key and r["revision"] == rev.number), None)
    if not row:
        return {"status": "pending" if ws.verification.enabled() and ws.writer else "offline"}
    if row["status"] == "running":
        live = ws.verification.progress(key, rev.number)
        return {"status": "running", **({"progress": live} if live else {})}
    if row["status"] == "failed":
        # Only expose fixed descriptions. Exceptions can contain private model input.
        detail = row.get("detail") or ""
        if "contradiction requires a supplied evidence passage ID" in detail:
            reason = ("The reviewer flagged a possible contradiction without a valid source "
                      "passage. Studio could not confirm the conflict.")
        elif "Quoted script sentence belongs to another passage" in detail:
            reason = "The reviewer linked a quotation to the wrong script passage."
        elif detail.startswith("Long draft"):
            reason = "Studio could not finish expanding the draft to the requested length."
        elif "Local model output incomplete (length limit" in detail:
            reason = "The reviewer reached its token limit. The review is incomplete and cannot be approved."
        elif "Ollama" in detail:
            reason = "The local model request failed. Check Ollama before retrying."
        else:
            reason = "The review did not finish. Studio has no valid report for this revision."
        return {"status": "failed", "reason": reason}
    if row["status"] == "interrupted":
        return {"status": row["status"]}
    try:
        report = json.loads(row["report"])
        if (report["script_digest"] != rev.digest or report["script_revision"] != rev.number
                or report["research_digest"] != research_digest or report["status"] != row["status"]):
            return {"status": "stale"}
        findings = report["passes"][-1]["findings"]
        if not isinstance(findings, list) or not all(isinstance(f, dict) and
                f.get("severity") in ("blocking", "advisory") for f in findings):
            return {"status": "stale"}
        status = "attention" if any(f["severity"] == "blocking" for f in findings) else row["status"]
        return {"status": status, "findings": findings, "passes": len(report["passes"])}
    except (TypeError, KeyError, IndexError, ValueError):
        return {"status": "stale"}


def desk_state(ws: Workspace, anchor: str, *, full: bool = True) -> dict:
    episode, state, payloads = _resolve(ws, anchor)
    key = episode["id"]
    research = state.current(Stage.RESEARCH)
    rev = state.current(Stage.SCRIPT)
    writing = next((j for j in ws.queue.list() if j["episode"] == key
                    and (j["status"] in ACTIVE or j["version"] == episode["version"])), None)
    feedback = [f for f in ws.feedback.records(key) if f["stage"] == "script"]
    failure = feedback[0].get("detail", "") if feedback else ""
    if not re.fullmatch(r"Local Ollama HTTP [45][0-9]{2}", failure):
        failure = ""
    policy = load_policy()
    script = payloads.get("script", {})
    host = script.get("host", policy["default_host"])
    result = {
        "title": episode["title"], "episode": key, "version": episode["version"],
        "research": research.digest, "revision": rev.number if rev else 0,
        "digest": rev.digest if rev else "", "approved": state.approved(Stage.SCRIPT),
        "autoWrite": bool(ws.queue.policy()["enabled"]), "autoRender": bool(ws.render and ws.render.enabled()),
        "writer": bool(ws.writer), "verifier": ws.verification.enabled(),
        "writing": {k: writing[k] for k in ("status", "due", "minutes", "id")} if writing else {},
        "pending": ws.feedback.pending(key),
        "feedbackFailure": failure,
        "feedback": [{k: f[k] for k in ("status", "feedback")} for f in feedback[:4]],
        "check": _review(ws, key, rev, research.digest),
        "host": host, "format": script.get("format", "hotfix"),
        "minutes": script.get("target_minutes") or (writing or ws.queue.policy())["minutes"],
    }
    if full:
        result.update(document=payloads["research"], script={k: script.get(k, "") for k in FIELDS},
                      changes=_changes(ws, key, episode["version"]) if rev else [],
                      rates={i: speaking_rate({"host": host, "target_minutes": i}, policy)
                             for i in range(2, 61)})
    return result


def _duration(data: dict) -> int:
    value = data.get("minutes")
    if type(value) is not int or not 2 <= value <= 60:
        raise ValueError("Choose a whole number of minutes from 2 to 60.")
    return value


def _save(ws: Workspace, current: dict, data: dict) -> None:
    episode, workflow, payloads = _resolve(ws, data["anchor"])
    if episode["version"] != current["version"]:
        raise ValueError("This episode changed. Refresh before saving.")
    previous = payloads.get("script", {})
    draft = previous.copy()
    for field in FIELDS:
        text = data["script"][field]
        if not isinstance(text, str) or not text.strip() or len(text) > (2000 if field == "image_prompt" else 100000):
            raise ValueError("Fill in all script fields. Artwork notes must fit within 2,000 characters.")
        draft[field] = text.strip()
    if previous and all(previous.get(k) == draft[k] for k in FIELDS):
        raise ValueError("Make a change before saving a revision.")
    policy = load_policy()
    if not previous:
        draft.update(host=current["host"], format="hotfix", target_minutes=_duration(data),
                     generation={"model": "manual", "policy_version": policy["version"],
                                 "research_digest": workflow.current(Stage.RESEARCH).digest})
    draft.pop("editor_feedback", None)
    draft.pop("verification_corrected", None)
    words = len((draft["cold_open"] + " " + draft["transcript"]).split())
    draft.update(word_count=words, estimated_runtime_minutes=round(words / speaking_rate(draft, policy), 2))
    ws.store.revise(episode["id"], Stage.SCRIPT, draft, current["version"])


def desk_action(ws: Workspace, data: dict) -> None:
    """Resolve the episode server-side and act only on the displayed revision."""
    with ws.mutation_lock:
        current = desk_state(ws, data["anchor"], full=False)
        if any(current[k] != data[k] for k in ("version", "research", "digest", "revision")):
            raise ValueError("A newer version exists. Review it before continuing.")
        if current["approved"] or current["pending"]:
            raise ValueError("Already approved or waiting for a revision. Refresh this story.")
        command = data["action"]
        job = current["writing"]
        status = job.get("status")
        fields = dict(token=ws.token, stage="script", id=current["episode"],
                      revision=str(current["revision"]), version=str(current["version"]), digest=current["digest"])
        if status == "running":
            raise ValueError("Writing is already in progress.")
        if command == "cancel":
            if status != "queued" or job["id"] != data["job"]:
                raise ValueError("This job is no longer queued.")
            ws.apply(dict(fields, action="cancel_job", job=job["id"]))
            return
        if command == "write" and not current["revision"]:
            ws.apply(dict(fields, action="schedule", minutes=str(_duration(data)), due=""))
            return
        if status == "queued":
            raise ValueError("Cancel the queued draft before saving your own.")
        report = current["check"]["status"]
        if report in ("pending", "running"):
            raise ValueError("Wait for verification to finish before changing the script.")
        if command == "save":
            _save(ws, current, data)
            return
        if not current["revision"]:
            raise ValueError("Write a draft first.")
        if command == "feedback":
            if not isinstance(data["feedback"], str):
                raise ValueError("Enter your revision request.")
            ws.apply(dict(fields, action="feedback", feedback=data["feedback"]))
        elif command == "retry":
            ws.apply(dict(fields, action="retry_verification"))
        elif command == "approve":
            if (data.get("confirmed") is not True or report != "reviewed" or not ws.verification.enabled()
                    or data.get("autoRender") is not current["autoRender"]):
                raise ValueError("Review the latest verification and explicitly confirm script approval.")
            ws.apply(dict(fields, action="approve", confirm="yes"))
        else:
            raise ValueError("Unsupported script action.")
