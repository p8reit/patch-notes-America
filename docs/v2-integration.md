# Studio V2 integration

This branch combines the published editorial foundation, browser acceptance,
long-form reliability and draft-repair changes. It is a staging branch.
The default Docker command still starts the original Studio. Do not replace
the running installation with this branch until TowerDoom's newer source
has been reconciled and tested.

## Collect TowerDoom source for review

Wait until the local development session has finished editing. Use the primary
checkout that built Story Desk. Use a full clone of the integration branch
so Git can read the baseline. No virtual environment or Docker access is needed.

```bash
cd ~/repos
git clone -b integration/studio-v2 git@github.com:p8reit/patch-notes-America.git patch-notes-v2-integration
python3 patch-notes-v2-integration/scripts/export_v2_source.py \
  patch-notes-studio-v2 ~/studio-v2-source.zip
```

The Python 3.10+ helper compares working files to the published editorial
foundation. The manifest lists deletions for review only. It includes changed
application, test and script source plus selected build and editorial policy
files. Git-ignored new files, runtime data, saved episodes, audio, host profiles,
.env and Git history are excluded. The check for embedded credentials is
heuristic. Inspect the archive before sharing. It never uploads anything,
edits the source checkout or overwrites an existing archive.

## Acceptance before replacing the installation

1. Reconcile the manifest against the integration branch. Review overlapping
   changes manually, especially verification, scheduler and voice timing.
   Confirm the deployed entry point and any external launch overrides separately.
2. Test a fresh full clone using an external virtual environment. Run
   `PYTHON=/path/to/venv/bin/python bash scripts/editorial-preflight.sh "$(git rev-parse HEAD)"`
   with requirements.txt, pytest, Node, FFmpeg and ffprobe installed.
3. Exercise Story Desk, scheduled writing, review, stale approvals and recovery
   against isolated data. Confirm no automatic render or publication.
4. Keep the existing checkout, image and mounts for rollback. Verify backups
   of configuration, voices, model volumes, databases, approvals and media.
   Verify data paths before cutover. Never start two workers on the same data.
5. Record the validated commit and install from that one revision. Qualify
   the two underlength drafts on copies before retrying live jobs.
