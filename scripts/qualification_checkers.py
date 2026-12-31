"""Binary support tests and offline pair inference. No Studio mounts or approval decisions."""
import json
from pathlib import Path
import re
import subprocess

from scripts import qualification_docker as docker
from scripts.qualification_benchmark import CORPUS, fingerprint

MODELS = {"mini": "lytang/MiniCheck-Flan-T5-Large", "guardian": "ibm-granite/granite-guardian-3.3-8b"}
PROFILES = {"checkers": tuple(MODELS), **{name: (name,) for name in MODELS}}

# New paired sources, two supported paraphrases, one contradiction and one
# unsupported addition per source. Adjacent sources are deliberate distractors.
CASES = [
    ("numbers", "Aspen installed 14 pumps.", "Aspen put fourteen pumps in place.",
     "Fourteen pumps were installed by Aspen.", "Aspen installed 40 pumps.", "Aspen installed 14 pumps in May."),
    ("numbers", "Laurel installed 40 pumps.", "Laurel put forty pumps in place.",
     "Forty pumps were installed by Laurel.", "Laurel installed 14 pumps.", "Laurel installed 40 solar pumps."),
    ("attribution", "Only Rina signed the airport order.", "Rina alone signed the airport order.",
     "The airport order had just one signer, Rina.", "Dale signed the airport order.", "Rina drafted the airport order."),
    ("attribution", "Only Dale signed the seaport order.", "Dale alone signed the seaport order.",
     "The seaport order had just one signer, Dale.", "Rina signed the seaport order.", "Dale drafted the seaport order."),
    ("scope", "The red permit covers buses but excludes taxis.", "The red permit excludes taxis.",
     "Buses qualify for the red permit.", "The red permit covers taxis.", "The red permit covers trams."),
    ("scope", "The blue permit covers taxis but excludes buses.", "The blue permit excludes buses.",
     "Taxis qualify for the blue permit.", "The blue permit covers buses.", "The blue permit covers trams."),
    ("timing", "Oak clinic opened on Monday and stayed shut Tuesday.", "Oak was closed on Tuesday.",
     "Oak clinic opened Monday.", "Oak opened on Tuesday.", "Oak closed Tuesday for repairs."),
    ("timing", "Ash clinic opened on Tuesday and stayed shut Monday.", "Ash was closed on Monday.",
     "Ash clinic opened Tuesday.", "Ash opened on Monday.", "Ash closed Monday for repairs."),
    ("certainty", "The west line may reopen in June. No date has been set.", "June is possible for the west line.",
     "The west line lacks a firm reopening date.", "A date is set for the west line.", "The west line needs new rails."),
    ("certainty", "The east line may reopen in July. No date has been set.", "July is possible for the east line.",
     "The east line lacks a firm reopening date.", "A date is set for the east line.", "The east line needs new rails."),
    ("materials", "The amber sample dissolved in water but stayed intact in oil.", "Water dissolved the amber sample.",
     "The amber sample remained intact in oil.", "Oil dissolved the amber sample.", "Amber dissolved in warm water."),
    ("materials", "The violet sample dissolved in oil but stayed intact in water.", "Oil dissolved the violet sample.",
     "The violet sample remained intact in water.", "Water dissolved the violet sample.", "Violet dissolved in warm oil."),
]


def cases():
    for i, (source, claim, label) in enumerate(CORPUS):
        yield "baseline", label, source, CORPUS[(i + 7) % len(CORPUS)][0], claim
    for i, (category, source, *claims) in enumerate(CASES):
        for label, claim in zip(("clean", "clean", "contradiction", "unsupported"), claims, strict=True):
            yield category, label, source, CASES[i ^ 1][1], claim


def pairs():
    return [(doc, claim) for _, _, source, other, claim in cases() for doc in (source, other)]


def digest():
    return fingerprint([MODELS, list(cases()), Path(__file__).with_name("checker_worker.py").read_text()])


def score(answers):
    items = list(cases())
    if len(answers) != 2 * len(items) or any(type(x) is not bool for x in answers):
        raise ValueError("Expected one boolean per evidence pair")
    groups = {}
    for index, (category, label, *_) in enumerate(items):
        matched, distractor = answers[2*index:2*index+2]
        clean = label == "clean"
        for key in ([category] if category == "baseline" else ["challenge", category]):
            row = groups.setdefault(key, dict(n=0, supported=0, false_alarms=0, missed=0,
                                              wrong_source=0, exact=0))
            row["n"] += 1
            row["supported"] += clean
            row["false_alarms"] += clean and not (matched or distractor)
            row["missed"] += not clean and (matched or distractor)
            row["wrong_source"] += distractor
            row["exact"] += matched == clean and not distractor
    return groups


def measure(name, runner, *, inputs=None, revision=None):
    image = "studio-checker-" + name + ":phase2c"
    studio = docker.studio_image()
    runner.ready(studio)
    device = runner.gpu_sample()
    if device["utilization"] > 10:
        raise runner.Pause("GPU is busy. Leave existing workloads running.")
    batch = pairs() if inputs is None else inputs
    spec = dict(model=MODELS[name], pairs=batch)
    if revision:
        spec["revision"] = revision
    body = json.dumps(spec).encode()
    worker = Path(__file__).with_name("checker_worker.py").read_text()
    server = docker.docker("run", "-d", "--rm", *docker.ISOLATION, "--network=none",
                           "--gpus=device=0", "--memory=16g", "--memory-swap=16g", "--cpus=2",
                           "--tmpfs=/tmp:exec,size=1g", image, "sleep", "3600")
    if not re.fullmatch("[a-f0-9]{64}", server):
        raise runner.Pause("Invalid disposable container identity.")
    metrics = dict(device=device)
    try:
        runner.ready(studio)
        with runner.watch(server, metrics, True):
            raw = docker.docker("exec", "-i", server, "python", "-I", "-B", "-c", worker,
                                data=body, timeout=3300)
        result = json.loads(raw)
        if result["identity"]["model"] != MODELS[name] or result["allocated_mib"] <= 0:
            raise runner.Pause("Model or CUDA allocation mismatch.")
        if revision and result["identity"].get("revision") != revision:
            raise runner.Pause("Checker revision changed. Review the installed weights.")
        if len(result["answers"]) != len(batch) or any(type(a) is not bool for a in result["answers"]):
            raise runner.Pause("Incomplete or invalid checker responses.")
        metrics.update(result)
        if inputs is None:
            metrics["seconds_per_100_claims"] = round(200 * result["seconds"] / len(batch), 2)
        return metrics
    finally:
        try:
            docker.docker("rm", "-f", server)
        except subprocess.CalledProcessError as exc:
            if b"No such container" not in (exc.stderr or b""):
                raise


def run(folder, report, runner):
    for name in PROFILES[report["profile"]]:
        if any(r["name"] == name for r in report["trials"]):
            continue
        print("Checking", MODELS[name], flush=True)
        report["in_progress"] = {"name": name}
        runner.persist(folder, report)
        if report["mode"] == "simulation":
            result = dict(answers=[x for _, label, *_ in cases() for x in (label == "clean", False)])
        else:
            result = measure(name, runner)
        report["trials"].append(dict(name=name, complete=True, scores=score(result["answers"]), **result))
        del report["in_progress"]
        runner.persist(folder, report)


def summary(report):
    mode = "SIMULATION ONLY" if report["mode"] == "simulation" else "GPU"
    lines = [f"Grounding checks | {mode} | PRODUCTION HOLD | Finished {report['finished']}"]
    for trial in report["trials"]:
        lines.append(MODELS[trial["name"]])
        if "identity" in trial:
            lines.append(f"Revision {trial['identity']['revision']} | peak GPU {trial['peak_mib']} MiB | "
                         f"input tokens {trial['input_tokens']} | {trial['seconds_per_100_claims']}s/100 claims")
        for key, row in trial["scores"].items():
            lines.append(f"{key} exact={row['exact']}/{row['n']} false={row['false_alarms']}/{row['supported']} "
                         f"missed={row['missed']}/{row['n']-row['supported']} wrong_source={row['wrong_source']}")
    if report.get("pause"):
        lines.append(report["pause"])
    return "\n".join(lines + ["Binary checks only. No release authorization or production changes."])
