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
