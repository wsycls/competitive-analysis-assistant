"""
Background job execution for long-running workflow operations.

Uses SQLite-backed JobStore for persistence across service restarts.
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime
from typing import Optional

from services.workflow_orchestrator import (
    WorkflowOrchestrator, WorkflowState,
    STATUS_RUNNING, STATUS_FAILED,
)
from api.services.job_store import JobRecord, get_job_store


def get_job(job_id: str) -> Optional[JobRecord]:
    """Get a job by ID from the persistent store."""
    return get_job_store().get(job_id)


def get_jobs_by_run(run_id: str) -> list[JobRecord]:
    """Get all jobs for a run."""
    return get_job_store().get_by_run(run_id)


def _run_in_background(job: JobRecord, orch: WorkflowOrchestrator,
                       target_func, *args, **kwargs):
    """Run a workflow operation in background, updating job status."""
    job.status = "running"
    job.started_at = datetime.now().isoformat()
    get_job_store().insert(job)

    try:
        result = target_func(*args, **kwargs)
        job.status = "succeeded"
    except Exception as e:
        job.status = "failed"
        job.error = str(e)[:500]
    finally:
        job.finished_at = datetime.now().isoformat()
        get_job_store().update(job)


def submit_workflow_start(orch: WorkflowOrchestrator,
                          description: str, is_test: bool,
                          review_mode: str = "exception_only") -> JobRecord:
    """Submit a workflow start job (creates new run)."""
    run_id, state = orch.prepare(description, is_test)

    job_id = f"job-{uuid.uuid4().hex[:10]}"
    job = JobRecord(job_id, run_id, "workflow_start", review_mode=review_mode)
    get_job_store().insert(job)

    def _start():
        return orch.start_prepared(run_id, description, state)

    t = threading.Thread(target=_run_in_background,
                         args=(job, orch, _start), daemon=True)
    t.start()
    return job


def submit_workflow_start_on_run(orch: WorkflowOrchestrator,
                                  run_id: str, description: str,
                                  review_mode: str = "exception_only") -> JobRecord:
    """Submit a workflow start job on an EXISTING prepared run.

    CRITICAL: Does NOT call orch.prepare(). Uses the given run_id directly.
    The run must already exist (created by a prior /prepare call).
    """
    from pathlib import Path
    import json

    # Load the existing state
    state = orch._load_state(run_id)
    if state is None:
        # Try to rebuild from metadata
        state = orch._build_state_from_metadata(run_id)
    if state is None:
        raise ValueError(f"Run {run_id} not found or has no state")

    # Ensure the workflow hasn't already been started
    if state.workflow_status not in ("running", ""):
        raise ValueError(
            f"Run {run_id} has status '{state.workflow_status}', "
            f"cannot start. Use resume instead."
        )

    job_id = f"job-{uuid.uuid4().hex[:10]}"
    job = JobRecord(job_id, run_id, "workflow_start", review_mode=review_mode)
    get_job_store().insert(job)

    def _start():
        return orch.start_prepared(run_id, description, state)

    t = threading.Thread(target=_run_in_background,
                         args=(job, orch, _start), daemon=True)
    t.start()
    return job


def submit_workflow_resume(orch: WorkflowOrchestrator,
                           run_id: str) -> JobRecord:
    """Submit a workflow resume job."""
    job_id = f"job-{uuid.uuid4().hex[:10]}"
    job = JobRecord(job_id, run_id, "workflow_resume")
    get_job_store().insert(job)

    t = threading.Thread(target=_run_in_background,
                         args=(job, orch, orch.resume, run_id), daemon=True)
    t.start()
    return job
