# Build using stdin only. No Studio workspace or operator credentials needed.
FROM python:3.11-slim
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cu126 torch==2.8.0
RUN pip install --no-cache-dir transformers==4.57.6 accelerate==1.12.0 bitsandbytes==0.48.2 sentencepiece==0.2.1 protobuf==5.29.5
ARG CHECKER
ENV HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_XET=1
RUN python - <<'PY'
import json, os
from huggingface_hub import model_info, snapshot_download
name = {"mini":"lytang/MiniCheck-Flan-T5-Large", "guardian":"ibm-granite/granite-guardian-3.3-8b"}[os.environ["CHECKER"]]
info = model_info(name)
license_id = (info.card_data or {}).get("license")
print(name, info.sha, license_id, flush=True)
files = [entry.rfilename for entry in info.siblings]
weights = "*.safetensors" if any(f.endswith(".safetensors") for f in files) else "pytorch_model*.bin"
snapshot_download(name, revision=info.sha, local_dir="/checker",
                  allow_patterns=[weights, "*.json", "*.model", "*.jinja", "README.md", "LICENSE*"])
with open("/identity.json", "w") as f:
    json.dump(dict(model=name, revision=info.sha, license=license_id), f)
PY
ENV HF_HUB_OFFLINE=1 HF_HOME=/tmp/hf HOME=/tmp
