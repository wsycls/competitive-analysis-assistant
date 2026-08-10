"""Pydantic schemas for API request/response."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


# ── Request schemas ──

class CreateWorkflowRequest(BaseModel):
    description: str = Field(..., min_length=1, max_length=5000,
                             description="产品描述文本")
    is_test_run: bool = Field(default=False,
                              description="是否为测试运行")


class SkipOptionalDataRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=1000,
                        description="跳过可选数据的原因")


class ImportDataRequest(BaseModel):
    source: str = Field(..., description="数据来源: qimai|appgrowing|iresearch|analysys|baidu_index|manual")


# ── Response schemas ──

class WorkflowStateResponse(BaseModel):
    run_id: str
    workflow_status: str
    current_stage: int
    current_gate: Optional[str] = None
    completed_stages: list[int] = []
    progress_percent: int = 0
    next_action: str = ""
    next_command: str = ""
    required_artifacts: list[str] = []
    allowed_actions: list[str] = []
    last_error: Optional[str] = None
    failed_stage: Optional[int] = None
    failed_step: Optional[str] = None
    error_type: Optional[str] = None
    error_traceback: Optional[str] = None
    retryable: bool = False
    is_test_run: bool = False
    formal_complete: bool = False
    final: bool = False
    not_for_final_report: bool = False
    updated_at: Optional[str] = None
    created_at: Optional[str] = None


class WorkflowCreatedResponse(BaseModel):
    run_id: str = Field(..., min_length=4, description="run-xxxxxxxx-xxxxxx 格式")
    job_id: str = Field(..., min_length=4, description="job-xxxxxxxxxx 格式")
    workflow_status: str
    message: str
    status_url: str


class JobStatusResponse(BaseModel):
    job_id: str = Field(..., min_length=4)
    run_id: str = Field(..., min_length=4)
    status: str  # queued | running | succeeded | failed
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    error: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    application: str
    version: str
    python_version: str
    orchestrator_available: bool
    runs_directory_available: bool


class ArtifactItem(BaseModel):
    filename: str
    artifact_type: str
    stage: Optional[int] = None
    size: int
    sha256: Optional[str] = None
    created_at: Optional[str] = None
    downloadable: bool = True


class ArtifactListResponse(BaseModel):
    run_id: str
    artifacts: list[ArtifactItem]
    total: int


class ErrorDetail(BaseModel):
    code: str
    message: str
    run_id: Optional[str] = None
    retryable: bool = False
    details: dict = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorDetail


class ActionResponse(BaseModel):
    action: str
    run_id: str
    success: bool
    message: str
    new_state: Optional[WorkflowStateResponse] = None
    job_id: Optional[str] = None
