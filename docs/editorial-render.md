# Approved script rendering (integrated mode only)

An opt-in production policy admits only scripts with current human approval
and a matching successful verification report. Existing host profiles are
read without modification; a missing configured reference recording blocks
submission. The cold open maps to existing intro lines, the transcript to
script, and the artwork prompt to the existing image prompt. No music is
selected automatically. The renderer retains its existing text normalization,
chunk construction, readiness checks, queue and manifests.

The editorial render.sqlite3 ledger records episode ID, exact script revision
and digest, submission state and returned production job ID. Before calling
the renderer a durable submitting record is written. Any ambiguous failure
or interrupted submission is held as uncertain; it is never blindly replayed.
Preflight failures can be retried. Linked job progress is polled through the
existing status function. An edit after admission does not cancel previously
admitted audio; that audio belongs to the earlier approved revision, not a
new release. No release or publication is enabled. Manual reconciliation of
uncertain submissions, audio QA and release review remain outstanding.
No changes to the renderer, legacy manifests, host profiles or deployment.
