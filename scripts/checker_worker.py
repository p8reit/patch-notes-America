"""Runs only in the disposable offline checker container. Document and claim pairs arrive via stdin."""
import json
import math
import re
import sys
from time import monotonic


def guardian_support(answer):
    # IBM's groundedness criterion asks if a risk is present.
    match = re.fullmatch(r"\s*(?:<think>\s*</think>\s*)?<score>\s*(yes|no)\s*</score>\s*",
                         answer, flags=re.I)
    if not match:
        raise ValueError("Missing or ambiguous groundedness score")
    return match[1].lower() == "no"


def mini_support(probability):
    if not math.isfinite(probability) or not 0 <= probability <= 1:
        raise ValueError("Invalid MiniCheck probability")
    return probability > 0.5


def main():
    import torch
    from transformers import (AutoModelForCausalLM, AutoModelForSeq2SeqLM,
                              AutoTokenizer, BitsAndBytesConfig)

    spec = json.load(sys.stdin)
    with open("/identity.json") as source:
        identity = json.load(source)
    if identity["model"] != spec["model"] or not torch.cuda.is_available():
        raise RuntimeError("Wrong model or no CUDA")
    if spec.get("revision") and spec["revision"] != identity.get("revision"):
        raise RuntimeError("Unexpected checker revision")
    start = monotonic()
    tok = AutoTokenizer.from_pretrained("/checker", local_files_only=True, trust_remote_code=False)
    mini = spec["model"] == "lytang/MiniCheck-Flan-T5-Large"
    options = dict(local_files_only=True, trust_remote_code=False, device_map={"": 0})
    if mini:
        model = AutoModelForSeq2SeqLM.from_pretrained("/checker", **options)
    else:
        quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                   bnb_4bit_compute_dtype=torch.bfloat16)
        model = AutoModelForCausalLM.from_pretrained("/checker", quantization_config=quant,
                                                     dtype=torch.bfloat16, **options)
    model.eval()
    if any(p.device.type != "cuda" for p in model.parameters()):
        raise RuntimeError("Model is not fully resident on GPU")
    torch.cuda.synchronize()
    load_seconds = monotonic() - start
    start = monotonic()
    answers = []
    tokens = 0
    with torch.inference_mode():
        for doc, claim in spec["pairs"]:
            if mini:
                inputs = tok("predict: " + doc + tok.eos_token + claim, return_tensors="pt")
            else:
                prompt = tok.apply_chat_template(
                    [{"role": "assistant", "content": claim}],
                    guardian_config={"criteria_id": "groundedness"},
                    documents=[{"doc_id": "0", "text": doc}], think=False,
                    tokenize=False, add_generation_prompt=True)
                if doc not in prompt or claim not in prompt:
                    raise ValueError("Template dropped input")
                inputs = tok(prompt, add_special_tokens=False, return_tensors="pt")
            inputs = inputs.to("cuda")
            length = inputs.input_ids.shape[1]
            if length > 2048:
                raise ValueError("Unexpected input length")
            tokens += length
            if mini:
                decoder = torch.zeros((1, 1), dtype=torch.long, device="cuda")
                logits = model(**inputs, decoder_input_ids=decoder).logits[0, 0, [3, 209]]
                supported = mini_support(logits.float().softmax(dim=-1)[1].item())
            else:
                output = model.generate(**inputs, do_sample=False, max_new_tokens=32)
                ids = output[0, length:].tolist()
                eos = model.generation_config.eos_token_id
                if ids and ids[-1] in (eos if isinstance(eos, list) else [eos]):
                    ids.pop()
                supported = guardian_support(tok.decode(ids, skip_special_tokens=False))
            answers.append(supported)
            if len(answers) % 24 == 0:
                print(f"Checked {len(answers)} pairs", file=sys.stderr, flush=True)
    torch.cuda.synchronize()
    print(json.dumps(dict(identity=identity, answers=answers, input_tokens=tokens,
                          load_seconds=load_seconds, seconds=monotonic()-start,
                          allocated_mib=torch.cuda.max_memory_allocated() / 2**20)))


if __name__ == "__main__":
    main()
