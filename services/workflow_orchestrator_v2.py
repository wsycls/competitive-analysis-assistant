"""
7-Step Competitor Discovery & Analysis Assistant — V2 Workflow Orchestrator.

State machine: created → discovering → collecting → analyzing → classifying →
  awaiting_core_selection → deep_analyzing → summarizing → completed / failed.

Key differences from v1 (10-stage):
  - 7 steps instead of 10
  - No PEST, no macro market analysis
  - Step 5 is a HUMAN waiting state (awaiting_core_selection), NOT an error
  - Analyzes selected (≥3) core competitors in depth
  - Outputs Excel + Word only (no PDF)
  - Market PDF/RAG is optional, not required

Usage:
    orch = WorkflowOrchestratorV2()
    state = orch.prepare(description, keywords, country)
    state = orch.start(run_id)
    state = orch.status(run_id)
    state = orch.resume(run_id)
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from stages_v2 import (
    STATUS_CREATED, STATUS_DISCOVERING, STATUS_COLLECTING,
    STATUS_ANALYZING, STATUS_CLASSIFYING, STATUS_AWAITING_CORE_SELECTION,
    STATUS_DEEP_ANALYZING, STATUS_SUMMARIZING, STATUS_COMPLETED, STATUS_FAILED,
    STEP_NAMES, WORKFLOW_VERSION,
    step1, step2, step3, step4, step5, step6, step7,
)

STATUS_RUNNING = "running"
STATUS_AWAITING_HUMAN = "awaiting_human"

# Status → step number mapping
STATUS_TO_STEP = {
    STATUS_DISCOVERING: 1,
    STATUS_COLLECTING: 2,
    STATUS_ANALYZING: 3,
    STATUS_CLASSIFYING: 4,
    STATUS_AWAITING_CORE_SELECTION: 5,
    STATUS_DEEP_ANALYZING: 6,
    STATUS_SUMMARIZING: 7,
}

STEP_TO_STATUS = {
    1: STATUS_DISCOVERING,
    2: STATUS_COLLECTING,
    3: STATUS_ANALYZING,
    4: STATUS_CLASSIFYING,
    6: STATUS_DEEP_ANALYZING,
    7: STATUS_SUMMARIZING,
}


@dataclass
class WorkflowStateV2:
    """7-step v2 workflow state."""
    run_id: str = ""
    workflow_version: str = WORKFLOW_VERSION
    workflow_status: str = STATUS_CREATED
    current_step: int = 0
    current_step_name: str = ""
    completed_steps: list[int] = field(default_factory=list)
    step_statuses: dict = field(default_factory=dict)
    progress_percent: int = 0
    total_steps: int = 7
    step_names: dict = field(default_factory=lambda: STEP_NAMES)
    last_error: Optional[str] = None
    failed_step: Optional[int] = None
    error_type: Optional[str] = None
    error_traceback: Optional[str] = None
    retryable: bool = False
    is_test_run: bool = False
    created_at: str = ""
    updated_at: str = ""
    # V2-specific
    task_description: str = ""
    keywords: list[str] = field(default_factory=list)
    country: str = "cn"
    max_candidates: int = 100
    limit_per_keyword: int = 20
    exclude_keywords: list[str] = field(default_factory=list)
    review_mode: str = "exception_only"
    # Timing
    timing: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "workflow_version": self.workflow_version,
            "workflow_status": self.workflow_status,
            "current_step": self.current_step,
            "current_step_name": self.current_step_name,
            "completed_steps": self.completed_steps,
            "step_statuses": self.step_statuses,
            "progress_percent": self.progress_percent,
            "total_steps": self.total_steps,
            "step_names": self.step_names,
            "last_error": self.last_error,
            "failed_step": self.failed_step,
            "error_type": self.error_type,
            "error_traceback": self.error_traceback,
            "retryable": self.retryable,
            "is_test_run": self.is_test_run,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "task_description": self.task_description,
            "keywords": self.keywords,
            "country": self.country,
            "max_candidates": self.max_candidates,
            "limit_per_keyword": self.limit_per_keyword,
            "exclude_keywords": self.exclude_keywords,
            "review_mode": self.review_mode,
            "timing": self.timing,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "WorkflowStateV2":
        return cls(
            run_id=d.get("run_id", ""),
            workflow_version=d.get("workflow_version", WORKFLOW_VERSION),
            workflow_status=d.get("workflow_status", STATUS_CREATED),
            current_step=d.get("current_step", 0),
            current_step_name=d.get("current_step_name", ""),
            completed_steps=d.get("completed_steps", []),
            step_statuses=d.get("step_statuses", {}),
            progress_percent=d.get("progress_percent", 0),
            total_steps=d.get("total_steps", 7),
            step_names=d.get("step_names", STEP_NAMES),
            last_error=d.get("last_error"),
            failed_step=d.get("failed_step"),
            error_type=d.get("error_type"),
            error_traceback=d.get("error_traceback"),
            retryable=d.get("retryable", False),
            is_test_run=d.get("is_test_run", False),
            created_at=d.get("created_at", ""),
            updated_at=d.get("updated_at", ""),
            task_description=d.get("task_description", ""),
            keywords=d.get("keywords", []),
            country=d.get("country", "cn"),
            max_candidates=d.get("max_candidates", 100),
            limit_per_keyword=d.get("limit_per_keyword", 20),
            exclude_keywords=d.get("exclude_keywords", []),
            review_mode=d.get("review_mode", "exception_only"),
            timing=d.get("timing", {}),
        )


class OrchCtxV2:
    """Simple context object for v2 steps."""
    def __init__(self, rid: str = ""):
        self.rid = rid
        self.run_id = rid
        self.audit_log: list[str] = []
        self.errors: list[str] = []

    def log(self, message: str) -> None:
        ts = datetime.now().isoformat()
        entry = f"[{ts}] {message}"
        self.audit_log.append(entry)
        print(f"  {message}")

    def error(self, message: str) -> None:
        ts = datetime.now().isoformat()
        entry = f"[{ts}] ERROR: {message}"
        self.errors.append(entry)
        print(f"  ! {message}")


class WorkflowOrchestratorV2:
    """7-step competitor discovery & analysis orchestrator."""

    def __init__(self, base_dir: str = "runs", json_mode: bool = False):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.json_mode = json_mode
        self._event_callback: Optional[Callable] = None
        self._active_run_id: Optional[str] = None

    def set_event_callback(self, cb: Callable) -> None:
        self._event_callback = cb

    def _emit(self, msg: str) -> None:
        if self.json_mode:
            print(msg, file=sys.stderr)

    def _emit_event(self, event_type: str, message: str, data: dict = None) -> None:
        if self._event_callback and self._active_run_id:
            try:
                self._event_callback(self._active_run_id, event_type, message, data)
            except Exception:
                pass

    def _emit_heartbeat(self, step: int, step_name: str, message: str,
                        processed: int = 0, total: int = 7) -> None:
        if self._event_callback and self._active_run_id:
            try:
                self._event_callback(self._active_run_id, "heartbeat", message, {
                    "stage": step, "step": step_name, "processed": processed,
                    "total": total,
                })
            except Exception:
                pass

    # ── State persistence ──

    def _state_path(self, run_id: str) -> Path:
        return self.base_dir / run_id / "workflow_state_v2.json"

    def _save_state(self, state: WorkflowStateV2) -> None:
        state.updated_at = datetime.now().isoformat()
        state_path = self._state_path(state.run_id)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state.to_dict(), f, ensure_ascii=False, indent=2)

    def _load_state(self, run_id: str) -> Optional[WorkflowStateV2]:
        state_path = self._state_path(run_id)
        if not state_path.exists():
            return None
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return WorkflowStateV2.from_dict(data)
        except Exception:
            return None

    # ── Artifact helpers ──

    def _artifact_exists(self, run_id: str, filename: str) -> bool:
        return (self.base_dir / run_id / filename).exists()

    def _read_json_artifact(self, run_id: str, filename: str) -> dict:
        path = self.base_dir / run_id / filename
        if not path.exists():
            return {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_json_artifact(self, run_id: str, filename: str, data: dict) -> None:
        path = self.base_dir / run_id / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ── Public API ──

    def prepare(self, task_description: str, keywords: list[str] | None = None,
                country: str = "cn", is_test: bool = False, **kwargs) -> tuple[str, WorkflowStateV2]:
        """Create a new v2 run. Returns (run_id, state)."""
        import uuid
        run_id = f"run-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"

        state = WorkflowStateV2(
            run_id=run_id,
            workflow_status=STATUS_CREATED,
            current_step=0,
            task_description=task_description,
            keywords=keywords or [],
            country=country,
            max_candidates=kwargs.get("max_candidates", 100),
            limit_per_keyword=kwargs.get("limit_per_keyword", 20),
            exclude_keywords=kwargs.get("exclude_keywords", []),
            review_mode=kwargs.get("review_mode", "exception_only"),
            is_test_run=is_test,
            created_at=datetime.now().isoformat(),
        )
        self._save_state(state)
        self._emit(f"V2 Workflow prepared: {run_id} | '{task_description[:80]}'")
        return run_id, state

    def start(self, run_id: str) -> WorkflowStateV2:
        """Start or resume a v2 workflow from its current state."""
        self._active_run_id = run_id
        state = self._load_state(run_id)
        if state is None:
            return self._make_error_state(run_id, f"Run not found: {run_id}")
        if state.workflow_status == STATUS_COMPLETED:
            return state

        # Record start time
        if not state.timing.get("execution_started_at"):
            state.timing["execution_started_at"] = datetime.now().isoformat()

        # Determine starting step
        start_step = self._determine_start_step(state)
        self._emit(f"\nV2 Workflow starting from step {start_step}/7: {STEP_NAMES.get(start_step, '')}")

        for step_num in range(start_step, 8):
            state.current_step = step_num
            state.current_step_name = STEP_NAMES.get(step_num, f"Step {step_num}")
            if step_num in STEP_TO_STATUS:
                state.workflow_status = STEP_TO_STATUS[step_num]
            self._save_state(state)

            # Skip completed steps
            if step_num in state.completed_steps:
                self._emit(f"[Step {step_num}] Already completed, skipping.")
                continue

            # Check if artifact exists (idempotent)
            artifact_name = self._step_artifact_name(step_num)
            if artifact_name and self._artifact_exists(run_id, artifact_name):
                self._emit(f"[Step {step_num}] Artifact {artifact_name} exists, checking if complete...")
                if state.step_statuses.get(str(step_num)) == "completed":
                    continue

            self._emit(f"\n-- Step {step_num}/7: {STEP_NAMES.get(step_num, '')} --")
            self._emit_heartbeat(step_num, STEP_NAMES.get(step_num, ""),
                                 f"Executing step {step_num}...",
                                 processed=step_num - 1, total=7)
            self._emit_event("step_run", f"Step {step_num}/7: {STEP_NAMES.get(step_num, '')}")

            try:
                result = self._execute_step(step_num, state)
                if result is None:
                    # Step 5: awaiting human input — pause workflow immediately
                    # Do NOT continue to steps 6, 7
                    self._save_state(state)
                    return state
                # Save result
                if isinstance(result, dict) and artifact_name:
                    self._save_json_artifact(run_id, artifact_name, result)
            except Exception as e:
                self._handle_error(state, f"Step {step_num} failed: {e}",
                                   failed_step=step_num,
                                   error_type=type(e).__name__)
                self._save_state(state)
                return state

            # Mark step complete
            if step_num not in state.completed_steps:
                state.completed_steps.append(step_num)
            state.step_statuses[str(step_num)] = "completed"
            state.progress_percent = int((len(state.completed_steps) / 7) * 100)
            state.current_step_name = STEP_NAMES.get(step_num, "")
            self._save_state(state)
            self._emit_event("step_done", f"Step {step_num}/7 complete")

        # All steps done.  Completion is only valid when both final exports
        # exist and every step was formally completed.
        run_dir = self.base_dir / run_id
        required_exports = (
            run_dir / "07_core_competitor_analysis.docx",
            run_dir / "competitor_research.xlsx",
        )
        if set(state.completed_steps) != set(range(1, 8)) or any(
            not path.exists() or path.stat().st_size <= 0 for path in required_exports
        ):
            self._handle_error(
                state,
                "Workflow cannot complete: step state or final export files are incomplete.",
                failed_step=7,
                error_type="IncompleteFinalArtifacts",
            )
            self._save_state(state)
            return state

        state.workflow_status = STATUS_COMPLETED
        state.progress_percent = 100
        state.current_step = 7
        state.step_statuses["7"] = "completed"
        self._save_state(state)
        self._emit_event("workflow_complete", "All 7 steps completed")
        self._emit_heartbeat(7, "completed", "Workflow complete", processed=7, total=7)
        return state

    def resume(self, run_id: str) -> WorkflowStateV2:
        """Resume from current state (handles awaiting_core_selection and failed)."""
        state = self._load_state(run_id)
        if state is None:
            return self._make_error_state(run_id, f"Run not found: {run_id}")

        # If awaiting_core_selection and selection is done, continue
        if state.workflow_status == STATUS_AWAITING_CORE_SELECTION:
            if self._core_selection_ready(run_id):
                state.workflow_status = STATUS_DEEP_ANALYZING
                if 5 not in state.completed_steps:
                    state.completed_steps.append(5)
                state.step_statuses["5"] = "completed"
                state.progress_percent = int((len(state.completed_steps) / 7) * 100)
                # Register the downstream artifact existence check bypass
                # so _determine_start_step returns 6, not 7
                self._save_state(state)
                self._emit("  Core selection confirmed, proceeding to step 6")
            else:
                self._emit("  Still awaiting core selection")
                return state

        # If failed, clear error and retry from failed step
        elif state.workflow_status == STATUS_FAILED:
            if not state.retryable:
                return state
            state.workflow_status = STATUS_RUNNING
            state.last_error = None
            state.retryable = False
            # Clear failed step from completed
            if state.failed_step and state.failed_step in state.completed_steps:
                state.completed_steps.remove(state.failed_step)
            state.step_statuses.pop(str(state.failed_step), None)
            self._save_state(state)

        return self.start(run_id)

    def status(self, run_id: str) -> Optional[WorkflowStateV2]:
        """Get current workflow state."""
        return self._load_state(run_id)

    def retry_step(self, run_id: str, step_num: int) -> WorkflowStateV2:
        """Retry a specific step."""
        state = self._load_state(run_id)
        if state is None:
            return self._make_error_state(run_id, f"Run not found: {run_id}")

        # Clear step completion
        if step_num in state.completed_steps:
            state.completed_steps.remove(step_num)
        state.step_statuses.pop(str(step_num), None)
        state.workflow_status = STATUS_RUNNING
        state.last_error = None
        state.failed_step = None
        state.error_type = None
        state.error_traceback = None
        state.retryable = False

        # Clear downstream completions
        state.completed_steps = [s for s in state.completed_steps if s < step_num]
        for key in list(state.step_statuses):
            try:
                if int(key) >= step_num:
                    state.step_statuses.pop(key, None)
            except (ValueError, TypeError):
                continue

        self._save_state(state)
        return self.start(run_id)

    def get_review_mode(self, run_id: str) -> str:
        """Get review mode for a run."""
        state = self._load_state(run_id)
        if state:
            return state.review_mode
        return "exception_only"

    # ── Core selection helpers (Step 5) ──

    def save_qimai_data(self, run_id: str, qimai_entries: list[dict],
                         global_observed_at: str = "") -> dict:
        """Save manual Qimai data entries. Each entry: {app_id, estimated_weekly_downloads, note}."""
        existing = self._read_json_artifact(run_id, "05_manual_qimai_data.json")
        if not existing:
            existing = {"entries": {}}

        entries = existing.get("entries", {})
        for entry in qimai_entries:
            app_id = str(entry.get("app_id", ""))
            if app_id:
                # Merge with existing entry to preserve data, then update
                old_entry = entries.get(app_id, {})
                entries[app_id] = {
                    "app_id": app_id,
                    "app_name": entry.get("app_name", old_entry.get("app_name", "")),
                    "estimated_weekly_downloads": entry.get("estimated_weekly_downloads",
                        entry.get("estimated_downloads_yesterday",
                        old_entry.get("estimated_weekly_downloads",
                        old_entry.get("estimated_downloads_yesterday")))),
                    "note": entry.get("note", old_entry.get("note", "")),
                    "updated_at": datetime.now().isoformat(),
                }

        if global_observed_at:
            existing["global_observed_at"] = global_observed_at

        existing["entries"] = entries
        existing["updated_at"] = datetime.now().isoformat()
        self._save_json_artifact(run_id, "05_manual_qimai_data.json", existing)
        return existing

    def upload_qimai_file(self, run_id: str, file_path: str) -> dict:
        """Upload and parse a Qimai CSV/XLSX file, matching to candidates."""
        from stages_v2.step5_core_selection import parse_qimai_upload_file, match_qimai_csv_row

        # Load current candidates
        step5_data = self._read_json_artifact(run_id, "05_core_selection_prep.json")
        products = step5_data.get("products_for_selection", [])

        rows = parse_qimai_upload_file(file_path)
        matched = []
        unmatched = []
        for row in rows:
            matched_id = match_qimai_csv_row(row, products)
            if matched_id:
                matched.append({**row, "matched_app_id": matched_id})
            else:
                unmatched.append(row)

        return {
            "total_rows": len(rows),
            "matched": len(matched),
            "unmatched": len(unmatched),
            "matched_entries": matched,
            "unmatched_entries": unmatched,
        }

    def select_core_competitors(self, run_id: str, selected_ids: list[str],
                                 selection_reasons: dict = None,
                                 selected_by: str = "web_ui",
                                 global_observed_at: str = "") -> dict:
        """Save the core competitor selections (at least 3)."""
        if len(selected_ids) < 3:
            raise ValueError(f"At least 3 core competitors required, got {len(selected_ids)}")

        state = self._load_state(run_id)

        # ── Clear downstream steps 6, 7 on re-submission ──
        if state:
            state.completed_steps = [s for s in state.completed_steps if s <= 5]
            state.step_statuses.pop("6", None)
            state.step_statuses.pop("7", None)
            # Clear workflow completed state
            if state.workflow_status == STATUS_COMPLETED:
                state.workflow_status = STATUS_DEEP_ANALYZING
            state.last_error = None
            state.failed_step = None
            state.error_type = None
            state.error_traceback = None
            state.retryable = False
            state.progress_percent = int((len(state.completed_steps) / 7) * 100)

        # ── Delete old downstream artifacts ──
        downstream_files = [
            "06_core_competitor_analysis.json",
            "06_cross_comparison.json",
            "06_sources.json",
            "07_summary.json",
            "07_core_competitor_analysis.docx",
            "competitor_research.xlsx",
        ]
        for fname in downstream_files:
            fpath = self.base_dir / run_id / fname
            if fpath.exists():
                try:
                    fpath.unlink()
                except Exception:
                    pass

        # Load step5 prep data
        step5_data = self._read_json_artifact(run_id, "05_core_selection_prep.json")
        products = {str(p.get("app_id", "")): p for p in step5_data.get("products_for_selection", [])}

        # Load qimai data
        qimai_data = self._read_json_artifact(run_id, "05_manual_qimai_data.json")
        qimai_entries = qimai_data.get("entries", {})

        # Use passed global_observed_at or fall back to saved one
        effective_observed_at = global_observed_at or qimai_data.get("global_observed_at", "")

        # Save global_observed_at if provided
        if global_observed_at:
            qimai_data["global_observed_at"] = global_observed_at
            self._save_json_artifact(run_id, "05_manual_qimai_data.json", qimai_data)

        selections = []
        for i, sid in enumerate(selected_ids):
            product = products.get(str(sid), {})
            qe = qimai_entries.get(str(sid), {})
            selections.append({
                "rank": i + 1,
                "app_id": str(sid),
                "app_name": product.get("app_name", ""),
                "estimated_weekly_downloads": qe.get("estimated_weekly_downloads",
                    qe.get("estimated_downloads_yesterday")),
                "qimai_observed_at": effective_observed_at,
                "qimai_note": qe.get("note", ""),
                "selection_reason": (selection_reasons or {}).get(str(sid), ""),
                "selected_at": datetime.now().isoformat(),
                "selected_by": selected_by,
            })

        self._save_json_artifact(run_id, "05_selected_core_competitors.json", {
            "selected_at": datetime.now().isoformat(),
            "selected_by": selected_by,
            "selections": selections,
        })

        # Update state → ready for step 6
        if state:
            state.workflow_status = STATUS_DEEP_ANALYZING
            if 5 not in state.completed_steps:
                state.completed_steps.append(5)
            state.step_statuses["5"] = "completed"
            state.progress_percent = int((len(state.completed_steps) / 7) * 100)
            self._save_state(state)

        return {"status": "selected", "selections": selections, "count": len(selections)}

    def _core_selection_ready(self, run_id: str) -> bool:
        """Check if core competitor selection is complete (≥3 selected)."""
        sel = self._read_json_artifact(run_id, "05_selected_core_competitors.json")
        return len(sel.get("selections", [])) >= 3

    # ── Internal helpers ──

    def _determine_start_step(self, state: WorkflowStateV2) -> int:
        """Determine which step to start from."""
        # Awaiting core selection → start from step 5 (or 6 if already selected)
        if state.workflow_status == STATUS_AWAITING_CORE_SELECTION:
            if self._core_selection_ready(state.run_id):
                return 6  # Resume from deep analysis
            return 5  # Will re-enter waiting state

        # Deep analyzing → resume the first unfinished deep-analysis step.
        if state.workflow_status == STATUS_DEEP_ANALYZING:
            return 6 if 6 not in state.completed_steps else 7

        # If step 5 is completed but 6 and 7 are not → start from 6
        if 5 in state.completed_steps and 6 not in state.completed_steps:
            return 6

        # Start from first uncompleted step (but never skip to 7 without 6)
        for s in range(1, 8):
            if s not in state.completed_steps:
                return s
        return 8  # Nothing left to execute.

    def _step_artifact_name(self, step_num: int) -> str:
        """Get the artifact filename for a step."""
        names = {
            1: "01_competitor_candidates.json",
            2: "02_competitor_base_data.json",
            3: "03_basic_analysis.json",
            4: "04_product_classifications.json",
            5: "05_core_selection_prep.json",
            6: "06_core_competitor_analysis.json",
            7: "07_summary.json",
        }
        return names.get(step_num, "")

    def _execute_step(self, step_num: int, state: WorkflowStateV2) -> Optional[dict]:
        """Execute a single step. Returns result dict or None for human-wait steps."""
        ctx = OrchCtxV2(rid=state.run_id)
        run_dir = self.base_dir / state.run_id

        # Load previous step data
        prev_data = {}
        if step_num > 1:
            prev_artifact = self._step_artifact_name(step_num - 1)
            prev_data = self._read_json_artifact(state.run_id, prev_artifact)

        if step_num == 1:
            # Step 1: App Store Discovery
            result = step1(
                ctx,
                task_description=state.task_description,
                keywords=state.keywords,
                country=state.country,
                limit_per_keyword=state.limit_per_keyword,
                max_candidates=state.max_candidates,
                exclude_keywords=state.exclude_keywords,
                previous_data=prev_data,
            )

        elif step_num == 2:
            # Step 2: Base Data Collection
            result = step2(
                ctx,
                candidates=prev_data if prev_data else None,
                country=state.country,
                task_description=state.task_description,
                previous_data=self._read_json_artifact(state.run_id, "02_competitor_base_data.json"),
            )

        elif step_num == 3:
            # Step 3: Basic Analysis & Filter to ~9
            base_data = self._read_json_artifact(state.run_id, "02_competitor_base_data.json")
            candidates = self._read_json_artifact(state.run_id, "01_competitor_candidates.json")
            result = step3(
                ctx,
                competitors=base_data.get("competitors", []) if base_data else [],
                candidates=candidates.get("candidates", []) if candidates else [],
                task_description=state.task_description,
                previous_data=self._read_json_artifact(state.run_id, "03_basic_analysis.json"),
            )

        elif step_num == 4:
            # Step 4: Multi-label Classification
            analysis_data = self._read_json_artifact(state.run_id, "03_basic_analysis.json")
            base_data = self._read_json_artifact(state.run_id, "02_competitor_base_data.json")
            result = step4(
                ctx,
                shortlisted_products=analysis_data.get("shortlisted_products", []) if analysis_data else [],
                competitors=base_data.get("competitors", []) if base_data else [],
                task_description=state.task_description,
                previous_data=self._read_json_artifact(state.run_id, "04_product_classifications.json"),
            )

        elif step_num == 5:
            # Step 5: Prepare core selection UI (enters awaiting_core_selection)
            analysis_data = self._read_json_artifact(state.run_id, "03_basic_analysis.json")
            class_data = self._read_json_artifact(state.run_id, "04_product_classifications.json")
            result = step5(
                ctx,
                classifications=class_data.get("classifications", []) if class_data else [],
                shortlisted_products=analysis_data.get("shortlisted_products", []) if analysis_data else [],
                task_description=state.task_description,
            )
            self._save_json_artifact(state.run_id, "05_core_selection_prep.json", result)

            # Check if already selected
            if self._core_selection_ready(state.run_id):
                state.workflow_status = STATUS_DEEP_ANALYZING
                if 5 not in state.completed_steps:
                    state.completed_steps.append(5)
                state.step_statuses["5"] = "completed"
            else:
                state.workflow_status = STATUS_AWAITING_CORE_SELECTION
                # Step 5 is NOT completed yet — waiting for human input
                if 5 in state.completed_steps:
                    state.completed_steps.remove(5)
                state.step_statuses["5"] = "awaiting_human"
                # Ensure completed_steps only has 1-4
                state.completed_steps = [s for s in state.completed_steps if s <= 4]
            state.current_step = 5
            state.current_step_name = STEP_NAMES.get(5, "")
            state.progress_percent = int((len(state.completed_steps) / 7) * 100)
            self._save_state(state)
            self._emit_event("awaiting_core_selection",
                             "Step 5: Awaiting core competitor selection (not an error)")
            if state.workflow_status == STATUS_AWAITING_CORE_SELECTION:
                return None  # Signal human-wait — workflow pauses here

        elif step_num == 6:
            # Step 6: Deep Analysis — guard: require ≥3 core competitors
            sel_data = self._read_json_artifact(state.run_id, "05_selected_core_competitors.json")
            selections = sel_data.get("selections", [])
            if len(selections) < 3:
                msg = (f"Step 6 requires at least 3 core competitors, "
                       f"but only {len(selections)} selected. "
                       f"Complete step 5 core selection first.")
                ctx.error(msg)
                self._handle_error(state, msg, failed_step=6,
                                   error_type="InsufficientCoreCompetitors")
                self._save_state(state)
                return None  # Pause — don't mark completed

            qimai_data = self._read_json_artifact(state.run_id, "05_manual_qimai_data.json")
            base_data = self._read_json_artifact(state.run_id, "02_competitor_base_data.json")

            result = step6(
                ctx,
                selected_core_competitors=selections,
                qimai_data=qimai_data.get("entries", {}),
                competitors_data=base_data,
                task_description=state.task_description,
                previous_data=self._read_json_artifact(state.run_id, "06_core_competitor_analysis.json"),
            )

            if not isinstance(result, dict) or result.get("error"):
                detail = result.get("error") if isinstance(result, dict) else "empty result"
                # Preserve partial analyses and usage diagnostics even when the
                # step fails.  The status API reads this artifact, and without
                # it the UI misleadingly reports zero LLM calls/cost.
                if isinstance(result, dict):
                    self._save_json_artifact(
                        state.run_id,
                        "06_core_competitor_analysis.json",
                        result,
                    )
                raise RuntimeError(f"Step 6 LLM deep analysis failed: {detail}")

            # Validate: step 6 must produce analyses for all selected competitors
            analyses = result.get("analyses", []) if isinstance(result, dict) else []
            if len(analyses) < len(selections):
                msg = (f"Step 6 produced {len(analyses)} analyses "
                       f"but {len(selections)} selected. LLM may have failed.")
                ctx.error(msg)
                self._handle_error(state, msg, failed_step=6,
                                   error_type="IncompleteAnalyses")
                self._save_state(state)
                return None  # Don't mark completed — LLM failed

        elif step_num == 7:
            # Step 7: Summary & Export — pre-flight validation
            analysis_data = self._read_json_artifact(state.run_id, "06_core_competitor_analysis.json")
            sel_data = self._read_json_artifact(state.run_id, "05_selected_core_competitors.json")
            selections = sel_data.get("selections", [])
            analyses = analysis_data.get("analyses", []) if analysis_data else []

            # Guard 1: ≥3 core competitors selected
            if len(selections) < 3:
                msg = (f"Step 7 blocked: only {len(selections)} core competitors selected "
                       f"(need ≥3). Complete step 5 first.")
                ctx.error(msg)
                self._handle_error(state, msg, failed_step=7,
                                   error_type="InsufficientCoreCompetitors")
                self._save_state(state)
                return None

            # Guard 2: 06 analysis file exists with ≥3 analyses
            if len(analyses) < 3:
                msg = (f"Step 7 blocked: only {len(analyses)} analyses in step 6 output "
                       f"(need ≥3). Re-run step 6 first.")
                ctx.error(msg)
                self._handle_error(state, msg, failed_step=7,
                                   error_type="MissingAnalyses")
                self._save_state(state)
                return None

            # Guard 3: all selected competitors have corresponding analyses
            selected_ids = {str(s.get("app_id", "")) for s in selections}
            analyzed_ids = {str(a.get("app_id", "")) for a in analyses}
            missing = selected_ids - analyzed_ids
            if missing:
                msg = (f"Step 7 blocked: selected competitors without analyses: {missing}. "
                       f"Re-run step 6 first.")
                ctx.error(msg)
                self._handle_error(state, msg, failed_step=7,
                                   error_type="MismatchedAnalyses")
                self._save_state(state)
                return None

            class_data = self._read_json_artifact(state.run_id, "04_product_classifications.json")
            s3_data = self._read_json_artifact(state.run_id, "03_basic_analysis.json")
            s1_data = self._read_json_artifact(state.run_id, "01_competitor_candidates.json")

            result = step7(
                ctx,
                analyses=analyses,
                cross_comparison=analysis_data.get("cross_comparison", {}) if analysis_data else {},
                selected_core=selections,
                classifications=class_data.get("classifications", []) if class_data else [],
                shortlisted_products=s3_data.get("shortlisted_products", []) if s3_data else [],
                candidates=s1_data,
                task_description=state.task_description,
                run_id=state.run_id,
                previous_data=self._read_json_artifact(state.run_id, "07_summary.json"),
            )

        else:
            raise NotImplementedError(f"Step {step_num} not implemented")

        # Clear previous data for next steps
        if result:
            result["_previous"] = None

        return result

    def _handle_error(self, state: WorkflowStateV2, message: str,
                       failed_step: int = None, error_type: str = None,
                       error_traceback: str = None) -> None:
        """Set error state on the workflow."""
        state.workflow_status = STATUS_FAILED
        state.last_error = message
        state.failed_step = failed_step
        state.error_type = error_type
        state.error_traceback = error_traceback or traceback.format_exc()
        state.retryable = True
        self._emit_event("step_failed", message, {"step": failed_step})
        self._emit_heartbeat(failed_step or 0, "failed", message,
                             processed=len(state.completed_steps), total=7)

    def _make_error_state(self, run_id: str, message: str) -> WorkflowStateV2:
        """Create an error state for missing runs."""
        return WorkflowStateV2(
            run_id=run_id,
            workflow_status=STATUS_FAILED,
            last_error=message,
            retryable=False,
        )
