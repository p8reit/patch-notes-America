# Studio V2 integration

The TowerDoom export from local HEAD 3a22a29 (29 files, no deletions)
is integrated with the published long-draft repair. Four overlapping
files were identical. Story pairing keeps the Q&A filter. Verification
uses bounded production batches and retains preview and numeric checks.
The original checkout and its runtime configuration remain separate.

## Validate the Docker plan without starting services

Run from the clean staged source directory. The V2 override selects the
integrated factory with one worker. Keep GPU_MODEL_HANDOFF enabled.
The default Compose command still launches the original entry point.

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.studio-v2.yml config --quiet
```

For a disposable image check using only committed files, run from the same
checkout with Bash and Docker. This runs no application lifespan or workers.

```bash
set -o pipefail
image="patchnotes-studio-v2:$(git rev-parse --short HEAD)"
git archive HEAD Dockerfile requirements.txt app config episodes | docker build -t "$image" -
docker run --rm --network none "$image" python -c 'from app.editorial_integrated import create_app; routes={r.path for r in create_app().routes}; assert {"/stories","/stories/script/{anchor}","/pause-reviews"} <= routes'
```

Keep production on hold. Starting Studio can resume persisted work and scan
completed masters. Before cutover, verify backups, host configuration, model
volumes, GPU readiness, port mappings and all bind mounts. Never point two
workers at the same data. Qualify on isolated copies with local models.
Require separate human research, script and release decisions. Do not publish.
Retain the old image, checkout and matching data snapshot for rollback.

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

## Optional TowerDoom voice comparison

Run only during an approved audition window with other inference paused.
The queue check is a snapshot. The diagnostic shares GPU 0 and cannot reserve
it against other processes. Keep production on hold. Use the existing local
Chatterbox image and populated model volume. If offline startup fails, check
the cache, available VRAM and image version before retrying.

From the integration checkout, set HOST_ID to the selected host's directory
name and supply both paths in the desired order. Docker needs sudo access.

```bash
bash scripts/compare-voices.sh --render \
  "$HOME/repos/patch-notes-America/data/voices/${HOST_ID:?}/reference.wav" \
  "$HOME/repos/patch-notes-v2-acceptance/data/voices/$HOST_ID/reference.wav"
```

A is the first file and B is the second. The disposable container runs without
network access and reads both references and the model cache read-only. Only
its new results directory under /var/tmp is mounted writable. Keep it private.
A complete run contains A.wav, B.wav, report.json and image.txt. Disregard
partial runs. Select a reference only after listening for voice continuity,
missing or repeated words, pacing, noise and clipped endings. Record the
choice alongside the image ID and reference hash. This does not update any
host profile, approve a script or publish an episode.

The report uses the input word count and includes five 250 ms gaps in each
duration. Count errors or repetitions invalidate the rate estimate. Matched
seeds and server defaults help compare references but cannot guarantee exact
GPU reproducibility or predict the production master's final duration.

## Apply the Wade Mercer audition decision on TowerDoom

The producer selected B, the 19.11-second Studio reference. The 174-word
audition measured 176.9 WPM. Keep the existing writing policy until a longer
production-style trial confirms cadence. Voice selection grants no script or
release approval.

Use the full reference_sha256 values from the audition report for A (previous
Chatterbox reference) and B (Studio reference). Keep the report outside Git.
Run as the WSL checkout owner, with all renders and voice edits on hold.
The queue checks are snapshots. They do not lock other clients. Confirm
Chatterbox still mounts patch-notes-America/data/voices at /voices and that
the Studio data root is patch-notes-v2-acceptance/data before applying.

```bash
python3 scripts/select_studio_voice.py "$A" "$B"
python3 scripts/select_studio_voice.py "$A" "$B" --action install-b
```

The first command only checks the files. The second checks both hashes,
backs up the originals under ~/patch-notes-backups/<host-id>/<B-hash>/,
and atomically replaces only the Chatterbox reference with the Studio bytes.
It preserves file ownership and mode. If permissions fail, inspect ownership
before retrying. Confirm the hash inside the running Chatterbox container
before using the voice. This is a one-time copy. Future Studio voice uploads
still require a comparison against the separate Chatterbox mount.

For rollback while idle, set the same A and B values and run
`python3 scripts/select_studio_voice.py "$A" "$B" --action restore-a`.
Confirm Chatterbox sees A. Studio remains on B, as before installation.

## Check and back up TowerDoom application data

Use Python 3.11+ from the WSL checkout owner's account. The helper calls sudo
for Docker inspection and GNU tar only. It never starts or stops a service.
While Studio is running, check the four expected acceptance bind mounts:

```bash
python3 scripts/backup_studio.py
```

This default check creates no backup. Before planned maintenance, verify the
replacement image, confirm the production queue and editorial workers are idle,
and keep all writers off the four directories. Only after the existing Studio
has exited cleanly during the agreed maintenance window, run:

```bash
python3 scripts/backup_studio.py --backup
```

Allow room for both an uncompressed archive and a temporary restore. A new
private folder under ~/patch-notes-backups contains studio.tar, manifest.json
and SHA256SUMS. Only a successful exit with all three files is valid.
From that folder run `sha256sum -c SHA256SUMS` before relying on the archive.
Never upload the archive. It may contain private voices, credentials and media.
Store a second protected copy separately before cutover.

The helper compares the archive with disk, restores into temporary storage
and checks SQLite integrity there. Unexpected mounts, links, a changed
container state or failed checks block acceptance. Keep the original container,
image, environment and existing data intact. This archive covers config, data,
episodes and output only. It excludes model volumes, separate Chatterbox
references, external control files and container settings. Retain those
separately. For a rollback drill restore into a new empty location and verify
the matching old image and mount plan before any switchover. Never extract
over a working installation.

## Rehearse with the replacement image

Keep the old application stopped. Set BACKUP to the verified private directory.
Use the validated image and run from the integration checkout.

```bash
sudo docker run --rm -i --network none \
  --mount "type=bind,src=${BACKUP:?},dst=/backup,readonly" \
  patch-notes-studio-v2:qualification-97f1370 python - < scripts/rehearse_studio.py
```

This checks the archive checksum and counts, then reads the restored editorial
workspace and job manifests inside a disposable container. It tests the Story
Desk page and state and the Pause Reviews page without application startup.
Media is excluded from this rehearsal. The preceding cold backup checks all
files. Enabled automatic rendering, unresolved render links or resumable jobs
block this step. Keep production on hold and review any scheduled writing
before starting a live worker. This test does not verify GPU access, model
services, live environment variables or media playback.

## Prepare a stopped application candidate

Run from the integration checkout after the cold backup and image checks.
Use the same private BACKUP folder. Leave the original stopped.

```bash
python3 -m scripts.prepare_studio "$BACKUP"
```

The helper checks that the original container still matches the backup,
rehearses the scheduler on the disposable restore, and compares archived
files against the original mounts. Existing writing jobs or research that
would queue on startup stop preparation. The enabled policy itself stays
unchanged. New research approvals can still trigger writing after startup.

The helper creates patch-notes-studio-v2-candidate-97f1370 with restart
disabled and checks the image, mounts, command, network, loopback port and
inherited environment. It does not start the candidate or rename the old
application. A name collision or failed verification requires inspection.
Do not share docker inspect output containing credentials. The candidate
shares live data with the original. Never run both. Before starting either,
review scheduling, recovery, the original restart policy and any external
service manager that might start the other container.

## Long draft recovery

The writing job saves the first draft. Verification separately expands eligible
short 25-minute drafts in memory. A completed writing job alone does not indicate
a release-ready script. Repeated and oversized additions are rejected and retried
with a shorter request and another supported focus when available. The limits
are three attempts per passage and 24 expansion requests overall. An empty
response, malformed output or service failure stops expansion. A failed run
saves no partial script. Retrying a failed verification starts from the saved
revision, so earlier in-memory additions from that failed run are unavailable.

After deploying the fix, open the existing Script Desk entry and use
**Retry verification** once on the failed revision. Do not create a second
episode. Review the result for evidence, on-air citations, length, cold open,
repetition and factual errors. The saved opening and original narration are
retained by expansion. A corrected revision still requires human approval.

## Stage the passage retry image on TowerDoom

From the integration checkout run `python3 -m scripts.stage_33342f7` to inspect
candidate 97f1370 and the locally built qualification-33342f7 image. Confirm
the production queue and editorial workers are idle before cleanly stopping
candidate 97f1370. Keep the original app stopped. Run
`python3 -m scripts.stage_33342f7 --stage` to create a fresh cold backup,
rehearse it offline and create the stopped replacement. Keep the printed
backup directory. No service starts automatically. The candidates share
storage, so never run both. On failure inspect the error before starting either.

## Ambiguous narration citations

Qualification on 33342f7 reached review after expansion. Revision 2 failed
when a finding for p243 quoted text found in p244, p254 and p261. No expanded
revision was committed. For a long draft, if the normal second review still
misattributes a sentence, Studio reviews that batch in two non-overlapping
sets of IDs. Both requests retain the original context and evidence. Each
gets one attempt. An invalid response fails verification without saving a
partial revision. A valid report still requires human review for repetition,
source attribution and length. The next live run must confirm model behavior.

On TowerDoom run `bash scripts/build_review_update.sh`, then
`python3 -m scripts.stage_33342f7 --review-update` for inspection.
Check live readiness against candidate 33342f7 before stopping it. Only
after a clean stop run `python3 -m scripts.stage_33342f7 --review-update --stage`
to back up that candidate and prepare 2337bd6. Keep both older containers
stopped when using the replacement. No helper starts Studio.

## Live script verification

Script Desk refreshes every four seconds while verification is pending or
running. Expansion counts describe the unsaved working draft. During review
the batch count includes the final combined opening and ending check. Retry
groups belong to the current batch. Time since last update measures worker
milestones, not model tokens or a timeout. The integrated worker keeps only
the current revision's counters in memory. Reloading the page reads those
counters again. Restarting Studio clears them. Approval rules are unchanged.

Build with `bash scripts/build_review_update.sh --progress` from the local
qualification-2337bd6 image. Inspect with `python3 -m scripts.stage_33342f7 --progress`.
After verification finishes, use check_studio_idle.py inside candidate 2337bd6
before stopping it. Only after a clean stop run
`python3 -m scripts.stage_33342f7 --progress --stage` for a fresh backup and
offline rehearsal. Start candidate 3ea422a only after staging succeeds and
keep all older Studio containers stopped.

## Contradiction evidence checks

Attempt four stopped on revision 2 because the reviewer supplied no valid
evidence ID for a contradiction. This is an invalid review, not an established
factual error. The local model now receives separate permitted outputs for
contradictions and other findings. A contradiction requires a supplied ID.
Studio independently checks responses and keeps invalid reviews ineligible
for approval. Script Desk maps known failures to fixed explanations and
does not show raw exception text. Live model qualification is still required.

To upgrade directly from candidate 2337bd6, build with
`bash scripts/build_review_update.sh --evidence` and inspect with
`python3 -m scripts.stage_33342f7 --evidence`. This image includes progress.
After checking that the source is idle and stopping it cleanly, use
`python3 -m scripts.stage_33342f7 --evidence --stage` for a fresh backup and
rehearsal before starting candidate fef2438. Never run two Studio candidates
against the same data. If already running 3ea422a, do not use this cutover.

The live idle check and offline rehearsal allow an existing queued writing
job more than 15 minutes in the future. This cutover buffer never changes
the scheduler. Running, overdue and imminent work still block staging.
The rehearsal checks that reconciliation on the disposable copy leaves
scheduled jobs unchanged. A scheduled job can run normally when due after
startup. Recheck readiness just before shutdown. Do not interrupt feedback
or verification to install an update.

## Long draft qualification from fef2438

From the integration checkout on TowerDoom, confirm the running source is
candidate fef2438 and older candidates remain stopped. Build the pinned Git
source with `bash scripts/build_review_update.sh --long-draft`. The isolated
image checks use no production volumes. Inspect without stopping Studio with
`python3 -m scripts.stage_33342f7 --long-draft`. Keep production on hold.

Only after confirming idle workers, preserved schedules and a clean source
stop, use `python3 -m scripts.stage_33342f7 --long-draft --stage` for the cold
backup, rehearsal and stopped candidate e233ce5. Save the backup manifest.
Never run two candidates on this storage. Existing in-range revisions do
not trigger the underlength expansion guard. Preserve the original revision
and review any new script separately before approving it.

## Opening-only feedback qualification from e233ce5

Leave active verification running. After Studio is idle, build the pinned
5579624 application with `bash scripts/build_review_update.sh --opening` and
inspect with `python3 -m scripts.stage_33342f7 --opening`. Keep fef2438 and
older candidates stopped. Recheck workers and scheduled work before shutdown.
Only after a clean stop of e233ce5, use
`python3 -m scripts.stage_33342f7 --opening --stage` for a fresh backup,
offline rehearsal and stopped candidate. Retain the new manifest. Never
start two candidates on shared storage. Production remains on hold.

## Verification recovery from 5579624

After confirming idle workers, build 5d8e584 from the local 5579624 image
with `bash scripts/build_review_update.sh --review-split`. Inspect with
`python3 -m scripts.stage_33342f7 --review-split`. Recheck idle workers and
schedules, stop 5579624 cleanly, then run
`python3 -m scripts.stage_33342f7 --review-split --stage` for a fresh backup,
rehearsal and stopped candidate. Keep the manifest. Never run two candidates
on the shared data. Leave production on hold and retry only verification
of the saved opening edit after successful startup.

## Quotation recovery from 5d8e584

With workers idle, use `bash scripts/build_review_update.sh --quotes` to build
a32e439 and `python3 -m scripts.stage_33342f7 --quotes` to inspect the source.
After rechecking schedules and workers and cleanly stopping 5d8e584, run
`python3 -m scripts.stage_33342f7 --quotes --stage`. Retain the backup
manifest and require a successful rehearsal. Keep all older candidates
stopped. After startup, retry verification on the saved revision only.
Keep production on hold.

## Passage assignment from a32e439

Use `bash scripts/build_review_update.sh --passages` to build 016a676 from
a32e439 and `python3 -m scripts.stage_33342f7 --passages` to inspect it.
Confirm idle workers and schedules before a clean stop of a32e439. Then run
`python3 -m scripts.stage_33342f7 --passages --stage` for a fresh backup,
offline rehearsal and stopped candidate. Keep the manifest and leave older
candidates stopped. After startup, retry verification of the saved revision.
Keep production on hold.
