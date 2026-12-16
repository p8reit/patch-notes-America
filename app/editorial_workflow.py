"""Pure editorial approval rules; no changes to rendering or existing storage."""
from dataclasses import dataclass, replace
from enum import Enum
from hashlib import sha256
import json


class Stage(str, Enum):
    RESEARCH = "research"
    SCRIPT = "script"
    RELEASE = "release"


ORDER = (Stage.RESEARCH, Stage.SCRIPT, Stage.RELEASE)


def fingerprint(payload: dict) -> str:
    """Canonical digest of the exact reviewed JSON document."""
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Revision:
    stage: Stage
    digest: str
    number: int


@dataclass(frozen=True)
class Approval:
    revision: Revision
    reviewer: str


@dataclass(frozen=True)
class EditorialWorkflow:
    """Immutable domain state. Persistence and authenticated UI are separate concerns."""
    revisions: tuple[Revision, ...] = ()
    approvals: tuple[Approval, ...] = ()
    sequence: int = 0

    def current(self, stage: Stage) -> Revision | None:
        return next((r for r in self.revisions if r.stage == stage), None)

    def approved(self, stage: Stage) -> bool:
        revision = self.current(stage)
        return revision is not None and any(a.revision == revision for a in self.approvals)

    def _require_predecessors(self, stage: Stage) -> None:
        if not all(self.approved(s) for s in ORDER[:ORDER.index(stage)]):
            raise ValueError("Prior editorial approvals are required")

    def revise(self, stage: Stage, payload: dict) -> "EditorialWorkflow":
        self._require_predecessors(stage)
        if not isinstance(payload, dict) or not payload:
            raise ValueError("A nonempty revision document is required")
        digest = fingerprint(payload)
        current = self.current(stage)
        if current is not None and current.digest == digest:
            return self
        affected = set(ORDER[ORDER.index(stage):])
        revision = Revision(stage, digest, self.sequence + 1)
        return replace(self, sequence=revision.number,
                       revisions=tuple(r for r in self.revisions if r.stage not in affected) + (revision,),
                       approvals=tuple(a for a in self.approvals if a.revision.stage not in affected))

    def approve(self, stage: Stage, expected: Revision, reviewer: str) -> "EditorialWorkflow":
        self._require_predecessors(stage)
        if not reviewer.strip():
            raise ValueError("Reviewer identity is required")
        if expected.stage != stage or self.current(stage) != expected:
            raise ValueError("Cannot approve a stale revision")
        if self.approved(stage):
            return self
        return replace(self, approvals=self.approvals + (Approval(expected, reviewer.strip()),))

    @property
    def next_review(self) -> Stage | None:
        return next((stage for stage in ORDER if not self.approved(stage)), None)

    @property
    def release_approved(self) -> bool:
        return all(self.approved(stage) for stage in ORDER)
