# Candidate inbox and research prompt

The independent CandidateInbox uses a dedicated new SQLite file, separate from
the editorial workflow database and all legacy production data. It preserves
new, selected and dismissed decisions across repeated discovery results.
Metadata changes advance the version and invalidate stale operator decisions.
The inbox is a library component, not yet connected to the discovery CLI or
browser. Selecting a candidate does not create an episode or approve research.

The research prompt helper accepts supplied excerpts and editorial policy,
and validates that model-returned source metadata matches supplied sources.
This is structural provenance validation, not a truth or quotation checker.
No model invocation or automated article retrieval is implemented here.

Tests: PYTHONPATH=. pytest -q tests/test_editorial_candidates.py tests/test_editorial_research_prompt.py
