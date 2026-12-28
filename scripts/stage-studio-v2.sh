#!/usr/bin/env bash
# Prepare a disposable validation checkout. Never start Studio or attach volumes.
set -euo pipefail
if [[ $# != 2 || ! $1 =~ ^[0-9a-f]{40}$ ]]; then
    echo "Usage: bash scripts/stage-studio-v2.sh FULL_COMMIT NEW_DIRECTORY" >&2
    exit 2
fi
revision=$1
root=$(cd "$(dirname "$0")/.." && pwd -P)
for tool in git ffmpeg ffprobe node python3; do command -v "$tool" >/dev/null; done
git -C "$root" cat-file -e "$revision^{commit}"
umask 077
mkdir -- "$2"
cd -- "$2"
stage=$PWD
git clone --quiet --no-local --no-checkout "$root" source
git -C source checkout --quiet --detach "$revision"
unset PYTHONPATH PYTHONHOME
python3 -m venv "$stage/venv"
export PYTHON="$stage/venv/bin/python"
cd source
"$PYTHON" -m pip install -r requirements.txt pytest==9.2.0
"$PYTHON" -m pip freeze > "$stage/packages.txt"
bash scripts/editorial-preflight.sh "$revision"
printf '%s\n' "$revision" > "$stage/offline-tested-commit.txt"
for file in app/{story_desk,script_desk,pause_reviews,editorial_integrated}.py \
    app/templates/{stories,script,pause-reviews}.html app/static/{stories,script}.{css,js} \
    docker-compose.studio-v2.yml; do
    if ! git cat-file -e "HEAD:$file" 2>/dev/null; then
        echo "Incomplete V2 source. Missing $file. Keep production on hold." >&2
        exit 3
    fi
done
echo "Offline checks passed. Live qualification and human approval remain required."
