"""
V2 Agent-run API endpoints for the 7-Step Competitor Discovery & Analysis Assistant.

POST   /api/v2/agent-runs/prepare
POST   /api/v2/agent-runs/{run_id}/start
GET    /api/v2/agent-runs/{run_id}                       — rich status
GET    /api/v2/agent-runs/{run_id}/events                — event log
GET    /api/v2/agent-runs/{run_id}/exceptions
POST   /api/v2/agent-runs/{run_id}/exceptions/{eid}/resolve
GET    /api/v2/agent-runs/{run_id}/artifacts
GET    /api/v2/agent-runs/{run_id}/candidates
GET    /api/v2/agent-runs/{run_id}/base-data
GET    /api/v2/agent-runs/{run_id}/classifications
GET    /api/v2/agent-runs/{run_id}/core-selection
POST   /api/v2/agent-runs/{run_id}/qimai-data
POST   /api/v2/agent-runs/{run_id}/qimai-upload
POST   /api/v2/agent-runs/{run_id}/select-core
POST   /api/v2/agent-runs/{run_id}/confirm-core
POST   /api/v2/agent-runs/{run_id}/retry-step
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Query

from api.dependencies_v2 import get_orchestrator_v2, check_run_exists_v2
from api.errors import ApiError, ERROR_CODES
from api.services.run_events import get_event_log
from stages_v2 import (
    STATUS_CREATED, STATUS_DISCOVERING, STATUS_COLLECTING,
    STATUS_ANALYZING, STATUS_CLASSIFYING, STATUS_AWAITING_CORE_SELECTION,
    STATUS_DEEP_ANALYZING, STATUS_SUMMARIZING, STATUS_COMPLETED, STATUS_FAILED,
    STEP_NAMES, WORKFLOW_VERSION,
)

router = APIRouter(tags=["agent-runs-v2"])


def _fmt_seconds(sec: int) -> str:
    if sec < 60:
        return f"{sec}秒"
    elif sec < 3600:
        return f"{sec // 60}分{sec % 60}秒"
    else:
        h = sec // 3600
        m = (sec % 3600) // 60
        return f"{h}时{m}分"


# ═══════════════════════════════════════════════════════════════
# Prepare
# ═══════════════════════════════════════════════════════════════

def _validate_confirmed_keywords(keywords: list[str], field_name: str = "搜索关键词") -> None:
    """Validate confirmed keywords meet minimum requirements."""
    if not keywords:
        raise ApiError("INVALID_REQUEST", f"{field_name}不能为空")
    if len(keywords) < 3:
        raise ApiError("INVALID_REQUEST",
                       f"{field_name}至少需要3个，当前只有{len(keywords)}个")
    if len(keywords) > 25:
        raise ApiError("INVALID_REQUEST",
                       f"{field_name}最多25个，当前有{len(keywords)}个")
    for kw in keywords:
        if not isinstance(kw, str) or not kw.strip():
            raise ApiError("INVALID_REQUEST", f"{field_name}包含空字符串")
        if len(kw.strip()) < 1 or len(kw.strip()) > 30:
            raise ApiError("INVALID_REQUEST",
                           f"单个关键词长度需在1~30字符之间: '{kw[:50]}'")
    # Check for duplicates
    normalized = [k.strip() for k in keywords]
    if len(normalized) != len(set(normalized)):
        raise ApiError("INVALID_REQUEST", f"{field_name}存在重复，请去重后再提交")


@router.post("/api/v2/agent-runs/prepare")
async def agent_run_prepare_v2(
    description: str = Form(..., description="产品/竞品需求描述"),
    keywords: str = Form("", description="搜索关键词，换行分隔"),
    country: str = Form("cn", description="App Store地区"),
    limit_per_keyword: int = Form(20, description="每个关键词最大返回数量"),
    max_candidates: int = Form(100, description="候选池最大数量"),
    exclude_keywords: str = Form("", description="排除关键词，逗号分隔"),
    review_mode: str = Form("exception_only"),
    is_test_run: bool = Form(False),
    # ── New: confirmed keyword strategy fields ──
    keyword_strategy_confirmed: bool = Form(False,
        description="用户已确认关键词策略"),
    description_fingerprint: str = Form("",
        description="关键词建议的指纹，用于追溯"),
):
    """Create a new v2 agent run.

    Supports two modes:
    1. Legacy mode (keyword_strategy_confirmed=false):
       keywords/exclude_keywords parsed from text fields, no extra validation.
    2. Confirmed mode (keyword_strategy_confirmed=true):
       Keywords must pass validation (3-25, deduped). Saves full keyword
       strategy metadata including system recommendations vs user choices.
    """
    if not description or not description.strip():
        raise ApiError("INVALID_REQUEST", "description must not be empty")

    # Parse keywords from form
    if keyword_strategy_confirmed:
        # Confirmed mode: keywords come as JSON arrays from the frontend
        try:
            kw_list = json.loads(keywords) if keywords else []
        except json.JSONDecodeError:
            kw_list = [k.strip() for k in keywords.replace("\n", ",").split(",") if k.strip()]
        try:
            ex_list = json.loads(exclude_keywords) if exclude_keywords else []
        except json.JSONDecodeError:
            ex_list = [k.strip() for k in exclude_keywords.split(",") if k.strip()]

        # ── Validate ──
        _validate_confirmed_keywords(kw_list, "搜索关键词")
        if ex_list:
            # Exclude keywords are optional, but validate if provided
            _validate_confirmed_keywords(ex_list, "排除关键词")
    else:
        # Legacy mode: parse from comma/newline-separated text
        kw_list = [k.strip() for k in keywords.replace("\n", ",").split(",") if k.strip()]
        ex_list = [k.strip() for k in exclude_keywords.split(",") if k.strip()]

    orch = get_orchestrator_v2()
    run_id, state = orch.prepare(
        task_description=description.strip(),
        keywords=kw_list,
        country=country,
        is_test=is_test_run,
        limit_per_keyword=limit_per_keyword,
        max_candidates=max_candidates,
        exclude_keywords=ex_list,
        review_mode=review_mode,
    )

    # Save agent metadata
    meta_path = orch.base_dir / run_id / "agent_meta.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_dict = {
        "run_id": run_id,
        "workflow_version": WORKFLOW_VERSION,
        "review_mode": review_mode,
        "created_at": datetime.now().isoformat(),
        "description": description.strip()[:500],
        "keywords": kw_list,
        "exclude_keywords": ex_list,
        "country": country,
        "is_test_run": is_test_run,
    }

    if keyword_strategy_confirmed:
        meta_dict["keyword_strategy_confirmed"] = True
        meta_dict["description_fingerprint"] = description_fingerprint
        meta_dict["confirmed_at"] = datetime.now().isoformat()

    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta_dict, f, ensure_ascii=False, indent=2)

    evt = get_event_log()
    mode_label = "(confirmed)" if keyword_strategy_confirmed else "(legacy)"
    evt.append(run_id, "run_prepared_v2",
               f"V2 task created {mode_label}. Keywords: {len(kw_list)}")
    evt.heartbeat(run_id, stage=0, step="prepared", message="Ready to start")

    return {
        "run_id": run_id,
        "workflow_version": WORKFLOW_VERSION,
        "review_mode": review_mode,
        "total_steps": 7,
        "step_names": STEP_NAMES,
        "keyword_strategy_confirmed": keyword_strategy_confirmed,
        "message": "V2 run prepared. POST /start to begin.",
    }


# ═══════════════════════════════════════════════════════════════
# Start
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v2/agent-runs/{run_id}/start")
async def agent_run_start_v2(run_id: str):
    """Start v2 workflow execution in background."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    orch = get_orchestrator_v2()

    def _bg_start():
        try:
            orch.start(run_id)
        except Exception as e:
            evt = get_event_log()
            evt.append(run_id, "run_failed_v2", str(e))

    t = threading.Thread(target=_bg_start, daemon=True)
    t.start()

    evt = get_event_log()
    evt.append(run_id, "run_started_v2", "V2 workflow started")
    evt.heartbeat(run_id, stage=1, step="started", message="Starting Step 1/7", processed=0, total=7)

    return {
        "run_id": run_id,
        "status": "started",
        "total_steps": 7,
        "message": "V2 Workflow started. Track at /api/v2/agent-runs/{run_id}",
    }


# ═══════════════════════════════════════════════════════════════
# Rich Status
# ═══════════════════════════════════════════════════════════════

@router.get("/api/v2/agent-runs/{run_id}")
async def agent_run_status_v2(run_id: str):
    """Get full v2 run status."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    orch = get_orchestrator_v2()
    state = orch.status(run_id)
    if state is None:
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    # Load metadata
    meta = {}
    meta_path = orch.base_dir / run_id / "agent_meta.json"
    if meta_path.exists():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            pass

    # Timing
    elapsed = 0
    if state.created_at:
        elapsed = int((datetime.now() - datetime.fromisoformat(state.created_at)).total_seconds())

    # Events/heartbeat
    evt = get_event_log()
    hb = evt.get_heartbeat(run_id) or {}

    # Step 6 writes the authoritative LLM usage statistics.  The frontend
    # previously expected these fields but the API never returned them, so it
    # misleadingly displayed zero calls even after real deep analysis.
    deep_data = orch._read_json_artifact(run_id, "06_core_competitor_analysis.json")
    deep_stats = deep_data.get("stats", {}) if isinstance(deep_data, dict) else {}

    # Determine if at awaiting_core_selection
    is_awaiting_selection = state.workflow_status == STATUS_AWAITING_CORE_SELECTION

    return {
        "run_id": run_id,
        "workflow_version": WORKFLOW_VERSION,
        "workflow_status": state.workflow_status,
        "current_step": state.current_step,
        "current_step_name": state.current_step_name or STEP_NAMES.get(state.current_step, ""),
        "completed_steps": state.completed_steps,
        "step_statuses": state.step_statuses,
        "progress_percent": state.progress_percent,
        "total_steps": 7,
        "step_names": STEP_NAMES,
        "last_error": state.last_error or "",
        "failed_step": state.failed_step,
        "error_type": state.error_type,
        "retryable": state.retryable,
        "is_awaiting_core_selection": is_awaiting_selection,
        "elapsed_seconds": elapsed,
        "elapsed_label": _fmt_seconds(elapsed),
        "latest_message": hb.get("latest_message", ""),
        "last_heartbeat_at": hb.get("timestamp", ""),
        "llm_call_count": int(deep_stats.get("total_llm_calls", 0) or 0),
        "cache_hits": int(deep_stats.get("cache_hits", 0) or 0),
        "estimated_cost_usd": float(deep_stats.get("estimated_cost_usd", 0) or 0),
        "deep_analysis_count": int(deep_stats.get("competitors_analyzed", 0) or 0),
        "task_description": state.task_description or meta.get("description", ""),
        "keywords": state.keywords or meta.get("keywords", []),
        "country": state.country or meta.get("country", "cn"),
        "review_mode": state.review_mode or meta.get("review_mode", "exception_only"),
        "created_at": state.created_at,
    }


# ═══════════════════════════════════════════════════════════════
# Events
# ═══════════════════════════════════════════════════════════════

@router.get("/api/v2/agent-runs/{run_id}/events")
async def agent_run_events_v2(
    run_id: str,
    after_seq: int = Query(0),
    limit: int = Query(200),
):
    """Get event log for v2 run."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    evt = get_event_log()
    events = evt.get_events(run_id, after_seq=after_seq, limit=limit)
    hb = evt.get_heartbeat(run_id)
    max_seq = evt.get_max_seq(run_id)

    return {
        "run_id": run_id,
        "events": events,
        "count": len(events),
        "max_seq": max_seq,
        "heartbeat": hb,
        "stale": evt.is_stale(run_id),
    }


# ═══════════════════════════════════════════════════════════════
# Exceptions
# ═══════════════════════════════════════════════════════════════

@router.get("/api/v2/agent-runs/{run_id}/exceptions")
async def agent_run_exceptions_v2(run_id: str):
    """Get exceptions for v2 run."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    from lib.exceptions import ExceptionManager
    exc_mgr = ExceptionManager()
    exceptions = exc_mgr.load(run_id)
    return {
        "run_id": run_id,
        "total": len(exceptions),
        "open": sum(1 for e in exceptions if e.status == "open"),
        "exceptions": [e.to_dict() for e in exceptions],
    }


@router.post("/api/v2/agent-runs/{run_id}/exceptions/{exception_id}/resolve")
async def agent_run_resolve_exception_v2(
    run_id: str, exception_id: str,
    resolution: str = Form(""),
    decision: str = Form("accept"),
):
    """Resolve an exception in v2 run."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    from lib.exceptions import ExceptionManager
    exc_mgr = ExceptionManager()
    resolved = exc_mgr.resolve(run_id, exception_id, resolution, "resolved")
    if resolved is None:
        raise ApiError("RUN_NOT_FOUND", f"Exception not found: {exception_id}")

    if decision == "accept":
        orch = get_orchestrator_v2()
        try:
            orch.resume(run_id)
        except Exception:
            pass

    return {"run_id": run_id, "exception_id": exception_id, "status": "resolved"}


# ═══════════════════════════════════════════════════════════════
# Data access endpoints
# ═══════════════════════════════════════════════════════════════

def _read_artifact(run_id: str, filename: str) -> dict:
    path = Path("runs") / run_id / filename
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


@router.get("/api/v2/agent-runs/{run_id}/candidates")
async def get_candidates_v2(run_id: str):
    """Get candidate pool from Step 1."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    data = _read_artifact(run_id, "01_competitor_candidates.json")
    return {"run_id": run_id, **data}


@router.get("/api/v2/agent-runs/{run_id}/base-data")
async def get_base_data_v2(run_id: str):
    """Get base data from Step 2."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    data = _read_artifact(run_id, "02_competitor_base_data.json")
    return {"run_id": run_id, **data}


@router.get("/api/v2/agent-runs/{run_id}/classifications")
async def get_classifications_v2(run_id: str):
    """Get classification results from Step 4."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)
    data = _read_artifact(run_id, "04_product_classifications.json")
    return {"run_id": run_id, **data}


@router.get("/api/v2/agent-runs/{run_id}/core-selection")
async def get_core_selection_v2(run_id: str):
    """Get core selection Step 5 data (prep, qimai, selections)."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    prep = _read_artifact(run_id, "05_core_selection_prep.json")
    qimai = _read_artifact(run_id, "05_manual_qimai_data.json")
    sel = _read_artifact(run_id, "05_selected_core_competitors.json")

    return {
        "run_id": run_id,
        "products_for_selection": prep.get("products_for_selection", []),
        "qimai_data": qimai.get("entries", {}),
        "global_observed_at": qimai.get("global_observed_at", ""),
        "selections": sel.get("selections", []),
        "is_selected": len(sel.get("selections", [])) >= 3,
    }


# ═══════════════════════════════════════════════════════════════
# Step 5: Qimai Data & Core Selection
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v2/agent-runs/{run_id}/qimai-data")
async def save_qimai_data_v2(run_id: str, entries: str = Form("[]"),
                              global_observed_at: str = Form("")):
    """Save manual Qimai data entries. JSON string of [{app_id, estimated_weekly_downloads, note}]."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    try:
        entry_list = json.loads(entries)
    except json.JSONDecodeError:
        raise ApiError("INVALID_REQUEST", "entries must be valid JSON array")

    orch = get_orchestrator_v2()
    result = orch.save_qimai_data(run_id, entry_list, global_observed_at)

    evt = get_event_log()
    evt.append(run_id, "qimai_data_saved_v2", f"{len(entry_list)} entries saved")

    return {"run_id": run_id, "saved_count": len(entry_list), "entries": result.get("entries", {})}


@router.post("/api/v2/agent-runs/{run_id}/qimai-upload")
async def upload_qimai_file_v2(
    run_id: str,
    file: UploadFile = File(..., description="CSV或XLSX文件"),
):
    """Upload Qimai CSV/XLSX for batch matching."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    from api.services.upload_service import validate_filename, validate_extension, validate_file_size

    fname = validate_filename(file.filename)
    validate_extension(fname, {".csv", ".xlsx", ".xlsm"})
    content = await file.read()
    validate_file_size(len(content))

    # Save temp file
    orch = get_orchestrator_v2()
    tmp_path = orch.base_dir / run_id / f"qimai_upload_{datetime.now().strftime('%Y%m%d%H%M%S')}_{fname}"
    tmp_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path.write_bytes(content)

    result = orch.upload_qimai_file(run_id, str(tmp_path))

    evt = get_event_log()
    evt.append(run_id, "qimai_upload_v2",
               f"Matched {result['matched']}/{result['total_rows']} rows")

    return {"run_id": run_id, **result}


@router.post("/api/v2/agent-runs/{run_id}/select-core")
async def select_core_competitors_v2(
    run_id: str,
    selected_ids: str = Form(..., description="JSON array of at least 3 app_ids"),
    selection_reasons: str = Form("{}", description="JSON object: {app_id: reason}"),
    selected_by: str = Form("web_ui"),
    global_observed_at: str = Form("", description="Global observation date for all products"),
):
    """Save core competitor selection (at least 3)."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    try:
        ids = json.loads(selected_ids)
        reasons = json.loads(selection_reasons)
    except json.JSONDecodeError:
        raise ApiError("INVALID_REQUEST", "Invalid JSON format")

    if len(ids) < 3:
        raise ApiError(
            "INVALID_REQUEST",
            f"At least 3 core competitors required, got {len(ids)}",
            details={"required": 3, "got": len(ids), "ids": ids},
        )

    orch = get_orchestrator_v2()
    try:
        result = orch.select_core_competitors(run_id, ids, reasons, selected_by, global_observed_at)
    except ValueError as e:
        raise ApiError("INVALID_REQUEST", str(e))

    evt = get_event_log()
    evt.append(run_id, "core_selected_v2", f"{len(ids)} core competitors selected by {selected_by}")

    return {"run_id": run_id, **result}


@router.post("/api/v2/agent-runs/{run_id}/confirm-core")
async def confirm_core_and_start_analysis_v2(run_id: str):
    """Confirm the core competitors and trigger Step 6 deep analysis."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    orch = get_orchestrator_v2()
    state = orch.status(run_id)

    if not orch._core_selection_ready(run_id):
        raise ApiError(
            "INVALID_REQUEST",
            "Core selection not complete. Select at least 3 core competitors first."
        )

    def _bg_resume():
        try:
            orch.resume(run_id)
        except Exception as e:
            evt = get_event_log()
            evt.append(run_id, "confirm_core_failed_v2", str(e))

    t = threading.Thread(target=_bg_resume, daemon=True)
    t.start()

    evt = get_event_log()
    evt.append(run_id, "core_confirmed_v2", "Starting Step 6 deep analysis")
    evt.heartbeat(run_id, stage=6, step="deep_analyzing",
                  message="Step 6/7: Deep Analysis", processed=5, total=7)

    return {
        "run_id": run_id,
        "status": "confirmed",
        "message": "Core selection confirmed. Step 6 deep analysis starting.",
    }


# ═══════════════════════════════════════════════════════════════
# Retry Step
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v2/agent-runs/{run_id}/retry-step")
async def retry_step_v2(
    run_id: str,
    step: int = Form(..., description="Step number to retry (1-7)"),
):
    """Retry a specific step."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    if step < 1 or step > 7:
        raise ApiError("INVALID_REQUEST", f"Step must be 1-7, got {step}")

    orch = get_orchestrator_v2()
    state = orch.retry_step(run_id, step)

    evt = get_event_log()
    evt.append(run_id, "step_retry_v2", f"Retrying step {step}/7")

    return {
        "run_id": run_id,
        "step": step,
        "status": state.workflow_status,
        "message": f"Step {step} retry triggered.",
    }


# ═══════════════════════════════════════════════════════════════
# Artifact Download
# ═══════════════════════════════════════════════════════════════

from fastapi.responses import FileResponse

_MEDIA_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".json": "application/json",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".pdf": "application/pdf",
}


@router.get("/api/v2/agent-runs/{run_id}/artifacts/{filename:path}")
async def download_artifact_v2(run_id: str, filename: str):
    """Download a generated artifact file from a run.

    Only allows files directly inside runs/{run_id}/ — no subdirectory traversal.
    Returns 404 if the file does not exist.
    """
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    # Prevent path traversal: normalize and check
    safe_name = Path(filename).name
    if safe_name != filename or ".." in filename or "/" in filename or "\\" in filename:
        raise ApiError(
            "INVALID_REQUEST",
            f"Invalid filename: path traversal not allowed",
        )

    runs_dir = get_orchestrator_v2().base_dir
    file_path = (runs_dir / run_id / safe_name).resolve()

    # Ensure the resolved path is still under runs/{run_id}/
    expected_dir = (runs_dir / run_id).resolve()
    if file_path.parent != expected_dir:
        raise ApiError(
            "INVALID_REQUEST",
            f"Invalid filename: path traversal detected",
        )

    if not file_path.exists() or not file_path.is_file():
        raise ApiError(
            "ARTIFACT_NOT_FOUND",
            f"Artifact not found: {safe_name}",
            run_id=run_id,
        )

    suffix = file_path.suffix.lower()
    media_type = _MEDIA_TYPES.get(suffix, "application/octet-stream")

    return FileResponse(
        path=str(file_path),
        media_type=media_type,
        filename=safe_name,
    )


# ═══════════════════════════════════════════════════════════════
# Artifacts
# ═══════════════════════════════════════════════════════════════

@router.get("/api/v2/agent-runs/{run_id}/artifacts")
async def agent_run_artifacts_v2(run_id: str):
    """List download artifacts for v2 run."""
    if not check_run_exists_v2(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    run_dir = get_orchestrator_v2().base_dir / run_id
    artifacts = []
    v2_files = [
        ("01_competitor_candidates.json", "candidates_json", 1),
        ("02_competitor_base_data.json", "base_data_json", 2),
        ("03_basic_analysis.json", "analysis_json", 3),
        ("03_shortlisted_products.json", "shortlist_json", 3),
        ("04_product_classifications.json", "classifications_json", 4),
        ("05_manual_qimai_data.json", "qimai_json", 5),
        ("05_selected_core_competitors.json", "selection_json", 5),
        ("06_core_competitor_analysis.json", "deep_analysis_json", 6),
        ("06_cross_comparison.json", "cross_compare_json", 6),
        ("06_sources.json", "sources_json", 6),
        ("competitor_research.xlsx", "excel", 7),
        ("07_core_competitor_analysis.docx", "word", 7),
    ]

    for fname, atype, stage in v2_files:
        fp = run_dir / fname
        if fp.exists():
            artifacts.append({
                "filename": fname,
                "artifact_type": atype,
                "stage": stage,
                "size": fp.stat().st_size,
                "downloadable": True,
            })

    return {"run_id": run_id, "artifacts": artifacts, "total": len(artifacts)}
