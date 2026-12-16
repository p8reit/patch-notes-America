"""Run configured feed discovery; output candidates, not verified claims."""
import argparse
import json
from pathlib import Path

from app.editorial_discovery import discover
from app.editorial_feed_fetch import fetch_feed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feeds", required=True, type=Path)
    args = parser.parse_args()
    feeds = json.loads(args.feeds.read_text(encoding="utf-8"))
    if not isinstance(feeds, list) or not 1 <= len(feeds) <= 30:
        parser.error("Provide 1–30 configured feeds")
    if any(not isinstance(f, dict) or any(not isinstance(f.get(k), str) or not f[k].strip()
           for k in ("url", "name", "category")) for f in feeds):
        parser.error("Every feed needs url, name and category")
    print(json.dumps(discover(feeds, fetch_feed), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
