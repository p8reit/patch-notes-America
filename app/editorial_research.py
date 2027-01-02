"""Validate structured research evidence without claiming automated verification."""
from urllib.parse import urlsplit
from datetime import date


STATUSES = {"supported", "uncertain", "contradicted", "unverified"}
RELATIONS = {"supports", "contradicts", "context"}


def validate_dossier(document: dict) -> dict:
    """Require traceable evidence for supported/contradicted material claims.

    This validates structure, not factual truth or source independence.
    Sources are stored as references; this function never fetches URLs.
    """
    if not isinstance(document, dict):
        raise ValueError("Research dossier must be an object")
    if not isinstance(document.get("angle"), str) or not document["angle"].strip():
        raise ValueError("Research angle is required")
    sources = document.get("sources")
    claims = document.get("claims")
    if not isinstance(sources, list) or not sources or not isinstance(claims, list) or not claims:
        raise ValueError("Sources and claims are required")
    source_ids = set()
    for source in sources:
        if not isinstance(source, dict):
            raise ValueError("Invalid source")
        for key in ("id", "title", "url", "retrieved_on"):
            if not isinstance(source.get(key), str) or not source[key].strip():
                raise ValueError(f"Source {key} is required")
        if source["id"] in source_ids:
            raise ValueError("Duplicate source ID")
        source_ids.add(source["id"])
        parsed = urlsplit(source["url"])
        if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Source must have a public web reference without credentials")
        date.fromisoformat(source["retrieved_on"])
        if source.get("published_on"):
            date.fromisoformat(source["published_on"])
    claim_ids = set()
    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError("Invalid claim")
        for key in ("id", "statement", "status"):
            if not isinstance(claim.get(key), str) or not claim[key].strip():
                raise ValueError(f"Claim {key} is required")
        if claim["id"] in claim_ids:
            raise ValueError("Duplicate claim ID")
        claim_ids.add(claim["id"])
        if claim["status"] not in STATUSES:
            raise ValueError("Unknown claim status")
        evidence = claim.get("evidence", [])
        if not isinstance(evidence, list):
            raise ValueError("Evidence must be an array")
        relations = set()
        for item in evidence:
            if not isinstance(item, dict) or item.get("source_id") not in source_ids:
                raise ValueError("Evidence references an unknown source")
            if item.get("relation") not in RELATIONS:
                raise ValueError("Unknown evidence relation")
            if not isinstance(item.get("note"), str) or not item["note"].strip():
                raise ValueError("Evidence explanation is required")
            relations.add(item["relation"])
        required = {"supported": "supports", "contradicted": "contradicts"}.get(claim["status"])
        if required and required not in relations:
            raise ValueError("Claim status requires corresponding evidence")
    return document


def review_summary(document: dict) -> dict:
    validate_dossier(document)
    counts = {status: 0 for status in sorted(STATUSES)}
    for claim in document["claims"]:
        counts[claim["status"]] += 1
    return {"source_count": len(document["sources"]), "claim_counts": counts,
            "requires_attention": [claim["id"] for claim in document["claims"]
                                   if claim["status"] != "supported"]}
