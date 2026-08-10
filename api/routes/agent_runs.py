"""
Agent-run API endpoints for the Web Agent MVP.

POST   /api/v1/agent-runs/prepare
POST   /api/v1/agent-runs/{run_id}/inputs/qimai          — multi-file Qimai
POST   /api/v1/agent-runs/{run_id}/inputs/market-reports
POST   /api/v1/agent-runs/{run_id}/start                 — uses existing run_id
GET    /api/v1/agent-runs/{run_id}                        — rich status
GET    /api/v1/agent-runs/{run_id}/events                — event log
GET    /api/v1/agent-runs/{run_id}/exceptions
POST   /api/v1/agent-runs/{run_id}/exceptions/{eid}/resolve
GET    /api/v1/agent-runs/{run_id}/artifacts
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Query

from api.dependencies import get_orchestrator, check_run_exists
from api.errors import ApiError
from api.schemas import (
    ActionResponse, WorkflowStateResponse, ArtifactListResponse, ArtifactItem,
)
from api.services.upload_service import (
    validate_filename, validate_extension, validate_file_size, save_upload,
    REVIEW_EXTENSIONS, REPORT_EXTENSIONS,
)
from api.services.job_store import JobRecord, get_job_store
from api.services.workflow_jobs import submit_workflow_start, submit_workflow_start_on_run
from api.services.run_events import get_event_log
from api.routes.workflows import _state_to_response
from lib.exceptions import ExceptionManager

router = APIRouter(tags=["agent-runs"])


# ── Helpers ──

def _fmt_seconds(sec: int) -> str:
    """Format seconds into human-readable string."""
    if sec < 60:
        return f"{sec}秒"
    elif sec < 3600:
        return f"{sec // 60}分{sec % 60}秒"
    else:
        h = sec // 3600
        m = (sec % 3600) // 60
        return f"{h}时{m}分"


def _load_optional_json(path: Path) -> dict:
    """Safely load a JSON file; return {} on any failure."""
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_claude_diagnostics(run_id: str, prov_data: dict | None = None) -> dict:
    """Load Claude CLI timeout/error diagnostics from provisional data."""
    if prov_data is None:
        prov_path = Path("runs") / run_id / "04_provisional_competitors.json"
        if prov_path.exists():
            try:
                with open(prov_path, "r", encoding="utf-8") as f:
                    prov_data = json.load(f)
            except Exception:
                prov_data = {}

    if not prov_data:
        return {"available": False, "message": "No provisional data"}

    llm_errors = prov_data.get("llm_errors", [])
    llm_stats = prov_data.get("llm_stats", {})
    fallback_used = prov_data.get("rule_fallback_applied", False) or \
        llm_stats.get("fallback_used", False) or \
        prov_data.get("fallback_used", False)
    decision_source = prov_data.get("decision_source", "")

    diag = {
        "available": True,
        "fallback_used": fallback_used,
        "decision_source": decision_source,
    }

    if llm_errors:
        err = llm_errors[0] if isinstance(llm_errors[0], dict) else {}
        # Sanitize: no tokens or auth content
        diag["provider"] = err.get("provider", "unknown")
        diag["model"] = err.get("model", "unknown")
        diag["duration_seconds"] = err.get("duration_seconds", 0)
        diag["timed_out"] = err.get("timed_out", False)
        diag["exit_code"] = err.get("exit_code", None)
        diag["stderr_summary"] = str(err.get("error_message", ""))[:200]
        diag["stdout_empty"] = not bool(err.get("stdout", ""))
        diag["possible_not_logged_in"] = _check_login_issue(str(err.get("error_message", "")))
        diag["possible_waiting_interaction"] = _check_interaction_issue(str(err.get("error_message", "")))
        diag["fallback_reason"] = prov_data.get("fallback_reason", "llm_smoke_test_timeout")

        # Capability status
        if err.get("timed_out"):
            diag["capability_status"] = "Claude CLI 超时，已使用规则降级"
        elif diag.get("possible_not_logged_in"):
            diag["capability_status"] = "Claude CLI 未登录"
        else:
            diag["capability_status"] = "Claude CLI 非交互调用失败"

    return diag


def _check_login_issue(error_msg: str) -> bool:
    """Check if error message suggests login issue."""
    indicators = ["not logged in", "authentication", "unauthorized",
                  "login", "credential", "api key", "401", "403"]
    return any(ind in error_msg.lower() for ind in indicators)


def _check_interaction_issue(error_msg: str) -> bool:
    """Check if error message suggests the CLI is waiting for interactive input."""
    indicators = ["interactive", "tty", "stdin", "prompt", "select",
                  "choose", "confirm", "waiting for input"]
    return any(ind in error_msg.lower() for ind in indicators)


# ═══════════════════════════════════════════════════════════════
# Capabilities
# ═══════════════════════════════════════════════════════════════

@router.get("/api/v1/capabilities")
async def get_capabilities():
    """Preflight check: detect all available capabilities."""
    from lib.llm_detector import detect_all_capabilities, clear_detection_cache
    clear_detection_cache()
    return detect_all_capabilities()


# ── Stage names ──
STAGE_NAMES = {
    0: "准备中", 1: "概念解析", 2: "关键词生成", 3: "竞品发现",
    4: "去重筛选", 5: "数据采集", 6: "动态分类", 7: "核心竞品",
    8: "市场分析", 9: "深度分析", 10: "报告生成",
}


# ═══════════════════════════════════════════════════════════════
# Prepare
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v1/agent-runs/prepare")
async def agent_run_prepare(
    description: str = Form(..., description="产品/竞品比较描述"),
    review_mode: str = Form("exception_only", description="human | exception_only | autonomous"),
    is_test_run: bool = Form(False),
):
    """Create a new agent run. Returns run_id immediately."""
    if not description or not description.strip():
        raise ApiError("INVALID_REQUEST", "description must not be empty")

    if review_mode not in ("human", "exception_only", "autonomous"):
        raise ApiError("INVALID_REQUEST",
                       f"Invalid review_mode: {review_mode}")

    orch = get_orchestrator()
    run_id, state = orch.prepare(description.strip(), is_test_run)

    # Persist agent metadata
    meta_path = Path("runs") / run_id / "agent_meta.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump({
            "run_id": run_id,
            "review_mode": review_mode,
            "created_at": datetime.now().isoformat(),
            "description": description.strip()[:500],
            "is_test_run": is_test_run,
        }, f, ensure_ascii=False, indent=2)

    # Event log
    evt = get_event_log()
    evt.append(run_id, "run_prepared", f"Task created. Mode: {review_mode}")
    evt.heartbeat(run_id, stage=0, step="prepared", message="Ready for uploads")

    return {
        "run_id": run_id,
        "review_mode": review_mode,
        "message": "Run prepared. Upload inputs, then POST /start.",
        "next_steps": [
            f"POST /api/v1/agent-runs/{run_id}/inputs/qimai",
            f"POST /api/v1/agent-runs/{run_id}/inputs/market-reports",
            f"POST /api/v1/agent-runs/{run_id}/start",
        ],
    }


# ═══════════════════════════════════════════════════════════════
# Upload Qimai — multi-file with content inspection
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v1/agent-runs/{run_id}/inputs/qimai")
async def agent_run_upload_qimai(
    run_id: str,
    files: list[UploadFile] = File(..., description="Qimai CSV/XLSX files"),
):
    """Upload one or more Qimai files. Inspects content, not filenames."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    if not files:
        raise ApiError("INVALID_REQUEST", "At least one file required")

    evt = get_event_log()
    evt.append(run_id, "qimai_upload_start", f"Receiving {len(files)} file(s)")

    results = []
    success_count = 0
    failed_count = 0

    for f in files:
        fname = validate_filename(f.filename)
        try:
            validate_extension(fname, {".csv", ".xlsx", ".xlsm"})
        except ApiError as e:
            results.append({
                "filename": fname, "status": "failed",
                "error": f"Unsupported format: {Path(fname).suffix}",
            })
            failed_count += 1
            continue

        content = await f.read()
        try:
            validate_file_size(len(content))
        except ApiError as e:
            results.append({
                "filename": fname, "status": "failed",
                "error": str(e.message),
            })
            failed_count += 1
            continue

        # Save to disk
        meta = save_upload(run_id, fname, content, "qimai")
        qimai_dir = Path("runs") / run_id / "05_qimai_input"
        qimai_dir.mkdir(parents=True, exist_ok=True)
        file_path = qimai_dir / fname
        file_path.write_bytes(content)

        # Also save for discovery
        discovery_dir = Path("runs") / run_id / "uploads"
        discovery_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        upload_subdir = discovery_dir / f"{ts}-{meta['sha256'][:12]}"
        upload_subdir.mkdir(parents=True, exist_ok=True)
        (upload_subdir / fname).write_bytes(content)

        # Content inspection
        try:
            from lib.qimai_inspector import QimaiFileInspector
            inspector = QimaiFileInspector()
            insp = inspector.inspect_file(str(file_path), fname)
            insp["sha256"] = meta["sha256"][:16]
            insp["size"] = len(content)
            results.append(insp)
            if insp["status"] == "parsed":
                success_count += 1
                evt.append(run_id, "qimai_parsed",
                           f"{fname}: {len(insp.get('detected_apps',[]))} app(s) — "
                           f"{', '.join(insp.get('detected_apps',[]))}",
                           {"filename": fname, "apps": insp.get("detected_apps", [])})
            else:
                failed_count += 1
                evt.append(run_id, "qimai_failed",
                           f"{fname}: {insp.get('error', insp.get('status'))}")
        except Exception as e:
            results.append({
                "filename": fname, "status": "failed",
                "sha256": meta["sha256"][:16],
                "error": f"Inspection error: {e}",
            })
            failed_count += 1

    # Build manifest
    from lib.qimai_inspector import build_qimai_manifest
    manifest = build_qimai_manifest(run_id, results)

    evt.append(run_id, "qimai_upload_done",
               f"{success_count} OK, {failed_count} failed, "
               f"{manifest['total_apps']} app(s) identified")
    evt.heartbeat(run_id, stage=0, step="qimai_uploaded",
                  message=f"{success_count}/{len(files)} parsed",
                  processed=success_count, total=len(files))

    return {
        "run_id": run_id,
        "total": len(files),
        "success": success_count,
        "failed": failed_count,
        "files": results,
        "manifest": {
            "total_apps": manifest["total_apps"],
            "apps": list(manifest.get("apps", {}).keys()),
        },
    }


# ═══════════════════════════════════════════════════════════════
# Upload Market Reports
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v1/agent-runs/{run_id}/inputs/market-reports")
async def agent_run_upload_reports(
    run_id: str,
    files: list[UploadFile] = File(...),
    auto_import: bool = Form(True, description="Auto-trigger import after upload if run is at gate"),
):
    """Upload market report files (PDF/XLSX/CSV/MD/TXT).

    Tracks per-file upload state. If the run is stuck at market_source_upload gate,
    automatically triggers async import + gate recovery after upload completes.
    """
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    if not files:
        raise ApiError("INVALID_REQUEST", "At least one file required")

    from lib.market_upload_tracker import get_upload_tracker

    evt = get_event_log()
    tracker = get_upload_tracker()

    # Register files as 'selected' first
    filenames = [validate_filename(f.filename) for f in files]
    tracker.register_files(run_id, filenames)

    evt.append(run_id, "reports_upload_start", f"Receiving {len(files)} report(s)")

    uploaded = []
    failed_uploads = []
    for f in files:
        fname = validate_filename(f.filename)
        try:
            validate_extension(fname, REPORT_EXTENSIONS)
        except ApiError as e:
            tracker.mark_failed(run_id, fname, str(e.message), stage="upload")
            failed_uploads.append({"filename": fname, "error": str(e.message)})
            continue

        tracker.mark_uploading(run_id, fname)
        try:
            content = await f.read()
            validate_file_size(len(content))
        except ApiError as e:
            tracker.mark_failed(run_id, fname, str(e.message), stage="upload")
            failed_uploads.append({"filename": fname, "error": str(e.message)})
            continue

        meta = save_upload(run_id, fname, content, "market_report")
        reports_dir = Path("runs") / run_id / "08_reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        (reports_dir / fname).write_bytes(content)

        tracker.mark_uploaded(run_id, fname,
                             size=len(content), sha256=meta["sha256"])
        uploaded.append({
            "filename": fname,
            "sha256": meta["sha256"][:16],
            "size": len(content),
        })

    evt.append(run_id, "reports_upload_done",
               f"{len(uploaded)} uploaded, {len(failed_uploads)} failed")

    # ── Auto-import trigger ──
    # Check if the run is stuck at market_source_upload gate
    import_triggered = False
    if auto_import and uploaded:
        ws_path = Path("runs") / run_id / "workflow_state.json"
        at_gate = False
        if ws_path.exists():
            try:
                import json as _json
                with open(ws_path, "r", encoding="utf-8") as f:
                    ws = _json.load(f)
                at_gate = (ws.get("current_gate") == "market_source_upload")
            except Exception:
                pass

        if at_gate:
            # Submit async background import + recovery
            import_triggered = True
            _submit_async_market_import(run_id)

    upload_summary = tracker.get_summary(run_id)
    status_display = tracker.get_status_display(run_id)

    return {
        "run_id": run_id,
        "uploaded": uploaded,
        "failed_uploads": failed_uploads,
        "count": len(uploaded),
        "failed_count": len(failed_uploads),
        "message": f"{len(uploaded)} report(s) uploaded",
        "import_triggered": import_triggered,
        "upload_status": {
            "display": status_display,
            "summary": upload_summary,
        },
    }


def _submit_async_market_import(run_id: str) -> None:
    """Submit an async background job to import market sources and recover gate."""
    import threading

    def _do_import():
        try:
            from services.market_source_service import get_market_source_service
            svc = get_market_source_service()
            svc.import_and_recover(run_id)
        except Exception:
            pass  # Errors logged via events; don't crash the thread

    t = threading.Thread(target=_do_import, daemon=True)
    t.start()


@router.get("/api/v1/agent-runs/{run_id}/market-upload-status")
async def agent_run_market_upload_status(run_id: str):
    """Get detailed market source upload/import status for a run."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    from lib.market_upload_tracker import get_upload_tracker
    tracker = get_upload_tracker()
    state = tracker.load(run_id)

    # Also check files on disk
    reports_dir = Path("runs") / run_id / "08_reports"
    disk_files = []
    if reports_dir.exists():
        for f in sorted(reports_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in REPORT_EXTENSIONS:
                disk_files.append({
                    "filename": f.name,
                    "size": f.stat().st_size,
                })

    # Check manifest
    manifest_path = Path("runs") / run_id / "08_source_manifest.json"
    manifest_sources = 0
    if manifest_path.exists():
        try:
            import json as _json
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = _json.load(f)
            manifest_sources = len(manifest.get("sources", []))
        except Exception:
            pass

    return {
        "run_id": run_id,
        "status_display": tracker.get_status_display(run_id),
        "summary": state.get("summary", {}),
        "files": state.get("files", {}),
        "disk_files": disk_files,
        "manifest_sources": manifest_sources,
        "manifest_exists": manifest_path.exists(),
    }


# ═══════════════════════════════════════════════════════════════
# Start — CRITICAL: uses existing run_id, does NOT create new one
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v1/agent-runs/{run_id}/start")
async def agent_run_start(run_id: str):
    """Start execution on the EXACT run_id from the URL.

    Does NOT call orch.prepare(). Uses submit_workflow_start_on_run().
    """
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    meta_path = Path("runs") / run_id / "agent_meta.json"
    review_mode = "exception_only"
    description = ""
    if meta_path.exists():
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
            review_mode = meta.get("review_mode", "exception_only")
            description = meta.get("description", "")

    if not description:
        from lib.session import SessionManager
        mgr = SessionManager()
        meta_obj = mgr._read_metadata(run_id)
        if meta_obj:
            description = meta_obj.user_input or ""

    if not description:
        raise ApiError("INVALID_REQUEST", "No description found in run metadata")

    orch = get_orchestrator()
    job = submit_workflow_start_on_run(orch, run_id, description, review_mode)

    # Sanity check
    assert job.run_id == run_id, \
        f"BUG: job.run_id={job.run_id} != url run_id={run_id}"

    evt = get_event_log()
    evt.append(run_id, "run_started",
               f"Execution started: job={job.job_id}, mode={review_mode}")
    evt.heartbeat(run_id, stage=0, step="running",
                  message="Workflow started", processed=0, total=10)

    return {
        "run_id": run_id,
        "job_id": job.job_id,
        "status": "started",
        "review_mode": review_mode,
        "message": f"Workflow started in {review_mode} mode on run {run_id}.",
        "status_url": f"/api/v1/agent-runs/{run_id}",
    }


# ═══════════════════════════════════════════════════════════════
# Retry Stage
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v1/agent-runs/{run_id}/retry-stage")
async def agent_run_retry_stage(
    run_id: str,
    stage: int = Form(4, description="Stage number to retry"),
    use_fallback: bool = Form(False, description="Use rule-based fallback instead of LLM"),
):
    """Retry a failed stage without re-running earlier stages.

    For stage 4: clears error state, re-executes stage 4 (optionally with rule fallback),
    then re-evaluates the gate with AutoReviewer.

    For stage 8: clears Stage 8+ error/completion state, preserves Stage 1-7 artifacts,
    uploads, extracted evidence, verification results, and RAG index. If auto-verification
    is already complete, goes directly to analyze_market without re-extracting or re-verifying.
    """
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    orch = get_orchestrator()
    evt = get_event_log()

    if stage == 8:
        # ── Stage 8 retry: clear Stage 8+ state, preserve everything else ──
        state = orch._load_state(run_id)
        if state is None:
            raise ApiError("RUN_NOT_FOUND", f"No state for run: {run_id}")

        # Remove Stage 8, 9, 10 from completed
        for s in (8, 9, 10):
            if s in state.completed_stages:
                state.completed_stages.remove(s)
        for key in ("8", "9", "10"):
            state.stage_statuses.pop(key, None)
        state.workflow_status = "running"
        state.current_gate = None
        state.current_stage = 8
        state.last_error = None
        state.failed_stage = None
        state.failed_step = None
        state.error_type = None
        state.error_traceback = None
        state.retryable = False
        orch._save_state(state)

        # Remove analysis artifacts (but NOT evidence, verification, or RAG)
        run_dir = Path("runs") / run_id
        analysis_files = [
            "08_market_analysis.json", "08_pest_analysis.json",
            "08_competitive_landscape.json", "08_market_analysis.md",
            "08_data_gap_report.json", "08_data_gap_report.md",
            "08_market_data_table.xlsx",
        ]
        for fname in analysis_files:
            fp = run_dir / fname
            if fp.exists():
                try:
                    fp.unlink()
                except OSError:
                    pass

        # Check if auto-verification is already done
        status_path = run_dir / "08_stage_status.json"
        auto_verify_done = False
        if status_path.exists():
            try:
                import json as _json
                with open(status_path, "r", encoding="utf-8") as f:
                    s8s = _json.load(f)
                auto_verify_done = s8s.get("auto_verification_completed", False)
                # Reset status to ready_for_analysis so analyze_market will run
                if auto_verify_done:
                    s8s["stage8_status"] = "ready_for_analysis"
                    s8s["stage8_complete"] = False
                    s8s["formal_complete"] = False
                    s8s["technical_complete"] = False
                    with open(status_path, "w", encoding="utf-8") as f:
                        _json.dump(s8s, f, ensure_ascii=False, indent=2)
            except Exception:
                pass

        evt.append(run_id, "stage_retry",
                   f"Stage 8 retry triggered (auto_verify_done={auto_verify_done})")

        # Resume workflow — will pick up from Stage 8 with verification already done
        orch.resume(run_id)

        state2 = orch._load_state(run_id) or state
        return {
            "run_id": run_id,
            "stage": stage,
            "use_fallback": False,
            "status": state2.workflow_status,
            "current_gate": state2.current_gate,
            "message": (f"Stage 8 retried. Auto-verification was {'already done' if auto_verify_done else 'pending'}. "
                       f"Status: {state2.workflow_status}."),
        }

    if stage == 4:
        # Clear stage 4 completion and error state
        state = orch._load_state(run_id)
        if state is None:
            raise ApiError("RUN_NOT_FOUND", f"No state for run: {run_id}")

        # Remove stage 4 from completed
        if 4 in state.completed_stages:
            state.completed_stages.remove(4)
        state.stage_statuses.pop("4", None)
        state.workflow_status = "running"
        state.current_gate = None
        state.last_error = None

        # Remove old filtered JSON to force re-generation
        filtered_path = Path("runs") / run_id / "04_filtered_competitors.json"
        if filtered_path.exists():
            filtered_path.unlink()

        orch._save_state(state)

        if use_fallback:
            # Rule-based fallback — classify all candidates using rule engine directly
            prov_path = Path("runs") / run_id / "04_provisional_competitors.json"
            disc_path = Path("runs") / run_id / "03_discoveries.json"
            brief_path = Path("runs") / run_id / "01_product_brief.json"

            candidates = []
            if disc_path.exists():
                import json as _json
                with open(disc_path, "r", encoding="utf-8") as f:
                    discoveries = _json.load(f)
                for d in discoveries:
                    candidates.append({
                        "app_name": d.get("app_name", ""),
                        "app_id": d.get("app_id", ""),
                        "platform": d.get("platform", ""),
                        "developer": d.get("developer", ""),
                        "category": d.get("category", ""),
                        "snippet": d.get("snippet", ""),
                    })

            concept_category = ""
            concept_features = []
            reference_products = []
            if brief_path.exists():
                import json as _json
                with open(brief_path, "r", encoding="utf-8") as f:
                    brief = _json.load(f)
                cat = brief.get("category", {})
                concept_category = str(cat.get("value", "")) if isinstance(cat, dict) else str(cat)
                feats = brief.get("core_features", {})
                concept_features = feats.get("value", []) if isinstance(feats, dict) else (feats if isinstance(feats, list) else [])
                refs = brief.get("reference_products", [])
                reference_products = refs.get("value", []) if isinstance(refs, dict) else (refs if isinstance(refs, list) else [])

            from lib.rule_classifier import classify_competitors_rule_based
            rule_results = classify_competitors_rule_based(
                candidates=candidates,
                concept_category=concept_category,
                concept_features=concept_features,
                reference_products=reference_products,
            )

            # Save results into provisional JSON
            if prov_path.exists():
                import json as _json
                with open(prov_path, "r", encoding="utf-8") as f:
                    prov = _json.load(f)
            else:
                prov = {}

            prov["llm_direct_candidates"] = rule_results["direct"]
            prov["llm_indirect_candidates"] = rule_results["indirect"]
            prov["llm_complementary_candidates"] = rule_results["complementary"]
            prov["llm_unrelated_candidates"] = rule_results["unrelated"]
            prov["unverified_pending"] = rule_results["unverified"]
            prov["rule_fallback_applied"] = True
            prov["fallback_stats"] = rule_results["stats"]
            prov["decision_source"] = "rule_fallback"
            prov["semantic_mode"] = "rule_fallback"
            with open(prov_path, "w", encoding="utf-8") as f:
                _json.dump(prov, f, ensure_ascii=False, indent=2)

            # Also update relation_counts and data_integrity for completeness
            prov["relation_counts"] = {
                "direct": len(rule_results["direct"]),
                "indirect": len(rule_results["indirect"]),
                "complementary": len(rule_results["complementary"]),
                "unrelated": len(rule_results["unrelated"]),
                "unverified": len(rule_results["unverified"]),
            }
            prov["data_integrity"] = rule_results.get("data_integrity", {})
            prov["llm_stats"] = {"successful_calls": 0, "failed_calls": 0,
                                "llm_coverage": 0.0, "fallback_used": True}
            with open(prov_path, "w", encoding="utf-8") as f:
                _json.dump(prov, f, ensure_ascii=False, indent=2)

            # Build filtered JSON from rule results and mark stage 4 complete
            orch2 = get_orchestrator()
            filtered = orch2._build_filtered_from_provisional(run_id, prov)
            if filtered:
                filtered["quality_warning"] = (
                    "本阶段因LLM不可用采用规则分类，结论置信度低于LLM语义分类。")
                filtered["fallback_used"] = True
                filtered["data_limitations"] = [
                    "规则分类精度低于语义分类", "未使用LLM进行关系推断"]
                with open(filtered_path, "w", encoding="utf-8") as f:
                    _json.dump(filtered, f, ensure_ascii=False, indent=2)

            # Mark stage 4 complete so resume skips it
            if 4 not in state.completed_stages:
                state.completed_stages.append(4)
            state.stage_statuses["4"] = "completed"
            state.progress_percent = 40
            orch2._save_state(state)

            # Generate review Excel from rule results
            review_rows = []
            for relation_type in ["direct", "indirect", "complementary", "unrelated", "unverified"]:
                for entry in rule_results.get(relation_type, []):
                    if isinstance(entry, dict):
                        review_rows.append({
                            "app_name": entry.get("app_name", ""),
                            "app_id": entry.get("app_id", ""),
                            "platform": entry.get("platform", "unknown"),
                            "developer": entry.get("developer", ""),
                            "competitor_relation": entry.get("competitor_relation", relation_type),
                            "product_type": entry.get("product_type", "other"),
                            "relevance_score": entry.get("relevance_score", 0.0),
                            "confidence": entry.get("confidence", 0.3),
                            "decision_source": "rule_fallback",
                            "evidence": entry.get("evidence", ""),
                            "needs_human_review": entry.get("needs_human_review", False),
                            "human_include": "", "human_relation": "",
                            "human_product_type": "",
                            "review_status": "rule_fallback",
                            "llm_called": False, "llm_status": "not_called",
                        })
            if review_rows:
                try:
                    from lib.review_workbook import generate_review_workbook
                    wb = generate_review_workbook(review_rows, run_id=run_id)
                    xlsx_path = Path("runs") / run_id / "04_competitor_review.xlsx"
                    wb.save(str(xlsx_path))
                except ImportError:
                    pass

            evt.append(run_id, "rule_fallback",
                       f"Rule fallback: direct={len(rule_results['direct'])}, "
                       f"indirect={len(rule_results['indirect'])}, "
                       f"raw_total={rule_results['stats']['total_raw']}, "
                       f"unique={rule_results['stats']['total_deduped']}")
        else:
            # Re-run stage 4
            from lib.session import SessionManager
            manager = SessionManager()
            ctx = type('ctx', (), {'log': lambda m: orch._emit(f"  {m}"),
                                    'error': lambda m: orch._emit(f"  ! {m}"),
                                    'rid': run_id, 'run_id': run_id})()

            try:
                orch._execute_stage4(ctx, run_id, manager)
                evt.append(run_id, "stage_retry", f"Stage 4 re-executed")
            except Exception as e:
                evt.append(run_id, "stage_retry_failed", f"Stage 4 retry failed: {e}")
                raise ApiError("WORKFLOW_FAILED", f"Stage 4 retry failed: {e}", run_id=run_id)

        # Re-evaluate gate with AutoReviewer
        state = orch._load_state(run_id)
        if state:
            state.workflow_status = "running"
            state.current_gate = None
            orch._save_state(state)

        # Resume to trigger auto-review
        state = orch.resume(run_id)

        evt.append(run_id, "retry_complete",
                   f"Stage {stage} retry complete. Status: {state.workflow_status}")

        return {
            "run_id": run_id,
            "stage": stage,
            "use_fallback": use_fallback,
            "status": state.workflow_status,
            "current_gate": state.current_gate,
            "message": (f"Stage {stage} retried. "
                       f"Status: {state.workflow_status}."),
        }

    raise ApiError("INVALID_REQUEST", f"Retry not supported for stage {stage}. Supported: 4, 8.")


# ═══════════════════════════════════════════════════════════════
# Rich Status
# ═══════════════════════════════════════════════════════════════

@router.get("/api/v1/agent-runs/{run_id}")
async def agent_run_status(run_id: str):
    """Get full agent run status with heartbeat and event info.

    Fault-isolated: every diagnostic module is independently wrapped.
    Core status fields (run_id, workflow_status, current_stage, completed_stages,
    stage_statuses, progress_percent, stage_names) are ALWAYS present.
    Diagnostic failures add entries to diagnostic_warnings and never cause 500.
    """
    # ── Core: validate run exists ──
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    orch = get_orchestrator()
    state = orch.status(run_id)
    if state is None:
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    state_resp = _state_to_response(state)
    diagnostic_warnings: list[str] = []

    # ── Build core response fields (derived from state, always available) ──
    wf_status = state.workflow_status if state else "unknown"
    current_stage = state.current_stage if state else 0
    core_response = {
        "run_id": run_id,
        "workflow_status": wf_status,
        "current_stage": current_stage,
        "completed_stages": state.completed_stages if state else [],
        "stage_statuses": state.stage_statuses if state else {},
        "progress_percent": state.progress_percent if state else 0,
        "last_error": state.last_error if state and state.last_error else "",
        "failed_stage": state.failed_stage if state else None,
        "failed_step": state.failed_step if state else None,
        "error_type": state.error_type if state else None,
        "stage_names": STAGE_NAMES,
        "diagnostic_warnings": diagnostic_warnings,
    }

    # ── Load stage 4 provisional data (safe, used by diagnostics) ──
    prov_path = Path("runs") / run_id / "04_provisional_competitors.json"
    prov_data = _load_optional_json(prov_path)

    # ═══════════════════════════════════════════════════════════════
    # Isolated diagnostic modules — each wrapped independently
    # ═══════════════════════════════════════════════════════════════

    # ── Exceptions (isolated) ──
    exceptions = []
    open_exceptions = []
    critical_open = 0
    try:
        exc_mgr = ExceptionManager()
        exceptions = exc_mgr.load(run_id)
        open_exceptions = [e.to_dict() for e in exceptions if e.status == "open"]
        critical_open = sum(1 for e in exceptions if e.status == "open" and e.severity == "critical")
        core_response["exceptions"] = {
            "total": len(exceptions),
            "open": len(open_exceptions),
            "critical_open": critical_open,
            "items": open_exceptions,
        }
    except Exception as e:
        diagnostic_warnings.append(f"exceptions_load_failed: {e}")
        core_response["exceptions"] = {"total": 0, "open": 0, "critical_open": 0, "items": []}

    # ── Heartbeat (isolated) ──
    hb = {}
    is_stale = False
    try:
        evt = get_event_log()
        hb = evt.get_heartbeat(run_id) or {}
        is_stale = evt.is_stale(run_id)
    except Exception as e:
        diagnostic_warnings.append(f"heartbeat_load_failed: {e}")

    # Only override last_error from heartbeat if it has a real value
    hb_last_error = hb.get("last_error", "") if hb else ""
    if hb_last_error:
        core_response["last_error"] = hb_last_error
    core_response["latest_message"] = hb.get("latest_message", "") if hb else ""
    core_response["last_heartbeat_at"] = hb.get("timestamp", "") if hb else ""
    core_response["heartbeat_stale"] = is_stale
    core_response["current_step"] = hb.get("current_step", "") if hb else ""

    # ── RAG stats (isolated) ──
    # ★ Per-run stats: read from 08_stage_status.json for the CURRENT run.
    # Fall back to global RAG stats only if per-run data is unavailable.
    try:
        status_path = Path("runs") / run_id / "08_stage_status.json"
        per_run_rag = {}
        if status_path.exists():
            try:
                with open(status_path, "r", encoding="utf-8") as f:
                    s8s = json.load(f)
                per_run_rag = {
                    "chunk_count": s8s.get("rag_chunk_count", 0),
                    "document_count": s8s.get("rag_document_count", 0),
                    "source_coverage": s8s.get("source_coverage", 0),
                    "scope": "run",
                    "run_id": run_id,
                }
            except Exception:
                pass

        # Global stats as supplementary (under a different key)
        rag_global_stats = {}
        try:
            from rag.service import RAGService
            rag = RAGService()
            rag_global_stats = rag.get_stats()
        except Exception:
            pass

        core_response["rag_stats"] = per_run_rag if per_run_rag else rag_global_stats
        if per_run_rag and rag_global_stats:
            core_response["rag_global_stats"] = rag_global_stats
    except Exception as e:
        diagnostic_warnings.append(f"rag_stats_failed: {e}")
        core_response["rag_stats"] = {}

    # ── Qimai manifest (isolated) ──
    try:
        qimai_info = {}
        qimai_manifest_path = Path("runs") / run_id / "qimai_manifest.json"
        if qimai_manifest_path.exists():
            with open(qimai_manifest_path, "r", encoding="utf-8") as f:
                qm = json.load(f)
            qimai_info = {
                "total_files": qm.get("total_files", 0),
                "total_apps": qm.get("total_apps", 0),
                "apps": list(qm.get("apps", {}).keys()),
                "total_rows": qm.get("total_rows", 0),
            }
        core_response["qimai"] = qimai_info
    except Exception as e:
        diagnostic_warnings.append(f"qimai_manifest_failed: {e}")
        core_response["qimai"] = {}

    # ── Upload counts (isolated) ──
    try:
        uploads_dir = Path("runs") / run_id / "uploads"
        uploaded_qimai = 0
        uploaded_reports = 0
        if uploads_dir.exists():
            for d in uploads_dir.iterdir():
                if d.is_dir():
                    for f in d.iterdir():
                        if f.suffix.lower() in (".csv", ".xlsx", ".xlsm"):
                            uploaded_qimai += 1
                        elif f.suffix.lower() in (".pdf", ".md", ".txt"):
                            uploaded_reports += 1
        reports_dir = Path("runs") / run_id / "08_reports"
        uploaded_report_count = len(list(reports_dir.glob("*"))) if reports_dir.exists() else 0
        core_response["uploads"] = {
            "qimai_count": uploaded_qimai,
            "report_count": uploaded_report_count,
        }
    except Exception as e:
        diagnostic_warnings.append(f"uploads_count_failed: {e}")
        core_response["uploads"] = {"qimai_count": 0, "report_count": 0}

    # ── Job info (isolated) ──
    try:
        job_store = get_job_store()
        jobs = job_store.get_by_run(run_id)
        latest_job = jobs[0] if jobs else None
        core_response["job_id"] = latest_job.job_id if latest_job else None
        core_response["job_status"] = latest_job.status if latest_job else "unknown"
    except Exception as e:
        diagnostic_warnings.append(f"job_info_failed: {e}")
        core_response["job_id"] = None
        core_response["job_status"] = "unknown"

    # ── Review mode / metadata (isolated) ──
    review_mode = "exception_only"
    created_at = ""
    try:
        meta_path = Path("runs") / run_id / "agent_meta.json"
        if meta_path.exists():
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            review_mode = meta.get("review_mode", "exception_only")
            created_at = meta.get("created_at", "")
    except Exception as e:
        diagnostic_warnings.append(f"meta_load_failed: {e}")
    core_response["review_mode"] = review_mode

    # ── Timing (isolated) ──
    elapsed_seconds = 0
    waiting_seconds = 0
    active_seconds = 0
    elapsed_label = "—"
    execution_started_at = ""
    execution_stopped_at = ""
    waiting_started_at = ""
    try:
        ws_path = Path("runs") / run_id / "workflow_state.json"
        timing_data = {}
        if ws_path.exists():
            with open(ws_path, "r", encoding="utf-8") as f:
                ws = json.load(f)
            timing_data = ws.get("timing", {})

        execution_started_at = timing_data.get("execution_started_at", created_at)
        execution_stopped_at = timing_data.get("execution_stopped_at", "")
        waiting_started_at = timing_data.get("waiting_started_at", "")
        active_elapsed = timing_data.get("active_elapsed_seconds", 0)
        _waiting_elapsed = timing_data.get("waiting_elapsed_seconds", 0)  # reserved

        if created_at:
            created_dt = datetime.fromisoformat(created_at)
            total_elapsed = (datetime.now() - created_dt).total_seconds()
            elapsed_seconds = int(total_elapsed)

        if wf_status in ("awaiting_human", "awaiting_optional_data"):
            if waiting_started_at:
                wait_start = datetime.fromisoformat(waiting_started_at)
                waiting_seconds = int((datetime.now() - wait_start).total_seconds())
            else:
                waiting_seconds = elapsed_seconds
            active_seconds = active_elapsed
            elapsed_label = f"等待人工处理 {_fmt_seconds(waiting_seconds)}"
        elif wf_status == "completed":
            active_seconds = active_elapsed if active_elapsed else elapsed_seconds
            elapsed_label = f"总耗时 {_fmt_seconds(active_seconds)}"
        elif wf_status == "failed":
            active_seconds = active_elapsed if active_elapsed else elapsed_seconds
            elapsed_label = f"失败前运行 {_fmt_seconds(active_seconds)}"
        elif wf_status == "running":
            active_seconds = active_elapsed
            if execution_started_at:
                start_dt = datetime.fromisoformat(execution_started_at)
                active_seconds = int((datetime.now() - start_dt).total_seconds())
            else:
                active_seconds = elapsed_seconds
            elapsed_label = f"运行 {_fmt_seconds(active_seconds)}"
        else:
            elapsed_label = _fmt_seconds(elapsed_seconds)
    except Exception as e:
        diagnostic_warnings.append(f"timing_compute_failed: {e}")

    core_response["elapsed_seconds"] = int(elapsed_seconds)
    core_response["waiting_seconds"] = int(waiting_seconds)
    core_response["active_seconds"] = int(active_seconds)
    core_response["elapsed_label"] = elapsed_label
    core_response["timing"] = {
        "execution_started_at": execution_started_at,
        "execution_stopped_at": execution_stopped_at,
        "waiting_started_at": waiting_started_at,
        "active_elapsed_seconds": active_seconds,
        "waiting_elapsed_seconds": waiting_seconds,
    }

    # ── Claude CLI diagnostics (isolated) ──
    try:
        claude_diag = _load_claude_diagnostics(run_id, prov_data)
        core_response["claude_diagnostics"] = claude_diag
    except Exception as e:
        diagnostic_warnings.append(f"claude_diagnostics_failed: {e}")
        core_response["claude_diagnostics"] = {"available": False, "message": str(e)[:200]}

    # ── Current stage name (always computed from state, safe) ──
    core_response["current_stage_name"] = STAGE_NAMES.get(
        current_stage, f"阶段{current_stage}")

    # Merge state_resp fields at the end so they don't override our core fields
    extra = state_resp.model_dump()
    for k, v in extra.items():
        if k not in core_response:
            core_response[k] = v

    return core_response


# ═══════════════════════════════════════════════════════════════
# Events
# ═══════════════════════════════════════════════════════════════

@router.get("/api/v1/agent-runs/{run_id}/events")
async def agent_run_events(
    run_id: str,
    after_seq: int = Query(0, description="Sequence number — only events after this"),
    after: float = Query(0.0, description="Unix timestamp fallback filter"),
    limit: int = Query(200, description="Max events to return"),
):
    """Get event log for a run. Uses sequence-based incremental polling."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    evt = get_event_log()
    events = evt.get_events(run_id, after_seq=after_seq, after_unix=after, limit=limit)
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

@router.get("/api/v1/agent-runs/{run_id}/exceptions")
async def agent_run_exceptions(run_id: str):
    """Get all exceptions for a run."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    exc_mgr = ExceptionManager()
    exceptions = exc_mgr.load(run_id)
    return {
        "run_id": run_id,
        "total": len(exceptions),
        "open": sum(1 for e in exceptions if e.status == "open"),
        "exceptions": [e.to_dict() for e in exceptions],
    }


@router.post("/api/v1/agent-runs/{run_id}/exceptions/{exception_id}/resolve")
async def agent_run_resolve_exception(
    run_id: str, exception_id: str,
    resolution: str = Form(""),
    decision: str = Form("accept"),
):
    """Resolve an exception."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    exc_mgr = ExceptionManager()
    resolved = exc_mgr.resolve(run_id, exception_id, resolution, "resolved")
    if resolved is None:
        raise ApiError("RUN_NOT_FOUND", f"Exception not found: {exception_id}")

    if decision == "accept":
        orch = get_orchestrator()
        try:
            orch.resume(run_id)
        except Exception:
            pass

    return {
        "run_id": run_id,
        "exception_id": exception_id,
        "status": "resolved",
        "message": f"Exception {exception_id} resolved.",
    }


# ═══════════════════════════════════════════════════════════════
# Apply Review (upload review Excel)
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v1/agent-runs/{run_id}/apply-review")
async def agent_run_apply_review(
    run_id: str,
    file: UploadFile = File(..., description="审核后的 Excel 文件 (04_competitor_review.xlsx)"),
):
    """Upload a human-reviewed Excel and apply the review decisions.

    Validates human_include, human_relation, human_product_type fields.
    Refuses empty review tables.
    Requires at least 3 valid competitors.
    Resolves related exceptions and auto-resumes.
    """
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    content = await file.read()
    if len(content) < 100:
        raise ApiError("INVALID_REQUEST", "Empty or too-small review file")

    # Save review xlsx
    review_path = Path("runs") / run_id / "04_competitor_review.xlsx"
    review_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.write_bytes(content)

    # Parse and validate
    try:
        from services.competitor_review import parse_review_xlsx, apply_competitor_review
        rows = parse_review_xlsx(str(review_path))
    except ImportError as e:
        raise ApiError("DEPENDENCY_MISSING", f"Cannot parse xlsx: {e}")
    except Exception as e:
        raise ApiError("PARSE_ERROR", f"Failed to parse review xlsx: {e}")

    if not rows:
        raise ApiError("INVALID_REQUEST", "Review xlsx has no data rows")

    # Count human-filled rows
    human_filled = 0
    for row in rows:
        inc = str(row.get("human_include", "") or "").strip().lower()
        rel = str(row.get("human_relation", "") or "").strip().lower()
        if inc or rel:
            human_filled += 1

    if human_filled < 3:
        raise ApiError("INVALID_REQUEST",
                       f"Only {human_filled} rows with human review. "
                       "At least 3 valid competitors required.")

    # Apply review
    result = apply_competitor_review(rows, run_id=run_id, runs_base="runs")

    if result.get("stage4_ready_for_stage5"):
        # Resolve related exceptions
        exc_mgr = ExceptionManager()
        exceptions = exc_mgr.load(run_id)
        for e in exceptions:
            if e.status == "open" and e.stage == 4 and e.gate == "competitor_review":
                e.status = "resolved"
                e.resolution = "Human reviewed Excel applied"
                e.resolved_at = datetime.now().isoformat()
        exc_mgr.save(run_id, exceptions)

        # Resume workflow
        orch = get_orchestrator()
        orch.resume(run_id)

        return {
            "run_id": run_id,
            "status": "applied_and_resumed",
            "message": "Review applied successfully. Workflow resumed.",
            "details": {
                "total": result["total_candidates"],
                "human_reviewed": result["human_reviewed_count"],
                "auto_classified": result["llm_auto_classified_count"],
                "stage4_ready": result["stage4_ready_for_stage5"],
            },
        }

    return {
        "run_id": run_id,
        "status": "partial_review",
        "message": "Review applied but more human input needed.",
        "pending_count": result.get("pending_human_review_count", 0),
    }


# ═══════════════════════════════════════════════════════════════
# Accept Rule Results
# ═══════════════════════════════════════════════════════════════

@router.post("/api/v1/agent-runs/{run_id}/accept-rule-results")
async def agent_run_accept_rule_results(run_id: str):
    """Accept rule-based classification results and proceed to stage 5.

    Validates rule result completeness, generates formal 04_filtered_competitors.json,
    marks decision_source=human_accepted_rule_fallback, resolves exceptions, and resumes.
    """
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    prov_path = Path("runs") / run_id / "04_provisional_competitors.json"
    if not prov_path.exists():
        raise ApiError("RUN_NOT_FOUND", "No provisional competitor data found")

    with open(prov_path, "r", encoding="utf-8") as f:
        prov_data = json.load(f)

    # Validate rule result completeness
    direct = prov_data.get("llm_direct_candidates", [])
    indirect = prov_data.get("llm_indirect_candidates", [])
    if len(direct) + len(indirect) < 3:
        raise ApiError("INVALID_REQUEST",
                       f"Only {len(direct) + len(indirect)} direct+indirect candidates. "
                       "At least 3 required.")

    # Generate formal filtered JSON
    orch = get_orchestrator()
    filtered = orch._build_filtered_from_provisional(run_id, prov_data)
    if not filtered:
        raise ApiError("WORKFLOW_FAILED", "Cannot build filtered competitors from provisional data")

    # Mark human accepted
    filtered["decision_source"] = "human_accepted_rule_fallback"
    filtered["accepted_at"] = datetime.now().isoformat()
    filtered["accepted_by"] = "web_ui"
    filtered["stage4_ready_for_stage5"] = True
    filtered["stage4_complete"] = True
    filtered["quality_warning"] = (
        "本阶段因LLM不可用采用规则分类，已由人工审核接受。")
    filtered["fallback_used"] = True

    filtered_path = Path("runs") / run_id / "04_filtered_competitors.json"
    with open(filtered_path, "w", encoding="utf-8") as f:
        json.dump(filtered, f, ensure_ascii=False, indent=2)

    # Update state
    state = orch._load_state(run_id)
    if state:
        if 4 not in state.completed_stages:
            state.completed_stages.append(4)
        state.stage_statuses["4"] = "completed"
        state.progress_percent = 40
        state.workflow_status = "running"
        state.current_gate = None
        orch._save_state(state)

    # Resolve related exceptions
    exc_mgr = ExceptionManager()
    exceptions = exc_mgr.load(run_id)
    resolved_count = 0
    for e in exceptions:
        if e.status == "open" and e.stage == 4 and e.gate == "competitor_review":
            e.status = "resolved"
            e.resolution = "Human accepted rule fallback results"
            e.resolved_at = datetime.now().isoformat()
            resolved_count += 1
    exc_mgr.save(run_id, exceptions)

    # Resume workflow
    try:
        orch.resume(run_id)
    except Exception as resume_err:
        pass  # May already be caught up

    evt = get_event_log()
    evt.append(run_id, "rule_results_accepted",
               f"Human accepted rule fallback results. "
               f"direct={len(direct)}, indirect={len(indirect)}. Resumed.")

    return {
        "run_id": run_id,
        "status": "accepted_and_resumed",
        "message": f"Rule results accepted. {resolved_count} exception(s) resolved. Workflow resumed.",
        "details": {
            "direct": len(direct),
            "indirect": len(indirect),
            "total": filtered.get("total_candidates", 0),
            "resolved_exceptions": resolved_count,
        },
    }


# ═══════════════════════════════════════════════════════════════
# Artifacts
# ═══════════════════════════════════════════════════════════════

@router.get("/api/v1/agent-runs/{run_id}/artifacts")
async def agent_run_artifacts(run_id: str):
    """List artifacts for a run."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    from api.services.artifact_service import list_artifacts
    artifacts = list_artifacts(run_id)
    return {
        "run_id": run_id,
        "artifacts": artifacts,
        "total": len(artifacts),
    }
