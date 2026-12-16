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
