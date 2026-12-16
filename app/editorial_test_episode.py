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
from app.editorial_local_writer import load_policy
from app.editorial_research_prompt import research_prompt, request_research
from app.editorial_preview import build_preview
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
            conn.execute("UPDATE test_episode SET status='discovering' WHERE id=?", (job["id"],))
            previous = [dict(r) for r in conn.execute("SELECT title,research FROM test_episode WHERE status='completed' ORDER BY rowid DESC LIMIT 200")]
        key = job["id"]
        diagnostics = []
        try:
            now = datetime.now(timezone.utc)
            found = discover(json.loads(job["feeds"]), self.discovery.fetch, now=now)
            diagnostics.extend(found["errors"])
            self.update(key, "discovering", diagnostics=json.dumps(diagnostics))
            items = [{"id": c["id"], "payload": c, "first_seen": now.isoformat()}
                     for c in found["candidates"]]
            previous_titles = [r["title"] for r in previous if r["title"]]
            previous_urls = set()
            for record in previous:
                if record["research"]:
                    previous_urls.update(s["url"] for s in json.loads(record["research"]).get("source_excerpts", []))
            groups = [g for g in rank_stories(items, now) if g["domains"] >= 2
                      and not any(same_story(g["title"], title) for title in previous_titles)
                      and not any(m["payload"]["url"] in previous_urls for m in g["members"])]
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
                        diagnostics.append({"source": candidate["url"], "error": str(exc)[:300]})
                    if len(sources) == MAX_SOURCES:
                        break
                if len(sources) >= 2:
                    break
            self.update(key, "collecting", diagnostics=json.dumps(diagnostics, ensure_ascii=False))
            if len(sources) < 2:
                raise ValueError("Insufficient accessible article evidence from distinct hostnames")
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
            if self.stop.is_set():
                raise InterruptedError("Test episode stopped")
            package = build_preview(title, research, self.writer, job["minutes"], fingerprint(research))
            self.update(key, "completed", result=json.dumps(package, ensure_ascii=False))
        except InterruptedError as exc:
            self.update(key, "interrupted", str(exc))
        except Exception as exc:
            self.update(key, "failed", str(exc)[:500], diagnostics=json.dumps(diagnostics, ensure_ascii=False))
        return True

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
