import pytest

from app.editorial_workflow import EditorialWorkflow, Stage, fingerprint


def approve(state, stage):
    return state.approve(stage, state.current(stage), "Randy")


def complete_workflow():
    state = EditorialWorkflow()
    for stage in Stage:
        state = state.revise(stage, {"content": stage.value})
        state = approve(state, stage)
    return state


def test_canonical_fingerprint():
    assert fingerprint({"a": 1, "b": 2}) == fingerprint({"b": 2, "a": 1})


def test_approval_order():
    state = EditorialWorkflow()
    assert state.next_review == Stage.RESEARCH
    with pytest.raises(ValueError, match="Prior"):
        state.revise(Stage.SCRIPT, {"script": "hello"})
    assert complete_workflow().release_approved


def test_research_change_invalidates_all_downstream_work():
    state = complete_workflow()
    changed = state.revise(Stage.RESEARCH, {"content": "corrected"})
    assert changed.next_review == Stage.RESEARCH
    assert not changed.release_approved
    assert changed.current(Stage.SCRIPT) is None
    assert changed.current(Stage.RELEASE) is None
    assert state.release_approved


def test_script_change_preserves_research_approval():
    state = complete_workflow().revise(Stage.SCRIPT, {"script": "updated"})
    assert state.approved(Stage.RESEARCH)
    assert not state.approved(Stage.SCRIPT)
    assert state.current(Stage.RELEASE) is None


def test_stale_approval_rejected_even_after_reverting_content():
    state = EditorialWorkflow().revise(Stage.RESEARCH, {"a": 1})
    previous = state.current(Stage.RESEARCH)
    state = state.revise(Stage.RESEARCH, {"a": 2}).revise(Stage.RESEARCH, {"a": 1})
    with pytest.raises(ValueError, match="stale"):
        state.approve(Stage.RESEARCH, previous, "Randy")


def test_unchanged_revision_and_repeated_approval_are_idempotent():
    state = complete_workflow()
    assert state.revise(Stage.RELEASE, {"content": "release"}) is state
    assert approve(state, Stage.RELEASE) is state


def test_release_change_only_invalidates_release():
    state = complete_workflow().revise(Stage.RELEASE, {"audio_sha256": "new"})
    assert state.approved(Stage.RESEARCH)
    assert state.approved(Stage.SCRIPT)
    assert not state.release_approved


def test_invalid_reviewer_and_empty_document():
    state = EditorialWorkflow()
    with pytest.raises(ValueError, match="nonempty"):
        state.revise(Stage.RESEARCH, {})
    state = state.revise(Stage.RESEARCH, {"facts": ["one"]})
    with pytest.raises(ValueError, match="Reviewer"):
        state.approve(Stage.RESEARCH, state.current(Stage.RESEARCH), " ")
