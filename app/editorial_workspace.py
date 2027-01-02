"""Local-only editorial browser workspace; no production routes or deployment changes."""
import argparse
import getpass
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit

from app.editorial_candidates import CandidateInbox
from app.editorial_research import validate_dossier
from app.editorial_store import EditorialStore, snapshot
from app.editorial_workflow import Stage, Revision, fingerprint
from app.editorial_local_writer import LocalWriter, generate_script, generate_research
from app.editorial_scheduler import WritingQueue, scheduled_time, EASTERN
from datetime import datetime
from app.editorial_discovery_worker import DiscoveryWorker
from app.editorial_evidence import EvidenceWorker
from app.editorial_story_selection import StorySelection
from app.editorial_story_rank import rank_stories
from app.editorial_research_worker import ResearchWorker
from app.editorial_verification_worker import VerificationWorker
from app.editorial_feedback import FeedbackQueue
from app.editorial_preview import PreviewWorker
from app.editorial_test_episode import TestEpisodeWorker
from threading import RLock

MAX_BODY = 2_000_000


def esc(value):
    return escape(str(value), quote=True)


def hidden(name, value):
    return f'<input type="hidden" name="{esc(name)}" value="{esc(value)}">'


def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2)


def feed_health_html(reports):
    if not reports:
        return ""
    h = ['<table style="width:100%;text-align:left;border-collapse:collapse"><thead><tr><th>Feed</th><th>Status</th><th>Parsed</th><th>Eligible</th><th>Added</th><th>ms</th></tr></thead><tbody>']
    for report in reports:
        name = f'{report["source"]} · {report["category"]}'
        h.append(f'<tr><td title="{esc(report["url"])}">{esc(name)}</td><td>{esc(report["status"])} · {esc(report["detail"])}</td>'
                 f'<td>{esc(report["parsed"])}</td><td>{esc(report["eligible"])}</td><td>{esc(report["added"])}</td><td>{esc(report["elapsed_ms"])}</td></tr>')
    h.append('</tbody></table>')
    return "".join(h)


def form(token, action, body):
    return f'<form method="post" action="/">{hidden("token", token)}{hidden("action", action)}{body}</form>'


class Workspace:
    def __init__(self, root: Path, writer=None):
        self.writer = writer
        self.store = EditorialStore(root / "editorial.sqlite3")
        self.inbox = CandidateInbox(root / "candidates.sqlite3")
        self.store.initialize()
        self.inbox.initialize()
        self.token = secrets.token_urlsafe(32)
        self.queue = WritingQueue(root / 'writing.sqlite3', self.store, writer)
        self.discovery = DiscoveryWorker(root / 'discovery.sqlite3', self.inbox)
        self.evidence = EvidenceWorker(root / 'evidence.sqlite3', self.inbox)
        self.selection = StorySelection(self.inbox)
        self.research = ResearchWorker(root / 'research.sqlite3', self.inbox, self.evidence, self.store, writer)
        self.verification = VerificationWorker(root / 'verification.sqlite3', self.store, writer)
        self.feedback = FeedbackQueue(root / 'feedback.sqlite3', self.store, writer)
        self.preview = PreviewWorker(root / 'preview.sqlite3', self.store, writer)
        self.test_episode = TestEpisodeWorker(root / 'test-episode.sqlite3', self.discovery, writer)
        self.mutation_lock = RLock()
        self.render = None
        self.qa = None
        self.release = None
        self.verification.skip_episode = self.feedback.pending

    def page(self, episode_id="", message="", submitted=None):
        h = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
             '<title>Patch Notes Editorial Lab</title><style>body{font:16px system-ui;background:#101827;color:#e5e7eb;margin:2rem auto;max-width:1100px;padding:0 1rem}section{background:#1c2839;padding:1rem;margin:1rem 0;border-radius:8px}input,textarea,button,select{font:inherit;padding:.5rem;margin:.3rem 0;max-width:100%;box-sizing:border-box}textarea{width:100%;background:#0f172a;color:#eee}a{color:#93c5fd}pre{white-space:pre-wrap;overflow-wrap:anywhere}button{cursor:pointer}nav{display:flex;flex-wrap:wrap;gap:1rem;padding:.8rem 0}section{scroll-margin-top:1rem}.progress{display:flex;flex-wrap:wrap;gap:.5rem;list-style:none;padding:0}.progress li{padding:.4rem .7rem;border:1px solid #65758b;border-radius:6px}.progress li[aria-current]{border-color:#93c5fd;background:#304765}.metric{display:inline-block;min-width:10rem;padding:.5rem}label{display:block}form{margin:.5rem 0}small{color:#b9c5d6}</style>',
             '<h1>Patch Notes America — Editorial Lab</h1><p>Research, editorial review and optional integrated audio production.</p>']
        h.append('<nav aria-label="Editorial navigation"><a href="#overview">Overview</a><a href="#test-episodes">Test episodes</a><a href="#schedule">Writing schedule</a><a href="#story-inbox">Research and feeds</a><a href="#episodes">Episodes</a></nav>')
        jobs = self.test_episode.records()
        active = [j for j in jobs if j["status"] in ("queued","discovering","collecting","researching","writing")]
        completed = sum(j["status"] == "completed" for j in jobs)
        h.append('<section id="overview"><h2>Editorial overview</h2><p>Last 20 test episodes · Refresh for current status.</p>')
        h.append(f'<p><span class="metric">Active tests: {len(active)}</span><span class="metric">Completed tests: {completed}</span><span class="metric">Configured feeds: {len(self.discovery.policy()["feeds"])}</span></p>')
        stages = (("queued","Queued"),("discovering","Discovery"),("collecting","Evidence"),("researching","Research"),("writing","Writing and review"),("completed","Complete"))
        for job in active:
            h.append(f'<p role="status">{esc(job["title"] or job["direction"] or "Automatic topic")} · {esc(job["status"])}</p><ol class="progress" aria-label="Test episode stages">')
            current = [key for key, _ in stages].index(job["status"])
            for index, (key, label) in enumerate(stages):
                marker = ' aria-current="step"' if index == current else ""
                prefix = "Done: " if index < current else "Current: " if index == current else "Pending: "
                h.append(f'<li{marker}>{prefix}{label}</li>')
            h.append('</ol>')
        h.append('</section>')
        if message:
            h.append(f'<p role="status">{esc(message)}</p>')
        h.append('<section id="test-episodes"><h2>Generate Test Episode</h2><p>One-off preview from saved feeds. No recurring policy changes, production revisions or approvals. Refresh to see progress.</p>')
        if self.writer is not None and self.discovery.policy()["feeds"]:
            h.append(form(self.token, "test_episode", '<label>Optional topic keywords<input name="direction" maxlength="300" placeholder="energy storage"></label><label>Target minutes<input type="number" name="minutes" min="2" max="30" value="5" required></label><button>Generate Test Episode</button>'))
        else:
            h.append('<p>Configure saved feeds and a local model first.</p>')
        for job in jobs:
            h.append(f'<details><summary>{esc(job["title"] or job["direction"] or "Automatic topic")} · {esc(job["status"])}</summary><p>{esc(job["detail"])}</p>')
            if job["status"] == "completed":
                h.append(form(self.token, "handoff_test", hidden("job", job["id"]) +
                              '<button>Open research in editorial review</button>'))
                h.append('<p>Imports research only. The preview remains separate; normal script and release approvals still apply.</p>')
                if (self.writer is not None and job["result"]
                        and json.loads(job["result"]).get("review") == "attention"):
                    h.append(form(self.token, "retry_test_review", hidden("job", job["id"]) +
                                  '<button>Re-review and correct saved draft</button>'))
                    h.append('<p>Uses this exact saved draft and research in a new test. No new discovery, initial writing or approvals.</p>')
            if (self.writer is not None and job["status"] in ("failed", "interrupted")
                    and job["research"] and not job["result"]):
                h.append(form(self.token, "retry_test_writing", hidden("job", job["id"]) +
                              '<button>Retry writing from saved research</button>'))
                h.append('<p>Queues a separate test using the original research. No new discovery or approvals.</p>')
            for field, label in (("research","Unapproved research"),("result","Preview script and consistency review")):
                if job[field]:
                    h.append(f'<h3>{label}</h3><pre>{esc(pretty(json.loads(job[field])))}</pre>')
            diagnostics = json.loads(job["diagnostics"])
            if diagnostics:
                h.append('<h3>Feed and article diagnostics</h3>')
                h.append(feed_health_html([d for d in diagnostics if d.get("kind") == "feed"]))
                other = [d for d in diagnostics if d.get("kind") != "feed"]
                if other:
                    h.append(f'<pre>{esc(pretty(other))}</pre>')
            h.append('</details>')
        h.append('</section>')
        h.append('<section id="schedule"><h2>Scheduled writing</h2><p>Times are Eastern. Refresh to see progress.</p>')
        checked = " checked" if self.verification.enabled() else ""
        h.append(form(self.token,"verification_policy",f'<label><input type="checkbox" name="enabled" value="yes"{checked}> Automatically review and correct scripts against approved research</label><button>Save verification policy</button>'))
        policy = self.queue.policy()
        checked = " checked" if policy["enabled"] else ""
        body = f'<label><input type="checkbox" name="enabled" value="yes"{checked}> Automatically schedule approved research</label>'
        body += '<fieldset><legend>Writing days (Eastern)</legend>'
        for index, name in enumerate(("Mon","Tue","Wed","Thu","Fri","Sat","Sun")):
            selected = " checked" if str(index) in policy["weekdays"].split(",") else ""
            body += f'<label><input type="checkbox" name="day{index}" value="yes"{selected}>{name}</label>'
        body += '</fieldset>'
        body += f'<label>Start time<input type="time" name="clock" required value="{esc(policy["clock"])}"></label><label>Target minutes<input type="number" name="minutes" min="2" max="60" required value="{policy["minutes"]}"></label><button>Save writing policy</button>'
        h.append(form(self.token, "writing_policy", body))
        h.append('<p>Disabling automation stops new automatic jobs; existing queued jobs remain scheduled.</p>')
        for job in self.queue.list():
            link = "/?" + urlencode({"episode": job["episode"]})
            due = datetime.fromtimestamp(job["due"], EASTERN).isoformat()
            h.append(f'<p><a href="{esc(link)}">Episode</a> · {esc(due)} · {esc(job["status"])} · {esc(job["detail"])}</p>')
            if job["status"] == "queued":
                h.append(form(self.token, "cancel_job", hidden("job", job["id"]) + '<button>Cancel scheduled job</button>'))
        h.append('</section><section id="story-inbox"><h2>Story inbox</h2>')
        policy = self.discovery.policy()
        checked = " checked" if policy["enabled"] else ""
        body = f'<label><input type="checkbox" name="enabled" value="yes"{checked}> Daily automatic discovery</label><label>Start time (Eastern)<input type="time" name="clock" required value="{esc(policy["clock"])}"></label>'
        body += f'<label>Feeds (JSON configuration, name/category/url)<textarea name="feeds" rows="6">{esc(pretty(policy["feeds"]))}</textarea></label><button>Save discovery policy</button>'
        h.append(form(self.token, "discovery_policy", body))
        if policy["feeds"]:
            h.append(form(self.token, "discovery_now", '<button>Run discovery now</button>'))
            h.append('<p>Uses saved feeds even when the daily schedule is disabled. Refresh for run progress. Downstream automation follows its own policies.</p>')
        for run in self.discovery.history():
            h.append(f'<details><summary>{esc(run["day"])} · {esc(run["status"])} · {run["count"]} candidates</summary>')
            try:
                report = json.loads(run["detail"])
            except ValueError:
                report = None
            if isinstance(report, dict) and "feeds" in report:
                h.append(feed_health_html(report["feeds"]))
            elif run["detail"]:
                h.append(f'<pre>{esc(run["detail"])}</pre>')
            h.append('</details>')
        checked = " checked" if self.evidence.enabled() else ""
        h.append(form(self.token, "evidence_policy", f'<label><input type="checkbox" name="enabled" value="yes"{checked}> Automatically collect selected article evidence</label><button>Save evidence policy</button>'))
        selection = self.selection.policy()
        checked = " checked" if selection["enabled"] else ""
        h.append(form(self.token, "selection_policy", f'<label><input type="checkbox" name="enabled" value="yes"{checked}> Automatically select stories for evidence collection</label><label>Daily story limit<input type="number" name="limit" min="1" max="10" value="{selection["daily_limit"]}" required></label><label>Minimum distinct hostnames<input type="number" name="domains" min="1" max="5" value="{selection["min_domains"]}" required></label><button>Save selection policy</button>'))
        h.append('<h3>Heuristic story groups</h3><p>Scores reflect coverage, not truth or independent corroboration.</p>')
        for group in rank_stories(self.inbox.list())[:20]:
            h.append(f'<details><summary>{esc(group["title"])} · {group["domains"]} hosts · score {group["score"]}</summary>')
            for member in group["members"]:
                h.append(f'<p>{esc(member["payload"]["title"])} · {esc(member["payload"]["source"])} · {esc(member["status"])}</p>')
            if group["domains"] >= 2 and all(m["status"] == "new" for m in group["members"]):
                h.append(form(self.token, "select_story_now", hidden("anchor", group["members"][0]["id"]) + '<button>Select story for research</button>'))
                h.append('<p>Evidence and research workers must be enabled to prepare the dossier.</p>')
            h.append('</details>')
        checked = " checked" if self.research.enabled() else ""
        h.append(form(self.token, "research_policy", f'<label><input type="checkbox" name="enabled" value="yes"{checked}> Automatically prepare research dossiers</label><button>Save research policy</button>'))
        for job in self.research.history():
            link = "/?" + urlencode({"episode":job["episode"]})
            h.append(f'<p><a href="{esc(link)}">Research episode</a> · {esc(job["status"])} · {esc(job["detail"])}</p>')
            if job["status"] in ("failed","interrupted"):
                h.append(form(self.token,"retry_research",hidden("origin",job["origin"])+'<button>Retry research</button>'))
        evidence = self.evidence.records()
        candidates = self.inbox.list()
        if not candidates:
            h.append('<p>No candidates yet. Import discovery JSON below.</p>')
        for item in candidates:
            payload = item["payload"]
            h.append(f'<article><h3>{esc(payload["title"])}</h3><p>{esc(payload["source"])} · {esc(item["status"])} · {esc(payload.get("published_at") or "Undated")}</p><p>{esc(payload["summary"])}</p><p><small>{esc(payload["url"])}</small></p>')
            body = hidden("id", item["id"]) + hidden("version", item["version"])
            body += '<label>Decision<select name="status">' + "".join(f'<option{" selected" if item["status"] == s else ""}>{s}</option>' for s in ("new","selected","dismissed")) + '</select></label><button>Save decision</button>'
            h.append(form(self.token, "decide", body))
            record = evidence.get(item["id"])
            if record:
                h.append(f'<p>Article evidence: {esc(record["status"])} · {esc(record["detail"])}</p>')
                if record["source"]:
                    h.append(f'<details><summary>Collected source (unverified)</summary><pre>{esc(pretty(json.loads(record["source"])))}</pre></details>')
                if record["status"] in ("failed","interrupted"):
                    h.append(form(self.token, "retry_evidence", hidden("id",item["id"]) + '<button>Retry evidence collection</button>'))
            if item["status"] == "selected":
                h.append(form(self.token, "create", f'<label>New episode title<input name="title" required maxlength="500" value="{esc(payload["title"])}"></label><button>Create episode</button>'))
            h.append('</article>')
        import_value = (submitted or {}).get("document", "") if (submitted or {}).get("action") == "ingest" else ""
        h.append(form(self.token, "ingest", f'<label>Discovery JSON<textarea name="document" rows="4" required>{esc(import_value)}</textarea></label><button>Import candidates</button>'))
        h.append('</section><section id="episodes"><h2>Episodes</h2>')
        h.append(form(self.token, "create", '<label>Episode title<input name="title" required maxlength="500"></label><button>Create episode</button>'))
        for episode, state, _ in self.store.list():
            link = "/?" + urlencode({"episode": episode["id"]})
            h.append(f'<p><a href="{esc(link)}">{esc(episode["title"])}</a> · Next review: {esc(state.next_review.value if state.next_review else "Complete")}</p>')
        h.append('</section>')
        if episode_id:
            record = snapshot(self.store.get(episode_id))
            h.append(f'<section><h2>{esc(record["title"])}</h2><p>Record version {record["version"]}</p>')
            approved = {a["revision"]["stage"] for a in record["approvals"]}
            if self.render is not None:
                h.append('<h3>Production handoff</h3>')
                checked = " checked" if self.render.enabled() else ""
                h.append(form(self.token,"render_policy",f'<label><input type="checkbox" name="enabled" value="yes"{checked}> Automatically render verified, approved scripts</label><button>Save production policy</button>'))
                for job in self.render.records(episode_id):
                    h.append(f'<p>Script revision {job["revision"]} · {esc(job["status"])} · {esc(job["job_id"] or "")} · {esc(job["detail"])}</p>')
                    if job["status"]=="uncertain":
                        h.append(form(self.token,"reconcile_render",hidden("id",episode_id)+hidden("revision",job["revision"])+'<label><input type="checkbox" name="confirm" value="yes" required> Inspect and adopt a unique matching render; do not resubmit.</label><button>Reconcile submission</button>'))
                    if job["status"]=="blocked":
                        h.append(form(self.token,"retry_render",hidden("id",episode_id)+hidden("revision",job["revision"])+'<button>Retry preflight</button>'))
            if self.qa is not None:
                h.append('<h3>Audio quality assurance</h3>')
                for item in self.qa.records(episode_id):
                    h.append(f'<p>Revision {item["revision"]} · {esc(item["status"])} · {esc(item["detail"])}</p>')
                    if item["report"]:
                        h.append(f'<details><summary>Audio QA report</summary><pre>{esc(pretty(json.loads(item["report"])))}</pre></details>')
                    if item["status"] in ("failed","interrupted"):
                        h.append(form(self.token,"retry_qa",hidden("id",episode_id)+hidden("revision",item["revision"])+hidden("job",item["job_id"])+'<button>Retry audio QA</button>'))
            for job in self.feedback.records(episode_id):
                h.append(f'<p>Editorial feedback · {esc(job["stage"])} · {esc(job["status"])} · {esc(job["detail"])}</p><pre>{esc(job["feedback"])}</pre>')
                if job["status"]=="queued":
                    h.append(form(self.token,"cancel_feedback",hidden("job",job["id"])+'<button>Cancel feedback</button>'))
            research_revision = next((r for r in record["revisions"] if r["stage"] == "research"), None)
            if ("research" in approved and research_revision and not record["payloads"].get("script")
                    and not self.feedback.pending(episode_id)):
                draft = self.test_episode.linked_script(episode_id, self.store, research_revision["digest"])
                if draft is not None:
                    digest = fingerprint(draft)
                    h.append('<h3>Adopt reviewed test script</h3><p>Imports the exact preview as an unapproved script. Production verification and human approval still apply.</p>')
                    h.append(f'<details><summary>Exact preview script · SHA-256 {esc(digest)}</summary><pre>{esc(pretty(draft))}</pre></details>')
                    body = hidden("id", episode_id) + hidden("version", record["version"]) + hidden("digest", digest)
                    body += '<label><input type="checkbox" name="confirm" value="yes" required> Import this exact draft for production review.</label><button>Adopt test script</button>'
                    h.append(form(self.token, "adopt_test_script", body))
            h.append('<h3>AI script preview (not for production)</h3><p>Preview generation does not approve research or create a production script. Refresh for progress.</p>')
            if self.writer is not None and record["payloads"].get("research"):
                fields = hidden("id", episode_id) + hidden("version", record["version"])
                h.append(form(self.token, "preview_script", fields + '<label>Target minutes<input type="number" name="minutes" min="2" max="60" value="5" required></label><button>Generate script preview</button>'))
            for job in self.preview.records(episode_id):
                stale = job["version"] != record["version"]
                h.append(f'<p>Preview · {esc(job["status"])}{" · older episode version" if stale else ""} · {esc(job["detail"])}</p>')
                if job["result"]:
                    h.append(f'<details><summary>Preview script and consistency findings (unapproved)</summary><pre>{esc(pretty(json.loads(job["result"])))}</pre></details>')
            for stage in ("research", "script"):
                revision = next((r for r in record["revisions"] if r["stage"] == stage), None)
                payload = record["payloads"].get(stage)
                h.append(f'<h3>{stage.title()} — {"Approved" if stage in approved else "Awaiting review" if revision else "Not started"}</h3>')
                if stage == "script" and "research" not in approved:
                    h.append('<p>Approve research before preparing a script.</p>')
                    continue
                fields = hidden("id", episode_id) + hidden("stage", stage) + hidden("version", record["version"])
                if self.writer is not None:
                    if stage == "research":
                        source_input = '<label>Source excerpts JSON<textarea name="sources" rows="5" required></textarea></label>'
                        h.append(form(self.token, "generate", fields + source_input + '<button>Generate research locally</button>'))
                    else:
                        h.append(form(self.token, "schedule", fields + '<label>Target minutes<input type="number" name="minutes" min="2" max="60" value="25" required></label><label>Start time (Eastern; blank = now)<input type="datetime-local" name="due"></label><button>Schedule script generation</button>'))
                if revision and self.writer is not None:
                    value = submitted.get("feedback","") if submitted and submitted.get("action")=="feedback" and submitted.get("stage")==stage else ""
                    h.append(form(self.token,"feedback",fields+f'<label>Editorial change request<textarea name="feedback" rows="4" maxlength="4000" required>{esc(value)}</textarea></label><button>Request AI revision</button>'))
                if stage == "script" and revision:
                    reports = [r for r in self.verification.records() if r["episode"] == episode_id and r["revision"] == revision["number"]]
                    if reports:
                        report = reports[0]
                        h.append(f'<p>AI consistency review: {esc(report["status"])} · {esc(report["detail"])}</p>')
                        if report["status"] in ("failed","interrupted"):
                            h.append(form(self.token,"retry_verification",fields+hidden("revision",revision["number"])+'<button>Retry verification</button>'))
                        if report["report"]:
                            h.append(f'<details><summary>Verification findings</summary><pre>{esc(pretty(json.loads(report["report"])))}</pre></details>')
                    elif self.verification.enabled():
                        h.append('<p>AI consistency review pending.</p>')
                if payload is not None:
                    h.append(f'<details open><summary>Current reviewed document</summary><pre>{esc(pretty(payload))}</pre></details>')
                value = pretty(payload) if payload is not None else ""
                if submitted and submitted.get("action") == "revise" and submitted.get("stage") == stage:
                    value = submitted.get("document", value)
                h.append(form(self.token, "revise", fields + f'<label>{stage.title()} JSON<textarea name="document" rows="12" required>{esc(value)}</textarea></label><button>Save revision</button>'))
                ready = not self.feedback.pending(episode_id)
                if stage=="script" and revision and self.verification.enabled():
                    ready = ready and self.verification.ready(episode_id,Revision(Stage.SCRIPT,revision["digest"],revision["number"]))
                if revision and stage not in approved and not ready:
                    h.append('<p>Approval held: editorial feedback or required script verification is outstanding.</p>')
                if revision and stage not in approved and ready:
                    body = fields + hidden("revision", revision["number"]) + hidden("digest", revision["digest"])
                    body += f'<p>Revision {revision["number"]} · SHA-256 <small>{esc(revision["digest"])}</small></p><label><input type="checkbox" name="confirm" value="yes" required> I have reviewed this exact document and approve it.</label><button>Approve {stage}</button>'
                    h.append(form(self.token, "approve", body))
            if self.release is not None:
                h.append('<h3>Final release review</h3><p>Audio package only. Artwork and publishing are not connected.</p>')
                fields = hidden("id",episode_id)+hidden("version",record["version"])
                h.append(form(self.token,"prepare_release",fields+'<button>Prepare or refresh release package</button>'))
                release = next((r for r in record["revisions"] if r["stage"]=="release"),None)
                if release:
                    doc=record["payloads"]["release"]
                    h.append(f'<details open><summary>Exact release package</summary><pre>{esc(pretty(doc))}</pre></details>')
                    if "release" in approved:
                        ready,detail=self.release.readiness(episode_id)
                        h.append(f'<p>{esc(detail)}</p>')
                    else:
                        body=fields+hidden("revision",release["number"])+hidden("digest",release["digest"])
                        body+='<label><input type="checkbox" name="confirm" value="yes" required> I reviewed the package and listened to the final audio.</label>'
                        if doc["qa"]["warnings"]:
                            body+='<label><input type="checkbox" name="warnings" value="yes" required> I reviewed and accept the listed QA warnings.</label>'
                        h.append(form(self.token,"approve_release",body+'<button>Approve unpublished release</button>'))
            h.append('<h3>Revision history</h3>')
            for event in self.store.history(episode_id):
                h.append(f'<details><summary>{esc(event["created_at"])} · {esc(event["kind"])} · {esc(event["stage"])}</summary><pre>{esc(pretty(event))}</pre></details>')
            h.append('</section>')
        return "".join(h)

    def apply(self, fields):
        with self.mutation_lock:
            return self._apply(fields)

    def _apply(self, fields):
        if not secrets.compare_digest(fields.get("token", ""), self.token):
            raise PermissionError("Invalid request token")
        action = fields["action"]
        if action in ("prepare_release","approve_release"):
            if self.release is None:
                raise ValueError("Integrated production mode required")
            key,version=fields["id"],int(fields["version"])
            if action=="prepare_release":
                self.release.prepare(key,version)
                return key,"Release package prepared; human review required."
            if fields.get("confirm")!="yes":
                raise ValueError("Explicit release review confirmation required")
            expected=Revision(Stage.RELEASE,fields["digest"],int(fields["revision"]))
            self.release.approve(key,version,expected,getpass.getuser(),fields.get("warnings")=="yes")
            return key,"Exact release package approved; nothing published."
        if action == "retry_qa":
            if self.qa is None:
                raise ValueError("Integrated production mode required")
            self.qa.retry(fields["id"],int(fields["revision"]),fields["job"])
            return fields["id"],"Audio QA retry requested."
        if action == "render_policy":
            if self.render is None:
                raise ValueError("Integrated production mode required")
            self.render.configure(fields.get("enabled")=="yes")
            return "", "Production policy saved."
        if action == "reconcile_render":
            if self.render is None or fields.get("confirm")!="yes":
                raise ValueError("Integrated mode and explicit reconciliation confirmation required")
            self.render.reconcile_uncertain(fields["id"],int(fields["revision"]))
            return fields["id"],"Existing production job linked."
        if action == "retry_render":
            if self.render is None:
                raise ValueError("Integrated production mode required")
            self.render.retry_blocked(fields["id"],int(fields["revision"]))
            return fields["id"], "Preflight retry requested."
        if action == "cancel_feedback":
            self.feedback.cancel(fields["job"])
            return "", "Feedback cancelled."
        if action == "verification_policy":
            self.verification.configure(fields.get("enabled") == "yes")
            return "", "Verification policy saved."
        if action == "research_policy":
            self.research.configure(fields.get("enabled") == "yes")
            return "", "Research policy saved."
        if action == "retry_research":
            self.research.retry(fields["origin"])
            return "", "Research queued for retry."
        if action == "select_story_now":
            if self.writer is None or not self.evidence.enabled() or not self.research.enabled():
                raise ValueError("Configure a local model and enable evidence and research workers first")
            count = self.selection.select_now(fields["anchor"])
            return "", f"Selected {count} articles for research."
        if action == "selection_policy":
            self.selection.configure(fields.get("enabled") == "yes", int(fields["limit"]), int(fields["domains"]))
            return "", "Story selection policy saved."
        if action == "evidence_policy":
            self.evidence.configure(fields.get("enabled") == "yes")
            return "", "Evidence policy saved."
        if action == "retry_evidence":
            self.evidence.retry(fields["id"])
            return "", "Evidence queued for retry."
        if action == "discovery_now":
            self.discovery.request_now()
            return "", "Discovery queued."
        if action == "discovery_policy":
            self.discovery.configure(fields.get("enabled") == "yes", fields["clock"], json.loads(fields["feeds"]))
            return "", "Discovery policy saved."
        if action == "writing_policy":
            days = [i for i in range(7) if fields.get(f"day{i}") == "yes"]
            self.queue.configure(fields.get("enabled") == "yes", days, fields["clock"], int(fields["minutes"]))
            return "", "Writing policy saved."
        if action == "cancel_job":
            self.queue.cancel(fields["job"])
            return "", "Job cancelled."
        if action == "adopt_test_script":
            if fields.get("confirm") != "yes":
                raise ValueError("Explicit draft adoption confirmation required")
            key = fields["id"]
            if self.feedback.pending(key):
                raise ValueError("Wait for pending editorial feedback")
            self.test_episode.adopt_script(key, self.store, int(fields["version"]), fields["digest"])
            return key, "Test script imported as an unapproved revision."
        if action == "handoff_test":
            key = self.test_episode.handoff(fields["job"], self.store)
            return key, "Test research ready for human editorial review."
        if action == "retry_test_review":
            self.test_episode.retry_review(fields["job"])
            return "", "Test review queued from saved draft and research."
        if action == "retry_test_writing":
            self.test_episode.retry_writing(fields["job"])
            return "", "Test writing queued from saved research."
        if action == "test_episode":
            self.test_episode.enqueue(fields.get("direction", ""), int(fields["minutes"]))
            return "", "Test episode queued."
        if action == "preview_script":
            self.preview.enqueue(fields["id"], int(fields["version"]), int(fields["minutes"]))
            return fields["id"], "Preview queued; no production approval."
        if action == "create":
            episode = snapshot(self.store.create(fields["title"]))
            return episode["id"], "Episode created."
        if action == "ingest":
            doc = json.loads(fields["document"])
            items = doc["candidates"] if isinstance(doc, dict) else doc
            if not isinstance(items, list) or len(items) > 3000:
                raise ValueError("Expected a discovery candidate array (maximum 3000)")
            count = self.inbox.ingest(items)
            return "", f"Imported {count} candidate records."
        if action == "decide":
            self.inbox.decide(fields["id"], fields["status"], int(fields["version"]))
            return "", "Candidate decision saved."
        episode_id = fields["id"]
        stage = Stage(fields["stage"])
        if stage not in (Stage.RESEARCH, Stage.SCRIPT):
            raise ValueError("Release approval is not enabled")
        version = int(fields["version"])
        if action == "feedback":
            self.feedback.enqueue(episode_id,version,stage,fields["feedback"])
            return episode_id, "Editorial revision queued."
        if action == "retry_verification":
            episode,state,_ = self.store.get(episode_id)
            current = state.current(Stage.SCRIPT)
            if stage != Stage.SCRIPT or episode["version"]!=version or current is None or current.number!=int(fields["revision"]) or state.approved(Stage.SCRIPT):
                raise ValueError("Reload the current unapproved script")
            self.verification.retry(episode_id,current.number)
            return episode_id,"Verification queued for retry."
        if action == "schedule":
            if stage != Stage.SCRIPT:
                raise ValueError("Only scripts can be scheduled")
            self.queue.enqueue(episode_id, version, int(fields["minutes"]), scheduled_time(fields.get("due", "")))
            return episode_id, "Writing scheduled."
        if action == "generate":
            if self.writer is None:
                raise ValueError("Local model is not configured")
            if stage == Stage.RESEARCH:
                generate_research(self.store, episode_id, version, json.loads(fields["sources"]), self.writer, self.writer.model)
            else:
                generate_script(self.store, episode_id, version, self.writer, self.writer.model, int(fields["minutes"]))
            return episode_id, "Local AI draft saved; human approval required."
        if action == "revise":
            doc = json.loads(fields["document"])
            if stage == Stage.RESEARCH:
                validate_dossier(doc)
            elif not isinstance(doc, dict) or not isinstance(doc.get("transcript"), str) or not doc["transcript"].strip():
                raise ValueError("Script needs a nonempty transcript")
            self.store.revise(episode_id, stage, doc, version)
            return episode_id, "Revision saved."
        if action == "approve":
            if fields.get("confirm") != "yes":
                raise ValueError("Explicit review confirmation required")
            expected = Revision(stage, fields["digest"], int(fields["revision"]))
            if self.feedback.pending(episode_id):
                raise ValueError("Wait for pending editorial feedback")
            if stage==Stage.SCRIPT and self.verification.enabled() and not self.verification.ready(episode_id,expected):
                raise ValueError("Current script needs a completed verification without blocking findings")
            self.store.approve(episode_id, stage, expected, getpass.getuser(), version)
            return episode_id, "Exact revision approved."
        raise ValueError("Unknown action")


def handler_for(workspace, port):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def send_page(self, body, status=200):
            raw = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def valid_host(self):
            return self.headers.get("Host") in allowed_hosts

        def do_GET(self):
            if not self.valid_host():
                self.send_error(403)
                return
            parsed = urlsplit(self.path)
            if parsed.path != "/":
                self.send_error(404)
                return
            try:
                episode = parse_qs(parsed.query).get("episode", [""])[0]
                self.send_page(workspace.page(episode))
            except KeyError:
                self.send_error(404)

        def do_POST(self):
            host = self.headers.get("Host")
            if (not self.valid_host() or self.path != "/" or
                    self.headers.get("Origin") != f"http://{host}"):
                self.send_error(403)
                return
            fields = {}
            try:
                if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                    raise ValueError("Invalid content type")
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_BODY:
                    raise ValueError("Invalid request size")
                data = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True, max_num_fields=20)
                if any(len(values) != 1 for values in data.values()):
                    raise ValueError("Duplicate form fields")
                fields = {key: values[0] for key, values in data.items()}
                episode, message = workspace.apply(fields)
            except PermissionError:
                self.send_error(403)
                return
            except (ValueError, KeyError, TypeError) as exc:
                episode = fields.get("id", "") if fields.get("action") in ("revise", "approve", "generate", "schedule", "feedback", "retry_verification", "prepare_release", "approve_release", "reconcile_render", "adopt_test_script") else ""
                try:
                    self.send_page(workspace.page(episode, str(exc), fields), 400)
                except KeyError:
                    self.send_error(404)
                return
            # Redirect after mutation to avoid repeat submissions on reload.
            self.send_response(303)
            self.send_header("Location", "/?" + urlencode({"episode": episode}))
            self.end_headers()

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8095)
    parser.add_argument("--model", default="")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434/api/chat")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose an unprivileged TCP port")
    workspace = Workspace(args.data, LocalWriter(args.model, args.ollama_url) if args.model else None)
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(workspace, args.port)) as server:
        print(f"Editorial Lab: http://127.0.0.1:{args.port}", flush=True)
        workspace.discovery.start()
        workspace.evidence.start()
        workspace.selection.start()
        if workspace.writer is not None:
            workspace.queue.start()
            workspace.research.start()
            workspace.verification.start()
            workspace.feedback.start()
            workspace.preview.start()
            workspace.test_episode.start()
        try:
            server.serve_forever()
        finally:
            workspace.queue.stop.set()
            workspace.discovery.stop.set()
            workspace.evidence.stop.set()
            workspace.selection.stop.set()
            workspace.research.stop.set()
            workspace.verification.stop.set()
            workspace.feedback.stop.set()
            workspace.preview.stop.set()
            workspace.test_episode.stop.set()


if __name__ == "__main__":
    main()
