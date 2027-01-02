"""Opt-in bounded selection for research, never editorial approval."""
from datetime import datetime, timezone
import logging
from threading import Event, Thread
from app.editorial_story_rank import rank_stories


class StorySelection:
    def __init__(self,inbox):
        self.inbox = inbox
        self.stop = Event()
        with inbox.transaction(True) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS story_selection_policy (
                id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL,
                daily_limit INTEGER NOT NULL, min_domains INTEGER NOT NULL)""")
            conn.execute("INSERT OR IGNORE INTO story_selection_policy VALUES (1,0,3,2)")
            conn.execute("""CREATE TABLE IF NOT EXISTS story_selection_run (
                day TEXT NOT NULL, anchor TEXT NOT NULL, members TEXT NOT NULL,
                PRIMARY KEY(day,anchor))""")

    def policy(self):
        with self.inbox.transaction() as conn:
            return dict(conn.execute("SELECT * FROM story_selection_policy WHERE id=1").fetchone())

    def configure(self,enabled,limit,min_domains):
        if not 1<=limit<=10 or not 1<=min_domains<=5:
            raise ValueError("Daily limit 1–10; minimum domains 1–5")
        with self.inbox.transaction(True) as conn:
            conn.execute("UPDATE story_selection_policy SET enabled=?,daily_limit=?,min_domains=? WHERE id=1",
                         (int(bool(enabled)),limit,min_domains))

    def select_now(self, anchor, now=None):
        """Explicitly select one current group without enabling recurring selection."""
        from app.editorial_scheduler import EASTERN
        import json
        now = now or datetime.now(timezone.utc)
        day = now.astimezone(EASTERN).date().isoformat()
        with self.inbox.transaction(True) as conn:
            items = [self.inbox._record(row) for row in conn.execute("SELECT * FROM candidate ORDER BY first_seen DESC,id LIMIT 3000")]
            group = next((g for g in rank_stories(items, now)
                          if g["members"][0]["id"] == anchor), None)
            if group is None:
                raise ValueError("Story group changed; refresh the inbox")
            members = group["members"]
            if group["domains"] < 2 or any(i["status"] != "new" for i in members):
                raise ValueError("Select a new group with at least two distinct hostnames")
            ids = [i["id"] for i in members]
            if not conn.execute("INSERT OR IGNORE INTO story_selection_run VALUES (?,?,?)",
                                (day, anchor, json.dumps(ids))).rowcount:
                raise ValueError("Story already selected")
            for key in ids:
                conn.execute("UPDATE candidate SET status='selected',version=version+1 WHERE id=? AND status='new'", (key,))
        return len(ids)

    def tick(self,now=None):
        from app.editorial_scheduler import EASTERN
        import json
        now = now or datetime.now(timezone.utc)
        day = now.astimezone(EASTERN).date().isoformat()
        # One transaction keeps the selection decision and its daily budget atomic.
        with self.inbox.transaction(True) as conn:
            policy = dict(conn.execute("SELECT * FROM story_selection_policy WHERE id=1").fetchone())
            if not policy["enabled"]:
                return 0
            remaining = policy["daily_limit"]-conn.execute("SELECT count(*) FROM story_selection_run WHERE day=?",(day,)).fetchone()[0]
            if remaining<=0:
                return 0
            items = [self.inbox._record(row) for row in conn.execute("SELECT * FROM candidate ORDER BY first_seen DESC,id LIMIT 3000")]
            groups = rank_stories(items,now)
            count = 0
            categories = set()
            for group in groups:
                if count>=remaining:
                    break
                members = group["members"]
                if group["domains"]<policy["min_domains"] or any(i["status"]!="new" for i in members):
                    continue
                if group["category"] in categories:
                    continue
                ids = [i["id"] for i in members]
                if not conn.execute("INSERT OR IGNORE INTO story_selection_run VALUES (?,?,?)",(day,ids[0],json.dumps(ids))).rowcount:
                    continue
                for key in ids:
                    conn.execute("UPDATE candidate SET status='selected',version=version+1 WHERE id=? AND status='new'",(key,))
                categories.add(group["category"])
                count += 1
            return count

    def start(self):
        def worker():
            while not self.stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logging.getLogger(__name__).exception("Story selection tick failed")
                self.stop.wait(60)
        thread = Thread(target=worker,daemon=True,name="editorial-selection")
        thread.start()
        return thread
