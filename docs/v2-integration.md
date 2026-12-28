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

## Install a pinned validation copy

Use Linux or WSL with Python 3.12 and venv, Git, Node, FFmpeg and ffprobe.
Run from a full integration clone. Choose a new directory outside all Studio
checkouts and production mounts. The script uses only committed files, installs
Python dependencies from the configured package index, and starts no services.

```bash
revision=$(git rev-parse HEAD)
bash scripts/stage-studio-v2.sh "$revision" "$HOME/studio-validation-$revision"
```

The new directory contains source, a virtual environment, resolved package
versions and, after successful tests, offline-tested-commit.txt. Exit 3 after
preflight means Story Desk source is incomplete. Keep the existing installation
in place. Even exit 0 covers only offline tests and source presence. Review
the launch command, data mounts and human checkpoints before any live run.
Use another new directory for retries. No rollback of Studio is needed.
