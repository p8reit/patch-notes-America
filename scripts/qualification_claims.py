"""Phase 3C evidence union and conservative claim checks for private reviews."""
from collections import Counter
import re

QUOTE = re.compile(r'["“]([^"”]+)["”]')
NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?:\s*(?:%|percent\b|degrees\b|nanometers?\b|years?\b))?", re.I)
COMPARISON = re.compile(r"\b(?:biggest|largest|best|worst|most|only|first|always|never|"
                        r"(?:higher|lower|more|less|faster|slower|stronger|weaker|better|cheaper|easier)\b[^.!?]{0,45}?\bthan|"
                        r"several times|twice|half)\b", re.I)
ATTRIBUTION = re.compile(r"\b(?:said|says|quotes?|according to|reports?|reported|researchers found|explains?|points? out|notes)\b", re.I)
SPLIT = re.compile(r",?\s+(?:and|but|whereas)\s+(?=(?:[A-Z][\w'-]*|[Tt]he [\w'-]+|[Ii]t|[Tt]hey)\s+"
                   r"(?:is|are|was|were|has|have|can|will|may|must|\w+ed)\b)")


def normalized(text):
    return " ".join(text.casefold().split())


def details(text):
    for kind, pattern in (("quotation", QUOTE), ("quantity", NUMBER),
                          ("comparison", COMPARISON), ("attribution", ATTRIBUTION)):
        for match in pattern.finditer(text):
            yield kind, match[1] if kind == "quotation" else match[0]


def atoms(text):
    """Retain the parent. Split only explicit independent subjects, never infer an actor."""
    if QUOTE.search(text) or ATTRIBUTION.search(text):
        parts = [q for q in QUOTE.findall(text) if len(q.split()) >= 3]
        role = re.search(r"\b([A-Z][a-z]+), (a professor [^,]+),", text)
        if role:
            parts.append(role[1] + " is " + role[2] + ".")
        if not parts:
            proposition = re.match(r"(?:[Aa]ccording to [^,]+, |[^,.]+? (?:reports?|points? out|says|explains?) that )(.+)", text)
            if proposition:
                parts.append(proposition[1])
        return list(dict.fromkeys(parts))
    if re.search(r"\b(if|unless|while|provided|assuming)\b", text, re.I):
        return []
    parts = SPLIT.split(text)
    return parts if 1 < len(parts) <= 4 and all(len(p.split()) >= 3 for p in parts) else []


def evidence_union(baseline, contextual):
    refs = {}
    for method, group in (("baseline", baseline), ("contextual", contextual)):
        for item in group:
            key = " ".join(item["text"].split())
            ref = refs.setdefault(key, dict(item, provenance=[]))
            record = dict(method=method, id=item["id"], source=item["source"])
            if record not in ref["provenance"]:
                ref["provenance"].append(record)
    return list(refs.values())


def combine(before, after):
    results = []
    for old, new in zip(before, after, strict=True):
        if any(old[key] != new[key] for key in ("id", "text", "field", "context")):
            raise ValueError("Passage alignment changed")
        refs = evidence_union(old["refs"], new["refs"])
        row = {k:v for k,v in new.items() if k not in ("mini", "guardian")}
        row["refs"] = refs
        row["manual"] = row["route"] in ("citation only", "possible commentary")
        results.append(row)
        for i, part in enumerate(atoms(row["query"]), 1):
            results.append(dict(row, id=f"{row['id']}a{i}", parent_id=row["id"], text=part,
                                query=part, route="atomic clause", manual=False))
    for row in results:
        row["checks"] = []
        for kind, value in details(row["query"]):
            matches = []
            for ref in row["refs"]:
                if kind == "quotation":
                    found = normalized(value).strip(".,!?") in normalized(ref["text"])
                elif kind == "attribution":
                    # A reporting verb alone cannot establish speaker identity.
                    found = False
                else:
                    found = any(k == kind and normalized(v) == normalized(value)
                                for k, v in details(ref["text"]))
                if found:
                    matches.append(ref["id"])
            row["checks"].append(dict(kind=kind, span=value, matches=matches))
    return results


def eligible(row):
    return bool(row["refs"]) and not row.get("manual")


def risks(row):
    reasons = []
    for check in row.get("checks", []):
        kind = check["kind"]
        if kind in ("attribution", "quotation", "comparison"):
            reasons.append(kind)
        elif not set(row.get("mini", [])) & set(check["matches"]):
            reasons.append("quantity not matched in accepted evidence")
    return sorted(set(reasons))


def aggregate(rows):
    children = {}
    for row in rows:
        if "parent_id" in row:
            children.setdefault(row["parent_id"], []).append(row)
    verdicts = {}
    for row in rows:
        if "parent_id" in row:
            continue
        group = [row, *children.get(row["id"], [])]
        if row["manual"]:
            reason = "manual"
        elif not row["refs"]:
            reason = "unmatched"
        elif any(not part.get("mini") for part in group):
            reason = "flagged"
        elif any(risks(part) for part in group):
            reason = "detail review"
        elif any("guardian" in part and not set(part["mini"]).intersection(part["guardian"]) for part in group):
            reason = "disagreement"
        else:
            reason = "provisional"
        verdicts[row["id"]] = reason
    return dict(Counter(verdicts.values()))
