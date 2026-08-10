#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段1~10统一可恢复工作流编排器。

直接调用现有阶段函数（不通过 subprocess），管理状态机、人工门禁、
幂等执行、审计记录和错误恢复。

Usage:
    orch = WorkflowOrchestrator()
    state = orch.start("产品描述")        # 创建并运行到第一个门禁
    state = orch.status(run_id)          # 查询状态（只读）
    state = orch.resume(run_id)          # 从门禁继续
    state = orch.skip_optional_data(run_id, "reason")  # 跳过可选数据
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from lib.exceptions import GateDecision

# ============================================================================
# 状态常量
# ============================================================================

STATUS_RUNNING = "running"
STATUS_AWAITING_HUMAN = "awaiting_human"
STATUS_AWAITING_OPTIONAL_DATA = "awaiting_optional_data"
STATUS_FAILED = "failed"
STATUS_COMPLETED = "completed"
STATUS_COMPLETED_NOT_FOR_FINAL = "completed_not_for_final_report"

GATE_COMPETITOR_REVIEW = "competitor_review"
GATE_OPTIONAL_EXTERNAL_DATA = "optional_external_data"
GATE_CORE_COMPETITOR_CONFIRMATION = "core_competitor_confirmation"
GATE_MARKET_SCOPE_CONFIRMATION = "market_scope_confirmation"
GATE_MARKET_SOURCE_UPLOAD = "market_source_upload"
GATE_MARKET_EVIDENCE_REVIEW = "market_evidence_review"

ALL_GATES = [
    GATE_COMPETITOR_REVIEW,
    GATE_OPTIONAL_EXTERNAL_DATA,
    GATE_CORE_COMPETITOR_CONFIRMATION,
    GATE_MARKET_SCOPE_CONFIRMATION,
    GATE_MARKET_SOURCE_UPLOAD,
    GATE_MARKET_EVIDENCE_REVIEW,
]

# ── Gate → action/command mapping ──
GATE_ACTION_MAP = {
    GATE_COMPETITOR_REVIEW: {
        "action": "apply-review",
        "command_template": "python cli.py apply-review --run-id {run_id}",
        "allowed_actions": ["apply-review", "retry-stage", "workflow-status"],
        "review_file": "04_competitor_review.xlsx",
    },
    GATE_CORE_COMPETITOR_CONFIRMATION: {
        "action": "confirm-core",
        "command_template": "python cli.py confirm-core --run-id {run_id} --file runs/{run_id}/07_core_review.xlsx",
        "allowed_actions": ["confirm-core", "retry-stage", "workflow-status"],
        "review_file": "07_core_review.xlsx",
    },
    GATE_MARKET_SCOPE_CONFIRMATION: {
        "action": "confirm-market-scope",
        "command_template": "python cli.py confirm-market-scope --run-id {run_id} --file runs/{run_id}/08_market_scope_review.xlsx",
        "allowed_actions": ["confirm-market-scope", "retry-stage", "workflow-status"],
        "review_file": "08_market_scope_review.xlsx",
    },
    GATE_MARKET_SOURCE_UPLOAD: {
        "action": "import-reports",
        "command_template": "python cli.py import-reports --run-id {run_id}",
        "allowed_actions": ["import-reports", "retry-stage", "workflow-status"],
        "review_file": "",
    },
    GATE_MARKET_EVIDENCE_REVIEW: {
        "action": "apply-market-review",
        "command_template": "python cli.py apply-market-review --run-id {run_id}",
        "allowed_actions": ["apply-market-review", "retry-stage", "workflow-status"],
        "review_file": "08_market_evidence_review.xlsx",
    },
    GATE_OPTIONAL_EXTERNAL_DATA: {
        "action": "import-data",
        "command_template": "python cli.py import-data --run-id {run_id} --source <SOURCE> --file <FILE>",
        "allowed_actions": ["import-data", "workflow-skip-optional-data", "workflow-status"],
        "review_file": "",
    },
}

# 返回码
EXIT_OK = 0
EXIT_GATE = 2
EXIT_ERROR = 1

# Stage display names
_STAGE_NAMES = {
    1: "概念解析", 2: "关键词生成", 3: "竞品发现", 4: "去重筛选",
    5: "数据采集", 6: "动态分类", 7: "核心竞品", 8: "市场分析",
    9: "深度分析", 10: "报告生成",
}

def _stage_name(n: int) -> str:
    return _STAGE_NAMES.get(n, f"阶段{n}")


# ============================================================================
# 数据结构
# ============================================================================

@dataclass
class WorkflowState:
    """工作流完整状态。"""

    run_id: str = ""
    workflow_status: str = STATUS_RUNNING
    current_stage: int = 0
    current_gate: Optional[str] = None
    completed_stages: list[int] = field(default_factory=list)
    stage_statuses: dict = field(default_factory=dict)
    progress_percent: int = 0
    next_action: str = ""
    next_command: str = ""
    required_artifacts: list[str] = field(default_factory=list)
    allowed_actions: list[str] = field(default_factory=list)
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
    created_at: str = ""
    updated_at: str = ""
    timing: dict = field(default_factory=dict)
    """Timing data: execution_started_at, execution_stopped_at,
       waiting_started_at, active_elapsed_seconds, waiting_elapsed_seconds"""

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "workflow_status": self.workflow_status,
            "current_stage": self.current_stage,
            "current_gate": self.current_gate,
            "completed_stages": self.completed_stages,
            "stage_statuses": self.stage_statuses,
            "progress_percent": self.progress_percent,
            "next_action": self.next_action,
            "next_command": self.next_command,
            "required_artifacts": self.required_artifacts,
            "allowed_actions": self.allowed_actions,
            "last_error": self.last_error,
            "failed_stage": self.failed_stage,
            "failed_step": self.failed_step,
            "error_type": self.error_type,
            "error_traceback": self.error_traceback,
            "retryable": self.retryable,
            "is_test_run": self.is_test_run,
            "formal_complete": self.formal_complete,
            "final": self.final,
            "not_for_final_report": self.not_for_final_report,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "timing": self.timing,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "WorkflowState":
        return cls(
            run_id=d.get("run_id", ""),
            workflow_status=d.get("workflow_status", STATUS_RUNNING),
            current_stage=d.get("current_stage", 0),
            current_gate=d.get("current_gate"),
            completed_stages=d.get("completed_stages", []),
            stage_statuses=d.get("stage_statuses", {}),
            progress_percent=d.get("progress_percent", 0),
            next_action=d.get("next_action", ""),
            next_command=d.get("next_command", ""),
            required_artifacts=d.get("required_artifacts", []),
            allowed_actions=d.get("allowed_actions", []),
            last_error=d.get("last_error"),
            failed_stage=d.get("failed_stage"),
            failed_step=d.get("failed_step"),
            error_type=d.get("error_type"),
            error_traceback=d.get("error_traceback"),
            retryable=d.get("retryable", False),
            is_test_run=d.get("is_test_run", False),
            formal_complete=d.get("formal_complete", False),
            final=d.get("final", False),
            not_for_final_report=d.get("not_for_final_report", False),
            created_at=d.get("created_at", ""),
            updated_at=d.get("updated_at", ""),
            timing=d.get("timing", {}),
        )


# ============================================================================
# 简易上下文（供阶段函数使用）
# ============================================================================

@dataclass
class SmokeTestResult:
    """Result of an LLM smoke test before full batch classification."""
    attempted: bool = False
    success: bool = False
    duration_seconds: float = 0.0
    provider: str = ""
    model: str = ""
    error_type: str = ""
    error_message: str = ""
    timed_out: bool = False
    result: dict | None = None


@dataclass
class Stage4ExecutionResult:
    """Unified result from stage 4 — LLM or rule fallback."""
    provisional: dict = field(default_factory=dict)
    review_rows: list = field(default_factory=list)
    valid_candidate_count: int = 0
    funnel_summary: str = ""
    semantic_mode: str = "unknown"
    decision_source: str = "unknown"
    fallback_used: bool = False
    llm_stats: dict = field(default_factory=dict)
    llm_errors: list = field(default_factory=list)
    execution_mode: str = "unknown"  # "llm" or "rule_fallback"
    fallback_reason: str = ""
    data_integrity_ok: bool = True


class OrchCtx:
    """编排器传递给阶段函数的上下文对象。"""

    def __init__(self, rid: str = "", orchestrator: "WorkflowOrchestrator" = None):
        self.rid = rid
        self.run_id = rid
        self.audit_log: list[str] = []
        self.errors: list[str] = []
        self.logs: list[str] = []
        self._orch = orchestrator

    def log(self, message: str) -> None:
        ts = datetime.now().isoformat()
        entry = f"[{ts}] {message}"
        self.audit_log.append(entry)
        if self._orch:
            self._orch._emit(f"  {message}")

    def error(self, message: str) -> None:
        ts = datetime.now().isoformat()
        entry = f"[{ts}] ERROR: {message}"
        self.errors.append(entry)
        if self._orch:
            self._orch._emit(f"  ! {message}")


# ============================================================================
# 编排器
# ============================================================================

class WorkflowOrchestrator:
    """阶段1~10统一可恢复工作流编排器。

    直接调用 stages/ 模块中的阶段函数，管理状态机和人工门禁。
    """

    def __init__(self, base_dir: str = "runs", json_mode: bool = False,
                 discovery_provider=None, enrichment_provider=None,
                 stage10_provider=None):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.json_mode = json_mode
        self._stderr = sys.stderr
        # 依赖注入：测试夹具提供者（仅在 is_test_run=True 时使用）
        self._discovery_provider = discovery_provider
        self._enrichment_provider = enrichment_provider
        self._stage10_provider = stage10_provider
        # 网络调用计数（用于自测离线验证）
        self.network_call_count = 0
        self._network_strict = False  # 严格模式：网络调用直接抛异常
        # 事件回调 — 由 API 层注入，用于 Web Agent 可观测性
        self._event_callback = None  # callable(run_id, event_type, message, data)
        self._active_run_id = None  # set during execution for heartbeat

    # ================================================================
    # 公共 API
    # ================================================================

    def prepare(self, description: str, is_test: bool = False) -> tuple[str, WorkflowState]:
        """仅创建 run 目录和初始状态，不执行任何阶段。
        返回 (run_id, WorkflowState)。

        用于 API 场景：先同步获得 run_id，再异步执行。
        """
        from lib.session import SessionManager

        manager = SessionManager(str(self.base_dir))
        run_id = manager.create(description, demo_mode=is_test)
        self._audit(run_id, "workflow_prepare", {"description": description[:200], "is_test": is_test})

        state = WorkflowState(
            run_id=run_id,
            workflow_status=STATUS_RUNNING,
            current_stage=0,
            is_test_run=is_test,
            not_for_final_report=is_test,
            created_at=datetime.now().isoformat(),
            updated_at=datetime.now().isoformat(),
        )
        self._save_state(state)

        self._emit(f"\n{'='*60}")
        self._emit(f"Workflow Prepared: {run_id}")
        self._emit(f"Description: {description[:100]}")
        if is_test:
            self._emit(f"Mode: TEST (is_test_run=true)")
        self._emit(f"{'='*60}\n")

        return run_id, state

    def start_prepared(self, run_id: str, description: str, state: WorkflowState) -> WorkflowState:
        """使用已 prepare 的 run_id 执行阶段 1-2 并继续到第一个门禁。
        不会创建新的 run 目录。并发安全（使用锁）。

        Args:
            run_id: prepare() 返回的 run_id。
            description: 产品描述文本。
            state: prepare() 返回的 WorkflowState。

        Returns:
            WorkflowState — 当前工作流状态。
        """
        self._active_run_id = run_id
        self._emit_heartbeat(0, "starting", "Initializing stages 1-2")
        self._emit_event("stage_start", f"开始执行 run {run_id}")

        # Record execution start time
        now_ts = datetime.now().isoformat()
        if not state.timing:
            state.timing = {}
        state.timing["execution_started_at"] = now_ts
        self._save_state(state)

        lock = self._acquire_lock(run_id)
        if lock is None:
            state.last_error = "Another process is running this workflow."
            state.retryable = True
            return state

        try:
            # 阶段1+2：内联执行（init）
            self._emit_event("stage_run", "执行阶段 1-2: 概念解析 + 关键词生成")
            self._emit_heartbeat(1, "running", "Parsing product concept...", processed=0, total=10)
            self._run_init(run_id, description, state)
            self._emit_heartbeat(2, "completed", "Stages 1-2 done", processed=2, total=10)
        finally:
            # 释放锁，让 resume() 可以重新获取
            self._release_lock(run_id, lock)

        # 继续推进到门禁（resume 会自己获取锁）
        return self.resume(run_id)

    def start(self, description: str, is_test: bool = False) -> WorkflowState:
        """创建新工作流并运行到第一个门禁（组合 prepare + start_prepared）。

        Args:
            description: 产品描述文本。
            is_test: 是否为测试运行（is_test_run=true）。

        Returns:
            WorkflowState — 当前工作流状态。
        """
        run_id, state = self.prepare(description, is_test)
        return self.start_prepared(run_id, description, state)

    def resume(self, run_id: str) -> WorkflowState:
        """从当前状态继续推进到下一个门禁或完成。

        In exception_only mode: if stuck at awaiting_human with no real open exceptions,
        re-evaluates the gate with AutoReviewer.

        Args:
            run_id: 运行ID。

        Returns:
            WorkflowState — 更新后的工作流状态。
        """
        self._active_run_id = run_id
        state = self._load_state(run_id)
        if state is None:
            return self._make_error_state(run_id, f"Run not found: {run_id}")

        review_mode = self.get_review_mode(run_id)

        # ── Auto-recovery: stuck awaiting_human in exception_only/autonomous ──
        if (state.workflow_status == STATUS_AWAITING_HUMAN and
            review_mode in ("exception_only", "autonomous")):
            # Check if there are real open exceptions
            from lib.exceptions import ExceptionManager
            exc_mgr = ExceptionManager(str(self.base_dir))
            open_exceptions = [e for e in exc_mgr.load(run_id) if e.status == "open"]

            if not open_exceptions:
                self._emit(f"\n  [AUTO-RECOVER] {review_mode} mode task stuck at "
                           f"{state.current_gate} with no open exceptions — re-evaluating gate")
                self._audit(run_id, "auto_recover_attempt",
                           {"gate": state.current_gate, "review_mode": review_mode})
                # Clear the gate and re-run the gate check
                state.workflow_status = STATUS_RUNNING
                state.current_gate = None
                self._save_state(state)
                # Re-detect gate — will call auto-reviewer
                gate = self._detect_post_stage_gate(run_id, state.current_stage or 4, state)
                if gate and state.workflow_status == STATUS_AWAITING_HUMAN:
                    self._emit(f"  [AUTO-RECOVER] Gate {gate} still not passable")
                    return state
                # If auto-passed, continue normally
                self._save_state(state)

        lock = self._acquire_lock(run_id)
        if lock is None:
            state.last_error = "Another process is running this workflow. Lock file exists."
            state.retryable = True
            return state

        try:
            manager = self._get_manager()
            retry_from_stage: Optional[int] = None

            # 如果状态是 failed，尝试重试
            if state.workflow_status == STATUS_FAILED:
                if not state.retryable:
                    return state
                self._audit(run_id, "workflow_retry", {"last_error": state.last_error})
                self._emit(f"\n  [RETRY] Recovering from failed state: {state.last_error}")
                retry_from_stage = state.failed_stage or state.current_stage
                state.workflow_status = STATUS_RUNNING
                state.last_error = None
                state.retryable = False
                if retry_from_stage:
                    # Invalidate the failed stage and every downstream stage.
                    # Existing files remain recoverable, but they cannot be
                    # treated as completed until their gates run again.
                    state.completed_stages = [
                        s for s in state.completed_stages if s < retry_from_stage
                    ]
                    for key in list(state.stage_statuses):
                        try:
                            if int(key) >= retry_from_stage:
                                state.stage_statuses.pop(key, None)
                        except (TypeError, ValueError):
                            continue
                # 从 failed 恢复时，确保不会因 artifacts 存在而跳过失败的阶段
                # _stage_artifacts_exist 已正确检查 stage10_complete=true

            # 确定起始阶段
            start_stage = retry_from_stage or self._determine_start_stage(state, manager)
            state.failed_stage = None
            state.failed_step = None
            state.error_type = None
            state.error_traceback = None

            # 主循环：逐阶段推进
            for stage_num in range(start_stage, 11):
                state.current_stage = stage_num
                state.updated_at = datetime.now().isoformat()

                # Stage 9 must never run on unverified Stage 8 evidence.  This
                # check also covers resume/idempotent paths where Stage 9
                # artifacts may already exist from an earlier faulty run.
                if stage_num == 9 and not state.is_test_run:
                    prerequisite_error = self._stage9_prerequisite_error(run_id)
                    if prerequisite_error:
                        state.current_stage = 8
                        state.stage_statuses["8"] = "failed"
                        state.stage_statuses.pop("9", None)
                        # ★ Distinguish: verification incomplete vs analysis not run
                        if "market analysis is not technically complete" in prerequisite_error:
                            failed_step = "stage8_market_analysis"
                        else:
                            failed_step = "market_evidence_auto_verification"
                        self._handle_error(
                            state,
                            prerequisite_error,
                            failed_stage=8,
                            failed_step=failed_step,
                            error_type="StageDependencyError",
                        )
                        self._save_state(state)
                        return state

                # 幂等检查：已完成则跳过
                if stage_num in state.completed_stages:
                    self._emit(f"[Stage {stage_num}] Already completed, skipping.")
                    continue

                # 幂等检查：阶段产物已存在则跳过执行（但仍检查门禁）
                if self._stage_artifacts_exist(run_id, stage_num):
                    self._emit(f"[Stage {stage_num}] Artifacts exist, skipping execution.")
                    # 直接进入门禁检测
                    gate = self._detect_post_stage_gate(run_id, stage_num, state)
                    # ⚠ 门禁检测可能设置 failed（如 _check_final_validation）
                    if state.workflow_status == STATUS_FAILED:
                        state.stage_statuses[str(stage_num)] = "failed"
                        self._audit(run_id, f"stage{stage_num}_failed_via_gate",
                                    {"error": state.last_error})
                        self._save_state(state)
                        return state
                    if gate:
                        self._save_state(state)
                        return state
                    # ★ Stage 8 completion guard (idempotent path)
                    if stage_num == 8 and not state.is_test_run:
                        s8s = self._load_stage8_status(run_id)
                        if not s8s.get("auto_verification_completed") or s8s.get("auto_verification_pending"):
                            state.stage_statuses["8"] = "failed"
                            self._handle_error(state,
                                "Stage 8 verification not complete — cannot mark as completed (idempotent)",
                                failed_stage=8, failed_step="market_evidence_auto_verification",
                                error_type="StageDependencyError")
                            self._save_state(state)
                            return state
                        if s8s.get("verified_evidence_count", 0) <= 0:
                            state.stage_statuses["8"] = "failed"
                            self._handle_error(state,
                                "Stage 8 has no verified evidence — cannot mark as completed (idempotent)",
                                failed_stage=8, failed_step="market_evidence_auto_verification",
                                error_type="StageDependencyError")
                            self._save_state(state)
                            return state
                        if not s8s.get("technical_complete"):
                            state.stage_statuses["8"] = "failed"
                            self._handle_error(state,
                                "Stage 8 market analysis is not technically complete — cannot mark as completed (idempotent)",
                                failed_stage=8, failed_step="stage8_market_analysis",
                                error_type="StageDependencyError")
                            self._save_state(state)
                            return state

                    # 门禁通过，标记完成
                    if stage_num not in state.completed_stages:
                        state.completed_stages.append(stage_num)
                    state.stage_statuses[str(stage_num)] = "completed"
                    state.progress_percent = self._compute_progress(state, run_id)
                    manager.mark_stage_complete(run_id, stage_num)
                    self._audit(run_id, f"stage{stage_num}_complete", {"idempotent": True})
                    self._save_state(state)
                    continue

                # 阶段前门禁检查（仅对 stage 5+ 检查 stage 4 门禁）
                if stage_num >= 5:
                    gate = self._check_stage4_gate(run_id, state)
                    if gate:
                        self._save_state(state)
                        return state

                self._emit(f"\n-- Stage {stage_num}/10 --")
                self._emit_event("stage_run", f"Stage {stage_num}/10: {_stage_name(stage_num)}")
                self._emit_heartbeat(stage_num, "running",
                                     f"Executing stage {stage_num}...",
                                     processed=stage_num - 1, total=10)

                try:
                    self._execute_stage(stage_num, run_id, state, manager)
                except NotImplementedError as e:
                    self._emit(f"  Stage {stage_num} not implemented: {e}")
                    state.stage_statuses[str(stage_num)] = "not_implemented"
                    self._audit(run_id, f"stage{stage_num}_skipped_not_implemented", {})
                    if stage_num >= 8:
                        state.completed_stages.append(stage_num)
                        state.stage_statuses[str(stage_num)] = "skeleton_complete"
                    self._save_state(state)
                    continue
                except Exception as e:
                    import traceback
                    self._handle_error(
                        state,
                        f"Stage {stage_num} failed: {e}",
                        failed_stage=stage_num,
                        failed_step=f"stage_{stage_num}_execution",
                        error_type=type(e).__name__,
                        error_traceback=traceback.format_exc(),
                    )
                    self._emit_event("stage_failed",
                                     f"Stage {stage_num} failed: {e}")
                    self._save_state(state)
                    return state

                # 阶段后检查：执行后是否已进入失败状态
                # ⚠ 必须在 stage_done 之前检查，防止日志同时出现
                #    "Stage 10 validation FAILED" 和 "Stage 10 complete"
                if state.workflow_status == STATUS_FAILED:
                    state.stage_statuses[str(stage_num)] = "failed"
                    self._emit_event("stage_failed",
                                     f"Stage {stage_num} failed: {state.last_error}")
                    self._audit(run_id, f"stage{stage_num}_failed",
                                {"error": state.last_error})
                    self._save_state(state)
                    return state

                gate = self._detect_post_stage_gate(run_id, stage_num, state)
                # A gate may detect a technical failure and return no human
                # gate.  Check the state again before marking the stage
                # complete or advancing to the next stage.
                if state.workflow_status == STATUS_FAILED:
                    failed_stage = state.failed_stage or stage_num
                    state.stage_statuses[str(failed_stage)] = "failed"
                    self._emit_event("stage_failed",
                                     f"Stage {failed_stage} failed via gate: {state.last_error}")
                    self._audit(run_id, f"stage{failed_stage}_failed_via_gate",
                                {"error": state.last_error,
                                 "failed_step": state.failed_step,
                                 "error_type": state.error_type})
                    self._save_state(state)
                    return state
                if gate:
                    self._save_state(state)
                    return state

                # 门禁通过后才标记阶段完成
                # ★ Stage 8 completion guard: must verify technical_complete
                if stage_num == 8 and not state.is_test_run:
                    s8s = self._load_stage8_status(run_id)
                    auto_verify_done = s8s.get("auto_verification_completed", False)
                    auto_verify_pending = s8s.get("auto_verification_pending", False)
                    verified_count = s8s.get("verified_evidence_count", 0)
                    technical_complete = s8s.get("technical_complete", False)

                    if not auto_verify_done or auto_verify_pending:
                        # Verification not complete — cannot proceed
                        state.stage_statuses["8"] = "failed"
                        self._handle_error(
                            state,
                            "Stage 8 verification not complete — cannot mark as completed",
                            failed_stage=8,
                            failed_step="market_evidence_auto_verification",
                            error_type="StageDependencyError",
                        )
                        self._save_state(state)
                        return state
                    if verified_count <= 0:
                        state.stage_statuses["8"] = "failed"
                        self._handle_error(
                            state,
                            "Stage 8 has no verified evidence — cannot mark as completed",
                            failed_stage=8,
                            failed_step="market_evidence_auto_verification",
                            error_type="StageDependencyError",
                        )
                        self._save_state(state)
                        return state
                    if not technical_complete:
                        # Verification done but analysis not complete — cannot proceed
                        state.stage_statuses["8"] = "failed"
                        self._handle_error(
                            state,
                            "Stage 8 market analysis is not technically complete — cannot mark as completed",
                            failed_stage=8,
                            failed_step="stage8_market_analysis",
                            error_type="StageDependencyError",
                        )
                        self._save_state(state)
                        return state

                # ── All gates and guards passed → stage is truly complete ──
                self._emit_event("stage_done", f"Stage {stage_num} complete")

                if stage_num not in state.completed_stages:
                    state.completed_stages.append(stage_num)
                state.stage_statuses[str(stage_num)] = "completed"
                state.progress_percent = self._compute_progress(state, run_id)
                manager.mark_stage_complete(run_id, stage_num)
                self._audit(run_id, f"stage{stage_num}_complete", {})

                self._save_state(state)

            # 全部完成 — 最终验证
            self._finalize(state, run_id)
            self._save_state(state)
            self._audit(run_id, "workflow_complete", state.to_dict())
            self._emit(f"\n{'='*60}")
            self._emit(f"Workflow Completed: {run_id}")
            self._emit(f"Status: {state.workflow_status}")
            self._emit(f"Formal complete: {state.formal_complete}")
            self._emit(f"Final: {state.final}")
            self._emit(f"{'='*60}")

        finally:
            self._release_lock(run_id, lock)

        return state

    def status(self, run_id: str) -> WorkflowState:
        """只读查询工作流状态。不修改任何文件。

        Args:
            run_id: 运行ID。

        Returns:
            WorkflowState — 当前工作流状态。
        """
        state = self._load_state(run_id)
        if state is None:
            # 尝试从 metadata.json 构建基本状态
            state = self._build_state_from_metadata(run_id)
        if state is None:
            return self._make_error_state(run_id, f"Run not found: {run_id}")

        # 深拷贝后刷新，确保不修改持久化的状态
        state = WorkflowState.from_dict(state.to_dict())
        self._refresh_state(state, run_id)
        return state

    def skip_optional_data(self, run_id: str, reason: str) -> WorkflowState:
        """跳过可选外部数据，写入审计记录后继续。

        Args:
            run_id: 运行ID。
            reason: 跳过原因。

        Returns:
            WorkflowState — 更新后的工作流状态。
        """
        state = self._load_state(run_id)
        if state is None:
            return self._make_error_state(run_id, f"Run not found: {run_id}")

        # 写入跳过记录
        skip_path = self.base_dir / run_id / "05_skip_optional_data.json"
        skip_data = {
            "skipped_at": datetime.now().isoformat(),
            "reason": reason,
            "run_id": run_id,
        }
        skip_path.parent.mkdir(parents=True, exist_ok=True)
        with open(skip_path, "w", encoding="utf-8") as f:
            json.dump(skip_data, f, ensure_ascii=False, indent=2)

        self._audit(run_id, "optional_data_skipped", {"reason": reason})
        self._emit(f"\n  Optional external data skipped: {reason}")

        # 清除门禁状态，继续推进
        if state.current_gate == GATE_OPTIONAL_EXTERNAL_DATA:
            state.current_gate = None
            state.workflow_status = STATUS_RUNNING

        self._save_state(state)
        return self.resume(run_id)

    # ================================================================
    # 阶段执行
    # ================================================================

    def _run_init(self, run_id: str, description: str, state: WorkflowState) -> None:
        """执行阶段1+2：产品解析 + 关键词生成。"""
        from lib.parser import ProductBriefParser
        from lib.keyword_engine import KeywordEngine

        manager = self._get_manager()
        ctx = OrchCtx(rid=run_id, orchestrator=self)

        # 阶段1：解析
        self._emit(f"\n[Stage 1] Parsing product concept...")
        parser = ProductBriefParser()
        brief = parser.parse(description)
        brief_dict = brief.to_dict()
        manager.save_json(run_id, 1, brief_dict)
        manager.mark_stage_complete(run_id, 1)
        if 1 not in state.completed_stages:
            state.completed_stages.append(1)
        state.stage_statuses["1"] = "completed"
        state.progress_percent = self._compute_progress(state, run_id)
        summary = brief.attribution_summary()
        self._emit(f"  Category: {brief.category.value}")
        self._emit(f"  Attribution: user_stated={summary['user_stated']}, "
                   f"model_inferred={summary['model_inferred']}")
        self._audit(run_id, "stage1_complete", {"category": str(brief.category.value)})

        # 阶段2：关键词
        self._emit(f"\n[Stage 2] Generating keywords...")
        engine = KeywordEngine()
        keywords = engine.generate(brief)
        kw_data = []
        for kw in keywords:
            kw_data.append({
                "keyword": kw.keyword,
                "keyword_type": kw.keyword_type,
                "rationale": kw.rationale,
                "confidence": kw.confidence,
                "generated_from": kw.generated_from,
            })
        manager.save_json(run_id, 2, kw_data)
        manager.mark_stage_complete(run_id, 2)
        if 2 not in state.completed_stages:
            state.completed_stages.append(2)
        state.stage_statuses["2"] = "completed"
        state.progress_percent = self._compute_progress(state, run_id)
        self._emit(f"  Generated {len(keywords)} keywords")
        self._audit(run_id, "stage2_complete", {"keyword_count": len(keywords)})

        self._save_state(state)

    def _execute_stage(self, stage_num: int, run_id: str, state: WorkflowState,
                       manager) -> None:
        """执行单个阶段。"""
        ctx = OrchCtx(rid=run_id, orchestrator=self)

        if stage_num == 3:
            self._execute_stage3(ctx, run_id, manager)
        elif stage_num == 4:
            self._execute_stage4(ctx, run_id, manager)
        elif stage_num == 5:
            self._execute_stage5(ctx, run_id, state)
        elif stage_num == 6:
            self._execute_stage6(ctx, run_id)
        elif stage_num == 7:
            self._execute_stage7(ctx, run_id)
        elif stage_num == 8:
            self._execute_stage8(ctx, run_id, state)
        elif stage_num == 9:
            self._execute_stage9(ctx, run_id)
        elif stage_num == 10:
            self._execute_stage10(ctx, run_id, state)
        else:
            raise ValueError(f"Invalid stage: {stage_num}")

    def _discover_from_qimai_import(self, run_id: str, keywords: list, ctx: OrchCtx) -> list:
        """Discover competitor candidates from uploaded Qimai CSV/XLSX files.

        Extracts app_id, app_name, developer, platform from import files.
        Falls back to reference_products from the brief if no Qimai data.
        """
        from models.competitor import RawDiscovery
        from models.keyword import CategoryKeyword
        from pathlib import Path

        discoveries = []
        run_dir = Path(self.base_dir) / run_id

        # Try to find Qimai import files
        uploads_dir = run_dir / "uploads"
        qimai_files = []
        if uploads_dir.exists():
            for d in uploads_dir.iterdir():
                if d.is_dir():
                    for f in d.iterdir():
                        if f.suffix.lower() in (".csv", ".xlsx", ".xlsm"):
                            qimai_files.append(f)

        if qimai_files:
            self._emit(f"  [DISCOVERY] qimai_import mode: found {len(qimai_files)} import file(s)")
            for fp in qimai_files:
                try:
                    candidates = self._parse_qimai_candidates(fp, keywords)
                    discoveries.extend(candidates)
                    self._emit(f"    {fp.name}: {len(candidates)} candidates")
                except Exception as e:
                    self._emit(f"    ! Failed to parse {fp.name}: {e}")

        # Fallback to reference_products
        if not discoveries:
            self._emit(f"  [DISCOVERY] No Qimai candidates, falling back to reference_products")
            discoveries = self._discover_from_reference_products(run_id, keywords, ctx)

        if len(discoveries) < 3:
            self._emit(f"  [DISCOVERY] WARNING: Only {len(discoveries)} candidates (< 3 minimum)")
            # Record as exception for the gate system
            self._record_discovery_gap(run_id, len(discoveries))

        return discoveries

    def _parse_qimai_candidates(self, filepath: Path, keywords: list) -> list:
        """Parse a Qimai CSV/XLSX file into RawDiscovery candidates."""
        from models.competitor import RawDiscovery
        from datetime import datetime

        candidates = []
        ext = filepath.suffix.lower()

        if ext == ".csv":
            import csv
            with open(filepath, "r", encoding="utf-8-sig", errors="replace") as f:
                reader = csv.DictReader(f)
                for i, row in enumerate(reader):
                    cand = self._row_to_discovery(row, i, keywords, str(filepath))
                    if cand:
                        candidates.append(cand)
        elif ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(str(filepath), read_only=True, data_only=True)
            ws = wb.active
            headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
            for r in range(2, ws.max_row + 1):
                row = {}
                for c, h in enumerate(headers, 1):
                    row[h] = ws.cell(row=r, column=c).value
                cand = self._row_to_discovery(row, r - 2, keywords, str(filepath))
                if cand:
                    candidates.append(cand)
            wb.close()

        return candidates

    def _row_to_discovery(self, row: dict, idx: int, keywords: list, source_path: str):
        """Convert a CSV/XLSX row to a RawDiscovery, or None if invalid."""
        from models.competitor import RawDiscovery
        from models.keyword import CategoryKeyword
        from datetime import datetime

        app_name = str(row.get("app_name", row.get("appName", row.get("name", "")))).strip()
        app_id = str(row.get("app_id", row.get("appId", row.get("id", "")))).strip()
        if not app_name and not app_id:
            return None

        developer = str(row.get("developer", row.get("dev", row.get("seller", "")))).strip()
        platform = str(row.get("platform", row.get("os", "ios"))).strip().lower()
        if platform in ("ios", "iphone", "ipad"):
            platform = "app_store"
        elif platform in ("android", "google_play", "googleplay", "gp"):
            platform = "google_play"

        kw = keywords[0] if keywords else CategoryKeyword(
            keyword="qimai_import", keyword_type="import", category_path=[],
            platform="qimai", language="zh-CN", rationale="Qimai import",
            generated_from="file", confidence="medium", generated_at=datetime.now(),
        )

        return RawDiscovery(
            app_name=app_name,
            app_id=app_id,
            platform=platform,
            category=str(row.get("category", row.get("categories", ""))),
            developer=developer,
            snippet=str(row.get("description", row.get("snippet", "")))[:200],
            source_keyword=kw,
            search_rank=idx + 1,
            source_url=f"qimai_import:{source_path}",
            discovered_at=datetime.now(),
        )

    def _discover_from_reference_products(self, run_id: str, keywords: list, ctx: OrchCtx) -> list:
        """Generate candidates from reference_products in the product brief."""
        from models.competitor import RawDiscovery
        from models.keyword import CategoryKeyword
        from datetime import datetime
        from pathlib import Path

        brief_path = Path(self.base_dir) / run_id / "01_product_brief.json"
        if not brief_path.exists():
            return []

        import json
        with open(brief_path, "r", encoding="utf-8") as f:
            brief = json.load(f)

        refs = brief.get("reference_products", [])
        if isinstance(refs, dict):
            refs = refs.get("value", []) or []
        if isinstance(refs, str):
            refs = [refs]

        discoveries = []
        kw = keywords[0] if keywords else CategoryKeyword(
            keyword="reference_product", keyword_type="reference", category_path=[],
            platform="manual", language="zh-CN", rationale="User reference product",
            generated_from="user_input", confidence="high", generated_at=datetime.now(),
        )

        for i, ref in enumerate(refs):
            if isinstance(ref, str):
                discoveries.append(RawDiscovery(
                    app_name=ref, app_id=f"ref-{i}",
                    platform="manual", category="",
                    developer="", snippet=f"Reference product: {ref}",
                    source_keyword=kw, search_rank=i + 1,
                    source_url="user_input:reference_products",
                    discovered_at=datetime.now(),
                ))

        self._emit(f"  [DISCOVERY] {len(discoveries)} candidates from reference_products")
        return discoveries

    def _record_discovery_gap(self, run_id: str, count: int) -> None:
        """Record insufficient candidates as a data gap."""
        import json
        from pathlib import Path
        gap_path = Path(self.base_dir) / run_id / "03_discovery_gap.json"
        gap_path.parent.mkdir(parents=True, exist_ok=True)
        with open(gap_path, "w", encoding="utf-8") as f:
            json.dump({
                "run_id": run_id,
                "candidate_count": count,
                "minimum_required": 3,
                "timestamp": datetime.now().isoformat(),
                "message": f"Insufficient candidates: {count} < 3 minimum",
            }, f, ensure_ascii=False, indent=2)

    def _record_network_call(self, source: str) -> None:
        """记录网络调用。在测试严格模式下会抛出异常。"""
        self.network_call_count += 1
        if self._network_strict:
            raise RuntimeError(
                f"NETWORK CALL BLOCKED in strict mode: {source}. "
                f"Self-test must not make real network calls."
            )
        self._emit(f"    [network] {source} (call #{self.network_call_count})")

    def _execute_stage3(self, ctx: OrchCtx, run_id: str, manager) -> None:
        """阶段3：竞品发现。

        Discovery mode (env DISCOVERY_MODE):
        - qimai_import: from uploaded Qimai files (default, offline)
        - app_store: from App Store iTunes Search API (needs network)
        - manual: from reference_products in brief only
        """
        from models.keyword import CategoryKeyword
        from lib.config import DISCOVERY_MODE

        kw_data = manager.load_json(run_id, 2)
        if not kw_data:
            raise RuntimeError("Stage 2 keyword data not found")

        keywords = []
        for kd in kw_data:
            keywords.append(CategoryKeyword(
                keyword=kd["keyword"],
                keyword_type=kd.get("keyword_type", "unknown"),
                category_path=[],
                platform="app_store",
                language="zh-CN",
                rationale=kd.get("rationale", ""),
                generated_from=kd.get("generated_from", ""),
                confidence=kd.get("confidence", "medium"),
                generated_at=datetime.now(),
            ))

        # 测试模式 + 夹具提供者 → 使用离线夹具
        state = self._load_state(run_id)
        if state and state.is_test_run and self._discovery_provider is not None:
            self._emit(f"  [TEST FIXTURE] Using offline discovery fixtures (NO network)")
            discoveries = self._discovery_provider(keywords, run_id)
            if discoveries is None:
                raise RuntimeError("discovery_provider returned None")
        elif DISCOVERY_MODE == "qimai_import":
            discoveries = self._discover_from_qimai_import(run_id, keywords, ctx)
        elif DISCOVERY_MODE == "manual":
            discoveries = self._discover_from_reference_products(run_id, keywords, ctx)
        else:
            from stages.stage3_discovery import run as stage3_run
            self._emit(f"  Searching with {len(keywords)} keywords...")
            self._record_network_call("App Store (stage3_discovery)")
            discoveries = stage3_run(ctx, keywords)

        disc_data = []
        for d in discoveries:
            # 支持 RawDiscovery 对象和纯 dict
            disc_data.append({
                "app_name": d.app_name if hasattr(d, 'app_name') else d["app_name"],
                "app_id": d.app_id if hasattr(d, 'app_id') else d["app_id"],
                "platform": d.platform if hasattr(d, 'platform') else d.get("platform", "app_store"),
                "category": d.category if hasattr(d, 'category') else d.get("category", ""),
                "developer": d.developer if hasattr(d, 'developer') else d.get("developer", ""),
                "snippet": (d.snippet[:100] if hasattr(d, 'snippet') and d.snippet else ""),
                "source_keyword": (d.source_keyword.keyword if hasattr(d, 'source_keyword') and d.source_keyword else d.get("source_keyword", "")),
                "search_rank": d.search_rank if hasattr(d, 'search_rank') else d.get("search_rank", 0),
                "source_url": d.source_url if hasattr(d, 'source_url') else d.get("source_url", ""),
                "discovered_at": (d.discovered_at.isoformat() if hasattr(d, 'discovered_at') and d.discovered_at else datetime.now().isoformat()),
            })
        manager.save_json(run_id, 3, disc_data)
        self._emit(f"  Discovered {len(discoveries)} raw candidates")
        self._audit(run_id, "stage3_complete", {"discovery_count": len(discoveries)})

    def _run_llm_smoke_test(self, llm, candidate, timeout_seconds: int = 20) -> SmokeTestResult:
        """Run a single smoke test to verify LLM availability.

        Uses its OWN timeout (LLM_SMOKE_TIMEOUT, default 20s) separate from batch LLM_TIMEOUT.
        Updates heartbeat every 5 seconds during the test.
        Cleanly kills subprocess on timeout.
        """
        result = SmokeTestResult(attempted=True, provider="unknown", model="unknown")

        if hasattr(llm, 'config'):
            result.provider = str(getattr(llm.config, 'provider', 'unknown'))
            result.model = str(getattr(llm.config, 'model', 'unknown'))
        elif hasattr(llm, 'provider'):
            result.provider = str(getattr(llm, 'provider', 'unknown'))

        candidate_name = candidate.app_name if hasattr(candidate, 'app_name') else str(candidate)

        # Use a separate thread with proper timeout and process kill
        import threading

        test_outcome = {"done": False, "result": None, "error": None}

        def _do_smoke():
            try:
                r = llm.classify_competitor(
                    f"Product: {candidate_name}", {}
                )
                test_outcome["result"] = r
            except Exception as e:
                test_outcome["error"] = e
            test_outcome["done"] = True

        smoke_start = time.time()
        t = threading.Thread(target=_do_smoke, daemon=True)
        t.start()

        # Wait with heartbeat updates every 5 seconds
        while not test_outcome["done"] and (time.time() - smoke_start) < timeout_seconds:
            elapsed = time.time() - smoke_start
            t.join(timeout=min(5, timeout_seconds - elapsed))
            if not test_outcome["done"] and self._active_run_id:
                try:
                    self._emit_heartbeat(4, "llm_smoke_test",
                                        f"检测Claude CLI中，已运行 {int(elapsed)} 秒...",
                                        processed=0, total=10)
                except Exception:
                    pass

        result.duration_seconds = time.time() - smoke_start

        if not test_outcome["done"]:
            # Timeout — the daemon thread will be cleaned up by the OS
            result.success = False
            result.timed_out = True
            result.error_type = "TimeoutExpired"
            result.error_message = f"Claude CLI smoke test timed out after {timeout_seconds}s"

            # Do not kill processes by image name here: that could terminate
            # unrelated Claude CLI sessions owned by the user. The smoke-test
            # worker is a daemon thread and cannot keep the interpreter alive.
            # A future cancellable client should retain and terminate only the
            # exact child-process handle it created.
            return result

        if test_outcome["error"]:
            result.success = False
            result.error_type = type(test_outcome["error"]).__name__
            msg = str(test_outcome["error"])
            # Sanitize: never log API keys, tokens, or auth headers
            for pattern in ["sk-ant-", "sk-", "Bearer ", "x-api-key:", "api_key="]:
                idx = msg.lower().find(pattern.lower())
                if idx >= 0:
                    msg = msg[:idx] + "[REDACTED]"
            result.error_message = msg[:300]
            return result

        res = test_outcome.get("result", {}) or {}
        result.result = res

        if res.get("competitor_relation") in ("unverified", None) and \
           res.get("needs_human_review", True):
            result.success = False
            result.error_type = "unverified_response"
            result.error_message = "LLM returned unverified classification"
        else:
            result.success = True

        return result

    def _run_stage4_rule_fallback(self, discoveries: list, category_name: str,
                                    features: list, refs: list,
                                    brief_data: dict | None,
                                    llm_diagnostics: dict | None = None) -> "Stage4ExecutionResult":
        """Run rule-based competitor classification (no LLM). Returns unified result."""
        from lib.rule_classifier import classify_competitors_rule_based

        concept_desc = ""
        if brief_data:
            raw = brief_data.get("raw_input", "")
            if raw:
                concept_desc = str(raw)
            else:
                ol = brief_data.get("one_liner", {})
                concept_desc = str(ol.get("value", "")) if isinstance(ol, dict) else ""

        rule_candidates = []
        for d in discoveries:
            rule_candidates.append({
                "app_name": d.app_name if hasattr(d, 'app_name') else d.get("app_name", ""),
                "app_id": d.app_id if hasattr(d, 'app_id') else d.get("app_id", ""),
                "platform": d.platform if hasattr(d, 'platform') else d.get("platform", ""),
                "developer": d.developer if hasattr(d, 'developer') else d.get("developer", ""),
                "category": d.category if hasattr(d, 'category') else d.get("category", ""),
                "snippet": (d.snippet if hasattr(d, 'snippet') else d.get("snippet", "")) or "",
            })

        rule_results = classify_competitors_rule_based(
            candidates=rule_candidates,
            concept_category=category_name,
            concept_features=features if isinstance(features, list) else [],
            reference_products=refs if isinstance(refs, list) else [],
            concept_description=concept_desc,
        )

        di = rule_results.get("data_integrity", {})
        stats = rule_results["stats"]
        raw_total = stats["total_raw"]
        unique_products = stats["total_deduped"]
        duplicates_removed = stats["duplicates_removed"]
        classified_total = stats["classified"]

        prov_dict = {
            "raw_total": raw_total,
            "unique_apps": unique_products,
            "unique_products": unique_products,
            "valid_candidates": unique_products,
            "duplicate_records": duplicates_removed,
            "classified_total": classified_total,
            "llm_direct_candidates": rule_results["direct"],
            "llm_indirect_candidates": rule_results["indirect"],
            "llm_complementary_candidates": rule_results["complementary"],
            "llm_unrelated_candidates": rule_results["unrelated"],
            "unverified_pending": rule_results["unverified"],
            "hard_rejected": [], "families": {},
            "semantic_mode": "rule_fallback",
            "needs_human_review": len(rule_results["unverified"]) > 0,
            "rule_fallback_applied": True,
            "fallback_reason": (llm_diagnostics or {}).get("fallback_reason", "llm_unavailable"),
            "fallback_stats": rule_results["stats"],
            "decision_source": "rule_fallback",
            "relation_counts": {
                "direct": len(rule_results["direct"]),
                "indirect": len(rule_results["indirect"]),
                "complementary": len(rule_results["complementary"]),
                "unrelated": len(rule_results["unrelated"]),
                "unverified": len(rule_results["unverified"]),
            },
            "data_integrity": di,
            "stats": rule_results["stats"],
            "llm_stats": {
                "successful_calls": (llm_diagnostics or {}).get("successful_calls", 0),
                "failed_calls": (llm_diagnostics or {}).get("failed_calls", 0),
                "llm_coverage": 0.0, "fallback_used": True,
            },
            "llm_errors": (llm_diagnostics or {}).get("errors", []),
            "llm_client_info": (llm_diagnostics or {}).get("client_info", {}),
        }

        # Build review rows for Excel generation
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
                        "matched_features": entry.get("matched_features", []),
                        "mismatch_reasons": entry.get("mismatch_reasons", []),
                        "human_include": "",
                        "human_relation": "",
                        "human_product_type": "",
                        "review_status": "rule_fallback",
                        "llm_called": False,
                        "llm_status": "not_called",
                    })

        stats = rule_results.get("stats", {})
        funnel = (f"{raw_total} raw → {unique_products} unique | rule_fallback | "
                  f"direct={stats.get('direct',0)} indirect={stats.get('indirect',0)} "
                  f"complementary={stats.get('complementary',0)} "
                  f"unrelated={stats.get('unrelated',0)} unverified={stats.get('unverified',0)} "
                  f"duplicates={duplicates_removed}")

        # Data integrity check: unique_products must equal sum of all classified buckets
        hard_rejected_count = len(rule_results.get("hard_rejected", []))
        classified_sum = (stats.get('direct', 0) + stats.get('indirect', 0) +
                         stats.get('complementary', 0) + stats.get('unrelated', 0) +
                         stats.get('unverified', 0) + hard_rejected_count)
        integrity_ok = (unique_products == classified_sum)
        if not integrity_ok:
            self._emit(f"  ! DATA INTEGRITY FAIL: unique_products={unique_products} != sum={classified_sum} "
                       f"(direct={stats.get('direct',0)} indirect={stats.get('indirect',0)} "
                       f"complementary={stats.get('complementary',0)} unrelated={stats.get('unrelated',0)} "
                       f"unverified={stats.get('unverified',0)} hard_rejected={hard_rejected_count})")

        return Stage4ExecutionResult(
            provisional=prov_dict,
            review_rows=review_rows,
            valid_candidate_count=unique_products,
            funnel_summary=funnel,
            semantic_mode="rule_fallback",
            decision_source="rule_fallback",
            fallback_used=True,
            llm_stats=prov_dict["llm_stats"],
            llm_errors=prov_dict.get("llm_errors", []),
            execution_mode="rule_fallback",
            fallback_reason=(llm_diagnostics or {}).get("fallback_reason", "llm_unavailable"),
            data_integrity_ok=integrity_ok,
        )

    def _execute_stage4(self, ctx: OrchCtx, run_id: str, manager) -> None:
        """阶段4：筛选（含LLM分类 + 审核Excel生成）。

        Single-result-path architecture:
        - All variables initialized before any branch
        - execution_mode determines the path: "llm" or "rule_fallback"
        - Both paths produce a unified Stage4ExecutionResult
        - No code paths reference uninitialized variables
        """
        from models.competitor import RawDiscovery
        from models.keyword import CategoryKeyword
        from stages.stage4_filter import run as stage4_run
        from lib.llm_client import create_llm_client_from_env

        # ── Phase 1: Initialize ALL variables BEFORE any branch ──
        disc_data = manager.load_json(run_id, 3)
        if not disc_data:
            raise RuntimeError("Stage 3 discovery data not found")

        brief_data = manager.load_json(run_id, 1)
        category_name = ""
        if brief_data and "category" in brief_data:
            cat = brief_data["category"]
            category_name = cat.get("value", "") if isinstance(cat, dict) else str(cat)

        discoveries = []
        for dd in disc_data:
            kw = CategoryKeyword(
                keyword=dd.get("source_keyword", ""), keyword_type="",
                category_path=[], platform="app_store", language="zh-CN",
                rationale="", generated_from="", confidence="medium",
                generated_at=datetime.now(),
            )
            discoveries.append(RawDiscovery(
                app_name=dd["app_name"], app_id=dd["app_id"],
                platform=dd["platform"], category=dd.get("category", ""),
                developer=dd.get("developer", ""), icon_url="",
                snippet=dd.get("snippet", ""), source_keyword=kw,
                search_rank=dd.get("search_rank", 0),
                source_url=dd.get("source_url", ""),
                discovered_at=datetime.now(),
            ))

        features = brief_data.get("core_features", {}).get("value", []) if brief_data else []
        users = brief_data.get("target_users", {}).get("value", []) if brief_data else []
        refs = brief_data.get("reference_products", []) if brief_data else []

        # ── SINGLE initialization of all result-tracked variables ──
        successful_calls = 0
        failed_calls = 0
        llm_coverage = 0.0
        execution_mode = "unknown"
        fallback_reason = ""
        prov_dict = None
        review_rows = []
        funnel_text = ""
        valid_candidate_count = len(discoveries)
        llm_errors_list = []
        llm_client_info = {}
        stage4_result = None
        smoke_timeout = max(5, min(60, int(os.environ.get("LLM_SMOKE_TIMEOUT", "20"))))
        smoke_test_diag = {
            "attempted": False, "success": False, "duration_seconds": 0.0,
            "provider": "", "model": "", "error_type": "", "error_message": "",
            "timed_out": False,
        }

        self._emit(f"  Filtering {len(discoveries)} candidates...")
        llm = create_llm_client_from_env()
        sm = llm.semantic_mode
        failure_policy = os.environ.get("LLM_FAILURE_POLICY", "retry_then_rule_fallback")
        skip_smoke = os.environ.get("SKIP_LLM_SMOKE_TEST", "").lower() in ("true", "1")

        # ── Phase 2: Determine execution mode ──
        if sm.llm_available and not sm.fallback_used:
            execution_mode = "llm"
            self._emit(f"  LLM mode: {sm.llm_provider} (model={sm.llm_model})")

            # Smoke test for Claude CLI (one call can save 60+ slow calls)
            if failure_policy in ("retry_then_rule_fallback", "retry_then_fallback") \
               and not skip_smoke and len(discoveries) > 5:
                test_candidate = discoveries[0]
                self._emit(f"  Testing LLM with 1 candidate before full batch "
                           f"(timeout={smoke_timeout}s)...")

                smoke_result = self._run_llm_smoke_test(llm, test_candidate, smoke_timeout)
                smoke_test_diag = {
                    "attempted": smoke_result.attempted,
                    "success": smoke_result.success,
                    "duration_seconds": smoke_result.duration_seconds,
                    "provider": smoke_result.provider,
                    "model": smoke_result.model,
                    "error_type": smoke_result.error_type,
                    "error_message": smoke_result.error_message,
                    "timed_out": smoke_result.timed_out,
                }

                if smoke_result.success:
                    self._emit(f"  LLM smoke test OK ({smoke_result.duration_seconds:.1f}s) "
                               f"— continuing with LLM")
                else:
                    execution_mode = "rule_fallback"
                    if smoke_result.timed_out:
                        fallback_reason = "llm_smoke_test_timeout"
                        self._emit(f"  LLM smoke test timed out after {smoke_timeout}s "
                                   f"— switching to rule fallback")
                    else:
                        fallback_reason = f"llm_smoke_test_failed: {smoke_result.error_type}"
                        self._emit(f"  LLM smoke test failed ({smoke_result.error_type}) "
                                   f"— switching to rule fallback")
                    self._emit_heartbeat(4, "rule_fallback",
                                        f"Claude CLI检测{'超时' if smoke_result.timed_out else '失败'}，使用规则分类",
                                        processed=0, total=10)
        else:
            execution_mode = "rule_fallback"
            fallback_reason = "llm_unavailable"
            self._emit(f"  No LLM available ({sm.message}) — using rule fallback")

        # ── Phase 3: Execute exactly ONE path ──
        if execution_mode == "llm":
            self._emit(f"  Running LLM classification on {len(discoveries)} candidates...")
            result = stage4_run(ctx, discoveries, category_name, features, users, refs,
                                concept_brief=brief_data, llm_client=llm)
            prov_dict = result.to_dict()
            stats = prov_dict.get("stats", {})
            successful_calls = stats.get("successful_calls", 0)
            failed_calls = stats.get("failed_calls", 0)
            llm_coverage = stats.get("llm_coverage", 0.0)

            # Check if LLM completely failed — auto-switch to rule fallback
            if failed_calls > 0 and successful_calls == 0 and failure_policy != "fail":
                self._emit(f"  LLM failed all {failed_calls} calls — applying rule fallback")
                llm_diag = {
                    "fallback_reason": "llm_all_failed",
                    "successful_calls": successful_calls,
                    "failed_calls": failed_calls,
                    "errors": getattr(llm, 'last_errors', []),
                    "client_info": {
                        "provider": getattr(llm, 'provider', 'unknown'),
                        "model": getattr(llm, 'model_name', getattr(llm, 'model', 'unknown')),
                    },
                }
                stage4_result = self._run_stage4_rule_fallback(
                    discoveries, category_name, features, refs, brief_data, llm_diag)
                execution_mode = "rule_fallback"
            else:
                # LLM succeeded (at least partially) — use LLM result
                review_rows = result.generate_review_rows()
                funnel_text = result.funnel_summary()
                valid_candidate_count = result.valid_candidates
                llm_errors_list = getattr(llm, 'last_errors', [])
                if hasattr(llm, 'error_log') and llm.error_log:
                    llm_errors_list.extend(llm.error_log)
                stage4_result = Stage4ExecutionResult(
                    provisional=prov_dict,
                    review_rows=review_rows,
                    valid_candidate_count=valid_candidate_count,
                    funnel_summary=funnel_text,
                    semantic_mode=str(sm.mode),
                    decision_source="llm",
                    fallback_used=False,
                    llm_stats={"successful_calls": successful_calls, "failed_calls": failed_calls,
                              "llm_coverage": llm_coverage, "fallback_used": False},
                    llm_errors=[{"error": str(e)[:200]} for e in (llm_errors_list or [])][:5],
                    execution_mode="llm",
                    fallback_reason="",
                    data_integrity_ok=True,
                )

        if execution_mode == "rule_fallback" and stage4_result is None:
            # Build diagnostics from smoke test or LL unavailability
            llm_diag = {
                "fallback_reason": fallback_reason,
                "successful_calls": successful_calls,
                "failed_calls": failed_calls,
                "errors": [smoke_test_diag] if smoke_test_diag else [],
                "client_info": {
                    "provider": getattr(llm, 'provider', 'unknown'),
                    "model": getattr(llm, 'model_name', getattr(llm, 'model', 'unknown')),
                    "semantic_mode": str(getattr(llm, 'semantic_mode', 'unknown')),
                },
            }
            stage4_result = self._run_stage4_rule_fallback(
                discoveries, category_name, features, refs, brief_data, llm_diag)

        # ── Phase 4: Unified save & audit (single code path) ──
        if stage4_result is None:
            raise RuntimeError("Stage 4 produced no result — internal error")

        prov_dict = stage4_result.provisional
        review_rows = stage4_result.review_rows
        funnel_text = stage4_result.funnel_summary
        successful_calls = stage4_result.llm_stats.get("successful_calls", 0)
        failed_calls = stage4_result.llm_stats.get("failed_calls", 0)

        # Add LLM client info (never includes API keys)
        prov_dict["llm_client_info"] = {
            "provider": getattr(llm, 'provider', 'unknown'),
            "model": getattr(llm, 'model_name', getattr(llm, 'model', 'unknown')),
            "has_api_key": bool(getattr(llm, 'api_key', None)),
            "semantic_mode": str(getattr(llm, 'semantic_mode', 'unknown')),
            "timeout": getattr(llm, 'timeout', None),
        }

        # ── Data integrity validation ──
        rc = prov_dict.get("relation_counts", {})
        hard_rejected_count = len(prov_dict.get("hard_rejected", []))
        classified_sum = (rc.get("direct", 0) + rc.get("indirect", 0) +
                         rc.get("complementary", 0) + rc.get("unrelated", 0) +
                         rc.get("unverified", 0) + hard_rejected_count)
        unique_products = prov_dict.get("unique_products", prov_dict.get("unique_apps",
                          prov_dict.get("valid_candidates", len(discoveries))))
        integrity_ok = (unique_products == classified_sum)
        if not integrity_ok:
            self._emit(f"  ! DATA INTEGRITY FAILED: unique_products={unique_products}, sum={classified_sum}")
            prov_dict["data_integrity"] = {"check": "unique_products == sum of classifications",
                                           "unique_products": unique_products, "sum": classified_sum,
                                           "passed": False}
            raise RuntimeError(
                f"Stage 4 data integrity failed: {unique_products} unique products but only {classified_sum} classified. "
                f"direct={rc.get('direct',0)} indirect={rc.get('indirect',0)} "
                f"complementary={rc.get('complementary',0)} unrelated={rc.get('unrelated',0)} "
                f"unverified={rc.get('unverified',0)} hard_rejected={hard_rejected_count}"
            )

        # Save provisional JSON
        prov_path = self.base_dir / run_id / "04_provisional_competitors.json"
        with open(prov_path, "w", encoding="utf-8") as f:
            json.dump(prov_dict, f, ensure_ascii=False, indent=2)

        # Generate review Excel
        if review_rows:
            try:
                from lib.review_workbook import generate_review_workbook
                wb = generate_review_workbook(review_rows, run_id=run_id)
                xlsx_path = self.base_dir / run_id / "04_competitor_review.xlsx"
                wb.save(str(xlsx_path))
                self._emit(f"  Review Excel saved: {xlsx_path}")
            except ImportError:
                self._emit(f"  (openpyxl not available, skipping review Excel)")
        else:
            self._emit(f"  (No review rows generated — skipping Excel)")

        self._emit(f"  {funnel_text.split(chr(10))[0] if funnel_text else 'Stage 4 complete'}")

        audit_data = {
            "candidates": prov_dict.get("unique_products", prov_dict.get("valid_candidates", 0)),
            "execution_mode": stage4_result.execution_mode,
            "fallback_reason": stage4_result.fallback_reason,
            "fallback_used": stage4_result.fallback_used,
            "direct": rc.get("direct", 0),
            "indirect": rc.get("indirect", 0),
            "complementary": rc.get("complementary", 0),
            "unrelated": rc.get("unrelated", 0),
            "unverified": rc.get("unverified", 0),
            "data_integrity_passed": integrity_ok,
            "successful_llm_calls": successful_calls,
            "failed_llm_calls": failed_calls,
            "decision_source": stage4_result.decision_source,
        }
        self._audit(run_id, "stage4_provisional_complete", audit_data)

    def _execute_stage5(self, ctx: OrchCtx, run_id: str, state: WorkflowState) -> None:
        """阶段5：数据采集与合并。"""
        # 测试模式 + 夹具提供者 → 使用离线夹具
        if state.is_test_run and self._enrichment_provider is not None:
            self._emit(f"  [TEST FIXTURE] Using offline enrichment fixtures (NO network)")
            status = self._enrichment_provider(run_id, state)
            if status is None:
                raise RuntimeError("enrichment_provider returned None")
        else:
            from stages.stage5_enrich import run as stage5_run
            self._emit(f"  Enriching competitor data...")
            self._record_network_call("App Store (stage5_enrich)")
            status = stage5_run(ctx, run_id=run_id, allow_draft=False, dry_run=False)

        if status.get("error"):
            raise RuntimeError(status["error"])

        draft = status.get("draft", False)
        if draft:
            self._emit(f"  Stage 5 ran in draft mode (missing stage 4 review)")
        self._emit(f"  Competitors: {status.get('competitor_count', 0)}, "
                   f"Observations: {status.get('observation_count', 0)}")
        self._audit(run_id, "stage5_complete", status)

    def _execute_stage6(self, ctx: OrchCtx, run_id: str) -> None:
        """阶段6：动态竞品分类。"""
        from stages.stage6_classify import run as stage6_run

        self._emit(f"  Classifying competitors...")
        status = stage6_run(ctx, run_id=run_id, allow_draft=False, dry_run=False)

        if not isinstance(status, dict):
            raise RuntimeError(
                f"Stage 6 run() returned non-dict: {type(status).__name__}. "
                f"This is a bug in stage6_classify.run() — it must return a dict."
            )
        if status.get("error"):
            raise RuntimeError(status["error"])
        if status.get("dry_run"):
            self._emit(f"  Dry-run complete.")
            return
        self._emit(f"  Classified: {status.get('classified_count', 0)}")
        self._audit(run_id, "stage6_complete", status)

    def _execute_stage7(self, ctx: OrchCtx, run_id: str) -> None:
        """阶段7：核心竞品推荐。"""
        from stages.stage7_select import run as stage7_run

        self._emit(f"  Recommending core competitors...")
        status = stage7_run(ctx, run_id=run_id, count=3, allow_draft=False, dry_run=False)

        if status.get("error"):
            raise RuntimeError(status["error"])
        if status.get("dry_run"):
            self._emit(f"  Dry-run complete.")
            return
        self._emit(f"  Recommended: {status.get('recommended_count', 0)}")
        self._audit(run_id, "stage7_complete", status)

    def _execute_stage8(self, ctx: OrchCtx, run_id: str, state: WorkflowState) -> None:
        """阶段8：市场分析（含子步骤和门禁）。

        子步骤：
        1. define_market_scope → gate: market_scope_confirmation
        2. import_reports → gate: market_source_upload
        3. extract_evidence → auto_verify_market_evidence → gate: market_evidence_review
        4. analyze_market
        """
        from stages import stage8_market as s8

        # ── 前置门禁：Stage 7 必须已确认 ──
        core_path = self.base_dir / run_id / "07_core_competitors.json"
        if not core_path.exists():
            raise RuntimeError(
                "Stage 7 core competitors not confirmed. "
                "Run confirm-core before proceeding to Stage 8."
            )
        try:
            with open(core_path, "r", encoding="utf-8") as f:
                core = json.load(f)
        except Exception as e:
            raise RuntimeError(f"Failed to read 07_core_competitors.json: {e}")
        if not core.get("stage7_complete", False):
            raise RuntimeError(
                "Stage 7 core competitors not confirmed (stage7_complete=false). "
                "Run confirm-core before proceeding to Stage 8."
            )

        # Step 1: 定义市场范围
        scope_path = self.base_dir / run_id / "08_market_scope.json"
        scope_confirmed = False
        if scope_path.exists():
            try:
                with open(scope_path, "r", encoding="utf-8") as f:
                    scope = json.load(f)
                scope_confirmed = scope.get("confirmed", False)
            except Exception:
                pass

        if not scope_confirmed:
            self._emit(f"  Defining market scope...")
            result = s8.define_market_scope(run_id, allow_draft=False, dry_run=False)
            if result.get("error"):
                raise RuntimeError(result["error"])
            self._audit(run_id, "stage8_market_scope_defined", result)
            return

        # Step 2: 导入行业报告
        manifest_path = self.base_dir / run_id / "08_source_manifest.json"
        has_sources = manifest_path.exists()
        if has_sources:
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
                has_sources = len(manifest.get("sources", [])) > 0
            except Exception:
                has_sources = False

        if not has_sources:
            self._emit(f"  No market sources imported. Gate: market_source_upload")
            self._audit(run_id, "stage8_awaiting_sources", {})
            return

        # Step 3 + 3b + 4: 提取证据 → 自动验证 → 检查审核状态
        # ★ Use the shared method to eliminate duplicate logic
        review_mode = self.get_review_mode(run_id)
        evidence_path = self.base_dir / run_id / "08_market_evidence.jsonl"
        verify_ensured: dict = {}  # Always initialized

        if review_mode in ("exception_only", "autonomous"):
            verify_ensured = self._ensure_market_evidence_verified(run_id, review_mode)

            # If verification failed, don't proceed — let the gate handle it
            if verify_ensured.get("verification_failed"):
                verification_error = verify_ensured.get("verification_error", "unknown")
                self._emit(f"  ! Auto-verification failed: {verification_error}")
                self._audit(run_id, "stage8_verification_failed_in_execute", verify_ensured)
                state.workflow_status = STATUS_FAILED
                state.last_error = f"Auto-verification failed: {verification_error}"
                state.failed_stage = 8
                state.failed_step = "market_evidence_auto_verification"
                state.error_type = verify_ensured.get("verification_error_type", "VerificationError")
                state.error_traceback = verify_ensured.get("verification_traceback")
                state.retryable = True
                state.current_gate = None
                state.stage_statuses["8"] = "failed"
                return

        # ★ Always reload status after shared method
        s8s = self._load_stage8_status(run_id)

        s8_status = s8s.get("stage8_status", "")
        auto_verify_done = s8s.get("auto_verification_completed", False)
        auto_verify_pending = s8s.get("auto_verification_pending", False)
        verified_count = s8s.get("verified_evidence_count", 0)
        technical_complete = s8s.get("technical_complete", False)

        # If verification was just triggered, check whether it completed
        if verify_ensured.get("verification_run"):
            if (auto_verify_done and not auto_verify_pending
                    and s8_status in ("ready_for_analysis", "complete")
                    and verified_count > 0):
                # ★ Verification completed successfully — proceed to analyze_market
                self._emit(f"  [AUTO-VERIFY] Verification completed ({verified_count} verified) "
                           f"— proceeding to market analysis")
                self._audit(run_id, "stage8_verification_and_proceeding", {
                    "verify_result": verify_ensured.get("verify_result", {}),
                    "verified_count": verified_count})
                # Fall through to analyze_market below
            else:
                # Verification was triggered but has NOT completed yet — defer
                self._emit(f"  [AUTO-VERIFY] Verification triggered — will resume after gate check")
                self._audit(run_id, "stage8_verification_triggered", {
                    "verify_result": verify_ensured.get("verify_result", {})})
                return

        # If extraction was just triggered but verification hasn't run yet
        # (only return if verification is truly still pending, not already done)
        if verify_ensured.get("evidence_extracted") and not auto_verify_done:
            self._emit(f"  [AUTO-EXTRACT] Extraction triggered — status now: {s8_status}")
            self._audit(run_id, "stage8_extraction_triggered", {})
            return

        evidence_reviewed = s8_status in ("ready_for_analysis", "complete")

        if not evidence_reviewed:
            self._emit(f"  Market evidence needs review. Gate: market_evidence_review")
            self._audit(run_id, "stage8_awaiting_evidence_review", {})
            return

        # ★ Guard: if technical_complete is already true, skip re-analysis
        if technical_complete:
            self._emit(f"  Market analysis already technically complete — skipping re-analysis.")
            self._audit(run_id, "stage8_analysis_already_complete", {})
            return

        # Step 5: 执行市场分析
        self._emit(f"  Running market analysis...")
        try:
            result = s8.analyze_market(run_id, allow_draft=False, dry_run=False)
        except Exception as e:
            import traceback
            self._emit(f"  ! Market analysis error: {e}")
            self._handle_error(
                state,
                f"Stage 8 market analysis failed: {e}",
                failed_stage=8,
                failed_step="stage8_market_analysis",
                error_type=type(e).__name__,
                error_traceback=traceback.format_exc(),
            )
            self._save_state(state)
            return
        if result.get("error"):
            self._emit(f"  ! Market analysis returned error: {result['error']}")
            self._handle_error(
                state,
                f"Stage 8 market analysis error: {result['error']}",
                failed_stage=8,
                failed_step="stage8_market_analysis",
                error_type="MarketAnalysisError",
            )
            self._save_state(state)
            return
        self._emit(f"  Market analysis complete: {result.get('stage8_status', '?')}, "
                   f"claims={result.get('claims', 0)}")

        # ★ Reload status after analysis to verify technical_complete
        s8s = self._load_stage8_status(run_id)
        technical_complete = s8s.get("technical_complete", False)
        if not technical_complete:
            self._emit(f"  ! Market analysis completed but technical_complete is false — check artifacts")
            # This is a quality issue, not a hard failure — let the gate handle it
        self._audit(run_id, "stage8_analysis_complete", {
            "result": result, "technical_complete": technical_complete})

    def _load_stage8_status(self, run_id: str) -> dict:
        """Load and return the 08_stage_status.json for the given run.
        Returns empty dict on any failure — never throws.
        """
        status_path = self.base_dir / run_id / "08_stage_status.json"
        if not status_path.exists():
            return {}
        try:
            with open(status_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _stage9_prerequisite_error(self, run_id: str) -> Optional[str]:
        """Return an error when Stage 8 is not safe to consume."""
        run_dir = self.base_dir / run_id
        status_path = run_dir / "08_stage_status.json"
        verified_path = run_dir / "08_verified_market_evidence.jsonl"

        if not status_path.exists():
            return "Stage 9 blocked: 08_stage_status.json is missing"
        try:
            with open(status_path, "r", encoding="utf-8") as f:
                status = json.load(f)
        except Exception as e:
            return f"Stage 9 blocked: failed to read Stage 8 status: {e}"

        if status.get("auto_verification_pending", False):
            detail = status.get("last_verification_error", "auto-verification is still pending")
            return f"Stage 9 blocked: Stage 8 {detail}"
        if not status.get("auto_verification_completed", False):
            return "Stage 9 blocked: Stage 8 auto-verification has not completed"
        if not verified_path.exists():
            return "Stage 9 blocked: 08_verified_market_evidence.jsonl is missing"
        if status.get("verified_evidence_count", 0) <= 0:
            return "Stage 9 blocked: Stage 8 produced no verified market evidence"
        if not status.get("technical_complete", False):
            # Distinguish: verification done but analysis not run vs verification not done
            if status.get("auto_verification_completed", False) and not status.get("auto_verification_pending", False):
                return "Stage 9 blocked: Stage 8 market analysis is not technically complete"
            else:
                return "Stage 9 blocked: Stage 8 auto-verification has not completed"
        return None

    def _execute_stage9(self, ctx: OrchCtx, run_id: str) -> None:
        """阶段9：核心竞品深度分析。"""
        from stages.stage9_deep import run as stage9_run

        self._emit(f"  Running deep analysis...")
        status = stage9_run(ctx, run_id=run_id, allow_draft=False, dry_run=False)

        if status.get("error"):
            raise RuntimeError(status["error"])
        if status.get("dry_run"):
            self._emit(f"  Dry-run complete.")
            return
        self._emit(f"  Analyses: {status.get('analyses', 0)}, "
                   f"Claims: {status.get('claims', 0)}")
        self._audit(run_id, "stage9_complete", status)

    def _execute_stage10(self, ctx: OrchCtx, run_id: str, state: WorkflowState) -> None:
        """阶段10：报告生成与验证。

        合同验证逻辑：
        1. 调用 stage10_report.run() 获得返回值。
        2. 读取 10_stage_status.json 作为权威来源。
        3. 交叉验证返回值与状态文件的关键字段。
        4. 如果返回值缺少字段但状态文件明确通过，使用状态文件补全（记录 contract warning）。
        5. 如果两者矛盾，产生明确的 Stage10ContractError。
        """
        # 测试模式 + 夹具提供者 → 使用可注入的 stage10 provider
        if state.is_test_run and self._stage10_provider is not None:
            self._emit(f"  [TEST FIXTURE] Using injectable stage10 provider (NO network)")
            status = self._stage10_provider(run_id, state)
            if status is None:
                raise RuntimeError("stage10_provider returned None")
        else:
            from stages.stage10_report import run as stage10_run
            self._emit(f"  Generating report...")
            self._record_network_call("stage10_report generation")
            status = stage10_run(ctx, run_id=run_id, allow_draft=False, dry_run=False)

        if status.get("error"):
            raise RuntimeError(status["error"])
        if status.get("dry_run"):
            self._emit(f"  Dry-run complete.")
            return

        # ── 加载 10_stage_status.json 作为权威来源 ──
        s10_status_path = self.base_dir / run_id / "10_stage_status.json"
        s10_file = {}
        if s10_status_path.exists():
            try:
                with open(s10_status_path, "r", encoding="utf-8") as f:
                    s10_file = json.load(f)
            except Exception as e:
                self._emit(f"  ! Warning: Cannot read 10_stage_status.json: {e}")

        # ── 合同验证：核对关键字段 ──
        CONTRACT_FIELDS = [
            "stage10_complete", "stage10_status", "technical_complete",
            "report_structure_valid", "formal_complete", "final", "overall_pass",
        ]

        contract_warnings = []
        for field in CONTRACT_FIELDS:
            ret_val = status.get(field)
            file_val = s10_file.get(field)
            if ret_val is None and file_val is not None:
                # 返回值缺字段，用状态文件补全
                status[field] = file_val
                contract_warnings.append(
                    f"Field '{field}' missing from return value, "
                    f"using status file value: {file_val}"
                )
            elif ret_val is not None and file_val is not None and ret_val != file_val:
                # 返回值与状态文件矛盾
                contract_warnings.append(
                    f"FIELD MISMATCH '{field}': return={ret_val}, file={file_val}"
                )

        if contract_warnings:
            for w in contract_warnings:
                self._emit(f"  [CONTRACT WARNING] {w}")
            self._audit(run_id, "stage10_contract_warnings", {
                "warnings": contract_warnings,
                "status_keys": sorted(status.keys()),
                "file_keys": sorted(s10_file.keys()),
            })

        # ── 判断阶段是否成功 ──
        # 优先使用状态文件（权威来源），返回值用于补充和日志
        s10_complete_file = s10_file.get("stage10_complete", False)
        report_valid_file = s10_file.get("report_structure_valid", False)
        overall_pass_file = s10_file.get("overall_pass",
                                         s10_file.get("stage10_status") == "complete")

        s10_complete_ret = status.get("stage10_complete", False)
        report_valid_ret = status.get("report_structure_valid", False)
        overall_pass_ret = status.get("overall_pass", False)

        # 如果状态文件明确通过，即使返回值缺字段也视为成功
        if s10_complete_file and report_valid_file and overall_pass_file:
            # 状态文件明确通过 → 阶段10成功
            self._emit(f"  Stage 10 report generated successfully "
                       f"(status file: complete={s10_complete_file}, "
                       f"valid={report_valid_file}, pass={overall_pass_file})")
            if contract_warnings:
                self._emit(f"  (Return value contract issues were auto-resolved from status file)")
            self._emit(f"  Claims: {status.get('claims', s10_file.get('claim_count', 0))}")
            self._audit(run_id, "stage10_complete", {
                "return_status": {k: status.get(k) for k in CONTRACT_FIELDS},
                "file_status": {k: s10_file.get(k) for k in CONTRACT_FIELDS},
                "contract_warnings": contract_warnings,
            })
            return

        # 状态文件不存在或不通过，检查返回值
        if not s10_status_path.exists():
            # 状态文件不存在，只能依赖返回值
            if s10_complete_ret and report_valid_ret and overall_pass_ret:
                self._emit(f"  Stage 10 report generated (return value: pass). "
                           f"Warning: 10_stage_status.json not found.")
                self._audit(run_id, "stage10_complete", {
                    "warning": "10_stage_status.json missing, relying on return value",
                    "return_status": {k: status.get(k) for k in CONTRACT_FIELDS},
                })
                return

            if not s10_complete_ret:
                self._set_stage10_failure(state, run_id, status,
                    failed_step="stage10_report_generation",
                    error_type="Stage10IncompleteError",
                    message="Stage 10 report generation did not complete successfully.")
                return

            if s10_complete_ret and not report_valid_ret:
                self._set_stage10_failure(state, run_id, status,
                    failed_step="stage10_quality_gate",
                    error_type="StageQualityGateError",
                    message="Stage 10 quality gate failed: report structure invalid.")
                return

        # 状态文件存在但不通过 → 检查具体原因
        if not s10_complete_file:
            self._set_stage10_failure(state, run_id, status,
                failed_step="stage10_report_generation",
                error_type="Stage10IncompleteError",
                message="Stage 10 did not complete (per 10_stage_status.json).")
            return

        if s10_complete_file and not report_valid_file:
            self._set_stage10_failure(state, run_id, status,
                failed_step="stage10_quality_gate",
                error_type="StageQualityGateError",
                message="Stage 10 quality gate failed: report structure invalid (per 10_stage_status.json).")
            return

        # 兜底：状态文件和返回值都不明确 → 合同错误
        self._set_stage10_failure(state, run_id, status,
            failed_step="stage10_result_contract",
            error_type="Stage10ContractError",
            message="Stage 10 result contract could not be validated. "
                    "Both return value and status file are ambiguous.")

    def _set_stage10_failure(self, state: WorkflowState, run_id: str,
                             status: dict, *,
                             failed_step: str, error_type: str,
                             message: str) -> None:
        """统一设置阶段10失败状态。"""
        self._emit(f"  {message}")
        self._emit(f"  Stage 10 validation FAILED — entering failed state.")
        state.workflow_status = STATUS_FAILED
        state.failed_stage = 10
        state.failed_step = failed_step
        state.error_type = error_type
        state.last_error = status.get("error") or message
        state.retryable = True
        self._audit(run_id, "stage10_validation_failed", {
            "failed_step": failed_step,
            "error_type": error_type,
            "message": message,
            "return_status": {k: status.get(k) for k in
                ["stage10_status", "stage10_complete", "overall_pass",
                 "technical_complete", "formal_complete", "report_structure_valid",
                 "report_usable_for_final", "citation_integrity"]},
        })

    # ================================================================
    # 门禁检测
    # ================================================================

    def get_review_mode(self, run_id: str) -> str:
        """Read review_mode from agent_meta.json. Safe default: exception_only."""
        meta_path = self.base_dir / run_id / "agent_meta.json"
        if meta_path.exists():
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                mode = meta.get("review_mode", "exception_only")
                if mode in ("human", "exception_only", "autonomous"):
                    return mode
            except Exception:
                pass
        return "exception_only"

    def _gate_should_auto_review(self, run_id: str) -> bool:
        """Check if the current run should auto-review gates."""
        mode = self.get_review_mode(run_id)
        return mode in ("exception_only", "autonomous")

    def _gate_auto_skip_all(self, run_id: str) -> bool:
        """Check if ALL gates should be auto-skipped (autonomous mode)."""
        return self.get_review_mode(run_id) == "autonomous"

    def _detect_post_stage_gate(self, run_id: str, stage_num: int,
                                 state: WorkflowState) -> Optional[str]:
        """检测阶段后的门禁。返回门禁名称或 None。"""
        if stage_num == 4:
            return self._check_competitor_review_gate(run_id, state)

        if stage_num == 5:
            return self._check_optional_data_gate(run_id, state)

        if stage_num == 7:
            return self._check_core_competitor_gate(run_id, state)

        if stage_num == 8:
            return self._check_stage8_gates(run_id, state)

        if stage_num == 10:
            return self._check_final_validation(run_id, state)

        return None

    def _check_stage4_gate(self, run_id: str, state: WorkflowState) -> Optional[str]:
        """检查阶段4门禁：是否已完成人工审核。"""
        return self._check_competitor_review_gate(run_id, state)

    def _check_competitor_review_gate(self, run_id: str,
                                       state: WorkflowState) -> Optional[str]:
        """检测 competitor_review 门禁。

        human模式: 总是暂停等待人工审核。
        exception_only模式: 调用AutoReviewer，通过则自动继续，失败则创建异常暂停。
        autonomous模式: 自动决策，仅critical异常暂停。
        """
        from lib.exceptions import GateDecision

        filtered_path = self.base_dir / run_id / "04_filtered_competitors.json"
        review_xlsx = self.base_dir / run_id / "04_competitor_review.xlsx"
        provisional_path = self.base_dir / run_id / "04_provisional_competitors.json"

        # Already passed — filtered JSON exists and is ready
        if filtered_path.exists():
            try:
                with open(filtered_path, "r", encoding="utf-8") as f:
                    stage4 = json.load(f)
                if stage4.get("stage4_ready_for_stage5"):
                    if 4 not in state.completed_stages:
                        state.completed_stages.append(4)
                        state.stage_statuses["4"] = "completed"
                        state.progress_percent = 40
                    return None
            except Exception:
                pass

        # Check if stage 4 has been executed (has provisional data or review xlsx)
        has_stage4_output = review_xlsx.exists() or provisional_path.exists()
        if not has_stage4_output:
            return None  # Stage 4 not yet executed

        review_mode = self.get_review_mode(run_id)

        # ── HUMAN mode: always pause ──
        if review_mode == "human":
            return self._set_human_gate(run_id, state, GATE_COMPETITOR_REVIEW,
                "请审核竞品筛选结果，在Excel中填写 human_include 和 human_relation 列后运行 apply-review",
                f"python cli.py apply-review --run-id {run_id}",
                artifacts=[f"runs/{run_id}/04_competitor_review.xlsx"],
                actions=["apply-review", "workflow-status"],
                progress=38)

        # ── EXCEPTION_ONLY / AUTONOMOUS: auto-review ──
        self._emit(f"\n  [GATE] competitor_review — {review_mode}模式，执行自动审核...")
        self._emit_event("auto_review_started", f"Auto-reviewing competitor_review gate",
                         {"gate": "competitor_review", "review_mode": review_mode})

        # Load provisional data
        prov_data = None
        if provisional_path.exists():
            try:
                with open(provisional_path, "r", encoding="utf-8") as f:
                    prov_data = json.load(f)
            except Exception:
                pass

        # If review xlsx exists, try to parse and auto-apply it
        if review_xlsx.exists() and prov_data:
            try:
                decision = self._auto_apply_competitor_review(run_id, prov_data, review_mode)
            except Exception as e:
                self._emit(f"  ! Auto-review failed: {e}")
                decision = GateDecision(
                    gate=GATE_COMPETITOR_REVIEW, decision="exception",
                    confidence=0.0, reasons=[f"Auto-review error: {e}"],
                    proposed_action="human_review")

            self._emit_event("auto_review_completed",
                             f"Auto-review decision: {decision.decision} (confidence={decision.confidence:.2f})",
                             decision.to_dict())

            if decision.is_pass():
                self._emit(f"  [AUTO-PASS] competitor_review gate passed (confidence={decision.confidence:.2f})")
                self._emit_event("gate_auto_passed", "competitor_review auto-passed",
                                 {"gate": "competitor_review", "decision": decision.to_dict()})
                # Generate filtered JSON if not exists
                if not filtered_path.exists():
                    result = self._build_filtered_from_provisional(run_id, prov_data)
                    if result:
                        filtered_path.parent.mkdir(parents=True, exist_ok=True)
                        with open(filtered_path, "w", encoding="utf-8") as f:
                            json.dump(result, f, ensure_ascii=False, indent=2)
                # Mark stage 4 complete
                if 4 not in state.completed_stages:
                    state.completed_stages.append(4)
                    state.stage_statuses["4"] = "completed"
                    state.progress_percent = 40
                self._audit(run_id, "gate_auto_passed",
                           {"gate": "competitor_review", "review_mode": review_mode,
                            "confidence": decision.confidence})
                return None

            # Not passed — create exception
            return self._set_exception_gate(run_id, state, GATE_COMPETITOR_REVIEW,
                decision,
                f"runs/{run_id}/04_competitor_review.xlsx")

        # No review xlsx but has prov data — run AutoReviewer against prov data
        if prov_data and not review_xlsx.exists():
            # Always call AutoReviewer for exception_only/autonomous modes
            from services.auto_review import AutoReviewer
            reviewer = AutoReviewer(runs_base=str(self.base_dir))
            stage4_like = self._build_stage4_like_from_provisional(run_id, prov_data)
            decision = reviewer.review_competitor_review(run_id, stage4_like) if stage4_like else None

            if decision and decision.is_pass():
                self._emit(f"  [AUTO-PASS] AutoReviewer passed provisional data (confidence={decision.confidence:.2f})")
                self._emit_event("gate_auto_passed", "competitor_review auto-passed (provisional)",
                               {"gate": "competitor_review", "decision": decision.to_dict()})
                if 4 not in state.completed_stages:
                    state.completed_stages.append(4)
                    state.stage_statuses["4"] = "completed"
                    state.progress_percent = 40
                self._audit(run_id, "gate_auto_passed_provisional",
                           {"review_mode": review_mode, "confidence": decision.confidence,
                            "decision_source": prov_data.get("decision_source", "")})
                # Generate filtered JSON
                result = self._build_filtered_from_provisional(run_id, prov_data)
                if result:
                    filtered_path = self.base_dir / run_id / "04_filtered_competitors.json"
                    filtered_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(filtered_path, "w", encoding="utf-8") as f:
                        json.dump(result, f, ensure_ascii=False, indent=2)
                return None

            # AutoReviewer created exception — set exception gate
            if decision:
                return self._set_exception_gate(run_id, state, GATE_COMPETITOR_REVIEW,
                    decision,
                    f"runs/{run_id}/04_competitor_review.xlsx")

        # Default: need human review — also create exception
        from lib.exceptions import create_exception, ExceptionManager
        exc = create_exception(
            run_id=run_id, stage=4, gate=GATE_COMPETITOR_REVIEW,
            code="competitor_review_required", severity="warning",
            title="需要审核竞品筛选结果",
            reason=f"自动审核无法通过（{review_mode}模式），需要人工审核竞品分类结果。",
            evidence_refs=[f"runs/{run_id}/04_competitor_review.xlsx",
                          f"runs/{run_id}/04_provisional_competitors.json"],
            proposed_decision="human_review",
        )
        exc_mgr2 = ExceptionManager(str(self.base_dir))
        exc_mgr2.add(run_id, exc)
        return self._set_human_gate(run_id, state, GATE_COMPETITOR_REVIEW,
            f"自动审核无法通过（{review_mode}模式），需要人工审核",
            f"python cli.py apply-review --run-id {run_id}",
            artifacts=[f"runs/{run_id}/04_competitor_review.xlsx"],
            actions=["apply-review", "workflow-status"],
            progress=38)

    def _try_auto_pass_from_provisional(self, run_id: str,
                                         prov_data: dict) -> bool:
        """Try to auto-pass stage 4 based on provisional data.

        Only auto-passes if there are classified direct competitors >= 3.
        If LLM hasn't classified anything, returns False (needs human review).
        """
        # Check actual data format
        if "buckets" in prov_data:
            buckets = prov_data["buckets"]
            direct = buckets.get("direct", [])
        else:
            direct = prov_data.get("llm_direct_candidates", [])
        if isinstance(direct, int): direct = []

        if len(direct) < 3:
            return False

        # Generate filtered JSON
        result = self._build_filtered_from_provisional(run_id, prov_data)
        if result and result.get("stage4_ready_for_stage5"):
            filtered_path = self.base_dir / run_id / "04_filtered_competitors.json"
            with open(filtered_path, "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
            return True
        return False

    def _build_filtered_from_provisional(self, run_id: str,
                                          prov_data: dict) -> dict | None:
        """Build 04_filtered_competitors.json from provisional stage 4 output.

        Handles both 'buckets' format (old tests) and the actual provisional format
        with llm_direct_candidates, llm_indirect_candidates, etc.
        """
        from datetime import datetime

        # Actual stage 4 format: llm_direct_candidates, llm_indirect_candidates, etc.
        # Legacy/test format: buckets.direct, buckets.indirect, etc.
        if "buckets" in prov_data:
            buckets = prov_data["buckets"]
            direct = buckets.get("direct", [])
            indirect = buckets.get("indirect", [])
            complementary = buckets.get("complementary", [])
            excluded = buckets.get("excluded", [])
            pending = buckets.get("pending", [])
        else:
            direct = prov_data.get("llm_direct_candidates", [])
            indirect = prov_data.get("llm_indirect_candidates", [])
            complementary = prov_data.get("llm_complementary_candidates", [])
            excluded = prov_data.get("llm_unrelated_candidates", [])
            pending = prov_data.get("unverified_pending", [])

        if isinstance(direct, int): direct = []
        if isinstance(indirect, int): indirect = []
        if isinstance(complementary, int): complementary = []
        if isinstance(excluded, int): excluded = []
        if isinstance(pending, int): pending = []

        focus = []
        watch = []
        complement = []
        auto_excluded = []

        for item in direct:
            entry = self._provisional_to_pool_entry(item, "direct", "direct_competitor")
            if entry: focus.append(entry)
        for item in indirect:
            entry = self._provisional_to_pool_entry(item, "indirect", "indirect_competitor")
            if entry: watch.append(entry)
        for item in complementary:
            entry = self._provisional_to_pool_entry(item, "complementary", "complementary")
            if entry: complement.append(entry)
        for item in excluded:
            entry = self._provisional_to_pool_entry(item, "unrelated", "auto_excluded")
            if entry: auto_excluded.append(entry)

        total = len(focus) + len(watch) + len(complement) + len(auto_excluded) + len(pending)
        candidates = prov_data.get("valid_candidates", prov_data.get("total_candidates", total))
        if not total:
            total = candidates or 0

        # In rule_fallback mode, unverified pending candidates are expected
        # and should not block stage5 progression
        is_fallback = prov_data.get("decision_source") == "rule_fallback" or \
            prov_data.get("rule_fallback_applied", False) or \
            prov_data.get("fallback_used", False)

        if is_fallback:
            ready = len(focus) >= 3  # Only need 3+ direct competitors
        else:
            ready = len(focus) >= 3 and len(pending) == 0

        return {
            "generated_at": datetime.now().isoformat(), "run_id": run_id,
            "total_candidates": total or candidates or 0,
            "human_reviewed_count": len(focus) + len(watch) + len(complement),
            "llm_auto_classified_count": len(direct) + len(indirect) + len(complementary) + len(excluded),
            "pending_human_review_count": len(pending),
            "pending_long_tail": 0,
            "pending_key_candidates": len(pending),
            "pending_direct": 0,
            "pending_reference_products": 0,
            "partial_invalid_count": 0,
            "human_overrides": 0,
            "pools": {
                "focus": focus, "watch": watch, "complement": complement,
                "auto_excluded": auto_excluded, "pending": pending,
            },
            "stage4_complete": ready,
            "stage4_full_review_complete": len(pending) == 0,
            "stage4_ready_for_stage5": ready,
            "stage4_status": "complete" if ready else "provisional",
            "final": ready,
        }

    def _provisional_to_pool_entry(self, item: dict, relation: str,
                                    product_type: str) -> dict | None:
        """Convert a provisional competitor item to a pool entry."""
        if isinstance(item, str):
            return {"app_name": item, "app_id": item, "decision_source": "auto_review",
                    "human_relation": relation, "human_product_type": product_type}
        if not isinstance(item, dict):
            return None
        return {
            "app_id": item.get("app_id", item.get("id", "")),
            "platform": item.get("platform", "app_store"),
            "app_name": item.get("app_name", item.get("name", "")),
            "developer": item.get("developer", ""),
            "human_relation": relation,
            "human_product_type": product_type,
            "provisional_score": item.get("score", item.get("relevance", 0)),
            "decision_source": "auto_review",
            "review_mode": self.get_review_mode(run_id=""),
            "review_confidence": item.get("confidence", 0.5),
        }

    def _auto_apply_competitor_review(self, run_id: str, prov_data: dict,
                                       review_mode: str) -> "GateDecision":
        """Use AutoReviewer to evaluate stage 4 data and auto-apply if possible."""
        from lib.exceptions import GateDecision

        # Build stage4-like data from provisional + review xlsx
        stage4_like = self._build_stage4_like_from_provisional(run_id, prov_data)
        if not stage4_like:
            return GateDecision(
                gate=GATE_COMPETITOR_REVIEW, decision="exception",
                confidence=0.0, reasons=["Cannot parse provisional data"],
                proposed_action="human_review")

        from services.auto_review import AutoReviewer
        reviewer = AutoReviewer(runs_base=str(self.base_dir))
        return reviewer.review_competitor_review(run_id, stage4_like)

    def _build_stage4_like_from_provisional(self, run_id: str,
                                             prov_data: dict) -> dict | None:
        """Build an AutoReviewer-compatible stage4 structure from provisional data.

        Handles both legacy 'buckets' format and actual stage 4 format.
        """
        if "buckets" in prov_data:
            buckets = prov_data["buckets"]
            direct = buckets.get("direct", [])
            indirect = buckets.get("indirect", [])
            complementary = buckets.get("complementary", [])
            excluded = buckets.get("excluded", [])
            pending = buckets.get("pending", [])
        else:
            direct = prov_data.get("llm_direct_candidates", [])
            indirect = prov_data.get("llm_indirect_candidates", [])
            complementary = prov_data.get("llm_complementary_candidates", [])
            excluded = prov_data.get("llm_unrelated_candidates", [])
            pending = prov_data.get("unverified_pending", [])

        if isinstance(direct, int): direct = []
        if isinstance(indirect, int): indirect = []
        if isinstance(complementary, int): complementary = []
        if isinstance(excluded, int): excluded = []
        if isinstance(pending, int): pending = []

        def _to_entry(item, rel, pt):
            if isinstance(item, str):
                return {"app_id": item, "app_name": item, "decision_source": "auto_review",
                        "human_relation": rel, "human_product_type": pt}
            if isinstance(item, dict):
                return {
                    "app_id": item.get("app_id", item.get("id", "")),
                    "app_name": item.get("app_name", item.get("name", "")),
                    "developer": item.get("developer", ""),
                    "decision_source": "auto_review",
                    "human_relation": rel,
                    "human_product_type": pt,
                    "provisional_score": item.get("score", item.get("relevance", 0)),
                }
            return None

        focus = [_to_entry(d, "direct", "direct_competitor") for d in direct]
        focus = [f for f in focus if f]
        watch = [_to_entry(d, "indirect", "indirect_competitor") for d in indirect]
        watch = [w for w in watch if w]
        comp = [_to_entry(d, "complementary", "complementary") for d in complementary]
        comp = [c for c in comp if c]

        # COUNTING PRIORITY (fix for "0 candidates" bug):
        # 1. total_candidates  2. valid_candidates  3. stats.valid_candidates
        # 4. unique_apps  5. stats.unique_apps  6. pool sum
        stats = prov_data.get("stats", {})
        candidates = (
            prov_data.get("total_candidates") or
            prov_data.get("valid_candidates") or
            stats.get("valid_candidates") or
            prov_data.get("unique_apps") or
            stats.get("unique_apps") or
            (len(focus) + len(watch) + len(comp) + len(pending)) or 0
        )

        # Extract LLM failure info for diagnostics
        llm_stats = {
            "successful_calls": stats.get("successful_calls", 0),
            "failed_calls": stats.get("failed_calls", 0),
            "llm_coverage": stats.get("llm_coverage", 0.0),
            "semantic_mode": prov_data.get("semantic_mode", "unknown"),
        }
        llm_errors = prov_data.get("llm_errors", stats.get("llm_errors", []))
        if isinstance(llm_errors, list) and llm_errors:
            llm_stats["error_samples"] = llm_errors[:5]

        return {
            "total_candidates": candidates,
            "valid_candidates": prov_data.get("valid_candidates", candidates),
            "unique_apps": prov_data.get("unique_apps", stats.get("unique_apps", 0)),
            "human_reviewed_count": len(focus),
            "llm_auto_classified_count": len(watch) + len(comp),
            "pending_human_review_count": len(pending),
            "pending_key_candidates": len(pending),
            "pending_direct": 0,
            "pools": {
                "focus": focus, "watch": watch, "complement": comp,
                "auto_excluded": [], "pending": pending,
            },
            "stage4_ready_for_stage5": len(focus) >= 3 and len(pending) == 0,
            "llm_stats": llm_stats,
            "data_integrity": prov_data.get("data_integrity", {}),
            "needs_human_review": prov_data.get("needs_human_review", False),
            # Pass through rule_fallback info so AutoReviewer can detect it
            "decision_source": prov_data.get("decision_source", ""),
            "fallback_used": prov_data.get("fallback_used", False) or prov_data.get("rule_fallback_applied", False),
            "rule_fallback_applied": prov_data.get("rule_fallback_applied", False),
            "reference_products": prov_data.get("reference_products", []),
        }

    def _set_human_gate(self, run_id: str, state: WorkflowState,
                         gate: str, action: str, command: str,
                         artifacts: list[str] | None = None,
                         actions: list[str] | None = None,
                         progress: int = 38) -> str:
        """Set the workflow to awaiting_human at a gate."""
        state.workflow_status = STATUS_AWAITING_HUMAN
        state.current_gate = gate
        state.progress_percent = progress
        state.next_action = action
        state.next_command = command
        state.required_artifacts = artifacts or []
        state.allowed_actions = actions or ["workflow-status"]
        # ── Record timing transition ──
        now_ts = datetime.now().isoformat()
        timing = state.to_dict().get("timing", {})
        timing["execution_stopped_at"] = now_ts
        timing["waiting_started_at"] = now_ts
        state.timing = timing
        self._emit(f"\n  [GATE] {gate} — 等待人工处理")
        self._emit(f"  Next: {command}")
        self._emit_heartbeat(0, "awaiting_human",
                            f"等待处理: {gate}",
                            processed=state.progress_percent // 10,
                            total=10)
        return gate

    def _set_exception_gate(self, run_id: str, state: WorkflowState,
                             gate: str, decision: "GateDecision",
                             review_file: str = "") -> str:
        """Set the workflow to awaiting_human due to an auto-review exception.

        Uses STABLE dedup key: run_id + stage + gate + root_cause_code.
        AutoReviewer already created the specific exception — we don't duplicate it.
        Uses GATE_ACTION_MAP for gate-specific commands and actions.

        ★ Consistency guard: if no open exception exists for this gate, create one
          to ensure workflow_state.json and workflow_exceptions.json are in sync.
        """
        # ── Consistency check: ensure at least one open exception exists ──
        try:
            from lib.exceptions import ExceptionManager as _EM_CONSISTENCY
            _em = _EM_CONSISTENCY(str(self.base_dir))
            open_exc = [e for e in _em.load(run_id)
                       if e.status == "open" and e.gate == gate]
            if not open_exc and decision.decision == "exception":
                # No open exception for this gate — create a fallback
                from lib.exceptions import create_exception as _create_exc
                fallback = _create_exc(
                    run_id=run_id, stage=8, gate=gate,
                    code="auto_review_blocked",
                    severity="warning",
                    title=f"Auto-review blocked at {gate}",
                    reason="; ".join(decision.reasons[:5]) if decision.reasons else "Coverage threshold not met",
                    proposed_decision="human_review",
                )
                _em.add(run_id, fallback)
                self._emit(f"  [CONSISTENCY] Created fallback exception {fallback.exception_id} for {gate}")
        except Exception:
            pass  # Best-effort; don't block the gate

        # AutoReviewer already created the specific exception.
        # Just set the gate state; don't create another exception.
        gate_info = GATE_ACTION_MAP.get(gate, {})
        state.workflow_status = STATUS_AWAITING_HUMAN
        state.current_gate = gate
        stage_num = 4 if gate == GATE_COMPETITOR_REVIEW else (
            7 if gate == GATE_CORE_COMPETITOR_CONFIRMATION else 8)
        # Progress by gate for precise tracking
        _GATE_PROGRESS = {
            GATE_COMPETITOR_REVIEW: 38,
            GATE_OPTIONAL_EXTERNAL_DATA: 48,
            GATE_CORE_COMPETITOR_CONFIRMATION: 68,
            GATE_MARKET_SCOPE_CONFIRMATION: 72,
            GATE_MARKET_SOURCE_UPLOAD: 75,
            GATE_MARKET_EVIDENCE_REVIEW: 78,
        }
        state.progress_percent = _GATE_PROGRESS.get(gate, 38 if gate == GATE_COMPETITOR_REVIEW else (
            68 if gate == GATE_CORE_COMPETITOR_CONFIRMATION else 72))
        state.next_action = f"自动审核未通过（confidence={decision.confidence:.2f}）。{'; '.join(decision.reasons[:3])}"
        state.next_command = gate_info.get("command_template",
            f"python cli.py apply-review --run-id {run_id}").format(run_id=run_id)
        if review_file:
            if review_file.startswith("runs/"):
                state.required_artifacts = [review_file]
            else:
                state.required_artifacts = [f"runs/{run_id}/{review_file}"]
        elif gate_info.get("review_file"):
            rf = gate_info["review_file"]
            state.required_artifacts = [f"runs/{run_id}/{rf}"]
        else:
            state.required_artifacts = []
        state.allowed_actions = gate_info.get("allowed_actions",
            ["apply-review", "retry-stage", "workflow-status"])
        # ── Record timing transition ──
        now_ts = datetime.now().isoformat()
        if not state.timing:
            state.timing = {}
        state.timing["execution_stopped_at"] = now_ts
        state.timing["waiting_started_at"] = now_ts
        self._emit(f"\n  [GATE] {gate} — 自动审核创建异常（confidence={decision.confidence:.2f}）")
        self._emit_heartbeat(0, "awaiting_exception",
                            f"异常等待: {gate} | {'; '.join(decision.reasons[:2])}",
                            processed=state.progress_percent // 10,
                            total=10)
        return gate

    def _check_optional_data_gate(self, run_id: str,
                                   state: WorkflowState) -> Optional[str]:
        """检测 optional_external_data 门禁。

        exception_only/autonomous: auto-skip with data gap record if no data.
        human: always pause.
        """
        imports_dir = self.base_dir / run_id / "05_raw_imports"
        qimai_dir = self.base_dir / run_id / "05_qimai_input"
        skip_path = self.base_dir / run_id / "05_skip_optional_data.json"

        has_imports = (imports_dir.exists() and any(imports_dir.iterdir())) or \
                      (qimai_dir.exists() and any(qimai_dir.iterdir()))
        has_skip = skip_path.exists()

        if has_imports or has_skip:
            return None

        review_mode = self.get_review_mode(run_id)

        # exception_only / autonomous: auto-skip with data gap
        if review_mode in ("exception_only", "autonomous"):
            self._emit(f"\n  [GATE] optional_external_data — {review_mode}模式，自动跳过（记录data gap）")
            skip_data = {
                "skipped_at": datetime.now().isoformat(),
                "reason": f"Auto-skipped in {review_mode} mode — no external data provided",
                "run_id": run_id,
                "review_mode": review_mode,
            }
            skip_path.parent.mkdir(parents=True, exist_ok=True)
            with open(skip_path, "w", encoding="utf-8") as f:
                json.dump(skip_data, f, ensure_ascii=False, indent=2)
            self._audit(run_id, "optional_data_auto_skipped",
                       {"review_mode": review_mode, "data_gap": True})
            self._emit_event("gate_auto_passed", "optional_external_data auto-skipped",
                           {"gate": "optional_external_data", "review_mode": review_mode})
            return None

        # human mode: pause
        state.workflow_status = STATUS_AWAITING_OPTIONAL_DATA
        state.current_gate = GATE_OPTIONAL_EXTERNAL_DATA
        state.progress_percent = 48
        state.next_action = ("可上传七麦、AppGrowing、易观、艾瑞、百度指数数据以提高数据质量，"
                             "也可以明确跳过（数据缺失将如实标注为未采集）")
        state.next_command = (f"上传数据: python cli.py import-data --run-id {run_id} --source <SOURCE> --file <FILE>\n"
                              f"跳过: python cli.py workflow-skip-optional-data --run-id {run_id} --reason \"原因\"")
        state.required_artifacts = []
        state.allowed_actions = ["import-data", "workflow-skip-optional-data", "workflow-status"]
        self._emit(f"\n  [GATE] optional_external_data — 可选外部数据导入")
        self._emit(f"  可上传外部数据或跳过")
        return GATE_OPTIONAL_EXTERNAL_DATA

    def _check_core_competitor_gate(self, run_id: str,
                                     state: WorkflowState) -> Optional[str]:
        """检测 core_competitor_confirmation 门禁。

        门禁逻辑：
        - 07_core_competitors.json 存在且 stage7_complete=true → 门禁通过
        - 07_core_competitors.json 存在但 stage7_complete=false → 门禁激活
        - 07_core_competitors.json 不存在，但推荐文件存在 → 门禁激活
        - 推荐文件也不存在 → 还未运行阶段7，不触发门禁

        exception_only/autonomous: auto-review → auto-confirm if passed.
        """
        core_path = self.base_dir / run_id / "07_core_competitors.json"
        recs_path = self.base_dir / run_id / "07_core_recommendations.json"
        review_path = self.base_dir / run_id / "07_core_review.xlsx"

        if core_path.exists():
            try:
                with open(core_path, "r", encoding="utf-8") as f:
                    core = json.load(f)
            except Exception:
                return None

            s7_complete = core.get("stage7_complete", False)
            if s7_complete:
                return None
            # 文件存在但 stage7_complete=false → 门禁激活
        else:
            # 正式确认文件不存在 — 检查是否有推荐文件
            has_recommendations = recs_path.exists() or review_path.exists()
            if not has_recommendations:
                # 还未运行阶段7，不触发门禁
                return None
            # 推荐文件已存在但未确认 → 门禁激活

        # 推荐已生成但未确认
        review_mode = self.get_review_mode(run_id)
        if review_mode in ("exception_only", "autonomous"):
            # Try auto-review for core competitor confirmation
            from services.auto_review import AutoReviewer
            reviewer = AutoReviewer(runs_base=str(self.base_dir))
            self._audit(run_id, "core_competitor_auto_review_started",
                       {"gate": "core_competitor_confirmation", "review_mode": review_mode})
            decision = reviewer.review_core_competitor(run_id)
            self._emit(f"\n  [GATE] core_competitor_confirmation — {review_mode}模式，自动审核")
            self._emit(f"  Decision: {decision.decision}, confidence={decision.confidence:.2f}")
            if decision.reasons:
                for r in decision.reasons[:5]:
                    self._emit(f"    - {r}")

            if decision.is_pass():
                self._emit(f"  [AUTO-PASS] core_competitor_confirmation passed — auto-confirming")
                self._audit(run_id, "core_competitor_auto_review_passed",
                           {"gate": "core_competitor_confirmation", "review_mode": review_mode,
                            "confidence": decision.confidence})

                # ── Auto-confirm: generate 07_core_competitors.json ──
                try:
                    from services.stage7_artifact_service import Stage7ArtifactService
                    svc = Stage7ArtifactService(runs_base=str(self.base_dir))
                    confirmed = svc.confirm_recommendations(
                        run_id, confirmation_source="auto_review",
                        review_mode=review_mode)
                    svc.persist_core_competitors(run_id, confirmed)
                    svc.update_stage_status(run_id, stage7_complete=True,
                                           confirmation_source="auto_review",
                                           status="complete")
                    self._emit(f"  [AUTO-CONFIRM] 07_core_competitors.json generated "
                              f"({confirmed['count']} competitors, source=auto_review)")
                    self._audit(run_id, "core_competitors_auto_confirmed",
                               {"count": confirmed["count"],
                                "confirmation_source": "auto_review",
                                "review_mode": review_mode})
                except Exception as e:
                    self._emit(f"  ! Auto-confirm failed: {e}")
                    self._audit(run_id, "core_competitor_auto_confirm_error",
                               {"error": str(e)})
                    return self._set_exception_gate(run_id, state,
                        GATE_CORE_COMPETITOR_CONFIRMATION, decision,
                        "07_core_review.xlsx")

                # Mark stage 7 complete and clear all gate flags
                if 7 not in state.completed_stages:
                    state.completed_stages.append(7)
                state.stage_statuses["7"] = "completed"
                state.progress_percent = 70
                state.current_gate = None
                state.workflow_status = STATUS_RUNNING
                state.not_for_final_report = False
                state.next_action = ""
                state.next_command = ""
                state.required_artifacts = []
                state.allowed_actions = []

                # ── Resolve stale gate exceptions ──
                from lib.exceptions import ExceptionManager as EM2
                em = EM2(str(self.base_dir))
                resolved_count = em.resolve_gate_exceptions(
                    run_id, GATE_CORE_COMPETITOR_CONFIRMATION,
                    resolution="Superseded by successful automatic re-evaluation",
                    resolved_by="auto_reviewer")
                if resolved_count > 0:
                    self._emit(f"  [AUTO-RESOLVE] Closed {resolved_count} stale "
                              f"exception(s) for {GATE_CORE_COMPETITOR_CONFIRMATION}")
                    self._audit(run_id, "stale_exceptions_resolved", {
                        "gate": GATE_CORE_COMPETITOR_CONFIRMATION,
                        "resolved_count": resolved_count,
                    })

                self._audit(run_id, "gate_auto_passed",
                           {"gate": "core_competitor_confirmation",
                            "review_mode": review_mode,
                            "confidence": decision.confidence})
                self._audit(run_id, "workflow_resumed",
                           {"from_stage": 7, "to_stage": 8})
                self._emit_event("gate_auto_passed",
                                "core_competitor_confirmation auto-passed and confirmed",
                                {"gate": "core_competitor_confirmation",
                                 "decision": decision.to_dict()})
                return None
            else:
                return self._set_exception_gate(run_id, state, GATE_CORE_COMPETITOR_CONFIRMATION,
                    decision, "07_core_review.xlsx")

        return self._set_human_gate(run_id, state, GATE_CORE_COMPETITOR_CONFIRMATION,
            "请确认3至5个核心竞品，在审核Excel中填写确认信息",
            f"python cli.py confirm-core --run-id {run_id} --file runs/{run_id}/07_core_review.xlsx",
            artifacts=[f"runs/{run_id}/07_core_review.xlsx"],
            actions=["confirm-core", "workflow-status"],
            progress=68)

    # ================================================================
    #  共享方法：市场证据提取 + 自动验证
    # ================================================================

    def _ensure_market_evidence_verified(self, run_id: str,
                                          review_mode: str) -> dict:
        """确保市场证据已提取并自动验证（单一入口，消除重复逻辑）。

        调用链：
        1. 读取最新状态
        2. 必要时执行 extract_evidence → 重新读取状态
        3. 必要时执行 auto_verify_market_evidence → 重新读取状态
        4. 返回最新状态和验证结果

        所有 Stage 8 入口 (_execute_stage8, _check_stage8_gates) 必须调用此方法。
        """
        result: dict = {"evidence_extracted": False, "verification_run": False,
                        "verify_result": None}
        evidence_path = self.base_dir / run_id / "08_market_evidence.jsonl"
        status_path = self.base_dir / run_id / "08_stage_status.json"
        max_retries = 2
        retry_delay = 1.0

        def _load_status() -> dict:
            if not status_path.exists():
                return {}
            try:
                with open(status_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return {}

        # ── Step 1: Read initial status ──
        status = _load_status()
        s8s = status.get("stage8_status", "")
        already_extracted = s8s in (
            "extraction_complete", "awaiting_evidence_review",
            "ready_for_analysis", "complete")

        # ── Step 2: Extract evidence if needed ──
        if not evidence_path.exists() and not already_extracted:
            self._emit(f"\n  [AUTO-EXTRACT] Extracting market evidence...")
            try:
                from stages import stage8_market as s8
                extract_result = s8.extract_evidence(run_id, rebuild=False)
                self._emit(f"  Evidence extracted: {extract_result.get('evidence_count', 0)} items, "
                          f"{extract_result.get('successful_sources', 0)}/{extract_result.get('source_count', 0)} sources")
                self._audit(run_id, "market_evidence_auto_extracted", extract_result)
                result["evidence_extracted"] = True
                result["extract_result"] = extract_result

                # ★ CRITICAL: reload status after extraction
                # extract_evidence writes auto_verification_pending=true
                status = _load_status()
            except Exception as e:
                self._emit(f"  ! Evidence extraction error: {e}")
                result["extraction_error"] = str(e)
                result["extraction_error_type"] = type(e).__name__
                return result

        # ── Step 3: Auto-verify if pending ──
        if not evidence_path.exists():
            return result

        # ★ ALWAYS reload status before checking — never use stale cache
        status = _load_status()
        auto_verify_pending = status.get("auto_verification_pending", False)
        auto_verify_done = status.get("auto_verification_completed", False)

        if auto_verify_pending and not auto_verify_done:
            self._emit(f"\n  [AUTO-VERIFY] Running market evidence auto-verification ({review_mode} mode)...")
            self._emit_event("market_evidence_verification_started",
                           "Starting auto-verification of market evidence",
                           {"run_id": run_id, "review_mode": review_mode})

            last_error = None
            last_traceback = None
            non_retryable_errors = (
                AttributeError, NameError, TypeError, SyntaxError,
                ImportError, ModuleNotFoundError, AssertionError,
            )
            for attempt in range(1, max_retries + 1):
                try:
                    from services.market_evidence_verifier import MarketEvidenceVerifier
                    verifier = MarketEvidenceVerifier(
                        runs_base=str(self.base_dir),
                        db_path=str(self.base_dir / "rag_index.db")
                    )
                    if self._event_callback:
                        verifier.set_event_callback(
                            lambda evt, msg, data: self._emit_event(evt, msg, data)
                        )
                    verify_result = verifier.auto_verify(run_id, rebuild_rag=True, skip_llm=False)
                    self._emit(f"  Auto-verification: {verify_result.get('verified_evidence_count', 0)}✓ "
                              f"{verify_result.get('rejected_evidence_count', 0)}✗ "
                              f"{verify_result.get('unreviewed_evidence_count', 0)}? "
                              f"{verify_result.get('rag_document_count', 0)} RAG docs, "
                              f"{verify_result.get('rag_chunk_count', 0)} chunks")
                    self._emit_event("market_evidence_verification_completed",
                                   "Market evidence auto-verification complete",
                                   verify_result)
                    self._audit(run_id, "stage8_auto_verification_complete", verify_result)
                    result["verification_run"] = True
                    result["verify_result"] = verify_result

                    # ★ Reload status after verification
                    status = _load_status()
                    break
                except Exception as e:
                    last_error = e
                    self._emit(f"  ! Auto-verification error (attempt {attempt}/{max_retries}): {e}")
                    import traceback
                    tb = traceback.format_exc()
                    last_traceback = tb
                    retryable_error = not isinstance(e, non_retryable_errors)
                    self._emit_event("market_evidence_verification_failed",
                                   f"Auto-verification failed (attempt {attempt}/{max_retries}): {e}",
                                   {"error": str(e), "error_type": type(e).__name__,
                                     "attempt": attempt, "max_retries": max_retries,
                                     "retryable": retryable_error,
                                     "traceback": tb[:2000]})
                    if not retryable_error:
                        self._emit("  [NO-RETRY] Programming/configuration error requires a code fix")
                        break
                    if attempt < max_retries:
                        self._emit(f"  [RETRY] Waiting {retry_delay}s before retry...")
                        time.sleep(retry_delay)
                        retry_delay *= 2

            if last_error and not result.get("verify_result"):
                # All retries exhausted — create a technical exception
                result["verification_failed"] = True
                result["verification_error"] = str(last_error)
                result["verification_error_type"] = type(last_error).__name__
                result["verification_traceback"] = last_traceback or ""

                # Persist the real failure on Stage 8 so the gate and UI do
                # not replace it with a generic "verification pending" error.
                failed_status = _load_status()
                failed_status.update({
                    "stage": 8,
                    "stage8_status": "auto_verification_failed",
                    "auto_verification_completed": False,
                    "auto_verification_pending": True,
                    "last_verification_error": str(last_error),
                    "last_verification_error_type": type(last_error).__name__,
                    "last_verification_traceback": (last_traceback or "")[:4000],
                    "last_verification_failed_at": datetime.now().isoformat(),
                })
                tmp_status = status_path.with_suffix(".tmp.json")
                with open(tmp_status, "w", encoding="utf-8") as f:
                    json.dump(failed_status, f, ensure_ascii=False, indent=2)
                os.replace(tmp_status, status_path)
                self._audit(run_id, "stage8_auto_verification_all_retries_exhausted", {
                    "error": str(last_error), "error_type": type(last_error).__name__,
                    "attempts": attempt,
                    "retryable": not isinstance(last_error, non_retryable_errors)})

        # ── Step 4: Return final status with result ──
        result["final_status"] = _load_status()
        return result

    def _check_stage8_gates(self, run_id: str, state: WorkflowState) -> Optional[str]:
        """检测阶段8的各级门禁。

        human: all gates pause.
        exception_only/autonomous: auto-review each gate. Auto-confirm on pass.
        Auto-processes market sources and RAG extraction when possible.
        """
        review_mode = self.get_review_mode(run_id)
        from services.auto_review import AutoReviewer
        from lib.exceptions import ExceptionManager as EM8
        reviewer = AutoReviewer(runs_base=str(self.base_dir))
        em = EM8(str(self.base_dir))

        # Gate 1: 市场范围确认
        scope_path = self.base_dir / run_id / "08_market_scope.json"
        scope_confirmed = False
        if scope_path.exists():
            try:
                with open(scope_path, "r", encoding="utf-8") as f:
                    scope_confirmed = json.load(f).get("confirmed", False)
            except Exception: pass

        if not scope_confirmed:
            if review_mode in ("exception_only", "autonomous"):
                decision = reviewer.review_market_scope(run_id)
                self._emit(f"\n  [GATE] market_scope_confirmation — {review_mode}模式自动审核")
                self._emit(f"  Decision: {decision.decision}, confidence={decision.confidence:.2f}")
                if decision.reasons:
                    for r in decision.reasons[:5]:
                        self._emit(f"    - {r}")
                if decision.metrics:
                    self._emit(f"  Metrics: {decision.metrics}")

                if decision.is_pass():
                    self._emit(f"  [AUTO-PASS] market_scope_confirmation — auto-confirming")

                    # ── Auto-confirm: generate 08_market_scope.json from proposal ──
                    try:
                        from services.market_scope_service import MarketScopeConfirmationService
                        svc = MarketScopeConfirmationService(runs_base=str(self.base_dir))
                        result = svc.confirm_from_proposal(
                            run_id, confirmation_source="auto_review",
                            review_mode=review_mode)
                        if result.get("market_scope_confirmed"):
                            self._emit(f"  [AUTO-CONFIRM] 08_market_scope.json generated "
                                      f"(source=auto_review, market={result.get('primary_market', '?')})")
                            self._audit(run_id, "market_scope_auto_confirmed", {
                                "confirmation_source": "auto_review",
                                "review_mode": review_mode,
                                "primary_market": result.get("primary_market", ""),
                            })
                        else:
                            err = result.get("error", "unknown")
                            self._emit(f"  ! Auto-confirm failed: {err}")
                            self._audit(run_id, "market_scope_auto_confirm_error",
                                       {"error": err})
                            gate_result = self._set_exception_gate(run_id, state,
                                GATE_MARKET_SCOPE_CONFIRMATION, decision,
                                f"runs/{run_id}/08_market_scope_review.xlsx")
                            # Ensure proposal is also listed
                            prop_artifact = f"runs/{run_id}/08_market_scope_proposal.json"
                            if prop_artifact not in state.required_artifacts:
                                state.required_artifacts.append(prop_artifact)
                            return gate_result
                    except Exception as e:
                        self._emit(f"  ! Auto-confirm error: {e}")
                        gate_result = self._set_exception_gate(run_id, state,
                            GATE_MARKET_SCOPE_CONFIRMATION, decision,
                            f"runs/{run_id}/08_market_scope_review.xlsx")
                        prop_artifact = f"runs/{run_id}/08_market_scope_proposal.json"
                        if prop_artifact not in state.required_artifacts:
                            state.required_artifacts.append(prop_artifact)
                        return gate_result

                    # ── Resolve stale market_scope exceptions ──
                    resolved_count = em.resolve_gate_exceptions(
                        run_id, GATE_MARKET_SCOPE_CONFIRMATION,
                        resolution="Superseded by successful automatic re-evaluation",
                        resolved_by="auto_reviewer")
                    if resolved_count > 0:
                        self._emit(f"  [AUTO-RESOLVE] Closed {resolved_count} stale "
                                  f"exception(s) for market_scope_confirmation")

                    self._audit(run_id, "gate_auto_passed",
                               {"gate": "market_scope_confirmation",
                                "review_mode": review_mode,
                                "confidence": decision.confidence})
                    self._audit(run_id, "workflow_resumed",
                               {"from_gate": "market_scope_confirmation",
                                "to": "market_source_upload"})
                    self._emit_event("gate_auto_passed",
                                    "market_scope_confirmation auto-passed and confirmed",
                                    {"gate": "market_scope_confirmation",
                                     "decision": decision.to_dict()})

                    # Fall through to check source upload gate
                    scope_confirmed = True
                else:
                    gate_result = self._set_exception_gate(run_id, state,
                        GATE_MARKET_SCOPE_CONFIRMATION, decision,
                        f"runs/{run_id}/08_market_scope_review.xlsx")
                    # Ensure proposal is listed in required artifacts
                    prop_artifact = f"runs/{run_id}/08_market_scope_proposal.json"
                    if prop_artifact not in state.required_artifacts:
                        state.required_artifacts.append(prop_artifact)
                    return gate_result
            else:
                return self._set_human_gate(run_id, state, GATE_MARKET_SCOPE_CONFIRMATION,
                    "请确认市场分析范围",
                    f"python cli.py confirm-market-scope --run-id {run_id} --file runs/{run_id}/08_market_scope_review.xlsx",
                    artifacts=[f"runs/{run_id}/08_market_scope_proposal.json",
                              f"runs/{run_id}/08_market_scope_review.xlsx"],
                    actions=["confirm-market-scope", "retry-stage", "workflow-status"],
                    progress=72)

        # Gate 2: 行业资料导入
        # ── Check manifest AND unimported files AND upload state ──
        manifest_path = self.base_dir / run_id / "08_source_manifest.json"
        has_sources = False
        if manifest_path.exists():
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest_data = json.load(f)
                has_sources = len(manifest_data.get("sources", [])) > 0
            except Exception:
                pass

        if not has_sources:
            # ── Step 1: Check upload tracker for in-progress uploads ──
            from lib.market_upload_tracker import get_upload_tracker
            tracker = get_upload_tracker()
            has_uploading = tracker.has_uploading(run_id)
            has_pending_import = tracker.has_pending_import(run_id)

            if has_uploading:
                # Files are still being uploaded — don't create exception, just wait
                self._emit(f"\n  [GATE] market_source_upload — 文件上传中，等待完成...")
                self._emit_heartbeat(8, "waiting_for_upload",
                                    "等待市场资料上传完成",
                                    processed=7, total=10)
                state.workflow_status = STATUS_RUNNING
                state.current_gate = None
                self._save_state(state)
                return GATE_MARKET_SOURCE_UPLOAD  # Return gate to signal not ready

            if has_pending_import:
                # Files uploaded but not imported — auto-import now
                self._emit(f"\n  [AUTO-IMPORT] Found uploaded files pending import")
                try:
                    from services.market_source_service import get_market_source_service
                    svc = get_market_source_service()
                    import_result = svc.import_and_recover(run_id)
                    imported = import_result.get("imported_count", 0)
                    if imported > 0:
                        has_sources = True
                        self._emit(f"  [AUTO-IMPORT] Imported {imported} file(s)")
                        self._audit(run_id, "market_sources_auto_imported",
                                   {"imported_count": imported,
                                    "failed_count": import_result.get("failed_count", 0)})
                except Exception as e:
                    self._emit(f"  ! Auto-import error: {e}")

            # ── Step 2: Check 08_reports/ directory for unimported files ──
            if not has_sources:
                reports_dir = self.base_dir / run_id / "08_reports"
                if reports_dir.exists():
                    report_files = []
                    for f in reports_dir.iterdir():
                        if f.is_file() and f.suffix.lower() in (".pdf", ".xlsx", ".csv", ".md", ".txt"):
                            report_files.append(f)
                    if report_files:
                        self._emit(f"\n  [AUTO-IMPORT] Found {len(report_files)} file(s) in 08_reports")
                        try:
                            from stages import stage8_market as s8
                            auto_imported = False
                            for rf in report_files:
                                result = s8.import_reports(run_id, str(rf), source_type="user_uploaded")
                                if result.get("imported", 0) > 0:
                                    self._emit(f"    Imported: {rf.name}")
                                    auto_imported = True
                                    has_sources = True
                                elif result.get("duplicates", 0) > 0:
                                    self._emit(f"    Duplicate (skipped): {rf.name}")
                                    has_sources = True
                            if auto_imported:
                                self._audit(run_id, "market_sources_auto_imported",
                                           {"file_count": len(report_files),
                                            "source": "08_reports"})
                        except Exception as e:
                            self._emit(f"  ! Auto-import error: {e}")

            # ── Step 3: Also check uploads/ directory (legacy path) ──
            if not has_sources:
                uploads_dir = self.base_dir / run_id / "uploads"
                if uploads_dir.exists() and review_mode in ("exception_only", "autonomous"):
                    report_files = []
                    for d in uploads_dir.iterdir():
                        if d.is_dir():
                            for f in d.iterdir():
                                if f.suffix.lower() in (".pdf", ".xlsx", ".csv", ".md", ".txt"):
                                    report_files.append(f)
                    if report_files:
                        self._emit(f"\n  [AUTO-IMPORT] Found {len(report_files)} market source(s) in uploads")
                        try:
                            from stages import stage8_market as s8
                            auto_imported = False
                            for rf in report_files:
                                result = s8.import_reports(run_id, str(rf), source_type="user_uploaded")
                                if result.get("imported", 0) > 0:
                                    self._emit(f"    Imported: {rf.name}")
                                    auto_imported = True
                                    has_sources = True
                                elif result.get("duplicates", 0) > 0:
                                    self._emit(f"    Duplicate (skipped): {rf.name}")
                                    has_sources = True
                            if auto_imported:
                                self._audit(run_id, "market_sources_auto_imported",
                                           {"file_count": len(report_files),
                                            "source": "uploads"})
                        except Exception as e:
                            self._emit(f"  ! Auto-import error: {e}")

            # ── Step 4: Only create no_market_sources if truly nothing ──
            if not has_sources:
                # Double-check: confirm no files on disk AND no uploads in progress
                has_disk_files = False
                reports_dir = self.base_dir / run_id / "08_reports"
                if reports_dir.exists():
                    has_disk_files = any(
                        f.is_file() and f.suffix.lower() in (".pdf", ".xlsx", ".csv", ".md", ".txt")
                        for f in reports_dir.iterdir()
                    )
                has_uploading_now = tracker.has_uploading(run_id)

                if has_uploading_now:
                    self._emit(f"\n  [GATE] market_source_upload — 文件正在上传，不创建异常")
                    state.workflow_status = STATUS_RUNNING
                    state.current_gate = None
                    self._save_state(state)
                    return GATE_MARKET_SOURCE_UPLOAD

                if has_disk_files:
                    # Files exist but couldn't be imported — try one more time
                    self._emit(f"\n  [GATE] market_source_upload — 08_reports有文件但导入失败，将重试")
                    state.workflow_status = STATUS_RUNNING
                    state.current_gate = None
                    self._save_state(state)
                    return GATE_MARKET_SOURCE_UPLOAD

                # Truly nothing — create exception
                if review_mode in ("exception_only", "autonomous"):
                    decision = reviewer.review_market_sources(run_id)
                    self._emit(f"\n  [GATE] market_source_upload — {review_mode}模式自动审核")
                    if decision.is_pass():
                        self._emit(f"  [AUTO-PASS] market_source_upload")
                        self._audit(run_id, "gate_auto_passed",
                                   {"gate": "market_source_upload", "review_mode": review_mode})
                    else:
                        return self._set_exception_gate(run_id, state,
                            GATE_MARKET_SOURCE_UPLOAD, decision, "")
                else:
                    return self._set_human_gate(run_id, state, GATE_MARKET_SOURCE_UPLOAD,
                        "请上传行业报告",
                        f"python cli.py import-reports --run-id {run_id}",
                        actions=["import-reports"], progress=75)

        # Gate 3: 提取证据 + 自动验证 (auto when sources available and not yet extracted/verified)
        ensure_result: dict = {}
        if has_sources and review_mode in ("exception_only", "autonomous"):
            ensure_result = self._ensure_market_evidence_verified(run_id, review_mode)

        # Gate 4: 市场证据审核 (uses coverage-based gate)
        # ★ After _ensure_market_evidence_verified, always reload status
        status_path = self.base_dir / run_id / "08_stage_status.json"
        s8s = {}
        if status_path.exists():
            try:
                with open(status_path, "r", encoding="utf-8") as f:
                    s8s = json.load(f)
            except Exception: pass

        s8_status = s8s.get("stage8_status", "")
        evidence_reviewed = s8_status in ("ready_for_analysis", "complete")
        auto_verify_pending = s8s.get("auto_verification_pending", False)
        auto_verify_done = s8s.get("auto_verification_completed", False)

        # ★ If verification is still pending after _ensure_market_evidence_verified,
        #   it means verification FAILED. This is a TECHNICAL error, NOT a human gate.
        if auto_verify_pending and not auto_verify_done and has_sources:
            self._emit(f"\n  [TECHNICAL-ERROR] Market evidence auto-verification failed or did not complete")
            error_detail = s8s.get("last_verification_error", "Verification did not complete after all retries")
            self._emit(f"  Error: {error_detail}")

            # Set state to failed/retryable — do NOT create a human gate
            state.workflow_status = STATUS_FAILED
            state.last_error = f"Auto-verification failed: {error_detail}"
            state.failed_stage = 8
            state.failed_step = "market_evidence_auto_verification"
            state.error_type = (
                ensure_result.get("verification_error_type")
                or s8s.get("last_verification_error_type")
                or "VerificationError"
            )
            state.error_traceback = (
                ensure_result.get("verification_traceback")
                or s8s.get("last_verification_traceback")
            )
            state.retryable = True
            state.current_gate = None  # Not a gate — a technical failure
            state.stage_statuses["8"] = "failed"
            self._emit_event("market_evidence_verification_failed",
                           f"Auto-verification did not complete: {error_detail}",
                           {"run_id": run_id, "error": error_detail})
            self._save_state(state)
            return None  # Let the orchestrator's retry logic handle it

        if not evidence_reviewed:
            if review_mode in ("exception_only", "autonomous"):
                # ── The new coverage-based gate ──
                decision = reviewer.review_market_evidence(run_id)
                self._emit(f"\n  [GATE] market_evidence_review — {review_mode}模式自动审核")
                self._emit(f"  Decision: {decision.decision}, confidence={decision.confidence:.2f}")
                if decision.reasons:
                    for r in decision.reasons[:5]:
                        self._emit(f"    - {r}")

                # ★ audit the raw decision before any transformation
                self._audit(run_id, "gate_market_evidence_review_decision", {
                    "decision": decision.decision,
                    "confidence": decision.confidence,
                    "reasons": decision.reasons[:10],
                    "auto_verify_pending": auto_verify_pending,
                    "auto_verify_done": auto_verify_done,
                    "stage8_status": s8_status,
                })

                if decision.is_pass():
                    self._emit(f"  [AUTO-PASS] market_evidence_review")
                    self._audit(run_id, "gate_auto_passed",
                               {"gate": "market_evidence_review", "review_mode": review_mode,
                                "confidence": decision.confidence})
                    # Resolve stale exceptions
                    from lib.exceptions import ExceptionManager as EM_S8
                    em_s8 = EM_S8(str(self.base_dir))
                    resolved = em_s8.resolve_gate_exceptions(
                        run_id, GATE_MARKET_EVIDENCE_REVIEW,
                        resolution="Superseded by coverage-based auto-review",
                        resolved_by="auto_reviewer")
                    if resolved > 0:
                        self._emit(f"  [AUTO-RESOLVE] Closed {resolved} stale exception(s)")
                    # Auto-resume
                    self._emit(f"  [AUTO-RESUME] Gate passed — continuing Stage 8")
                    state.workflow_status = STATUS_RUNNING
                    state.current_gate = None
                    self._emit_event("workflow_auto_resumed",
                                   f"Stage 8 auto-resumed after evidence verification",
                                   {"gate": "market_evidence_review"})
                    self._save_state(state)
                    # Trigger analyze_market in the same flow
                    try:
                        from stages import stage8_market as s8_analysis
                        analysis_result = s8_analysis.analyze_market(run_id, allow_draft=False, dry_run=False)
                        if analysis_result.get("error"):
                            self._emit(f"  ! Market analysis error: {analysis_result['error']}")
                            state.workflow_status = STATUS_FAILED
                            state.last_error = f"Stage 8 market analysis failed: {analysis_result['error']}"
                            state.failed_stage = 8
                            state.failed_step = "stage8_market_analysis"
                            state.error_type = "MarketAnalysisError"
                            state.retryable = True
                            state.current_gate = None
                            state.stage_statuses["8"] = "failed"
                            self._audit(run_id, "stage8_analysis_failed_in_gate", analysis_result)
                            self._save_state(state)
                            return None  # Let orchestrator retry logic handle it
                        self._emit(f"  Market analysis: {analysis_result.get('stage8_status', '?')}, "
                                   f"claims={analysis_result.get('claims', 0)}")
                        self._audit(run_id, "stage8_analysis_auto_triggered", analysis_result)
                    except Exception as e:
                        import traceback
                        self._emit(f"  ! Market analysis exception: {e}")
                        state.workflow_status = STATUS_FAILED
                        state.last_error = f"Stage 8 market analysis failed: {e}"
                        state.failed_stage = 8
                        state.failed_step = "stage8_market_analysis"
                        state.error_type = type(e).__name__
                        state.error_traceback = traceback.format_exc()
                        state.retryable = True
                        state.current_gate = None
                        state.stage_statuses["8"] = "failed"
                        self._audit(run_id, "stage8_analysis_exception_in_gate", {"error": str(e)})
                        self._save_state(state)
                        return None
                    return None
                else:
                    return self._set_exception_gate(run_id, state,
                        GATE_MARKET_EVIDENCE_REVIEW, decision,
                        f"runs/{run_id}/08_market_evidence_review.xlsx")
            else:
                return self._set_human_gate(run_id, state, GATE_MARKET_EVIDENCE_REVIEW,
                    "请审核市场证据",
                    f"python cli.py apply-market-review --run-id {run_id}",
                    artifacts=[f"runs/{run_id}/08_market_evidence_review.xlsx"],
                    actions=["apply-market-review"], progress=78)

        # ★ Evidence IS reviewed (ready_for_analysis or complete).
        # Check whether analyze_market() has actually run (technical_complete).
        if evidence_reviewed:
            technical_complete = s8s.get("technical_complete", False)
            if not technical_complete and review_mode in ("exception_only", "autonomous"):
                self._emit(f"\n  [AUTO-ANALYZE] Evidence reviewed but market analysis not run — auto-triggering")
                try:
                    from stages import stage8_market as s8_analysis
                    analysis_result = s8_analysis.analyze_market(run_id, allow_draft=False, dry_run=False)
                    if analysis_result.get("error"):
                        self._emit(f"  ! Market analysis error: {analysis_result['error']}")
                        state.workflow_status = STATUS_FAILED
                        state.last_error = f"Stage 8 market analysis failed: {analysis_result['error']}"
                        state.failed_stage = 8
                        state.failed_step = "stage8_market_analysis"
                        state.error_type = "MarketAnalysisError"
                        state.retryable = True
                        state.current_gate = None
                        state.stage_statuses["8"] = "failed"
                        self._audit(run_id, "stage8_analysis_failed_in_gate_recovery", analysis_result)
                        self._save_state(state)
                        return None
                    self._emit(f"  Market analysis: {analysis_result.get('stage8_status', '?')}, "
                               f"claims={analysis_result.get('claims', 0)}")
                    self._audit(run_id, "stage8_analysis_auto_recovered_in_gate", analysis_result)

                    # ★ Reload status and verify technical_complete
                    s8s = self._load_stage8_status(run_id)
                    technical_complete = s8s.get("technical_complete", False)
                    if not technical_complete:
                        self._emit(f"  ! Market analysis ran but technical_complete is still false")
                        state.workflow_status = STATUS_FAILED
                        state.last_error = "Stage 8 market analysis completed but technical_complete is false"
                        state.failed_stage = 8
                        state.failed_step = "stage8_market_analysis"
                        state.error_type = "TechnicalCompleteError"
                        state.retryable = True
                        state.current_gate = None
                        state.stage_statuses["8"] = "failed"
                        self._save_state(state)
                        return None
                except Exception as e:
                    import traceback
                    self._emit(f"  ! Market analysis exception: {e}")
                    state.workflow_status = STATUS_FAILED
                    state.last_error = f"Stage 8 market analysis failed: {e}"
                    state.failed_stage = 8
                    state.failed_step = "stage8_market_analysis"
                    state.error_type = type(e).__name__
                    state.error_traceback = traceback.format_exc()
                    state.retryable = True
                    state.current_gate = None
                    state.stage_statuses["8"] = "failed"
                    self._audit(run_id, "stage8_analysis_exception_in_gate_recovery", {"error": str(e)})
                    self._save_state(state)
                    return None

        return None

    def _check_final_validation(self, run_id: str,
                                 state: WorkflowState) -> Optional[str]:
        """阶段10后的最终验证。"""
        status_path = self.base_dir / run_id / "10_stage_status.json"
        if not status_path.exists():
            state.workflow_status = STATUS_FAILED
            state.last_error = "Stage 10 status file not found"
            state.retryable = True
            return None

        try:
            with open(status_path, "r", encoding="utf-8") as f:
                s10 = json.load(f)
        except Exception as e:
            state.workflow_status = STATUS_FAILED
            state.last_error = f"Failed to read stage 10 status: {e}"
            state.retryable = True
            return None

        s10_complete = s10.get("stage10_complete", False)
        report_valid = s10.get("report_structure_valid", False)

        if s10_complete and report_valid:
            # 全部通过 — 由 _finalize 处理
            return None

        if not s10_complete:
            state.workflow_status = STATUS_FAILED
            state.last_error = "Stage 10 did not complete. Check stage 10 status."
            state.retryable = True

        if s10_complete and not report_valid:
            state.workflow_status = STATUS_FAILED
            state.last_error = "Report validation failed. Review and regenerate."
            state.retryable = True

        return None

    # ================================================================
    # 最终化
    # ================================================================

    def _finalize(self, state: WorkflowState, run_id: str) -> None:
        """最终验证和状态设置。"""
        # ⚠ 失败保护：_finalize 不得覆盖失败状态
        if state.workflow_status == STATUS_FAILED:
            self._emit(f"\n  [FINALIZE] Skipped — workflow is in failed state.")
            return

        if state.is_test_run:
            state.workflow_status = STATUS_COMPLETED_NOT_FOR_FINAL
            state.formal_complete = False
            state.final = False
            state.not_for_final_report = True
            state.progress_percent = 100
            state.next_action = "测试运行已完成。测试运行不能用于正式报告。"
            state.next_command = ""
            self._emit(f"\n  [WARNING] Test run — NOT for final report.")
            return

        # 检查所有门禁是否已通过
        all_gates_passed = True
        for gate in ALL_GATES:
            if not self._check_gate_satisfied(run_id, gate):
                all_gates_passed = False
                break

        if all_gates_passed:
            state.workflow_status = STATUS_COMPLETED
            state.formal_complete = True
            state.final = True
            state.not_for_final_report = False
            state.progress_percent = 100
            state.next_action = "报告已生成，可以下载查看"
            state.next_command = ""
            state.required_artifacts = [
                f"runs/{run_id}/10_competitive_analysis_report.md",
                f"runs/{run_id}/10_competitive_analysis_report.docx",
                f"runs/{run_id}/10_competitive_analysis_data.xlsx",
            ]
        else:
            state.workflow_status = STATUS_COMPLETED_NOT_FOR_FINAL
            state.formal_complete = False
            state.final = False
            state.not_for_final_report = True
            state.progress_percent = 95
            state.next_action = "工作流已执行完毕但存在未通过的门禁，报告不可用于正式用途"

    def _check_gate_satisfied(self, run_id: str, gate: str) -> bool:
        """检查指定门禁是否已满足。"""
        if gate == GATE_COMPETITOR_REVIEW:
            fp = self.base_dir / run_id / "04_filtered_competitors.json"
            if fp.exists():
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        d = json.load(f)
                    return d.get("stage4_ready_for_stage5", False)
                except Exception:
                    pass
            return False

        if gate == GATE_OPTIONAL_EXTERNAL_DATA:
            imports = self.base_dir / run_id / "05_raw_imports"
            skip = self.base_dir / run_id / "05_skip_optional_data.json"
            return (imports.exists() and any(imports.iterdir())) or skip.exists()

        if gate == GATE_CORE_COMPETITOR_CONFIRMATION:
            fp = self.base_dir / run_id / "07_core_competitors.json"
            if fp.exists():
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        d = json.load(f)
                    return d.get("stage7_complete", False)
                except Exception:
                    pass
            return False

        if gate == GATE_MARKET_SCOPE_CONFIRMATION:
            fp = self.base_dir / run_id / "08_market_scope.json"
            if fp.exists():
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        d = json.load(f)
                    return d.get("confirmed", False)
                except Exception:
                    pass
            return False

        if gate == GATE_MARKET_SOURCE_UPLOAD:
            fp = self.base_dir / run_id / "08_source_manifest.json"
            if fp.exists():
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        d = json.load(f)
                    return len(d.get("sources", [])) > 0
                except Exception:
                    pass
            return False

        if gate == GATE_MARKET_EVIDENCE_REVIEW:
            fp = self.base_dir / run_id / "08_stage_status.json"
            if fp.exists():
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        d = json.load(f)
                    return d.get("stage8_status", "") in ("ready_for_analysis", "complete")
                except Exception:
                    pass
            return False

        return True

    # ================================================================
    # 幂等性辅助
    # ================================================================

    def _stage_artifacts_exist(self, run_id: str, stage_num: int) -> bool:
        """检查阶段的关键产物是否已存在（用于幂等性判断）。"""
        run_dir = self.base_dir / run_id

        if stage_num == 1:
            return (run_dir / "01_product_brief.json").exists()
        if stage_num == 2:
            return (run_dir / "02_keywords.json").exists()
        if stage_num == 3:
            return (run_dir / "03_discoveries.json").exists()
        if stage_num == 4:
            # 筛选产物：必须有 filtered JSON 才算真正完成
            # provisional/review xlsx 存在只能说明执行过，不代表审核完成
            filtered = run_dir / "04_filtered_competitors.json"
            if filtered.exists():
                try:
                    with open(filtered, "r", encoding="utf-8") as f:
                        s4 = json.load(f)
                    if s4.get("stage4_ready_for_stage5"):
                        return True
                except Exception:
                    pass
            return False  # Stage 4 not truly complete — can re-execute
        if stage_num == 5:
            return ((run_dir / "05_stage_status.json").exists() or
                    (run_dir / "05_draft_stage_status.json").exists())
        if stage_num == 6:
            return ((run_dir / "06_taxonomy.json").exists() or
                    (run_dir / "06_competitor_classifications.json").exists())
        if stage_num == 7:
            return ((run_dir / "07_core_recommendations.json").exists() or
                    (run_dir / "07_core_competitors.json").exists())
        if stage_num == 8:
            return (run_dir / "08_stage_status.json").exists()
        if stage_num == 9:
            return (run_dir / "09_core_competitor_analysis.json").exists()
        if stage_num == 10:
            # Stage 10 幂等检查：文件存在且 stage10_complete=true 且报告验证通过才跳过
            s10_path = run_dir / "10_stage_status.json"
            if not s10_path.exists():
                return False
            try:
                with open(s10_path, "r", encoding="utf-8") as f:
                    s10 = json.load(f)
            except Exception:
                return False
            s10_complete = s10.get("stage10_complete", False)
            report_valid = s10.get("report_structure_valid", False)
            # 必须同时满足：stage10_complete=true 且 report_structure_valid=true
            if s10_complete and report_valid:
                return True
            # 文件存在但验证失败 → 不跳过，重新执行
            self._emit(f"  Stage 10 status exists but incomplete/validation_failed "
                       f"(complete={s10_complete}, valid={report_valid}) — re-executing")
            return False
        return False

    # ================================================================
    # 状态管理
    # ================================================================

    def _determine_start_stage(self, state: WorkflowState,
                                manager) -> int:
        """确定从哪个阶段开始执行。"""
        # 如果正在门禁，从当前阶段继续
        if state.workflow_status in (STATUS_AWAITING_HUMAN, STATUS_AWAITING_OPTIONAL_DATA):
            return state.current_stage

        # 否则从下一个未完成阶段开始
        status = manager.get_stage_status(state.run_id)
        for s in range(1, 11):
            if not status.get(s, False) and s not in state.completed_stages:
                return s
        return 10  # 全部完成，重新验证阶段10

    def _compute_progress(self, state: WorkflowState, run_id: str) -> int:
        """唯一的进度计算函数 — 所有位置使用同一逻辑。

        规则：
        - 如果停在门禁，使用门禁特定的进度值
        - 否则使用 completed_stages * 10
        - 该函数不修改 state，只返回计算结果
        """
        # 门禁特定进度值（按优先级排列）
        GATE_PROGRESS = {
            GATE_COMPETITOR_REVIEW: 38,
            GATE_OPTIONAL_EXTERNAL_DATA: 48,
            GATE_CORE_COMPETITOR_CONFIRMATION: 68,
            GATE_MARKET_SCOPE_CONFIRMATION: 72,
            GATE_MARKET_SOURCE_UPLOAD: 75,
            GATE_MARKET_EVIDENCE_REVIEW: 78,
        }

        # 如果在门禁状态，使用门禁特定值
        if state.current_gate and state.workflow_status in (
            STATUS_AWAITING_HUMAN, STATUS_AWAITING_OPTIONAL_DATA
        ):
            if state.current_gate in GATE_PROGRESS:
                return GATE_PROGRESS[state.current_gate]

        # 已完成状态
        if state.workflow_status in (STATUS_COMPLETED, STATUS_COMPLETED_NOT_FOR_FINAL):
            return 100

        # 失败状态
        if state.workflow_status == STATUS_FAILED:
            return len(state.completed_stages) * 10

        # 默认：完成阶段数 * 10
        return len(state.completed_stages) * 10

    def _refresh_state(self, state: WorkflowState, run_id: str) -> None:
        """刷新动态状态字段（不持久化）。只读操作。"""
        # 使用统一进度计算 — 不覆盖门禁特定进度
        state.progress_percent = self._compute_progress(state, run_id)

        # 检查门禁状态（仅在未处于门禁时）
        if not state.current_gate:
            for gate in ALL_GATES:
                if self._check_gate_satisfied(run_id, gate):
                    continue
                # 找到第一个不满足的门禁
                state.current_gate = gate
                break

    def _save_state(self, state: WorkflowState) -> None:
        """保存工作流状态到文件。"""
        state.updated_at = datetime.now().isoformat()
        state_path = self.base_dir / state.run_id / "workflow_state.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state.to_dict(), f, ensure_ascii=False, indent=2)

    def _load_state(self, run_id: str) -> Optional[WorkflowState]:
        """从文件加载工作流状态。"""
        state_path = self.base_dir / run_id / "workflow_state.json"
        if not state_path.exists():
            return None
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                d = json.load(f)
            return WorkflowState.from_dict(d)
        except Exception:
            return None

    def _build_state_from_metadata(self, run_id: str) -> Optional[WorkflowState]:
        """从 metadata.json 构建基本状态（当 workflow_state.json 不存在时）。"""
        meta_path = self.base_dir / run_id / "metadata.json"
        if not meta_path.exists():
            return None
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            state = WorkflowState(
                run_id=run_id,
                workflow_status=STATUS_RUNNING,
                completed_stages=meta.get("completed_stages", []),
                current_stage=meta.get("current_stage", 0),
                is_test_run=meta.get("demo_mode", False),
                not_for_final_report=meta.get("demo_mode", False),
                created_at=meta.get("created_at", ""),
                updated_at=meta.get("updated_at", ""),
            )
            state.progress_percent = len(state.completed_stages) * 10
            for s in state.completed_stages:
                state.stage_statuses[str(s)] = "completed"
            return state
        except Exception:
            return None

    def _make_error_state(self, run_id: str, error: str) -> WorkflowState:
        """创建错误状态。"""
        return WorkflowState(
            run_id=run_id,
            workflow_status=STATUS_FAILED,
            last_error=error,
            retryable=False,
            updated_at=datetime.now().isoformat(),
        )

    # ================================================================
    # 审计和错误
    # ================================================================

    def _audit(self, run_id: str, event: str, details: Any) -> None:
        """写入审计日志。"""
        audit_path = self.base_dir / run_id / "workflow_audit.jsonl"
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        entry = json.dumps({
            "timestamp": datetime.now().isoformat(),
            "event": event,
            "details": details if isinstance(details, dict) else str(details),
        }, ensure_ascii=False)
        with open(audit_path, "a", encoding="utf-8") as f:
            f.write(entry + "\n")

    def _handle_error(self, state: WorkflowState, error: str, *,
                      failed_stage: Optional[int] = None,
                      failed_step: Optional[str] = None,
                      error_type: Optional[str] = None,
                      error_traceback: Optional[str] = None) -> None:
        """处理错误：保存状态、写入错误日志、更新心跳。"""
        state.workflow_status = STATUS_FAILED
        state.last_error = error
        state.failed_stage = failed_stage if failed_stage is not None else state.current_stage
        state.failed_step = failed_step
        state.error_type = error_type
        state.error_traceback = error_traceback
        state.retryable = True
        state.updated_at = datetime.now().isoformat()

        error_path = self.base_dir / state.run_id / "workflow_errors.jsonl"
        error_path.parent.mkdir(parents=True, exist_ok=True)
        entry = json.dumps({
            "timestamp": datetime.now().isoformat(),
            "stage": state.failed_stage,
            "step": state.failed_step,
            "error_type": state.error_type,
            "error": error,
            "traceback": state.error_traceback,
        }, ensure_ascii=False)
        with open(error_path, "a", encoding="utf-8") as f:
            f.write(entry + "\n")

        # Update heartbeat to reflect failure (not "Executing stage 4...")
        self._emit_heartbeat(
            state.failed_stage or state.current_stage, "failed",
            f"阶段{state.current_stage}执行失败",
            processed=state.current_stage - 1, total=10,
            error=error)

        self._audit(state.run_id, "workflow_error", {"error": error})
        self._emit(f"\n  [ERROR] Stage {state.current_stage}: {error}")

    # ================================================================
    # 文件锁
    # ================================================================

    def _acquire_lock(self, run_id: str):
        """获取运行锁。返回锁文件路径或 None（已被锁定）。"""
        lock_path = self.base_dir / run_id / ".lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)

        if lock_path.exists():
            # 检查锁是否过期（超过30分钟自动释放）
            try:
                mtime = lock_path.stat().st_mtime
                if time.time() - mtime > 1800:
                    lock_path.unlink()
                else:
                    return None
            except OSError:
                pass

        try:
            lock_path.write_text(str(os.getpid()))
            return str(lock_path)
        except OSError:
            return None

    def _release_lock(self, run_id: str, lock_path: Optional[str]) -> None:
        """释放运行锁。"""
        if lock_path:
            try:
                Path(lock_path).unlink()
            except OSError:
                pass

    # ================================================================
    # 输出
    # ================================================================

    def set_event_callback(self, callback) -> None:
        """Set an event callback for Web Agent observability.

        callback signature: (run_id: str, event_type: str, message: str, data: dict | None) -> None
        """
        self._event_callback = callback

    def _emit_event(self, event_type: str, message: str, data: dict | None = None) -> None:
        """Emit an event through the callback if configured."""
        if self._event_callback and self._active_run_id:
            try:
                self._event_callback(self._active_run_id, event_type, message, data)
            except Exception:
                pass

    def _emit_heartbeat(self, stage: int, step: str = "", message: str = "",
                        processed: int = 0, total: int = 0,
                        error: str = "") -> None:
        """Emit a heartbeat event."""
        self._emit_event("heartbeat", message, {
            "stage": stage, "step": step, "processed": processed, "total": total,
            "last_error": error,
        })

    def _emit(self, message: str) -> None:
        """输出日志消息。JSON模式下输出到stderr。"""
        # Also emit as event for Web Agent
        if self._event_callback and self._active_run_id:
            try:
                self._event_callback(self._active_run_id, "log", message.strip(), None)
            except Exception:
                pass
        if self.json_mode:
            print(message, file=self._stderr)
        else:
            try:
                print(message)
            except UnicodeEncodeError:
                # Windows GBK 编码回退：替换无法编码的字符
                print(message.encode(sys.stdout.encoding or 'utf-8',
                                     errors='replace').decode(
                    sys.stdout.encoding or 'utf-8', errors='replace'))

    def _get_manager(self):
        """获取 SessionManager 实例。"""
        from lib.session import SessionManager
        return SessionManager(str(self.base_dir))


# ============================================================================
# 便捷函数
# ============================================================================

def create_orchestrator(json_mode: bool = False) -> WorkflowOrchestrator:
    """创建编排器实例。"""
    return WorkflowOrchestrator(json_mode=json_mode)
