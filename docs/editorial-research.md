# Research dossier contract

An editorial dossier contains an angle, source records and claim records.
Source records have stable IDs, title, URL, retrieval date and optional publication
date. Claims contain an ID, statement, status and evidence references with an
explanation and relation (supports, contradicts or context). Supported and
contradicted claims must have corresponding evidence. Uncertain and unverified
claims remain visible for human review.

The validator is a structural check only. It does not fetch URLs, establish
public address reachability, prove claims, or assess source independence.
Future retrieval adapters must separately enforce outbound network restrictions,
redirect validation, response limits and untrusted-document handling.

config/editorial-policy.json is the proposed version 1 policy configuration.
It is not yet loaded by the existing writing engine and does not alter its
defaults. Long-format target values are initial configurable assumptions.

Run PYTHONPATH=. pytest -q tests/test_editorial_research.py.
