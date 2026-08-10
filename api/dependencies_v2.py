"""V2 FastAPI dependencies — singleton orchestrator for 7-step workflow."""

from __future__ import annotations

from pathlib import Path

from services.workflow_orchestrator_v2 import (
    WorkflowOrchestratorV2,
)


_orchestrator_v2: WorkflowOrchestratorV2 | None = None


def get_orchestrator_v2() -> WorkflowOrchestratorV2:
    """Get the singleton V2 WorkflowOrchestrator instance."""
    global _orchestrator_v2
    if _orchestrator_v2 is None:
        _orchestrator_v2 = WorkflowOrchestratorV2(json_mode=True)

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
                        total=data.get("total", 7),
                        error=data.get("error", ""),
                    )
            except Exception:
                pass

        _orchestrator_v2.set_event_callback(_on_event)

    return _orchestrator_v2


def check_run_exists_v2(run_id: str) -> bool:
    """Check if a run directory exists."""
    return (Path("runs") / run_id).is_dir()
