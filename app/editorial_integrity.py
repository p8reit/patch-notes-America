"""Deterministic long-form narration checks. Never edit the supplied script."""
import re
from collections import Counter

from app.editorial_script_quality import SOURCE_TAG, quality_findings

START = r"(?:^|(?<=[.!?])\s+|\n+)"
OPEN = re.compile(START + r"(?:hey(?: there| everyone| folks)?[,! ]+)?(?:and )?welcome (?:back )?to (?:the )?(?:hotfix|patch notes america)\b", re.I)
CLOSE = re.compile(START + r"(?:and )?(?:that(?:['’]s| is) (?:it|all) for (?:this |today['’]s )?(?:hotfix|episode|show|patch notes america|today)|that wraps up (?:this |today['’]s )?(?:hotfix|episode|show)|thanks for listening|thank you for listening|until next time|goodbye)\b", re.I)
TAIL = re.compile(r"^(?:and )?(?:thanks for (?:listening|joining)|thank you for listening|until next time|goodbye|stay curious|take care|see you next time|i['’]m \w+|this (?:was|has been) )\b", re.I)


def markers(pattern, text):
    return [(m.end()-len(m.group().lstrip()), m.group().strip()) for m in pattern.finditer(text)]


def structure(text):
    """Recognize explicit broadcast cues, allowing adjacent farewell phrases."""
    issues = []
    openings = markers(OPEN, text)
    if openings and (len(openings) > 1 or len(text[:openings[0][0]].split()) > 60):
        issues.append((openings[-1][1], "Keep one introduction at the start of the episode."))
    endings = markers(CLOSE, text)
    if endings:
        start, quote = endings[0]
        tail = re.split(r"(?<=[.!?])\s+|\n+", text[start:].strip())
        if (any(not TAIL.match(line) for line in tail[1:] if line)
                or len(text[start:].split()) > 65
                or len({q.casefold() for _, q in endings}) != len(endings)):
            issues.append((quote, "Narration resumes or a sign-off repeats after the closing. Keep one closing at the end."))
    return issues


def integrity_findings(script, policy):
    if script.get("target_minutes") != 25:
        return []
    text = script["transcript"]
    issues = structure(text)
    # Duration alone can be repaired by the existing bounded expansion path.
    mechanical = quality_findings(script, policy)
    blockers = [f for f in mechanical if not f["reason"].startswith("Spoken word count ")]
    return blockers + [dict(quote=q, reason=reason, severity="blocking") for q, reason in issues]


def inventory(passages):
    body = [p["text"] for p in passages.values() if p["field"] == "transcript"]
    counts = Counter(body)
    return dict(passages=len(body), duplicate_passages=len(body)-len(counts),
                duplicate_words=sum((n-1)*len(t.split()) for t, n in counts.items()),
                tags=sum(len(SOURCE_TAG.findall(t)) for t in body),
                signoff_cues=len(markers(CLOSE, " ".join(body))))
