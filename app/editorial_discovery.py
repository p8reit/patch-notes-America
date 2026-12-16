"""Bounded RSS/Atom discovery from explicitly configured public HTTPS feeds.

Feed text is untrusted editorial input, never verified research or instructions.
No automatic requests to article URLs are made.
"""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html import unescape
from urllib.parse import urlsplit, urlunsplit
import re
from time import monotonic
import xml.etree.ElementTree as ET

MAX_FEED_BYTES = 2_000_000
MAX_ITEMS = 100


@dataclass(frozen=True)
class Candidate:
    id: str
    title: str
    url: str
    source: str
    summary: str
    published_at: str | None
    category: str


def article_url(value):
    parts = urlsplit(value.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("Invalid article reference")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def clean(value, limit):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", value or "")).split())[:limit]


def timestamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat()


def parse_feed(raw: bytes, source: str, category: str) -> list[Candidate]:
    if len(raw) > MAX_FEED_BYTES:
        raise ValueError("Feed exceeds size limit")
    # Feed formats are UTF-8; reject alternate encodings and entity declarations.
    decoded = raw.decode("utf-8-sig")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", decoded, re.IGNORECASE):
        raise ValueError("DTD/entity declarations are not accepted")
    root = ET.fromstring(decoded)
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    if root.tag == "rss":
        entries = root.findall("./channel/item")
    elif root.tag == "feed":
        entries = root.findall("entry")
    else:
        raise ValueError("Unsupported feed format")
    candidates = {}
    for entry in entries[:MAX_ITEMS]:
        title = clean(entry.findtext("title"), 500)
        url = ""
        for link in entry.findall("link"):
            if link.get("rel", "alternate") == "alternate":
                url = link.get("href") or link.text or ""
                if url:
                    break
        try:
            url = article_url(url)
        except ValueError:
            continue
        if not title:
            continue
        key = sha256(url.encode()).hexdigest()[:24]
        summary = clean(entry.findtext("description") or entry.findtext("summary"), 2000)
        published = timestamp(entry.findtext("pubDate") or entry.findtext("published")
                              or entry.findtext("updated"))
        candidates.setdefault(key, Candidate(key, title, url, source, summary, published, category))
    return list(candidates.values())


def discover(feeds, fetch, *, now=None, max_age_days=14):
    """Fetch configured feed identifiers using an injected, restricted fetcher.

    A failed feed is visible without discarding successful feeds. Undated items
    remain visible but rank below dated candidates. No item is factual evidence.
    """
    now = now or datetime.now(timezone.utc)
    candidates, errors, health = {}, [], []
    for feed in feeds:
        start = monotonic()
        report = {"source": feed.get("name", "unknown"), "category": feed.get("category", ""),
                  "url": feed.get("url", ""), "status": "ok", "parsed": 0,
                  "eligible": 0, "added": 0, "detail": ""}
        try:
            items = parse_feed(fetch(feed["url"]), feed["name"], feed["category"])
            report["parsed"] = len(items)
            for item in items:
                if item.published_at:
                    age = (now - datetime.fromisoformat(item.published_at)).total_seconds()
                    if age < -86400 or age > max_age_days * 86400:
                        continue
                report["eligible"] += 1
                if item.id not in candidates:
                    candidates[item.id] = item
                    report["added"] += 1
            if not report["eligible"]:
                report["status"] = "empty"
                report["detail"] = "No eligible recent articles"
        except (ValueError, OSError, ET.ParseError, KeyError) as exc:
            errors.append({"source": feed.get("name", "unknown"), "error": str(exc)})
            report["status"] = "failed"
            report["detail"] = str(exc)[:500]
        report["elapsed_ms"] = round((monotonic() - start) * 1000)
        health.append(report)
    ranked = sorted(candidates.values(), key=lambda c: c.published_at or "", reverse=True)
    return {"candidates": [asdict(c) for c in ranked], "errors": errors, "feed_health": health}
