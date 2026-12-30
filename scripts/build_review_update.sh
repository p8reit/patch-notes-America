#!/usr/bin/env bash
# Build only from committed source and the existing local qualification image.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
base=33342f7
revision=2337bd6
if [[ ${1:-} == --progress ]]; then
    base=2337bd6
    revision=3ea422a
elif [[ ${1:-} == --evidence ]]; then
    base=2337bd6
    revision=fef2438
elif [[ ${1:-} == --long-draft ]]; then
    base=fef2438
    revision=e233ce5
elif [[ ${1:-} == --opening ]]; then
    base=e233ce5
    revision=5579624
elif [[ ${1:-} == --review-split ]]; then
    base=5579624
    revision=5d8e584
elif [[ ${1:-} == --quotes ]]; then
    base=5d8e584
    revision=a32e439
elif [[ ${1:-} == --passages ]]; then
    base=a32e439
    revision=016a676
elif (( $# )); then
    echo 'Expected --progress, --evidence, --long-draft, --opening, --review-split, --quotes, --passages or no arguments' >&2
    exit 2
fi
git archive "$revision" app | tar -x -C "$tmp"
sudo docker image inspect patch-notes-studio-v2:qualification-$base >/dev/null
image=patch-notes-studio-v2:qualification-$revision
printf 'FROM patch-notes-studio-v2:qualification-%s\nCOPY app /app/app\n' "$base" |
    sudo docker build --network=none -t "$image" -f - "$tmp"
sudo docker run --rm --network none "$image" python -c '
from app.editorial_integrated import create_app
from app.editorial_verification import MisquotedPassage
from app.editorial_long_draft import MAX_ATTEMPTS
assert MAX_ATTEMPTS == 3 and any(r.path == "/stories" for r in create_app().routes)
print("Review update image check passed")
'
if [[ $base == 2337bd6 || $base == fef2438 || $base == e233ce5 || $base == 5579624 || $base == 5d8e584 || $base == a32e439 ]]; then
    sudo docker run --rm --network none "$image" python -c '
from app.editorial_verification_worker import VerificationWorker
from pathlib import Path
assert callable(VerificationWorker.progress)
assert "verificationProgress" in Path("/app/app/static/script.js").read_text()
print("Verification progress image check passed")
'
fi
if [[ $revision == fef2438 || $revision == e233ce5 || $revision == 5579624 || $revision == 5d8e584 || $revision == a32e439 || $revision == 016a676 ]]; then
    sudo docker run --rm --network none "$image" python -c '
from app.editorial_verification import review_schema
from pathlib import Path
items = review_schema({"p1": {}}, {"e1": {}})["properties"]["findings"]["items"]
ordinary, conflict = items["anyOf"]
assert "contradiction" not in ordinary["properties"]["kind"]["enum"]
assert conflict["properties"]["evidence_ref"]["enum"] == ["e1"]
assert "escapeText(c.reason)" in Path("/app/app/static/script.js").read_text()
print("Evidence and failure message checks passed")
'
fi
if [[ $revision == e233ce5 || $revision == 5579624 || $revision == 5d8e584 || $revision == a32e439 || $revision == 016a676 ]]; then
    sudo docker run --rm --network none "$image" python -c '
from app.editorial_feedback import revise_long_script
from app.editorial_long_draft import _rejection
assert callable(revise_long_script)
assert _rejection("A *primary* ingredient.", "", "", [])
assert _rejection("New. " + "word " * 30, "", "", [])
print("Long draft and feedback checks passed")
'
fi
if [[ $revision == 5579624 || $revision == 5d8e584 || $revision == a32e439 || $revision == 016a676 ]]; then
    sudo docker run --rm --network none "$image" python -c '
from app.editorial_feedback import revise_opening, opening_only
from pathlib import Path
assert callable(revise_opening) and opening_only("Revise only the cold opening.")
assert "feedbackFailure" in Path("/app/app/static/script.js").read_text()
print("Opening and feedback status checks passed")
'
fi
if [[ $revision == 5d8e584 || $revision == a32e439 || $revision == 016a676 ]]; then
    sudo docker run --rm --network none "$image" python -c '
from app.editorial_verification import _review_with_length_recovery
from pathlib import Path
assert callable(_review_with_length_recovery)
assert "splitDepth" in Path("/app/app/static/script.js").read_text()
print("Verification split checks passed")
'
fi
if [[ $revision == a32e439 || $revision == 016a676 ]]; then
    sudo docker run --rm --network none "$image" python -c '
from app.editorial_verification import _review_duplicate_quote
from pathlib import Path
assert callable(_review_duplicate_quote)
assert "quoteGroup" in Path("/app/app/static/script.js").read_text()
print("Quotation recovery checks passed")
'
fi
if [[ $revision == 016a676 ]]; then
    sudo docker run --rm --network none "$image" python -c '
from app.editorial_verification import _review_fixed_slots
from pathlib import Path
assert callable(_review_fixed_slots)
assert "Checking passage assignments" in Path("/app/app/static/script.js").read_text()
print("Passage assignment checks passed")
'
fi
