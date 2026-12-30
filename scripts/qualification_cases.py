"""Synthetic regression cases. No private scripts, network or production workers."""
import json
from time import monotonic

from app import editorial_verification as review
from app.editorial_local_writer import IncompleteModelResponse, parse_model_response
from app.editorial_long_draft import _rejection
from app.editorial_script_quality import quality_findings

CASES = ("length-8192", "context-16384", "outside-p146", "duplicate-p278",
         "invalid-evidence", "unsupported", "repetition", "spoken-artifacts",
         "clean-control")


def require(condition):
    if not condition:
        raise AssertionError("Regression expectation failed")


def truncated(prompt, output):
    return parse_model_response(json.dumps(dict(done=True, done_reason="length",
        prompt_eval_count=prompt, eval_count=output, message={"content": '{"findings":[]}'})))


def exercise(name):
    if name == "length-8192":
        try:
            truncated(6380, 8192)
        except IncompleteModelResponse as exc:
            require("eval_count=8192" in str(exc))
            return 1
        raise AssertionError("Truncation accepted")
    quote = "The research team reported a result under carefully controlled laboratory conditions during spring trials."
    if name == "repetition":
        require(_rejection("Another detail. " + quote, "", "", [quote]))
        require(quality_findings({"transcript": quote + " " + quote}, {}))
        return 0
    if name == "spoken-artifacts":
        for artifact in ("*primary*", "[0123456789abcdef01234567]", "https://example.org"):
            require(_rejection(artifact, "", "", []))
        return 0

    first = 278 if name == "duplicate-p278" else 146
    passages = {f"p{i}": dict(field="transcript", text=f"Observation number {i}.")
                for i in range(first, first + 20)}
    if name == "duplicate-p278":
        for key in ("p279", "p287"):
            passages[key]["text"] = quote
    if name == "outside-p146":
        passages["p159"]["text"] = quote
    script = {"transcript": " ".join(p["text"] for p in passages.values())}
    request = review.review_plan({"claims": [{"id": "C1", "status": "supported",
                                             "statement": quote}]}, script)[0]
    # Reproduce the numbering of a later failed batch without a full episode.
    request["passages"] = passages
    covered = []
    calls = 0

    class RecordedWriter:
        def structured(self, prompt, schema):
            nonlocal calls
            calls += 1
            if name == "context-16384" and calls == 1:
                return truncated(11615, 4769)
            finding = dict(reason="Unsubstantiated detail", kind="unsupported",
                           evidence_ref="", severity="blocking")
            if schema["required"] != ["findings"]:
                ids = schema["required"]
                covered.extend(ids)
                return json.dumps({key: [finding] for key in ids})
            branch = schema["properties"]["findings"]["items"]["anyOf"][0]
            ids = branch["properties"]["passage_id"]["enum"]
            if name in ("duplicate-p278", "outside-p146") and calls <= 3:
                finding["reason"] = f'The script says "{quote}"'
            else:
                covered.extend(ids)
            if name == "invalid-evidence":
                finding.update(kind="contradiction", evidence_ref="unknown")
            rows = [] if name == "clean-control" else [dict(finding, passage_id=ids[0])]
            return json.dumps({"findings": rows})

    try:
        findings = review.review_planned_batch(RecordedWriter(), request)
    except review.InvalidVerificationResponse as exc:
        require(name == "invalid-evidence" and "evidence" in str(exc))
        return calls
    require(name != "invalid-evidence" and sorted(covered) == sorted(passages))
    require(bool(findings) == (name != "clean-control"))
    require(all(f["severity"] == "blocking" for f in findings))
    if name == "duplicate-p278":
        require(sum(f["quote"] == quote for f in findings) == 2)
    return calls


def regressions(names=CASES):
    results = []
    for name in names:
        start = monotonic()
        try:
            calls = exercise(name)
            result = dict(status="pass", simulated_calls=calls)
        except Exception as exc:
            result = dict(status="fail", error=type(exc).__name__)
        results.append(dict(case=name, seconds=round(monotonic()-start, 4), **result))
    return results
