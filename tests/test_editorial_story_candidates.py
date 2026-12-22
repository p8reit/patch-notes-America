import json
import pytest
from app.editorial_story_candidates import related_pairs, check_related_evidence


def item(key, host, title, summary, date="2026-12-16T12:00:00+00:00"):
    return {"id":key, "payload":{"title":title,"summary":summary,"category":"science",
             "url":f"https://{host}/{key}", "published_at":date}}


def test_related_pair_uses_summaries_and_distinct_hosts():
    a = item("a","example.org","Lithium battery factory opens in Nevada",
             "Redwood launches recycling plant for electric vehicle batteries")
    b = item("b","example.com","Redwood expands recycling capacity",
             "The Nevada lithium battery factory opened Tuesday")
    c = item("c","example.net","School opens library in Nevada","Students celebrate")
    pairs = related_pairs([a,b,c])
    assert len(pairs) == 1
    assert {m["id"] for m in pairs[0]["members"]} == {"a","b"}
    assert related_pairs([a,b], {"astronomy"}) == []
    b["payload"]["url"] = "https://example.org/b"
    assert related_pairs([a,b]) == []


def test_evidence_check_requires_grounded_quotes():
    sources = [{"id":"a","excerpt":"Redwood opened its Nevada battery recycling factory Tuesday."},
               {"id":"b","excerpt":"The Nevada battery recycling factory began operations Tuesday."}]
    doc = {"related":True,"reason":"Both describe factory opening","quotes":[
        {"source_id":s["id"],"quote":s["excerpt"]} for s in sources]}
    assert check_related_evidence(sources, lambda _: json.dumps(doc))[0]
    doc["quotes"][0]["quote"] = "This invented excerpt is not grounded in source text."
    with pytest.raises(ValueError, match="not found"):
        check_related_evidence(sources, lambda _: json.dumps(doc))
    doc["related"] = False
    assert not check_related_evidence(sources, lambda _: json.dumps(doc))[0]


def test_qa_headline_format_is_not_shared_evidence():
    science = item("a", "science.example", "AI in science: 5 existential questions, answered",
                   "Adam had three mechanical arms and a centrifuge to investigate yeast genetics.")
    politics = item("b", "politics.example", "Why does the US give Israel so much aid? Your questions answered",
                    "Listeners ask about foreign aid and congressional opposition.")
    assert related_pairs([science, politics]) == []

    # Keep legitimate Q&A pairs when the subject itself overlaps.
    experiment = item("c", "lab.example", "Yeast genetics questions answered",
                      "Adam performs a laboratory experiment for science.")
    assert related_pairs([science, experiment])
