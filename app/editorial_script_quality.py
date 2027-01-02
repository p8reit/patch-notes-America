"""Deterministic editorial checks; not independent factual verification."""
import re
from math import ceil, floor

# Acceptance tolerance around the requested spoken word count, not an audio guarantee.
DURATION_TOLERANCE_PERCENT = 15
REPEATED_WORDS = 12
WEB_ADDRESS = re.compile(
    r"(?i)\b(?:https?://[^\s<>]+|www\.[^\s<>]+|"
    r"(?:[a-z0-9-]+\.)+(?:com|org|net|io|gov|edu|co\.uk|ai)\b)"
)


def duration_bounds(script, policy):
    """Return the actual spoken count and inclusive range, if a target is set."""
    target = script.get("target_minutes")
    if not isinstance(target, (int, float)) or isinstance(target, bool) or target <= 0:
        return None
    wpm = policy.get("estimated_words_per_minute", 140)
    actual = len((script.get("cold_open", "") + " " + script.get("transcript", "")).split())
    lower = ceil(target * wpm * (100-DURATION_TOLERANCE_PERCENT) / 100)
    upper = floor(target * wpm * (100+DURATION_TOLERANCE_PERCENT) / 100)
    return actual, lower, upper


def duration_gap(script, policy):
    bounds = duration_bounds(script, policy)
    if bounds is None:
        return 0
    actual, lower, upper = bounds
    return max(lower - actual, actual - upper, 0)


def quality_findings(script, policy):
    """Return blocking findings anchored in the exact current spoken text."""
    transcript = script.get("transcript", "")
    cold_open = script.get("cold_open", "")
    findings = []

    def add(quote, reason):
        if quote and quote.strip():
            findings.append({"quote": quote[:1800], "reason": reason, "severity": "blocking"})

    # Use offsets from the original text: Unicode casefold can change length.
    def spans(text):
        return list(re.finditer(r"\b[\w]+(?:['’][\w]+)*\b", text))

    def excerpt(text, matches, index, count):
        return text[matches[index].start():matches[index+count-1].end()]

    wpm = policy.get("estimated_words_per_minute", 140)
    target = script.get("target_minutes")
    bounds = duration_bounds(script, policy)
    if bounds is not None:
        actual, lower, upper = bounds
        if not lower <= actual <= upper:
            add(transcript or cold_open,
                f"Spoken word count {actual} is outside {lower}–{upper} for the {target}-minute target. "
                "Expand with sourced explanation or shorten repetition; never invent facts to fill time.")

    max_open = int(policy.get("cold_open_max_seconds", 25) * wpm / 60)
    if len(cold_open.split()) > max_open:
        add(cold_open, f"Cold open exceeds {max_open} words (estimated 25-second limit). Shorten it.")

    ts, cs = spans(transcript), spans(cold_open)
    tt = [m.group().casefold().replace("’", "'") for m in ts]
    ct = [m.group().casefold().replace("’", "'") for m in cs]
    count = min(REPEATED_WORDS, len(ct))
    # Require enough words to avoid flagging normal short greetings.
    if count >= 6:
        intro = tuple(ct[:count])
        for i in range(len(tt)-count+1):
            if tuple(tt[i:i+count]) == intro:
                add(excerpt(transcript, ts, i, count),
                    "Cold open repeats in the transcript. Start the main narration with new material.")
                break

    seen = {}
    for i in range(len(tt)-REPEATED_WORDS+1):
        phrase = tuple(tt[i:i+REPEATED_WORDS])
        earlier = seen.setdefault(phrase, i)
        if i-earlier >= REPEATED_WORDS:
            add(excerpt(transcript, ts, i, REPEATED_WORDS),
                "A long spoken passage is repeated verbatim. Remove the duplicate, including repeated calls to action.")
            break

    for field in ("transcript", "cold_open", "description"):
        match = WEB_ADDRESS.search(script.get(field, ""))
        if match:
            add(match.group(), "Do not insert web addresses in the script or description. "
                "Use the Patch Notes America name and a generic follow/subscribe invitation only.")
    return findings
