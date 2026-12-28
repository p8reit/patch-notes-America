import json
import pytest
from app.editorial_workspace import Workspace


class Writer:
    model = "test"

    def __call__(self, prompt):
        if prompt.startswith("Prepare a draft research"):
            sources = json.loads(prompt.split("INPUT JSON:\n", 1)[1])["sources"]
            return json.dumps({"angle":"Energy","sources":[{k:v for k,v in s.items() if k!="excerpt"} for s in sources],
                "claims":[{"id":"c","statement":"A report exists","status":"unverified"}]})
        if prompt.startswith("Audit"):
            return '{"findings":[]}'
        return json.dumps({"transcript":"A report exists.","cold_open":"Welcome.","description":"Report.","image_prompt":"Blueprint"})


def prepared(tmp_path):
    ws = Workspace(tmp_path, Writer())
    feeds = [{"name":host,"category":"energy","url":f"https://{host}/rss"} for host in ("example.org","example.com")]
    ws.discovery.configure(False,"02:00",feeds)
    ws.discovery.fetch = lambda url: f"<rss><channel><item><title>National energy storage report released</title><link>{url}/article</link></item></channel></rss>".encode()
    ws.test_episode.collect = lambda c, now: {"id":c["id"],"title":c["title"],"url":c["url"],"retrieved_on":now.date().isoformat(),"excerpt":"Evidence "*1000}
    return ws


def test_one_click_test_is_isolated(tmp_path):
    ws = prepared(tmp_path)
    ws.apply({"token":ws.token,"action":"test_episode","direction":"energy","minutes":"5"})
    with pytest.raises(ValueError, match="already"):
        ws.test_episode.enqueue("",5)
    assert ws.test_episode.tick()
    job = ws.test_episode.records()[0]
    assert job["status"] == "completed", job["detail"]
    research = json.loads(job["research"])
    assert len(research["source_excerpts"]) == 2
    assert len(research["source_excerpts"][0]["excerpt"]) == 4000
    assert json.loads(job["result"])["review"] == "reviewed"
    assert not ws.store.list()
    assert not ws.inbox.list()
    assert not ws.discovery.policy()["enabled"]
    assert not ws.selection.policy()["enabled"]
    assert not ws.evidence.enabled()
    assert not ws.research.enabled()
    assert "Generate Test Episode" in ws.page()


def test_insufficient_evidence_fails_without_ai(tmp_path):
    ws = prepared(tmp_path)
    def fail(*args, **kwargs):
        raise OSError("unavailable")
    ws.test_episode.collect = fail
    ws.test_episode.enqueue("",5)
    assert ws.test_episode.tick()
    job = ws.test_episode.records()[0]
    assert job["status"] == "failed"
    assert "Insufficient" in job["detail"]
    assert job["research"] is None
    assert job["result"] is None


def test_topic_mismatch(tmp_path):
    ws = prepared(tmp_path)
    ws.test_episode.enqueue("astronomy",5)
    assert ws.test_episode.tick()
    assert "No new matching" in ws.test_episode.records()[0]["detail"]


def test_duplicate_test_story_rejected(tmp_path):
    ws = prepared(tmp_path)
    ws.test_episode.enqueue("",5)
    assert ws.test_episode.tick()
    assert ws.test_episode.records()[0]["status"] == "completed"
    ws.discovery.fetch = lambda url: f"<rss><channel><item><title>National energy storage report releases</title><link>{url}/new-article</link></item></channel></rss>".encode()
    ws.test_episode.enqueue("",5)
    assert ws.test_episode.tick()
    assert ws.test_episode.records()[0]["status"] == "failed"
    assert "No new matching" in ws.test_episode.records()[0]["detail"]


def test_topic_matches_non_anchor_category(tmp_path):
    ws = prepared(tmp_path)
    feeds = ws.discovery.policy()["feeds"]
    feeds[0]["category"] = "business"
    ws.discovery.configure(False,"02:00",feeds)
    ws.test_episode.enqueue("business",5)
    assert ws.test_episode.tick()
    assert ws.test_episode.records()[0]["status"] == "completed"


def test_handoff_preserves_editorial_approvals_and_edits(tmp_path):
    from app.editorial_workflow import Stage
    ws = prepared(tmp_path)
    job = ws.test_episode.enqueue("",5)
    with pytest.raises(ValueError, match="completed"):
        ws.test_episode.handoff(job, ws.store)
    assert ws.test_episode.tick()
    assert "Open research in editorial review" in ws.page()
    fields = {"token":ws.token,"action":"handoff_test","job":job}
    key, _ = ws.apply(fields)
    episode, state, payloads = ws.store.get(key)
    assert episode["version"] == 1
    assert not state.approved(Stage.RESEARCH)
    assert state.current(Stage.SCRIPT) is None
    assert payloads["research"] == json.loads(ws.test_episode.records()[0]["research"])
    revised = {**payloads["research"], "angle":"Edited by human"}
    ws.store.revise(key, Stage.RESEARCH, revised, 1)
    assert ws.apply(fields)[0] == key
    assert len(ws.store.list()) == 1
    assert ws.store.get(key)[2]["research"] == revised
    assert ws.store.get(key)[0]["version"] == 2
    with pytest.raises(PermissionError):
        ws.apply({"action":"handoff_test","job":job})


def test_adopt_exact_test_script(tmp_path):
    from app.editorial_workflow import Stage, fingerprint
    ws = prepared(tmp_path)
    job = ws.test_episode.enqueue("",5)
    assert ws.test_episode.tick()
    key = ws.test_episode.handoff(job, ws.store)
    package = json.loads(ws.test_episode.records()[0]["result"])
    script = package["script"]
    fields = dict(token=ws.token, action="adopt_test_script", id=key, version="1",
                  digest=fingerprint(script), confirm="yes")
    with pytest.raises(ValueError, match="Approve"):
        ws.apply(fields)
    _, state, _ = ws.store.get(key)
    ws.store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "human", 1)
    fields["version"] = "2"
    assert "Adopt test script" in ws.page(key)
    with pytest.raises(ValueError, match="confirmation"):
        ws.apply({**fields,"confirm":""})
    with pytest.raises(ValueError, match="matching"):
        ws.apply({**fields,"digest":"wrong"})
    ws.apply(fields)
    episode, state, payloads = ws.store.get(key)
    assert episode["version"] == 3
    assert payloads["script"] == script
    assert state.approved(Stage.RESEARCH)
    assert not state.approved(Stage.SCRIPT)
    assert not ws.verification.ready(key, state.current(Stage.SCRIPT))
    with pytest.raises(ValueError, match="overwritten"):
        ws.apply({**fields,"version":"3"})
    assert ws.store.get(key)[0]["version"] == 3


def test_adoption_rejects_changed_research(tmp_path):
    from app.editorial_workflow import Stage, fingerprint
    ws = prepared(tmp_path)
    job = ws.test_episode.enqueue("",5)
    assert ws.test_episode.tick()
    key = ws.test_episode.handoff(job, ws.store)
    script = json.loads(ws.test_episode.records()[0]["result"])["script"]
    research = ws.store.get(key)[2]["research"]
    _, state, _ = ws.store.revise(key, Stage.RESEARCH, {**research,"angle":"Revised"}, 1)
    ws.store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "human", 2)
    with pytest.raises(ValueError, match="matching"):
        ws.test_episode.adopt_script(key, ws.store, 3, fingerprint(script))
    assert ws.store.get(key)[1].current(Stage.SCRIPT) is None


def test_topic_failure_retains_diagnostics(tmp_path):
    ws = prepared(tmp_path)
    ws.test_episode.enqueue("astronomy",5)
    assert ws.test_episode.tick()
    diagnostics = json.loads(ws.test_episode.records()[0]["diagnostics"])
    assert len([d for d in diagnostics if d["kind"] == "feed"]) == 2
    selection = next(d for d in diagnostics if d["kind"] == "selection")
    assert selection["candidates"] == 2
    assert selection["multi_host_groups"] == 1
    assert selection["topic_matches"] == 0
    assert "Eligible" in ws.page()


def test_overview_shows_active_test_stage(tmp_path):
    ws = prepared(tmp_path)
    ws.test_episode.enqueue("energy",5)
    page = ws.page()
    assert 'id="overview"' in page
    assert 'href="#test-episodes"' in page
    assert "Active tests: 1" in page
    assert 'aria-current="step">Current: Queued' in page
    assert "Configured feeds: 2" in page
    assert ws.test_episode.tick()
    page = ws.page()
    assert "Active tests: 0" in page
    assert "Completed tests: 1" in page


@pytest.mark.parametrize("accepted", [True, False])
def test_related_fallback_requires_evidence_confirmation(tmp_path, accepted):
    ws = prepared(tmp_path)
    def fetch(url):
        if "example.org" in url:
            title, summary = "Lithium battery factory opens in Nevada", "Redwood launches recycling plant"
        else:
            title, summary = "Redwood expands recycling capacity", "Nevada lithium battery factory opened Tuesday"
        return f"<rss><channel><item><title>{title}</title><description>{summary}</description><link>{url}/article</link></item></channel></rss>".encode()
    ws.discovery.fetch = fetch
    ws.test_episode.collect = lambda c, now: {
        "id": c["id"], "title": c["title"], "url": c["url"],
        "retrieved_on": now.date().isoformat(),
        "excerpt": "Redwood opened its Nevada battery recycling facility. " + c["title"]}
    class RelatedWriter(Writer):
        def __call__(self, prompt):
            if prompt.startswith("Decide if these two"):
                sources = json.loads(prompt.split("INPUT JSON:\n",1)[1])
                return json.dumps({"related":accepted,"reason":"Fixture decision","quotes":[
                    {"source_id":s["id"],"quote":s["excerpt"][:80]} for s in sources]})
            return super().__call__(prompt)
    ws.test_episode.writer = RelatedWriter()
    ws.test_episode.enqueue("",5)
    assert ws.test_episode.tick()
    job = ws.test_episode.records()[0]
    assert job["status"] == ("completed" if accepted else "failed"), job["detail"]
    diagnostics = json.loads(job["diagnostics"])
    assert next(d for d in diagnostics if d["kind"]=="selection")["related_candidates"] == 1
    assert next(d for d in diagnostics if d["kind"]=="related_evidence")["accepted"] == accepted
    assert not ws.store.list()
    if not accepted:
        assert job["research"] is None


def test_retry_writing_uses_saved_research_and_preserves_failed_job(tmp_path):
    ws = prepared(tmp_path)
    class BadReviewer(Writer):
        def __call__(self, prompt):
            if prompt.startswith("Audit"):
                return json.dumps({"findings":[{"quote":"Invented", "reason":"Check", "severity":"blocking"}]})
            return super().__call__(prompt)
    ws.test_episode.writer = BadReviewer()
    old = ws.test_episode.enqueue("", 5)
    assert ws.test_episode.tick()
    original = ws.test_episode.records()[0]
    assert original["status"] == "failed" and original["research"]
    assert "Retry writing from saved research" in ws.page()
    ws.test_episode.writer = Writer()
    def forbidden(*args, **kwargs):
        pytest.fail("Retry must not fetch news or articles")
    ws.discovery.fetch = ws.test_episode.collect = forbidden
    ws.apply({"token":ws.token,"action":"retry_test_writing","job":old})
    with pytest.raises(ValueError, match="already"):
        ws.test_episode.retry_writing(old)
    assert ws.test_episode.tick()
    job, prior = ws.test_episode.records()[:2]
    assert job["status"] == "completed", job["detail"]
    assert job["id"] != old
    assert job["research"] == original["research"]
    assert prior == original
    assert json.loads(job["diagnostics"])[-1]["from_job"] == old
    assert not ws.store.list()
    with pytest.raises(ValueError, match="Only a failed"):
        ws.test_episode.retry_writing(job["id"])


def test_retry_writing_requires_saved_research(tmp_path):
    ws = prepared(tmp_path)
    key = ws.test_episode.enqueue("astronomy", 5)
    assert ws.test_episode.tick()
    with pytest.raises(ValueError, match="saved research"):
        ws.test_episode.retry_writing(key)


@pytest.mark.parametrize("truncated", [False, True])
def test_invalid_numbered_review_retains_test_preview_but_prevents_adoption(tmp_path, truncated):
    from app.editorial_workflow import Stage, fingerprint
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA, EXPANSION_RESPONSE_SCHEMA, parse_model_response

    ws = prepared(tmp_path)

    class BadReviewer(Writer):
        def __call__(self, prompt):
            if prompt.startswith("Audit"):
                return json.dumps({"findings":[{"quote":"Invented", "reason":"Check", "severity":"blocking"}]})
            return super().__call__(prompt)

    ws.test_episode.writer = BadReviewer()
    old = ws.test_episode.enqueue("", 5)
    assert ws.test_episode.tick()
    original = ws.test_episode.records()[0]
    assert original["status"] == "failed" and original["research"]

    class InvalidStructuredReviewer(Writer):
        reviews = 0
        repairs = 0
        def structured(self, prompt, schema):
            if schema == EXPANSION_RESPONSE_SCHEMA:
                assert self.reviews == 0, "Unvalidated findings cannot trigger a rewrite"
                self.repairs += 1
                return json.dumps({"addition":" ".join(f"new{i}" for i in range(309))})
            if schema == SCRIPT_RESPONSE_SCHEMA:
                assert not prompt.startswith("Revise")
                return json.dumps({"transcript":" ".join(f"word{i}" for i in range(640)),
                    "cold_open":"Welcome.", "description":"Report.", "image_prompt":"Blueprint"})
            self.reviews += 1
            if truncated:
                return parse_model_response(json.dumps({"done":True,"done_reason":"length","eval_count":8192}))
            return json.dumps({"findings":[{"passage_id":"p1", "reason":"Claim conflict",
                "severity":"blocking", "kind":"contradiction", "evidence_ref":"e999"}]})

    writer = InvalidStructuredReviewer()
    ws.test_episode.writer = writer
    new = ws.test_episode.retry_writing(old)
    assert ws.test_episode.tick()
    job, prior = ws.test_episode.records()[:2]
    assert job["id"] == new and job["status"] == "completed"
    assert prior == original and job["research"] == original["research"]
    assert writer.reviews == (1 if truncated else 2) and writer.repairs == 1
    assert not ws.store.list()
    package = json.loads(job["result"])
    assert package["review"] == "attention"
    assert package["script"]["word_count"] == 950
    assert package["passes"][-1]["digest"] == fingerprint(package["script"])
    assert any(f["severity"] == "blocking" for f in package["passes"][-1]["findings"])
    assert ("Verification incomplete (model output truncated)" if truncated
            else "Verification incomplete after two attempts") in ws.page()

    key = ws.test_episode.handoff(new, ws.store)
    _, state, _ = ws.store.get(key)
    ws.store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "human", 1)
    with pytest.raises(ValueError, match="No matching reviewed test script"):
        ws.test_episode.adopt_script(key, ws.store, 2, fingerprint(package["script"]))
    assert ws.store.get(key)[1].current(Stage.SCRIPT) is None


def saved_attention_draft(ws):
    from app.editorial_workflow import fingerprint

    key = ws.test_episode.enqueue("", 5)
    assert ws.test_episode.tick()
    original = ws.test_episode.records()[0]
    package = json.loads(original["result"])
    script = package["script"]
    script["transcript"] = "Unsupported detail. " + " ".join(f"word{i}" for i in range(947))
    script.update(word_count=950, estimated_runtime_minutes=5.0)
    package["review"] = "attention"
    package["passes"] = [{"digest": fingerprint(script), "findings": [{
        "quote": "Unsupported detail.", "reason": "Unsupported.", "severity": "blocking"}]}]
    ws.test_episode.update(key, "completed", result=json.dumps(package))
    return ws.test_episode.records()[0], package


def test_retry_review_preserves_original_and_skips_initial_writing(tmp_path):
    from app.editorial_workflow import Stage, fingerprint
    from app.editorial_local_writer import SCRIPT_RESPONSE_SCHEMA

    ws = prepared(tmp_path)
    original, package = saved_attention_draft(ws)
    script = package["script"]
    assert "Re-review and correct saved draft" in ws.page()

    class Reviewer:
        model = "review-model"
        calls = []
        def structured(self, prompt, schema):
            self.calls.append(prompt)
            data = json.loads(prompt.split("INPUT JSON:\n", 1)[1])
            assert schema != SCRIPT_RESPONSE_SCHEMA, "Review retry must not regenerate the full script"
            if schema.get("required") == ["edits"]:
                assert prompt.startswith("Patch")
                assert list(data["targets"]) == ["p1"]
                assert data["targets"]["p1"]["text"] == "Unsupported detail."
                return json.dumps({"edits": [{"passage_id": "p1", "replacement": "Supported detail."}]})
            assert prompt.startswith("Audit")
            if len(self.calls) == 1:
                assert data["passages"]["p1"]["text"] == "Unsupported detail."
                return json.dumps({"findings": [{"passage_id": "p1", "kind": "unsupported",
                    "severity": "blocking", "reason": "Unsupported.", "evidence_ref": ""}]})
            assert data["passages"]["p1"]["text"] == "Supported detail."
            return '{"findings":[]}'

    writer = Reviewer()
    ws.test_episode.writer = writer
    def forbidden(*args, **kwargs):
        pytest.fail("Review retry must not discover, collect or generate an initial draft")
    ws.discovery.fetch = ws.test_episode.collect = forbidden
    ws.test_episode.complete_preview = forbidden
    fields = {"token": ws.token, "action": "retry_test_review", "job": original["id"]}
    ws.apply(fields)
    with pytest.raises(ValueError, match="already"):
        ws.apply(fields)
    assert ws.test_episode.tick()
    job, previous = ws.test_episode.records()[:2]
    assert job["status"] == "completed", job["detail"]
    assert previous == original
    assert job["id"] != original["id"] and job["research"] == original["research"]
    marker = json.loads(job["diagnostics"])[-1]
    assert marker == {"kind": "review_retry", "from_job": original["id"],
                      "research_digest": package["research_digest"], "script_digest": fingerprint(script),
                      "review_model": writer.model}
    assert len(writer.calls) == 3
    new = json.loads(job["result"])
    assert new["review"] == "reviewed"
    assert new["passes"][0]["digest"] == fingerprint(script)
    assert new["passes"][-1]["digest"] == fingerprint(new["script"])
    assert new["script"]["generation"] == script["generation"]
    assert new["script"]["transcript"] == script["transcript"].replace("Unsupported", "Supported")
    assert all(new["script"][k] == script[k] for k in ("cold_open", "description", "image_prompt"))
    assert not ws.store.list()
    # Even a reviewed retry must be explicitly adopted after research approval.
    key = ws.test_episode.handoff(job["id"], ws.store)
    with pytest.raises(ValueError, match="Approve"):
        ws.test_episode.adopt_script(key, ws.store, 1, fingerprint(new["script"]))
    assert ws.store.get(key)[1].current(Stage.SCRIPT) is None
    with pytest.raises(ValueError, match="attention draft"):
        ws.test_episode.retry_review(job["id"])


@pytest.mark.parametrize("change", ["research_digest", "script_digest", "model"])
def test_review_retry_fails_if_saved_input_changes(tmp_path, change):
    from app.editorial_workflow import fingerprint

    ws = prepared(tmp_path)
    original, package = saved_attention_draft(ws)
    new = ws.test_episode.retry_review(original["id"])
    if change == "research_digest":
        package["research_digest"] = "changed"
    elif change == "script_digest":
        package["script"]["transcript"] += " Changed."
        package["passes"][-1]["digest"] = fingerprint(package["script"])
    else:
        ws.test_episode.writer.model = "different-model"
    ws.test_episode.update(original["id"], "completed", result=json.dumps(package))
    preserved = next(j for j in ws.test_episode.records() if j["id"] == original["id"])
    assert ws.test_episode.tick()
    job, prior = ws.test_episode.records()[:2]
    assert job["id"] == new and job["status"] == "failed"
    assert job["result"] is None and prior == preserved
    assert "digest" in job["detail"] or "changed before retry" in job["detail"]


def test_review_retry_rejects_mismatched_final_digest(tmp_path):
    ws = prepared(tmp_path)
    original, package = saved_attention_draft(ws)
    package["passes"][-1]["digest"] = "wrong"
    ws.test_episode.update(original["id"], "completed", result=json.dumps(package))
    with pytest.raises(ValueError, match="exact attention draft"):
        ws.test_episode.retry_review(original["id"])


def test_review_retry_truncation_keeps_new_draft_blocked(tmp_path):
    from app.editorial_workflow import Stage, fingerprint
    from app.editorial_local_writer import parse_model_response

    ws = prepared(tmp_path)
    original, package = saved_attention_draft(ws)

    class TruncatedReviewer:
        model = "test"
        calls = 0
        def structured(self, prompt, schema):
            self.calls += 1
            assert prompt.startswith("Audit")
            return parse_model_response(json.dumps({"done": True, "done_reason": "length",
                                                     "eval_count": 8192}))

    writer = TruncatedReviewer()
    ws.test_episode.writer = writer
    retry = ws.test_episode.retry_review(original["id"])
    assert ws.test_episode.tick()
    job, previous = ws.test_episode.records()[:2]
    assert previous == original and job["id"] == retry and job["status"] == "completed"
    new = json.loads(job["result"])
    assert writer.calls == 1 and new["review"] == "attention"
    assert new["script"] == package["script"]
    assert new["passes"][-1]["digest"] == fingerprint(new["script"])
    assert "Verification incomplete" in new["passes"][-1]["findings"][0]["reason"]
    key = ws.test_episode.handoff(retry, ws.store)
    _, state, _ = ws.store.get(key)
    ws.store.approve(key, Stage.RESEARCH, state.current(Stage.RESEARCH), "human", 1)
    with pytest.raises(ValueError, match="No matching reviewed test script"):
        ws.test_episode.adopt_script(key, ws.store, 2, fingerprint(new["script"]))
