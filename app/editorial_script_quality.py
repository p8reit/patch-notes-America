"""Deterministic editorial checks; not independent factual verification."""
import re
from math import ceil, floor

# Acceptance tolerance around the requested spoken word count, not an audio guarantee.
DURATION_TOLERANCE_PERCENT = 15
WADE_FIVE_MINUTE_TOLERANCE_PERCENT = 3
REPEATED_WORDS = 12
SOURCE_TAG = re.compile(r"\[\s*[0-9a-fA-F]{24}\s*\]")
SPOKEN_EMPHASIS = re.compile(r"(?<![\w*])(\*{1,2})[^\W\d_][^*\n]{0,99}(?<!\s)\1(?![\w*])")
WEB_ADDRESS = re.compile(
    r"(?i)\b(?:https?://[^\s<>]+|www\.[^\s<>]+|"
    r"(?:[a-z0-9-]+\.)+(?:com|org|net|io|gov|edu|co\.uk|ai)\b)"
)


# Wade's native-speed audition measured 84 spoken words in 30.3 seconds.
HOST_WPM = {"Wade Mercer": 166}
STORY_TIMING = (
    "Preserve the host's natural cadence. Never change speaking speed or stretch audio to fit. "
    "If short, answer a listener question with a sourced consequence, example or background. "
    "If long, trim repeated explanations. Never add filler or unsupported claims. "
)


def speaking_rate(script: dict, policy: dict) -> int:
    """Use measured host cadence, with the existing estimate for uncalibrated hosts."""
    host = script.get("host")
    fallback = policy.get("estimated_words_per_minute", 140)
    if not isinstance(host, str):
        return fallback
    default = HOST_WPM.get(host, fallback)
    # Roman review: 824 words in 260.15 seconds after pause cleanup.
    if host == "Wade Mercer" and script.get("target_minutes") == 5:
        default = 190
    # Galaxy and Mariana: 9,800 words in 2,832.39 cleaned seconds (207.6 WPM).
    elif host == "Wade Mercer" and script.get("target_minutes") == 25:
        default = 208
    rate = policy.get("host_words_per_minute", {}).get(host, default)
    if type(rate) is not int or rate <= 0:
        raise ValueError("Host speaking rate must be a positive integer")
    return rate


def duration_bounds(script, policy):
    """Return the actual spoken count and inclusive range, if a target is set."""
    target = script.get("target_minutes")
    if not isinstance(target, (int, float)) or isinstance(target, bool) or target <= 0:
        return None
    wpm = speaking_rate(script, policy)
    actual = len((script.get("cold_open", "") + " " + script.get("transcript", "")).split())
    tolerance = DURATION_TOLERANCE_PERCENT
    if script.get("host") == "Wade Mercer" and target == 5:
        tolerance = WADE_FIVE_MINUTE_TOLERANCE_PERCENT
    lower = ceil(target * wpm * (100-tolerance) / 100)
    upper = floor(target * wpm * (100+tolerance) / 100)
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

    wpm = speaking_rate(script, policy)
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

    for label, text in (("cold open", cold_open), ("narration", transcript)):
        # Group repeated artifacts to avoid flooding verification with identical IDs.
        for pattern, instruction in (
            (SOURCE_TAG, "Remove bracketed source IDs and attribute claims in spoken language."),
            (SPOKEN_EMPHASIS, "Remove Markdown emphasis and keep the spoken words."),
        ):
            matches = list(pattern.finditer(text))
            if matches:
                add(matches[0].group(), f"{instruction} Found {len(matches)} in the {label}.")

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
