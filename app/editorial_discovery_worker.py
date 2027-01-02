"""Persist daily feed discovery and import results without an AI dependency."""
from contextlib import closing
from datetime import datetime
import json
import logging
from pathlib import Path
import sqlite3
from threading import Event, Thread
from urllib.parse import urlsplit
from uuid import uuid4

from app.editorial_discovery import discover
from app.editorial_feed_fetch import fetch_feed
from app.editorial_scheduler import EASTERN, scheduled_time


def validate_feeds(feeds):
    if not isinstance(feeds, list) or not 1 <= len(feeds) <= 30:
        raise ValueError("Configure 1–30 feeds")
    for feed in feeds:
        if not isinstance(feed, dict) or any(not isinstance(feed.get(k), str) or not feed[k].strip()
                for k in ("name", "category", "url")):
            raise ValueError("Each feed needs name, category and URL")
        url = urlsplit(feed["url"])
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.port not in (None, 443) or url.fragment):
            raise ValueError("Feed requires a public HTTPS URL without credentials")
    return feeds


class DiscoveryWorker:
    def __init__(self, path: Path, inbox, fetch=fetch_feed):
        self.path, self.inbox, self.fetch = Path(path), inbox, fetch
        self.stop = Event()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS discovery_policy (
                id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL,
                clock TEXT NOT NULL, feeds TEXT NOT NULL
            )""")
            conn.execute("INSERT OR IGNORE INTO discovery_policy VALUES (1,0,'02:00','[]')")
            conn.execute("""CREATE TABLE IF NOT EXISTS discovery_run (
                day TEXT PRIMARY KEY, status TEXT NOT NULL, count INTEGER NOT NULL,
                detail TEXT NOT NULL
            )""")

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def policy(self):
        with closing(self.connect()) as conn:
            row = dict(conn.execute("SELECT * FROM discovery_policy WHERE id=1").fetchone())
            row["feeds"] = json.loads(row["feeds"])
            return row

    def configure(self, enabled, clock, feeds):
        clock = datetime.strptime(clock, "%H:%M").strftime("%H:%M")
        if enabled or feeds:
            validate_feeds(feeds)
        elif feeds != []:
            raise ValueError("Expected feed list")
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE discovery_policy SET enabled=?,clock=?,feeds=? WHERE id=1",
                         (int(bool(enabled)),clock,json.dumps(feeds)))

    def history(self):
        with closing(self.connect()) as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM discovery_run ORDER BY day DESC LIMIT 30")]

    def request_now(self):
        """Queue a separate manual run without consuming the daily schedule."""
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            policy = dict(conn.execute("SELECT * FROM discovery_policy WHERE id=1").fetchone())
            validate_feeds(json.loads(policy["feeds"]))
            if conn.execute("SELECT 1 FROM discovery_run WHERE status IN ('queued','running')").fetchone():
                raise ValueError("Discovery is already queued or running")
            key = datetime.now(EASTERN).isoformat(timespec="seconds") + " manual " + uuid4().hex[:8]
            conn.execute("INSERT INTO discovery_run VALUES (?,'queued',0,'')", (key,))
        return key

    def tick(self, now=None):
        instant = scheduled_time("") if now is None else now
        local = datetime.fromtimestamp(instant, EASTERN)
        day = local.date().isoformat()
        policy = self.policy()
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if dict(conn.execute("SELECT * FROM discovery_policy WHERE id=1").fetchone()) != {
                    **policy, "feeds": json.dumps(policy["feeds"])}:
                return False
            if conn.execute("SELECT 1 FROM discovery_run WHERE status='running'").fetchone():
                return False
            manual = conn.execute("SELECT day FROM discovery_run WHERE status='queued' ORDER BY day LIMIT 1").fetchone()
            if manual:
                day = manual["day"]
                conn.execute("UPDATE discovery_run SET status='running' WHERE day=?", (day,))
            else:
                if not policy["enabled"]:
                    return False
                try:
                    due = scheduled_time(f"{day}T{policy['clock']}")
                except ValueError:
                    return False
                if instant < due:
                    return False
                if not conn.execute("INSERT OR IGNORE INTO discovery_run VALUES (?,'running',0,'')",(day,)).rowcount:
                    return False
        count, status, detail = 0, "completed", ""
        try:
            result = discover(policy["feeds"], self.fetch, now=local)
            count = self.inbox.ingest(result["candidates"])
            if result["errors"]:
                status = "partial" if len(result["errors"]) < len(policy["feeds"]) else "failed"
            detail = json.dumps({"feeds": result["feed_health"], "errors": result["errors"]}, ensure_ascii=False)
        except Exception as exc:
            status, detail = "failed", str(exc)[:1000]
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE discovery_run SET status=?,count=?,detail=? WHERE day=?",
                         (status,count,detail,day))
        return True

    def start(self):
        # Single lab process per data directory. Discovery is safe to repeat,
        # but interrupted runs are recorded rather than silently replayed.
        with closing(self.connect()) as conn, conn:
            conn.execute("UPDATE discovery_run SET status='interrupted' WHERE status='running'")
        def worker():
            while not self.stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logging.getLogger(__name__).exception("Discovery tick failed")
                self.stop.wait(30)
        thread = Thread(target=worker, daemon=True, name="editorial-discovery")
        thread.start()
        return thread
