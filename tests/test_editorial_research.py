from copy import deepcopy
import pytest

from app.editorial_research import validate_dossier, review_summary


@pytest.fixture
def dossier():
    return {"angle": "Engineering review",
            "sources": [{"id": "s1", "title": "Official report",
                         "url": "https://example.org/report", "retrieved_on": "2026-12-15"}],
            "claims": [{"id": "c1", "statement": "A report exists", "status": "supported",
                        "evidence": [{"source_id": "s1", "relation": "supports",
                                      "note": "Report header"}]}]}


def test_summary(dossier):
    assert validate_dossier(dossier) == dossier
    assert review_summary(dossier)["claim_counts"]["supported"] == 1


def test_dangling_evidence(dossier):
    dossier["claims"][0]["evidence"][0]["source_id"] = "missing"
    with pytest.raises(ValueError, match="unknown source"):
        validate_dossier(dossier)


def test_supported_requires_evidence(dossier):
    dossier["claims"][0]["evidence"] = []
    with pytest.raises(ValueError, match="corresponding"):
        validate_dossier(dossier)


def test_unverified_is_flagged(dossier):
    dossier["claims"][0].update(status="unverified", evidence=[])
    assert review_summary(dossier)["requires_attention"] == ["c1"]


def test_duplicate_source(dossier):
    dossier["sources"].append(deepcopy(dossier["sources"][0]))
    with pytest.raises(ValueError, match="Duplicate"):
        validate_dossier(dossier)


def test_nonweb_source_rejected(dossier):
    dossier["sources"][0]["url"] = "file:///etc/passwd"
    with pytest.raises(ValueError, match="web reference"):
        validate_dossier(dossier)
