"""Conservative matching of uncertain render intents to durable renderer jobs."""
from datetime import datetime
import json
from pathlib import Path
import re
from app.editorial_audio_qa import contained


def find_matches(output, request, created, canonicalize):
    earliest=datetime.fromisoformat(created)
    script,intro=canonicalize({"transcript":request["script"],"cold_open":request["intro_lines"]})
    hosts=json.loads(request["hosts_json"])
    matches=[]
    for manifest in Path(output).glob("*/job.json"):
        try:
            job_id=manifest.parent.name
            if not re.fullmatch(r"[A-Za-z0-9_-]+",job_id):
                continue
            root=manifest.parent.resolve()
            if root.parent!=Path(output).resolve():
                continue
            job=json.loads(contained(root,"job.json").read_text(encoding="utf-8"))
            if job.get("id")!=job_id or datetime.fromisoformat(job["created_at"])<earliest:
                continue
            if (job.get("title")!=request["title"] or job.get("hosts")!=hosts
                or job.get("image_prompt")!=request["image_prompt"].strip()
                or job.get("intro",{}).get("lines")!=intro
                or job.get("intro",{}).get("track") is not None
                or job.get("intro",{}).get("overlap") is not False
                or job.get("performance",{}).get("enabled") is not False):
                continue
            if contained(root,"script.txt").read_text(encoding="utf-8")!=script:
                continue
            if intro and contained(root,"intro-lines.txt").read_text(encoding="utf-8")!=intro:
                continue
            matches.append(job_id)
        except (OSError,ValueError,TypeError,KeyError):
            continue
    return sorted(matches)
