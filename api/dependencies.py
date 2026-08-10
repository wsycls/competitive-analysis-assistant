"""FastAPI dependencies — singleton orchestrator and utilities."""

from __future__ import annotations

from pathlib import Path

from services.workflow_orchestrator import (
    WorkflowOrchestrator, WorkflowState,
    STATUS_FAILED, STATUS_AWAITING_HUMAN,
    ALL_GATES,
)

# ── Singleton ──

_orchestrator: WorkflowOrchestrator | None = None


def get_orchestrator() -> WorkflowOrchestrator:
    """Get the singleton WorkflowOrchestrator instance with event logging."""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = WorkflowOrchestrator(json_mode=True)

        # Wire event callback for Web Agent observability
        def _on_event(run_id, event_type, message, data=None):
            try:
                from api.services.run_events import get_event_log
                evt = get_event_log()
                evt.append(run_id, event_type, message, data)
                if event_type == "heartbeat" and data:
                    evt.heartbeat(
                        run_id,
                        stage=data.get("stage", 0),
                        step=data.get("step", ""),
                        message=message,
                        processed=data.get("processed", 0),
                        total=data.get("total", 0),
                        error=data.get("last_error", ""),
                    )
            except Exception:
                pass

        _orchestrator.set_event_callback(_on_event)

    return _orchestrator


def get_runs_dir() -> Path:
    """Get the runs directory path."""
    return Path("runs")


def load_workflow_state(run_id: str) -> WorkflowState | None:
    """Load workflow state from disk, returning None if not found."""
    orch = get_orchestrator()
    state = orch._load_state(run_id)
    if state is None:
        state = orch._build_state_from_metadata(run_id)
    return state


def check_run_exists(run_id: str) -> bool:
    """Check if a run directory exists."""
    runs_dir = get_runs_dir()
    return (runs_dir / run_id).is_dir()
