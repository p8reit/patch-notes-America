#!/usr/bin/env bash
# Build only from committed source and the existing local qualification image.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
git archive 2337bd6 app | tar -x -C "$tmp"
sudo docker image inspect patch-notes-studio-v2:qualification-33342f7 >/dev/null
image=patch-notes-studio-v2:qualification-2337bd6
printf 'FROM patch-notes-studio-v2:qualification-33342f7\nCOPY app /app/app\n' |
    sudo docker build --network=none -t "$image" -f - "$tmp"
sudo docker run --rm --network none "$image" python -c '
from app.editorial_integrated import create_app
from app.editorial_verification import MisquotedPassage
from app.editorial_long_draft import MAX_ATTEMPTS
assert MAX_ATTEMPTS == 3 and any(r.path == "/stories" for r in create_app().routes)
print("Review update image check passed")
'
