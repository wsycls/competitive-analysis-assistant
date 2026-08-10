"""
Gate decision and workflow exception models for the exception_only review mode.

GateDecision: Immutable record of an automated gate review decision.
WorkflowException: Persistable exception that pauses the workflow for human review.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


# ── Gate Decision ──

@dataclass
class GateDecision:
    """Immutable automated review decision for a workflow gate."""

    gate: str
    """Gate identifier: competitor_review, optional_external_data, etc."""

    decision: str
    """One of: pass | exception | fail"""

    confidence: float
    """Aggregated confidence score 0.0–1.0"""

    reasons: list[str] = field(default_factory=list)
    """Human-readable reasons for the decision."""

    evidence_refs: list[str] = field(default_factory=list)
    """References to evidence files or data points."""

    proposed_action: str = ""
    """Suggested action if exception/fail: 'auto_resolve', 'human_review', 'skip_with_gap'."""

    policy_version: str = "1.0"
    """Version of the AutoReviewPolicy used."""

    decided_at: str = ""
    """ISO timestamp of the decision."""

    metrics: dict = field(default_factory=dict)
    """Optional metrics computed during auto-review (e.g. recommended_count, average_confidence)."""

    def __post_init__(self):
        if not self.decided_at:
            self.decided_at = datetime.now().isoformat()

    def is_pass(self) -> bool:
        return self.decision == "pass"

    def is_exception(self) -> bool:
        return self.decision == "exception"

    def is_fail(self) -> bool:
        return self.decision == "fail"

    def to_dict(self) -> dict:
        return {
            "gate": self.gate,
            "decision": self.decision,
            "confidence": self.confidence,
            "reasons": self.reasons,
            "evidence_refs": self.evidence_refs,
            "proposed_action": self.proposed_action,
            "policy_version": self.policy_version,
            "decided_at": self.decided_at,
            "metrics": self.metrics,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "GateDecision":
        return cls(
            gate=d.get("gate", ""),
            decision=d.get("decision", "exception"),
            confidence=d.get("confidence", 0.0),
            reasons=d.get("reasons", []),
            evidence_refs=d.get("evidence_refs", []),
            proposed_action=d.get("proposed_action", ""),
            policy_version=d.get("policy_version", "1.0"),
            decided_at=d.get("decided_at", ""),
            metrics=d.get("metrics", {}),
        )


# ── Workflow Exception ──

@dataclass
class WorkflowException:
    """A persisted exception that represents a decision point requiring human attention.

    Exceptions are stored in runs/{run_id}/workflow_exceptions.json.
    """

    exception_id: str
    """Unique ID: exc-{uuid}"""

    run_id: str
    """Parent workflow run ID."""

    stage: int
    """Stage number where the exception occurred (1-10)."""

    gate: str
    """Gate identifier that triggered the exception."""

    code: str
    """Machine-readable exception code: low_confidence, insufficient_candidates, etc."""

    severity: str
    """info | warning | critical"""

    title: str
    """Short human-readable title."""

    reason: str
    """Detailed explanation of why the exception was created."""

    evidence_refs: list[str] = field(default_factory=list)
    """References to supporting evidence."""

    proposed_decision: str = ""
    """System-proposed resolution: accept_suggestion | modify | ignore."""

    status: str = "open"
    """open | resolved | dismissed"""

    resolution: str = ""
    """How the exception was resolved (human input)."""

    created_at: str = ""
    resolved_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "exception_id": self.exception_id,
            "run_id": self.run_id,
            "stage": self.stage,
            "gate": self.gate,
            "code": self.code,
            "severity": self.severity,
            "title": self.title,
            "reason": self.reason,
            "evidence_refs": self.evidence_refs,
            "proposed_decision": self.proposed_decision,
            "status": self.status,
            "resolution": self.resolution,
            "created_at": self.created_at,
            "resolved_at": self.resolved_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "WorkflowException":
        return cls(
            exception_id=d.get("exception_id", ""),
            run_id=d.get("run_id", ""),
            stage=d.get("stage", 0),
            gate=d.get("gate", ""),
            code=d.get("code", ""),
            severity=d.get("severity", "warning"),
            title=d.get("title", ""),
            reason=d.get("reason", ""),
            evidence_refs=d.get("evidence_refs", []),
            proposed_decision=d.get("proposed_decision", ""),
            status=d.get("status", "open"),
            resolution=d.get("resolution", ""),
            created_at=d.get("created_at", ""),
            resolved_at=d.get("resolved_at", ""),
        )


# ── Exception Manager ──

class ExceptionManager:
    """Persist and manage workflow exceptions per run."""

    def __init__(self, runs_base: str = "runs"):
        self.runs_base = Path(runs_base)

    def _exceptions_path(self, run_id: str) -> Path:
        return self.runs_base / run_id / "workflow_exceptions.json"

    def load(self, run_id: str) -> list[WorkflowException]:
        """Load all exceptions for a run."""
        path = self._exceptions_path(run_id)
        if not path.exists():
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return [WorkflowException.from_dict(e) for e in data.get("exceptions", [])]
        except (json.JSONDecodeError, KeyError):
            return []

    def save(self, run_id: str, exceptions: list[WorkflowException]) -> None:
        """Save all exceptions for a run."""
        path = self._exceptions_path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "run_id": run_id,
            "updated_at": datetime.now().isoformat(),
            "exceptions": [e.to_dict() for e in exceptions],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def add(self, run_id: str, exception: WorkflowException) -> bool:
        """Add a new exception to the run. Returns True if added, False if deduped.

        Dedup key: run_id + stage + gate + code.
        Only one open exception per dedup key is allowed.
        Resolved exceptions are preserved in history.
        """
        exceptions = self.load(run_id)

        # ── Dedup: check if an open exception with same key already exists ──
        dedup_key = (exception.stage, exception.gate, exception.code)
        for existing in exceptions:
            existing_key = (existing.stage, existing.gate, existing.code)
            if existing_key == dedup_key and existing.status == "open":
                # Already exists — update reason/evidence if needed, but don't duplicate
                if exception.reason and exception.reason != existing.reason:
                    existing.reason = exception.reason
                if exception.evidence_refs:
                    existing.evidence_refs = list(set(existing.evidence_refs + exception.evidence_refs))
                existing.proposed_decision = exception.proposed_decision or existing.proposed_decision
                self.save(run_id, exceptions)
                return False

        exceptions.append(exception)
        self.save(run_id, exceptions)
        return True

    def resolve(self, run_id: str, exception_id: str,
                resolution: str, status: str = "resolved") -> Optional[WorkflowException]:
        """Resolve an exception by ID."""
        exceptions = self.load(run_id)
        for e in exceptions:
            if e.exception_id == exception_id:
                e.status = status
                e.resolution = resolution
                e.resolved_at = datetime.now().isoformat()
                self.save(run_id, exceptions)
                return e
        return None

    def count_open(self, run_id: str) -> int:
        """Count unresolved exceptions."""
        return sum(1 for e in self.load(run_id) if e.status == "open")

    def count_critical_open(self, run_id: str) -> int:
        """Count unresolved critical exceptions."""
        return sum(1 for e in self.load(run_id)
                   if e.status == "open" and e.severity == "critical")

    def has_unresolved_critical(self, run_id: str) -> bool:
        """Check if there are any unresolved critical exceptions."""
        return self.count_critical_open(run_id) > 0

    def resolve_gate_exceptions(self, run_id: str, gate: str,
                                 resolution: str = "",
                                 resolved_by: str = "auto_reviewer") -> int:
        """Resolve all open exceptions for a specific gate.

        Called when a gate auto-passes — old exceptions for that gate are
        superseded by the new successful evaluation.

        - Preserves exception history (status changed to 'resolved', not deleted).
        - Records resolved_at and resolution.
        - Only affects open exceptions for the given gate.
        - Other gate exceptions are not touched.

        Args:
            run_id: The run ID.
            gate: Gate identifier (e.g. 'core_competitor_confirmation').
            resolution: Human-readable resolution reason.
            resolved_by: Who/what resolved it.

        Returns:
            Number of exceptions resolved.
        """
        exceptions = self.load(run_id)
        resolved_count = 0
        now = datetime.now().isoformat()

        for e in exceptions:
            if e.gate == gate and e.status == "open":
                e.status = "resolved"
                e.resolution = resolution or f"Superseded by successful {gate} re-evaluation"
                e.resolved_at = now
                resolved_count += 1

        if resolved_count > 0:
            self.save(run_id, exceptions)

        return resolved_count


def create_exception(
    run_id: str,
    stage: int,
    gate: str,
    code: str,
    severity: str,
    title: str,
    reason: str,
    evidence_refs: list[str] | None = None,
    proposed_decision: str = "",
) -> WorkflowException:
    """Factory for creating a WorkflowException with auto-generated ID."""
    return WorkflowException(
        exception_id=f"exc-{uuid.uuid4().hex[:10]}",
        run_id=run_id,
        stage=stage,
        gate=gate,
        code=code,
        severity=severity,
        title=title,
        reason=reason,
        evidence_refs=evidence_refs or [],
        proposed_decision=proposed_decision,
    )
