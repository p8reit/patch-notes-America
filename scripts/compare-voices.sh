#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 3 || $1 != --render ]]; then
    echo 'Usage: bash scripts/compare-voices.sh --render first.wav second.wav' >&2
    exit 2
fi
runner=$(realpath "$(dirname "$0")/voice_ab.py")
first=$(realpath -e "$2")
second=$(realpath -e "$3")
[[ -f "$first" && -f "$second" ]]
image=$(sudo docker inspect --format '{{.Image}}' patch-notes-america-chatterbox-1)
volume=patch-notes-america_chatterbox-models
sudo docker volume inspect "$volume" >/dev/null
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:8083/api/production-queue |
    python3 -c 'import json,sys
q=json.load(sys.stdin)
if q["active"] is not None or q["waiting"] != []: sys.exit("Production queue busy")'
out=$(mktemp -d /var/tmp/studio-voice-XXXXXXXX)
echo "Private results directory $out"
sudo docker run --rm --network none --gpus device=0 --name studio-voice-comparison \
    --env CHATTERBOX_DEVICE=cuda --env HF_HUB_OFFLINE=1 --env TRANSFORMERS_OFFLINE=1 \
    --mount "type=volume,src=$volume,dst=/models,readonly,volume-nocopy" \
    --mount "type=bind,src=$first,dst=/voices/A.wav,readonly" \
    --mount "type=bind,src=$second,dst=/voices/B.wav,readonly" \
    --mount "type=bind,src=$runner,dst=/service/voice_ab.py,readonly" \
    --mount "type=bind,src=$out,dst=/results" \
    "$image" python3 /service/voice_ab.py
printf '%s\n' "$image" > "$out/image.txt"
sudo chown "$(id -u):$(id -g)" "$out"/{A.wav,B.wav,report.json}
echo "Review A.wav, B.wav and report.json in $out"
