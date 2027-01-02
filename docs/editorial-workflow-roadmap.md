# Integrated editorial studio

## Product goal

One episode identity from discovery, research and evidence review through script,
production, QA, release approval and publication. Human decisions remain mandatory
at research, script and release gates. Imported JSON remains supported.

## Editorial defaults

Wade Mercer is the default solo host. Hotfix is the primary format; favor two or
three substantive episodes weekly rather than daily volume. Proposed target:
20–30 minutes at an estimated 140 words/minute; retain explicit episode overrides.
Other formats include Deep Dive, Weekly Patch, Version History, Changelog,
Bug Report and Patch Notes: 101. Favor topic variety and reserve space coverage
for significant stories. Prefer primary evidence and independent corroboration,
distinguish verified findings from uncertainty, verify dates and calculations,
and avoid partisan advocacy. Keep the cold open within 25 seconds, use a fresh
brief humorous CTA near the beginning, and finish Hotfix with a positive item.
Keep citations and production instructions separate from spoken narration.
Maintain the current import schema and existing host identities.

## Phase 1: domain foundation

The new app/editorial_workflow.py module provides immutable current revisions,
canonical JSON fingerprints, ordered approvals, stale revision rejection, and
downstream invalidation. It is deliberately not wired into existing APIs. It
does not yet store content, authenticate reviewers, maintain an audit history,
or enforce approvals on rendering or publishing. Its release flag is not a
publication authorization until integration enforces exact asset matching.

## Follow-on milestones

1. Explicitly approve additive persistent data contracts: separate SQLite
   workflow store, immutable payloads and append-only approval/audit events,
   transactional optimistic concurrency, migration and backup tests.
2. Add discovery, source retrieval, evidence dossiers and research review UI.
   Treat fetched text as untrusted; restrict network retrieval and record
   source provenance. Never treat model confidence as evidence.
3. Add versioned writing policies, script generation, claim verification,
   revision comparisons and script review.
4. Specifically approve integration with the protected rendering boundary.
   Associate durable jobs with approved script and configuration digests.
   Preserve existing rendering, cancellation and recovery semantics.
5. Check audio integrity, duration, loudness, silence and transcript alignment;
   assemble exact asset manifests and require release approval.
6. Implement supported publishing adapter or manual handoff, with explicit
   release authorization, durable publication receipts and duplicate prevention.
7. Add analytics and retire only verified obsolete paths.

## Validation and deployment

Run PYTHONPATH=. pytest -q tests/test_editorial_workflow.py followed by the
full suite. No GPU is needed for domain tests. No production data migration or
deployment is needed for this initial domain-only change. Do not deploy as
a functioning end-to-end editorial workflow until integration is complete.
