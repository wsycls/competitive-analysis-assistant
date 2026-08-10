"""Workflow CRUD endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException

from api.dependencies import (
    get_orchestrator, load_workflow_state, check_run_exists,
)
from api.errors import ApiError
from api.schemas import (
    CreateWorkflowRequest, WorkflowCreatedResponse,
    WorkflowStateResponse, JobStatusResponse,
)
from api.services.workflow_jobs import (
    submit_workflow_start, submit_workflow_resume, get_job,
)

router = APIRouter(tags=["workflows"])


def _state_to_response(state) -> WorkflowStateResponse:
    """Convert WorkflowState to API response."""
    return WorkflowStateResponse(
        run_id=state.run_id,
        workflow_status=state.workflow_status,
        current_stage=state.current_stage,
        current_gate=state.current_gate,
        completed_stages=state.completed_stages,
        progress_percent=state.progress_percent,
        next_action=state.next_action,
        next_command=state.next_command,
        required_artifacts=state.required_artifacts,
        allowed_actions=state.allowed_actions,
        last_error=state.last_error,
        failed_stage=state.failed_stage,
        failed_step=state.failed_step,
        error_type=state.error_type,
        error_traceback=state.error_traceback,
        retryable=state.retryable,
        is_test_run=state.is_test_run,
        formal_complete=state.formal_complete,
        final=state.final,
        not_for_final_report=state.not_for_final_report,
        updated_at=state.updated_at,
        created_at=state.created_at,
    )


@router.post("/api/v1/workflows", status_code=202,
             response_model=WorkflowCreatedResponse)
async def create_workflow(req: CreateWorkflowRequest):
    """Create a new workflow and start execution in background."""
    if not req.description or not req.description.strip():
        raise ApiError("INVALID_REQUEST", "description must not be empty")

    orch = get_orchestrator()
    job = submit_workflow_start(orch, req.description.strip(), req.is_test_run)

    return WorkflowCreatedResponse(
        run_id=job.run_id,
        job_id=job.job_id,
        workflow_status="queued",
        message=f"Workflow created. Track progress at the status URL.",
        status_url=f"/api/v1/jobs/{job.job_id}",
    )


@router.get("/api/v1/workflows/{run_id}",
            response_model=WorkflowStateResponse)
async def get_workflow(run_id: str):
    """Get current workflow state (read-only)."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    orch = get_orchestrator()
    state = orch.status(run_id)
    if state is None:
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    return _state_to_response(state)


@router.post("/api/v1/workflows/{run_id}/resume",
             status_code=202, response_model=JobStatusResponse)
async def resume_workflow(run_id: str):
    """Resume a workflow from its current state. Runs in background."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    orch = get_orchestrator()
    job = submit_workflow_resume(orch, run_id)
    return JobStatusResponse(**job.to_dict())


@router.get("/api/v1/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str):
    """Check the status of a background job."""
    job = get_job(job_id)
    if job is None:
        raise ApiError("RUN_NOT_FOUND", f"Job not found: {job_id}")
    return JobStatusResponse(**job.to_dict())
