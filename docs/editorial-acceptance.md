# Studio 2.0 acceptance checkpoint

Use a separate worktree and lab data directory. Do not clean/reset production,
copy secrets into Git, or run two application processes against one GPU.

## Gate A — offline regression

From the isolated worktree, with its Python environment activated:

    PYTHONPATH=. python -m pytest -q tests/test_editorial*.py
    PYTHONPATH=. python -m pytest -q
    python -m compileall -q app/editorial*.py
    git diff --check

Do not advance if tests fail. Existing production tests include dependencies
such as Node and FFmpeg; record missing prerequisites separately from code failures.

## Gate B — live isolated runtime

Verify AA-Voice is moved, model installed, GPU handoff and Chatterbox readiness.
Use a separately planned integrated deployment with one app process, isolated
output/editorial directories and authorized voice profiles. Do not change
production deployment until reviewed. No automatic publishing exists.

Start with automation disabled. Use two known source excerpts and a short
3–5 minute script. Review research, generate and verify script, request feedback,
approve the exact revised script, enable render policy, check progress, inspect
QA, listen in existing studio, prepare release and confirm final approval.
Confirm no release of stale revisions and no network publication.

## Gate C — recovery

Test interrupted discovery/research/writing, stale feedback, interrupted
submission, completed audio recovery, artifact tampering and release invalidation.
Uncertain render intents retain request and admission time. Explicit operator
reconciliation adopts only a unique matching durable manifest with matching
text, host profile and intro settings. No match or multiple matches remain
held; older uncertain records without intent require manual investigation.
Identical manual jobs can be indistinguishable; matching is not proof of
origin. Never automatically retry an uncertain submission.

## Gate D — full episode

Only after the above pass, generate a 20–30 minute Hotfix and review voice,
pronunciation, factual quality, cold open and release audio. Cover art and
publication integration are separate acceptance gates.


## Gate B0 — one-shot editorial preview

Before live audio tests, save feeds with recurring policies disabled. Run a
five-minute test with no topic filter. Refresh the editorial overview and inspect
feed health, selection counts, research excerpts, script and final consistency
findings. Require two accessible distinct hostnames; do not treat this as proof
of independent corroboration. If no matching story exists, inspect diagnostics
and adjust feeds rather than lowering evidence requirements.

Confirm that the test creates no production episode, approval or render job.
Explicitly hand off its research, approve the exact dossier, then adopt the
matching test script if eligible. Run normal production verification before
script approval. Repeating handoff must not overwrite existing edits. Check that
changed research blocks adoption. Repeat with a 25-minute target only after
the short preview passes. Compare actual word count against the 140 WPM target.

For the consolidated preview candidate, run `PYTHON=.venv/bin/python bash scripts/editorial-preflight.sh <full-commit-sha>` from a clean isolated worktree with its existing dependencies installed. The preflight runs editorial and full regression suites, dependency and syntax checks, and verifies the worktree. It never starts services or alters deployment. Do not build or replace a container if it fails. Wider internet discovery, same-port frontend exposure, artwork/publishing, semantic deduplication and model replacement are deferred until the core acceptance gates pass.

Gate B0 quality: a completed job alone is insufficient. Require a clean final consistency review, target word count within ±15%, no duplicated cold open or repeated CTA, no invented promotional destinations, accurate attribution and neutral framing, early humorous CTA and constructive close. Review against the actual saved excerpts before any handoff. A technical preview that fails quality must not be adopted. Retest writing from the same saved failed research when available.

## Offline production reliability check

From an isolated Studio V2 checkout with the application dependencies, pytest,
FFmpeg and FFprobe installed, run

    PYTHONPATH=. python -m pytest -q tests/test_editorial_production_reliability.py

The check uses temporary SQLite stores and output directories. It supplies
a clean model review and synthetic speech responses. The real verification
worker, approval store, render intent, audio queue, MP3 assembly, QA and
release manager run together. No live model, persistent approval, deployment
or publication is involved.

- Interrupt after durable job creation but before the editorial link is saved.
  A restart must hold the intent for operator reconciliation. Zero or multiple
  matches must leave it unresolved. A unique match recovers the existing job.
- Interrupt speech during the second chunk. Recovery must reuse the first
  recording and produce one job, one cold open and one final MP3.
- Reject zero samples, excessive clipping and repeated PCM blocks. Measure an
  interior gap and reject silent or wrong-duration MP3 copies. Check that QA
  and release review leave the original files byte-for-byte intact.
- Require a matching QA report and explicit simulated release approval. Edit
  the script, attempt stale approval, then revert to the original words.
  Both revisions require new verification and approval.

A pass establishes these offline behaviors for the tested revision. Repetition
here means repeated signal blocks. Human review still covers repeated words,
voice quality, pause edits and the final approved master on the target host.
