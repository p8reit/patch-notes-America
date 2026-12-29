# Studio V2 qualification handoff · 29 December 2026

Resume in Ubuntu WSL on TowerDoom. Production remains on hold. Preserve
local edits, all original audio, approved research, schedules and backups.
Work on integration/studio-v2 only. Leave main unchanged. Require separate
human approvals for research, the exact script revision and final release.
Never publish automatically. Keep model calls and audio production local.

## Last observation

The recyclable plastic from carbon dioxide episode was expanding passage 22
with 21 accepted passages, 5,044 working words against about 5,200, elapsed
17m 15s and an update 6s earlier. These were live counters, not a saved
revision or proof of a 25-minute runtime. No final outcome was observed.
Leave WSL, Docker and Studio running. Do not repeat the retry or restart
services on the basis of this snapshot. The progress display is in memory.
A feedback job ran after revision 2 failed. Resolve the current revision
from Script Desk before acting.

The last reported candidate was fef2438, including evidence requirements,
live progress, failure explanations and bounded retries. Tooling baseline
ec42d61 preserves future writing slots. The previous candidate 2337bd6
shares storage and must remain stopped. The latest staging rehearsal passed.
Find the matching pre-cutover backup manifest under ~/patch-notes-backups
before any rollback. Earlier backups predate recent edits. A separate AI
chip exports episode was scheduled for 30 December at 04:00 Eastern.
Check its current status without rescheduling it.

## First checks in WSL

Run these read-only checks in the local checkout. Confirm this is the
intended host. Do not start a second container if the service is unavailable.

```bash
cd ~/repos/patch-notes-v2-clean
git status -sb
git log -1 --oneline
sudo docker ps -a --filter name=patch-notes-studio-v2
curl -fsS http://127.0.0.1:8083/api/production-queue
curl -fsS http://127.0.0.1:8083/api/health
sudo docker exec -i patch-notes-studio-v2-candidate-fef2438 python - < scripts/check_studio_idle.py
```

An outstanding work result is expected during verification. Open the existing
draft from http://127.0.0.1:8083/stories and inspect its revision, feedback,
approval and check status. If running, observe until terminal. If failed,
capture the exact reason and revision before deciding on a repair. Do not
create a duplicate episode. For future updates, first confirm the integration
branch and preserve local edits, then use the Git installation command
`git pull --ff-only origin integration/studio-v2`. No rebuild is needed to
resume monitoring.

## Remaining acceptance work

Earlier runs failed at expansion passages 4 and 21, then on a misattributed
quote and a contradiction without a valid evidence ID. The new safeguards
still need live qualification. Inspect repetition, source IDs, Markdown,
cold open, unsupported claims, attribution, word count and actual pacing.
A reviewed result still requires human script approval. Confirm automatic
rendering remains disabled before approval. Keep production on hold.

After explicit authorization for qualification audio, use the selected Wade
Mercer Studio B voice, check CUDA and model handoff, preserve original WAVs
and verify decoded order, duration, silence, clipping, repetition and release
readiness. Record performance, defects, recovery and human listening results.
Prior 1,500-second simulated runs including three restarts passed. Real audio
and final human acceptance remain outstanding. See docs/v2-integration.md.
