"""Human gate action endpoints."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, Form, UploadFile

from api.dependencies import get_orchestrator, check_run_exists
from api.errors import ApiError
from api.schemas import (
    ActionResponse, WorkflowStateResponse, SkipOptionalDataRequest,
)
from api.services.upload_service import (
    validate_filename, validate_extension,
    validate_file_size, save_review_file,
    REVIEW_EXTENSIONS, REPORT_EXTENSIONS,
)
from api.routes.workflows import _state_to_response

router = APIRouter(tags=["actions"])


def _verify_gate(run_id: str, expected_gate: str) -> None:
    """Verify that the workflow is at the expected gate."""
    orch = get_orchestrator()
    state = orch.status(run_id)
    if state.current_gate != expected_gate:
        raise ApiError(
            "GATE_MISMATCH",
            f"Expected gate '{expected_gate}', current gate is '{state.current_gate}'",
            run_id=run_id,
            details={"expected_gate": expected_gate,
                     "current_gate": state.current_gate,
                     "workflow_status": state.workflow_status},
        )


@router.post("/api/v1/workflows/{run_id}/actions/apply-competitor-review",
             response_model=ActionResponse)
async def apply_competitor_review(run_id: str, file: UploadFile = File(...)):
    """Upload 04_competitor_review.xlsx and apply competitor review."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    _verify_gate(run_id, "competitor_review")

    fname = validate_filename(file.filename)
    validate_extension(fname, REVIEW_EXTENSIONS)
    content = await file.read()
    validate_file_size(len(content))

    meta = save_review_file(run_id, fname, content, "competitor_review")

    # Apply the review using the shared service layer (not cli.py internals)
    from services.competitor_review import apply_review_and_persist

    review_path = Path("runs") / run_id / "04_competitor_review.xlsx"
    review_path.write_bytes(content)

    result = apply_review_and_persist(str(review_path), run_id)

    if result.get("value_errors") or result.get("conflict_errors"):
        errors = (result.get("value_errors") or []) + (result.get("conflict_errors") or [])
        raise ApiError("FILE_VALIDATION_FAILED",
                       f"Review has {len(errors)} issue(s): {'; '.join(errors[:3])}",
                       run_id=run_id)

    orch = get_orchestrator()
    try:
        state = orch.resume(run_id)
    except Exception as e:
        raise ApiError("WORKFLOW_FAILED",
                       f"Failed to apply competitor review: {e}",
                       run_id=run_id)

    return ActionResponse(
        action="apply-competitor-review",
        run_id=run_id, success=True,
        message=f"Competitor review applied ({meta['sha256'][:16]}).",
        new_state=_state_to_response(state),
    )


@router.post("/api/v1/workflows/{run_id}/actions/skip-optional-data",
             response_model=ActionResponse)
async def skip_optional_data(run_id: str, req: SkipOptionalDataRequest):
    """Skip optional external data import."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    _verify_gate(run_id, "optional_external_data")

    if not req.reason or not req.reason.strip():
        raise ApiError("INVALID_REQUEST", "reason must not be empty")

    orch = get_orchestrator()
    state = orch.skip_optional_data(run_id, req.reason.strip())

    return ActionResponse(
        action="skip-optional-data", run_id=run_id, success=True,
        message=f"Optional data skipped: {req.reason[:100]}",
        new_state=_state_to_response(state),
    )


@router.post("/api/v1/workflows/{run_id}/actions/import-data",
             response_model=ActionResponse)
async def import_data(
    run_id: str,
    file: UploadFile = File(...),
    source: str = Form(..., description="qimai|appgrowing|iresearch|analysys|baidu_index|manual"),
):
    """Import external data file for Stage 5 — actually calls the import pipeline."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    _verify_gate(run_id, "optional_external_data")

    VALID_SOURCES = {"qimai", "appgrowing", "iresearch", "analysys", "baidu_index", "manual"}
    if source not in VALID_SOURCES:
        raise ApiError("INVALID_REQUEST",
                       f"Invalid source: {source}. Must be one of {sorted(VALID_SOURCES)}")

    fname = validate_filename(file.filename)
    content = await file.read()
    validate_file_size(len(content))

    meta = save_review_file(run_id, fname, content, f"import_{source}")

    # Actually run the stage5 import pipeline
    from lib.stage5_import import import_file
    run_dir = Path("runs") / run_id
    file_path = run_dir / fname
    file_path.write_bytes(content)

    import_result = import_file(str(file_path), source=source, run_id=run_id)

    orch = get_orchestrator()
    state = orch.resume(run_id)

    return ActionResponse(
        action="import-data", run_id=run_id, success=True,
        message=(f"Data imported from {source}: {fname} "
                 f"({import_result.get('imported', 0)} observations, "
                 f"batch {import_result.get('batch_id', '?')})"),
        new_state=_state_to_response(state),
    )


@router.post("/api/v1/workflows/{run_id}/actions/confirm-core",
             response_model=ActionResponse)
async def confirm_core(run_id: str, file: UploadFile = File(...)):
    """Upload 07_core_review.xlsx and confirm core competitors."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    _verify_gate(run_id, "core_competitor_confirmation")

    fname = validate_filename(file.filename)
    validate_extension(fname, REVIEW_EXTENSIONS)
    content = await file.read()
    validate_file_size(len(content))

    meta = save_review_file(run_id, fname, content, "core_confirmation")

    # Call confirm_core from stage7_select
    from stages.stage7_select import confirm_core as do_confirm_core
    review_path = Path("runs") / run_id / fname
    review_path.write_bytes(content)

    result = do_confirm_core(run_id, str(review_path))
    if result.get("errors"):
        raise ApiError("FILE_VALIDATION_FAILED",
                       "; ".join(result["errors"]), run_id=run_id)

    orch = get_orchestrator()
    state = orch.resume(run_id)

    return ActionResponse(
        action="confirm-core", run_id=run_id, success=True,
        message=f"Core competitors confirmed: {result.get('count', 0)} selected.",
        new_state=_state_to_response(state),
    )


@router.post("/api/v1/workflows/{run_id}/actions/confirm-market-scope",
             response_model=ActionResponse)
async def confirm_market_scope(run_id: str, file: UploadFile = File(...)):
    """Upload 08_market_scope_review.xlsx and confirm market scope."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    _verify_gate(run_id, "market_scope_confirmation")

    fname = validate_filename(file.filename)
    validate_extension(fname, REVIEW_EXTENSIONS)
    content = await file.read()
    validate_file_size(len(content))

    meta = save_review_file(run_id, fname, content, "market_scope")

    # Call confirm_market_scope from stage8_market
    from stages.stage8_market import confirm_market_scope as do_confirm_scope
    review_path = Path("runs") / run_id / fname
    review_path.write_bytes(content)

    result = do_confirm_scope(run_id, str(review_path))
    if result.get("error"):
        raise ApiError("FILE_VALIDATION_FAILED", result["error"], run_id=run_id)

    orch = get_orchestrator()
    state = orch.resume(run_id)

    return ActionResponse(
        action="confirm-market-scope", run_id=run_id, success=True,
        message=f"Market scope confirmed ({meta['sha256'][:16]}).",
        new_state=_state_to_response(state),
    )


@router.post("/api/v1/workflows/{run_id}/actions/import-reports",
             response_model=ActionResponse)
async def import_reports(run_id: str, files: list[UploadFile] = File(...)):
    """Upload industry reports (PDF/XLSX/CSV/MD) for Stage 8 — actually imports and generates manifest."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    _verify_gate(run_id, "market_source_upload")

    if not files:
        raise ApiError("INVALID_REQUEST", "At least one file required")

    total_imported = 0
    total_duplicates = 0
    for f in files:
        fname = validate_filename(f.filename)
        validate_extension(fname, REPORT_EXTENSIONS)
        content = await f.read()
        validate_file_size(len(content))
        save_review_file(run_id, fname, content, "market_report")

        # Also save to runs/{run_id}/08_reports/ for stage8_market.import_reports
        reports_dir = Path("runs") / run_id / "08_reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        (reports_dir / fname).write_bytes(content)

    # Actually run the stage8 import_reports pipeline
    from stages.stage8_market import import_reports as do_import_reports
    reports_dir = str(Path("runs") / run_id / "08_reports")
    result = do_import_reports(run_id, reports_dir, source_type="user_uploaded")
    total_imported = result.get("imported", 0)
    total_duplicates = result.get("duplicates", 0)

    orch = get_orchestrator()
    state = orch.resume(run_id)

    return ActionResponse(
        action="import-reports", run_id=run_id, success=True,
        message=(f"Imported {total_imported} report(s), "
                 f"{total_duplicates} duplicate(s), "
                 f"{result.get('total_sources', 0)} total sources."),
        new_state=_state_to_response(state),
    )


@router.post("/api/v1/workflows/{run_id}/actions/apply-market-review",
             response_model=ActionResponse)
async def apply_market_review(run_id: str, file: UploadFile = File(...)):
    """Upload 08_market_evidence_review.xlsx and apply market evidence review."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    _verify_gate(run_id, "market_evidence_review")

    fname = validate_filename(file.filename)
    validate_extension(fname, REVIEW_EXTENSIONS)
    content = await file.read()
    validate_file_size(len(content))

    meta = save_review_file(run_id, fname, content, "market_review")

    # Call apply_market_review from stage8_market
    from stages.stage8_market import apply_market_review as do_apply_review
    review_path = Path("runs") / run_id / fname
    review_path.write_bytes(content)

    result = do_apply_review(run_id, str(review_path))
    if result.get("error"):
        raise ApiError("FILE_VALIDATION_FAILED", result["error"], run_id=run_id)

    orch = get_orchestrator()
    state = orch.resume(run_id)

    return ActionResponse(
        action="apply-market-review", run_id=run_id, success=True,
        message=f"Market evidence review applied: {result.get('accepted_count', 0)} accepted.",
        new_state=_state_to_response(state),
    )
