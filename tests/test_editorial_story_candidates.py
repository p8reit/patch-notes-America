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


@pytest.mark.parametrize("second,expected", [
    ("NASA's Roman Space Telescope reveals the aftermath of a galaxy collision.", False),
    ("The Earth Return Orbiter was designed for Mars Sample Return.", True),
])
def test_distinct_missions_need_shared_quote_evidence(second, expected):
    sources = [{"id": "a", "excerpt": "European Space Agency's Earth Return Orbiter for Mars."},
               {"id": "b", "excerpt": second}]
    doc = {"related": True, "reason": "Both cover space", "quotes": [
        {"source_id": s["id"], "quote": s["excerpt"]} for s in sources]}
    assert check_related_evidence(sources, lambda _: json.dumps(doc))[0] is expected


@pytest.mark.parametrize("text,blocked", [
    ("Europe currently pays €5 billion.", True),
    ("Europe pays five billion euros per year.", True),
    ("Europe could pay €5bn over the next six years.", True),
    ("Europe could pay five billion euros over the next ten years.", False),
    ("Europe could pay €5 billion over the next 10 years.", False),
])
def test_forecast_window_must_survive_narration(text, blocked):
    from app.editorial_verification import evidence_number_findings
    research = {"source_excerpts": [{"excerpt": "It may cost €5bn (£4.2bn) over the next 10 years."}],
                "claims": [{"status": "supported", "statement": "Europe currently pays €5 billion."}]}
    results = evidence_number_findings(research, {"transcript": text, "cold_open": ""})
    assert bool(results) is blocked
    assert all(item["severity"] == "blocking" for item in results)


@pytest.mark.parametrize("gap,accepted", [("", True), ("unrelated " * 30, False)])
def test_subject_can_be_named_near_quote_but_not_elsewhere(gap, accepted):
    a = "Its job done, the module would cast itself off."
    b = "The Earth Return Orbiter will catch a container."
    sources = [{"id": "a", "excerpt": "The Earth Return Orbiter approached Mars. " + gap + a},
               {"id": "b", "excerpt": b}]
    doc = {"related": True, "reason": "Same mission", "quotes": [
        {"source_id": "a", "quote": a}, {"source_id": "b", "quote": b}]}
    assert check_related_evidence(sources, lambda _: json.dumps(doc))[0] is accepted
