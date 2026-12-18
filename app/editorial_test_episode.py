"""One-shot feed-to-preview jobs, deliberately isolated from production records."""
from contextlib import closing
from datetime import datetime, timezone
import json
import logging
import sqlite3
from threading import Event, Thread
from urllib.parse import urlsplit
from uuid import uuid4

from app.editorial_discovery import discover
from app.editorial_discovery_worker import validate_feeds
from app.editorial_article import collect_article
from app.editorial_story_rank import rank_stories, tokens, same_story
from app.editorial_story_candidates import related_pairs, check_related_evidence
from app.editorial_local_writer import load_policy
from app.editorial_research_prompt import research_prompt, request_research, parse_research_response
from app.editorial_preview import build_preview
from app.editorial_verification import review_and_correct
from app.editorial_workflow import Stage, fingerprint
from app.editorial_research import validate_dossier
from app.editorial_store import Conflict

# Bound the evidence prompt for the existing 16K context model.
MAX_SOURCES = 3
MAX_EXCERPT = 4000
ACTIVE = ("queued", "discovering", "collecting", "researching", "writing")


class TestEpisodeWorker:
    __test__ = False

    def __init__(self, path, discovery, writer, collect=collect_article):
        self.path, self.discovery, self.writer, self.collect = path, discovery, writer, collect
        self.stop = Event()
        with closing(self.connect()) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS test_episode (
                id TEXT PRIMARY KEY, direction TEXT NOT NULL, minutes INTEGER NOT NULL,
                feeds TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL,
                title TEXT, research TEXT, result TEXT, diagnostics TEXT NOT NULL)""")

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def records(self):
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM test_episode ORDER BY rowid DESC LIMIT 20")]

    def handoff(self, key, store):
        """Explicitly adopt completed research, without approving or importing a script."""
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM test_episode WHERE id=?", (key,)).fetchone()
        if row is None or row["status"] != "completed" or not row["research"] or not row["result"]:
            raise ValueError("Only a completed test episode can enter editorial review")
        research = validate_dossier(json.loads(row["research"]))
        package = json.loads(row["result"])
        if package.get("research_digest") != fingerprint(research):
            raise ValueError("Test preview and research digest do not match")
        episode, state, _ = store.create_from_origin("test-preview:" + key, row["title"])
        # Repeated handoffs open the existing record, never replace editorial work.
        if state.current(Stage.RESEARCH) is not None:
            return episode["id"]
        try:
            store.revise(episode["id"], Stage.RESEARCH, research, episode["version"])
        except Conflict:
            _, latest, _ = store.get(episode["id"])
            if latest.current(Stage.RESEARCH) is None:
                raise
        return episode["id"]

    def linked_script(self, episode_id, store, research_digest):
        """Find the exact reviewed test draft associated with this episode."""
        origin = store.origin_for(episode_id)
        if not origin or not origin.startswith("test-preview:"):
            return None
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM test_episode WHERE id=?",
                               (origin.removeprefix("test-preview:"),)).fetchone()
        if row is None or row["status"] != "completed" or not row["research"] or not row["result"]:
            return None
        research = validate_dossier(json.loads(row["research"]))
        package = json.loads(row["result"])
        if fingerprint(research) != research_digest or package.get("research_digest") != research_digest:
            return None
        script = package.get("script")
        passes = package.get("passes")
        if not isinstance(script, dict) or not isinstance(passes, list) or not passes:
            return None
        if package.get("review") != "reviewed" or passes[-1].get("digest") != fingerprint(script):
            return None
        findings = passes[-1].get("findings")
        if not isinstance(findings, list) or any(
                not isinstance(f, dict) or f.get("severity") != "advisory" for f in findings):
            return None
        generation = script.get("generation")
        if not isinstance(generation, dict) or generation.get("research_digest") != research_digest:
            return None
        if any(not isinstance(script.get(k), str) or not script[k].strip()
               for k in ("transcript", "cold_open", "description", "image_prompt")):
            return None
        if len(script["image_prompt"]) > 2000:
            return None
        return script

    def adopt_script(self, episode_id, store, version, expected_digest):
        """Adopt only the first draft; production review and approval remain mandatory."""
        episode, state, _ = store.get(episode_id)
        if episode["version"] != version:
            raise Conflict("Episode changed; reload before adopting the preview")
        if not state.approved(Stage.RESEARCH):
            raise ValueError("Approve the exact research before adopting a script")
        if state.current(Stage.SCRIPT) is not None:
            raise ValueError("An existing script must not be overwritten")
        script = self.linked_script(episode_id, store, state.current(Stage.RESEARCH).digest)
        if script is None or fingerprint(script) != expected_digest:
            raise ValueError("No matching reviewed test script for the approved research")
        return store.revise(episode_id, Stage.SCRIPT, script, version)

    def enqueue(self, direction, minutes):
        direction = direction.strip()
        if self.writer is None:
            raise ValueError("Configure a local model first")
        if len(direction) > 300 or not 2 <= minutes <= 30:
            raise ValueError("Direction must be at most 300 characters; target 2–30 minutes")
        if direction and not tokens(direction):
            raise ValueError("Provide a specific topic or leave direction blank")
        feeds = validate_feeds(self.discovery.policy()["feeds"])
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM test_episode WHERE status IN ('queued','discovering','collecting','researching','writing')").fetchone():
                raise ValueError("A test episode is already queued or running")
            key = uuid4().hex
            conn.execute("INSERT INTO test_episode VALUES (?,?,?,?,'queued','',NULL,NULL,NULL,'[]')",
                         (key, direction, minutes, json.dumps(feeds)))
        return key

    def retry_writing(self, key):
        """Queue a fresh preview using only the exact saved research of a failed test."""
        if self.writer is None:
            raise ValueError("Configure a local model first")
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM test_episode WHERE status IN ('queued','discovering','collecting','researching','writing')").fetchone():
                raise ValueError("A test episode is already queued or running")
            row = conn.execute("SELECT * FROM test_episode WHERE id=?", (key,)).fetchone()
            if (row is None or row["status"] not in ("failed", "interrupted")
                    or not row["research"] or not row["title"] or row["result"]):
                raise ValueError("Only a failed or interrupted test with saved research can retry writing")
            research = validate_dossier(json.loads(row["research"]))
            sources = research.get("source_excerpts", [])
            # Revalidate original evidence shape and canonical source binding.
            research_prompt({"title": row["title"]}, sources, load_policy())
            parse_research_response(row["research"], sources)
            if len({urlsplit(s["url"]).hostname for s in sources}) < 2:
                raise ValueError("Retry requires two saved source hostnames")
            diagnostics = json.loads(row["diagnostics"])
            diagnostics.append({"kind": "writing_retry", "from_job": key,
                                "research_digest": fingerprint(research)})
            new = uuid4().hex
            conn.execute("INSERT INTO test_episode VALUES (?,?,?,?,'queued','',?,?,NULL,?)",
                         (new, row["direction"], row["minutes"], row["feeds"], row["title"],
                          row["research"], json.dumps(diagnostics, ensure_ascii=False)))
        return new

    @staticmethod
    def review_retry_input(row: sqlite3.Row | None) -> tuple[dict, dict]:
        """Validate the exact unapproved draft and its bound research."""
        if (row is None or row["status"] != "completed" or not row["research"]
                or not row["title"] or not row["result"]):
            raise ValueError("Only a completed test with a saved draft can retry review")
        research = validate_dossier(json.loads(row["research"]))
        digest = fingerprint(research)
        sources = research.get("source_excerpts", [])
        research_prompt({"title": row["title"]}, sources, load_policy())
        parse_research_response(row["research"], sources)
        if len({urlsplit(s["url"]).hostname for s in sources}) < 2:
            raise ValueError("Retry requires two saved source hostnames")
        package = json.loads(row["result"])
        if not isinstance(package, dict) or package.get("research_digest") != digest:
            raise ValueError("Saved review research digest does not match")
        script = package.get("script")
        passes = package.get("passes")
        if (package.get("review") != "attention" or not isinstance(script, dict)
                or not isinstance(passes, list) or not passes
                or not isinstance(passes[-1], dict)
                or passes[-1].get("digest") != fingerprint(script)):
            raise ValueError("Review retry requires an exact attention draft")
        findings = passes[-1].get("findings")
        if (not isinstance(findings, list)
                or any(not isinstance(f, dict) or f.get("severity") not in ("blocking", "advisory")
                       for f in findings)
                or not any(f["severity"] == "blocking" for f in findings)):
            raise ValueError("Review retry requires unresolved blocking findings")
        generation = script.get("generation")
        if (not isinstance(generation, dict) or generation.get("research_digest") != digest
                or script.get("target_minutes") != row["minutes"]
                or any(not isinstance(script.get(k), str) or not script[k].strip()
                       for k in ("transcript", "cold_open", "description", "image_prompt"))
                or len(script["image_prompt"]) > 2000):
            raise ValueError("Saved draft is not bound to the original research and target")
        return research, script

    def retry_review(self, key: str) -> str:
        """Queue a separate bounded re-review of a saved attention draft."""
        if self.writer is None:
            raise ValueError("Configure a local model first")
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM test_episode WHERE status IN ('queued','discovering','collecting','researching','writing')").fetchone():
                raise ValueError("A test episode is already queued or running")
            row = conn.execute("SELECT * FROM test_episode WHERE id=?", (key,)).fetchone()
            research, script = self.review_retry_input(row)
            diagnostics = json.loads(row["diagnostics"])
            diagnostics.append({"kind": "review_retry", "from_job": key,
                                "research_digest": fingerprint(research),
                                "script_digest": fingerprint(script),
                                "review_model": self.writer.model})
            new = uuid4().hex
            conn.execute("INSERT INTO test_episode VALUES (?,?,?,?,'queued','',?,?,NULL,?)",
                         (new, row["direction"], row["minutes"], row["feeds"], row["title"],
                          row["research"], json.dumps(diagnostics, ensure_ascii=False)))
        return new

    def complete_review_retry(self, job: dict, marker: dict) -> None:
        if self.stop.is_set():
            raise InterruptedError("Test episode stopped")
        with closing(self.connect()) as conn:
            row = conn.execute("SELECT * FROM test_episode WHERE id=?", (marker["from_job"],)).fetchone()
        research, script = self.review_retry_input(row)
        digest = fingerprint(research)
        if (row["research"] != job["research"] or row["title"] != job["title"]
                or row["minutes"] != job["minutes"] or digest != marker["research_digest"]
                or fingerprint(script) != marker["script_digest"]
                or self.writer.model != marker["review_model"]):
            raise ValueError("Saved draft, research, target or reviewer changed before retry")
        script, reports = review_and_correct(research, script, self.writer, preview=True)
        if self.stop.is_set():
            raise InterruptedError("Test episode stopped")
        package = {"research_digest": digest, "script": script, "passes": reports,
                   "review": "attention" if any(f["severity"] == "blocking"
                                                for f in reports[-1]["findings"]) else "reviewed"}
        self.update(job["id"], "completed", result=json.dumps(package, ensure_ascii=False))

    def update(self, key, status, detail="", **fields):
        # Column names are internal constants, never request parameters.
        allowed = {"title", "research", "result", "diagnostics"}
        if not fields.keys() <= allowed:
            raise ValueError("Invalid test episode update")
        assignments = ["status=?", "detail=?"] + [name + "=?" for name in fields]
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE test_episode SET " + ",".join(assignments) + " WHERE id=?",
                         (status, detail, *fields.values(), key))

    def tick(self):
        if self.writer is None or self.stop.is_set():
            return False
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM test_episode WHERE status IN ('discovering','collecting','researching','writing')").fetchone():
                return False
            row = conn.execute("SELECT * FROM test_episode WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
            if row is None:
                return False
            job = dict(row)
            status = "writing" if job["research"] else "discovering"
            conn.execute("UPDATE test_episode SET status=? WHERE id=?", (status, job["id"]))
            previous = [dict(r) for r in conn.execute("SELECT title,research FROM test_episode WHERE status='completed' ORDER BY rowid DESC LIMIT 200")]
        key = job["id"]
        diagnostics = []
        try:
            if job["research"]:
                diagnostics = json.loads(job["diagnostics"])
                if diagnostics and diagnostics[-1].get("kind") == "review_retry":
                    self.complete_review_retry(job, diagnostics[-1])
                else:
                    research = validate_dossier(json.loads(job["research"]))
                    self.complete_preview(key, job["title"], research, job["minutes"])
                return True
            now = datetime.now(timezone.utc)
            found = discover(json.loads(job["feeds"]), self.discovery.fetch, now=now)
            diagnostics.extend({"kind": "feed", **report} for report in found["feed_health"])
            self.update(key, "discovering", diagnostics=json.dumps(diagnostics))
            items = [{"id": c["id"], "payload": c, "first_seen": now.isoformat()}
                     for c in found["candidates"]]
            previous_titles = [r["title"] for r in previous if r["title"]]
            previous_urls = set()
            for record in previous:
                if record["research"]:
                    previous_urls.update(s["url"] for s in json.loads(record["research"]).get("source_excerpts", []))
            ranked = rank_stories(items, now)
            multi_host = [g for g in ranked if g["domains"] >= 2]
            groups = [g for g in multi_host
                      if not any(same_story(g["title"], title) for title in previous_titles)
                      and not any(m["payload"]["url"] in previous_urls for m in g["members"])]
            before_topic = len(groups)
            direction = tokens(job["direction"])
            if direction:
                def topic_score(group):
                    matched = set()
                    for member in group["members"]:
                        candidate = member["payload"]
                        matched.update(direction & tokens(candidate["title"] + " " + candidate["category"]))
                    return len(matched)
                groups = [g for g in groups if topic_score(g)]
                groups.sort(key=lambda g: (-topic_score(g), -g["score"], g["title"]))
            strict_matches = len(groups)
            if not groups:
                # The live feed corpus may have no near-identical headlines. Consider
                # related articles, but require an explicit check of their actual text.
                fresh = [i for i in items if i["payload"]["url"] not in previous_urls
                         and not any(same_story(i["payload"]["title"], t) for t in previous_titles)]
                groups = related_pairs(fresh, direction)
            diagnostics.append({"kind": "selection", "candidates": len(items),
                                "story_groups": len(ranked), "multi_host_groups": len(multi_host),
                                "duplicates_excluded": len(multi_host) - before_topic,
                                "topic_matches": strict_matches,
                                "related_candidates": len(groups) if not strict_matches else 0})
            self.update(key, "discovering", diagnostics=json.dumps(diagnostics, ensure_ascii=False))
            if not groups:
                raise ValueError("No new matching multi-host story in configured feeds; try a broader topic or more feeds")
            # Try a bounded number of groups and article requests, never fabricate missing evidence.
            sources = []
            for group in groups[:3]:
                if self.stop.is_set():
                    raise InterruptedError("Test episode stopped")
                self.update(key, "collecting", title=group["title"])
                sources, hosts = [], set()
                for member in group["members"][:8]:
                    if self.stop.is_set():
                        raise InterruptedError("Test episode stopped")
                    candidate = member["payload"]
                    host = urlsplit(candidate["url"]).hostname
                    if host in hosts:
                        continue
                    try:
                        source = self.collect(candidate, now=now)
                        source = {**source, "excerpt": source["excerpt"][:MAX_EXCERPT]}
                        sources.append(source)
                        hosts.add(host)
                    except Exception as exc:
                        diagnostics.append({"kind": "article", "source": candidate["url"], "error": str(exc)[:300]})
                    if len(sources) == MAX_SOURCES:
                        break
                if len(sources) >= 2:
                    if group.get("match") == "related_candidate":
                        try:
                            accepted, reason = check_related_evidence(sources, self.writer)
                        except (ValueError, TypeError, KeyError) as exc:
                            accepted, reason = False, str(exc)[:500]
                        diagnostics.append({"kind": "related_evidence", "title": group["title"],
                                            "accepted": accepted, "reason": reason})
                        self.update(key, "collecting", diagnostics=json.dumps(diagnostics, ensure_ascii=False))
                        if not accepted:
                            sources = []
                            continue
                    break
            self.update(key, "collecting", diagnostics=json.dumps(diagnostics, ensure_ascii=False))
            if len(sources) < 2:
                raise ValueError("Insufficient accessible article evidence from distinct hostnames or related-evidence check rejected the available pairs")
            if self.stop.is_set():
                raise InterruptedError("Test episode stopped")
            title = group["title"]
            self.update(key, "researching", title=title)
            policy = load_policy()
            prompt = research_prompt({"title": title}, sources, policy)
            research = request_research(self.writer, prompt, sources)
            research["source_excerpts"] = sources
            research["generation"] = {"model": self.writer.model, "policy_version": policy["version"]}
            self.update(key, "writing", research=json.dumps(research, ensure_ascii=False))
            self.complete_preview(key, title, research, job["minutes"])
        except InterruptedError as exc:
            self.update(key, "interrupted", str(exc))
        except Exception as exc:
            self.update(key, "failed", str(exc)[:500], diagnostics=json.dumps(diagnostics, ensure_ascii=False))
        return True

    def complete_preview(self, key, title, research, minutes):
        if self.stop.is_set():
            raise InterruptedError("Test episode stopped")
        package = build_preview(title, research, self.writer, minutes, fingerprint(research))
        self.update(key, "completed", result=json.dumps(package, ensure_ascii=False))

    def start(self):
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE test_episode SET status='interrupted',detail='Restarted during generation' WHERE status IN ('discovering','collecting','researching','writing')")
        def worker():
            while not self.stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logging.getLogger(__name__).exception("Test episode tick failed")
                self.stop.wait(2)
        thread = Thread(target=worker, daemon=True, name="editorial-test-episode")
        thread.start()
        return thread
