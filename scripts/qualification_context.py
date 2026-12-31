"""Contextual shadow retrieval. Neighbouring script text is never evidence."""
from collections import Counter
import math
import re

from app.editorial_script_quality import SOURCE_TAG

TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+", re.UNICODE)
STOP = set("and for the are this that what which when why from will were has had have but "
           "you your our their its they them those these was with about there one now here "
           "how can also more very into not who just then would could some".split())
REFERENT = re.compile(r"^(?:(?:and|but|so|now|however|well)[, ]+)*(?:it|they|this|that|these|those|its|he|she|their)\b", re.I)
ASIDE = re.compile(r"^(?:thanks for listening|and that['’]s it for this hotfix|"
                   r"hey everyone, and welcome to hotfix|i['’]m wade mercer|"
                   r"we really appreciate you|so, what['’]s the takeaway here|"
                   r"one of the biggest|it sounds complicated|but|and)[,.!?; ]*$", re.I)


def terms(text):
    text = re.sub(r"\bco[₂2]\b", "carbon dioxide", text.casefold())
    return {w for w in TOKEN.findall(text) if w not in STOP and (len(w) > 2 or w[0].isdigit())}


def annotate(rows):
    previous, seen = {}, {}
    for row in rows:
        field = row["field"]
        pid = row["id"].split("c")[0]
        old, parent, neighbour = previous.get(field, (None, "", ""))
        if pid != old:
            neighbour = parent
        previous[field] = pid, row["context"], neighbour
        clean = SOURCE_TAG.sub(" ", row["text"]).strip()
        row["query"] = clean
        row["previous"] = neighbour
        row["duplicate"] = seen.setdefault((field, row["text"]), row["id"])
        if not clean:
            row["route"] = "citation only"
        elif ASIDE.fullmatch(clean):
            row["route"] = "possible commentary"
        elif clean.endswith("?"):
            row["route"] = "question"
        elif REFERENT.match(clean) or row["text"] != row["context"]:
            row["route"] = "context needed"
        else:
            row["route"] = "claim candidate"


def retrieve(rows, evidence):
    annotate(rows)
    index = {eid: terms(e["text"]) for eid, e in evidence.items()
             if len(TOKEN.findall(e["text"])) >= 3}
    freq = Counter(t for tokens in index.values() for t in tokens)
    weights = {t: 1 + math.log((1 + len(index))/(1 + n)) for t, n in freq.items()}
    for row in rows:
        row["refs"] = []
        if row["route"] in ("citation only", "possible commentary"):
            continue
        direct = terms(row["query"])
        context = set()
        if row["route"] == "context needed":
            context = terms(SOURCE_TAG.sub(" ", row["previous"] + " " + row["context"])) - direct

        def score(eid):
            words = index[eid]
            shared = direct & words
            if not any(not t[0].isdigit() for t in shared):
                return 0
            weight = sum(weights[t] for t in sorted(shared))
            extra = sum(weights[t] for t in sorted(words & context))
            return (weight + min(weight * 0.5, extra * 0.35)) / math.sqrt(len(words))

        scores = {eid: score(eid) for eid in index}
        seen = set()
        for eid in sorted(scores, key=lambda e: (-scores[e], int(e[1:]))):
            if not scores[eid]:
                break
            item = evidence[eid]
            if item["text"] not in seen:
                row["refs"].append(dict(item, id=eid))
                seen.add(item["text"])
            if len(row["refs"]) == 2:
                break


def priority(row):
    if "guardian" in row and (bool(row["mini"]) != bool(row["guardian"]) or
                              (row["mini"] and not set(row["mini"]) & set(row["guardian"]))):
        return 0
    if row.get("duplicate", row["id"]) != row["id"]:
        return 5
    if row.get("route") in ("citation only", "possible commentary"):
        return 4
    if not row["refs"]:
        return 1
    return 2 if not row.get("mini") else 3
