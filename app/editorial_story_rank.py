"""Conservative, deterministic story grouping; scores are editorial hints."""
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit
import re

STOP = set("the a an and or of for to in on at with by from is are was were as new how why what after before about says said will has have".split())


# Explicit equivalences avoid aggressive stemming of unrelated headline words.
TOKEN_EQUIVALENTS = {
    "publishes": "publish", "published": "publish", "publishing": "publish",
    "releases": "release", "released": "release", "releasing": "release",
    "announces": "announce", "announced": "announce", "announcing": "announce",
}


def tokens(title):
    return {TOKEN_EQUIVALENTS.get(word, word)
            for word in re.findall(r"[a-z0-9]+", title.lower())
            if len(word)>2 and word not in STOP}


def similar(a,b):
    left,right = tokens(a),tokens(b)
    return len(left & right)>=3 and len(left & right)/len(left | right)>=0.6 if left and right else False


def cross_category_match(a, b):
    """Require stronger overlap across category boundaries."""
    left, right = tokens(a), tokens(b)
    return bool(left and right and len(left & right) >= 4
                and len(left & right) / len(left | right) >= 0.75)


def same_story(a, b):
    """Conservative duplicate hint, not semantic identity."""
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split()) or cross_category_match(a, b)


def rank_stories(items, now=None):
    now = now or datetime.now(timezone.utc)
    eligible = []
    for item in items:
        p = item["payload"]
        try:
            stamp = datetime.fromisoformat(p["published_at"] or item["first_seen"])
            if not now-timedelta(days=14)<=stamp<=now+timedelta(days=1):
                continue
        except (ValueError,TypeError):
            continue
        eligible.append(item)
    eligible.sort(key=lambda i:(i["payload"].get("published_at") or "",i["id"]),reverse=True)
    groups = []
    # Match only the anchor, not transitive chains of weak similarities.
    for item in eligible[:1000]:
        p = item["payload"]
        group = next((g for g in groups if
                      (similar(g[0]["payload"]["title"], p["title"])
                       if g[0]["payload"]["category"] == p["category"]
                       else cross_category_match(g[0]["payload"]["title"], p["title"]))), None)
        if group is None:
            groups.append([item])
        else:
            group.append(item)
    result=[]
    for members in groups:
        hosts = {urlsplit(i["payload"]["url"]).hostname for i in members}
        anchor = members[0]
        score = 10*min(len(hosts),4) + min(len(members),5)
        result.append({"title":anchor["payload"]["title"],"category":anchor["payload"]["category"],
                       "members":members,"score":score,"domains":len(hosts),
                       "categories":sorted({i["payload"]["category"] for i in members})})
    return sorted(result,key=lambda g:(-g["score"],g["title"]))
