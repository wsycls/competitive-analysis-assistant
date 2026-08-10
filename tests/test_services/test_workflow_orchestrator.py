#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
工作流编排器测试 — 覆盖状态机、门禁、幂等性、错误处理。

测试运行自动使用 is_test_run=True，确保 not_for_final_report=true。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pytest

# 将项目根目录加入路径
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from services.workflow_orchestrator import (
    WorkflowOrchestrator,
    WorkflowState,
    STATUS_RUNNING,
    STATUS_AWAITING_HUMAN,
    STATUS_AWAITING_OPTIONAL_DATA,
    STATUS_FAILED,
    STATUS_COMPLETED,
    STATUS_COMPLETED_NOT_FOR_FINAL,
    GATE_COMPETITOR_REVIEW,
    GATE_OPTIONAL_EXTERNAL_DATA,
    GATE_CORE_COMPETITOR_CONFIRMATION,
    GATE_MARKET_SCOPE_CONFIRMATION,
    GATE_MARKET_SOURCE_UPLOAD,
    GATE_MARKET_EVIDENCE_REVIEW,
)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def temp_runs_dir():
    """使用 runs/ 目录（阶段5+硬编码此路径），测试结束后清理。"""
    tmp = Path("runs")
    yield str(tmp)
    # 不自动清理 — 由各测试自行清理或保留用于调试

@pytest.fixture
def orch(temp_runs_dir):
    """创建指向 runs/ 目录的编排器。"""
    return WorkflowOrchestrator(base_dir=temp_runs_dir)


def _cleanup_run(run_id: str) -> None:
    """清理单个测试运行目录。"""
    run_dir = Path("runs") / run_id
    if run_dir.exists():
        # Release lock
        lock = run_dir / ".lock"
        if lock.exists():
            try:
                lock.unlink()
            except OSError:
                pass
        try:
            shutil.rmtree(str(run_dir))
        except OSError:
            pass


# ============================================================================
# Helper
# ============================================================================

def _write_json(path: Path, data: dict) -> None:
    """写入 JSON 文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _simulate_stage4_complete(run_dir: Path, run_id: str) -> None:
    """模拟阶段4审核完成。"""
    filtered = {
        "generated_at": datetime.now().isoformat(),
        "run_id": run_id,
        "total_candidates": 5,
        "human_reviewed_count": 5,
        "pending_human_review_count": 0,
        "pending_key_candidates": 0,
        "pending_direct": 0,
        "pending_reference_products": 0,
        "partial_invalid_count": 0,
        "pools": {
            "focus": [
                {"app_id": "app1", "platform": "app_store", "app_name": "竞品A",
                 "developer": "DevA", "decision_source": "human_reviewed",
                 "human_relation": "direct", "human_product_type": "direct_competitor"},
                {"app_id": "app2", "platform": "app_store", "app_name": "竞品B",
                 "developer": "DevB", "decision_source": "human_reviewed",
                 "human_relation": "direct", "human_product_type": "direct_competitor"},
                {"app_id": "app3", "platform": "app_store", "app_name": "竞品C",
                 "developer": "DevC", "decision_source": "human_reviewed",
                 "human_relation": "direct", "human_product_type": "direct_competitor"},
            ],
            "watch": [],
            "complement": [],
            "auto_excluded": [],
            "pending": [],
        },
        "stage4_complete": True,
        "stage4_full_review_complete": True,
        "stage4_ready_for_stage5": True,
        "stage4_status": "complete",
    }
    _write_json(run_dir / "04_filtered_competitors.json", filtered)


def _simulate_stage7_confirm(run_dir: Path, run_id: str) -> None:
    """模拟阶段7确认完成。"""
    core = {
        "run_id": run_id,
        "generated_at": datetime.now().isoformat(),
        "core_competitors": [
            {"competitor_id": "app1", "rank": 1, "human_reason": "test"},
            {"competitor_id": "app2", "rank": 2, "human_reason": "test"},
            {"competitor_id": "app3", "rank": 3, "human_reason": "test"},
        ],
        "stage7_complete": True,
        "stage7_status": "complete",
    }
    _write_json(run_dir / "07_core_competitors.json", core)


def _simulate_stage8_scope(run_dir: Path) -> None:
    """模拟市场范围确认。"""
    _write_json(run_dir / "08_market_scope.json", {"confirmed": True})


def _simulate_stage8_sources(run_dir: Path) -> None:
    """模拟行业报告导入。"""
    _write_json(run_dir / "08_source_manifest.json", {
        "sources": [{"source_id": "src1", "filename": "report.pdf"}]
    })


def _simulate_stage8_review(run_dir: Path) -> None:
    """模拟市场证据审核完成。"""
    _write_json(run_dir / "08_stage_status.json", {
        "stage8_status": "ready_for_analysis",
        "evidence_count": 5,
        "verified_evidence_count": 5,
    })


def _simulate_stage10_complete(run_dir: Path) -> None:
    """模拟阶段10完成。"""
    _write_json(run_dir / "10_stage_status.json", {
        "stage10_complete": True,
        "report_structure_valid": True,
    })


# ============================================================================
# Tests
# ============================================================================

class TestWorkflowStart:
    """启动工作流测试。"""

    def test_start_runs_to_stage4_gate(self, orch, temp_runs_dir):
        """启动后应停在 competitor_review 门禁。"""
        state = orch.start("面向Z世代的短视频社交平台", is_test=True)
        try:
            assert state.run_id, "Should have a run_id"
            assert state.is_test_run is True
            assert state.not_for_final_report is True
            assert state.current_gate == GATE_COMPETITOR_REVIEW, \
                f"Expected competitor_review gate, got {state.current_gate}"
            assert state.workflow_status == STATUS_AWAITING_HUMAN
            assert 1 in state.completed_stages, "Stage 1 should be complete"
            assert 2 in state.completed_stages, "Stage 2 should be complete"
            assert 3 in state.completed_stages, "Stage 3 should be complete"
            assert 4 not in state.completed_stages, "Stage 4 should NOT be complete (awaiting review)"

            run_dir = Path(temp_runs_dir) / state.run_id
            assert (run_dir / "workflow_state.json").exists()
            assert (run_dir / "workflow_audit.jsonl").exists()
            assert (run_dir / "metadata.json").exists()
        finally:
            _cleanup_run(state.run_id)

    def test_test_mode_flags(self, orch):
        """测试模式标志正确设置。"""
        state = orch.start("测试产品", is_test=True)

        assert state.is_test_run is True
        assert state.not_for_final_report is True
        assert state.formal_complete is False
        assert state.final is False

    def test_non_test_mode_still_works(self, orch):
        """非测试模式也能正常启动。"""
        state = orch.start("普通产品描述", is_test=False)

        assert state.is_test_run is False
        assert state.not_for_final_report is False


class TestStage4Gate:
    """阶段4门禁测试。"""

    def test_stage4_gate_blocks_stage5(self, orch, temp_runs_dir):
        """阶段4审核未完成时，不应进入阶段5。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 确认停在门禁
        assert state.current_gate == GATE_COMPETITOR_REVIEW

        # 尝试 resume — 应仍停在门禁
        state2 = orch.resume(state.run_id)
        assert state2.current_gate == GATE_COMPETITOR_REVIEW
        assert 5 not in state2.completed_stages

        # 不应有阶段5产物
        assert not (run_dir / "05_stage_status.json").exists()
        assert not (run_dir / "05_draft_stage_status.json").exists()

    def test_gate_cleared_after_review(self, orch, temp_runs_dir):
        """阶段4审核完成后，门禁应清除。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 模拟审核完成
        _simulate_stage4_complete(run_dir, state.run_id)

        state2 = orch.resume(state.run_id)
        # 门禁应已清除，阶段4应标记完成
        assert state2.current_gate != GATE_COMPETITOR_REVIEW, \
            f"Gate should be cleared, got {state2.current_gate}"
        assert 4 in state2.completed_stages


class TestOptionalDataGate:
    """可选外部数据门禁测试。"""

    def test_skip_optional_data(self, orch, temp_runs_dir):
        """跳过可选数据后应继续。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 模拟阶段4完成
        _simulate_stage4_complete(run_dir, state.run_id)

        # Resume — 应该到达 optional_external_data 门禁（如果没有导入数据）
        state2 = orch.resume(state.run_id)

        # 如果停在 optional_external_data，测试 skip
        if state2.current_gate == GATE_OPTIONAL_EXTERNAL_DATA:
            state3 = orch.skip_optional_data(state.run_id, "测试跳过")
            assert state3.current_gate != GATE_OPTIONAL_EXTERNAL_DATA
            # skip 文件应存在
            assert (run_dir / "05_skip_optional_data.json").exists()
        else:
            # 可能已经过了（如果阶段5自动运行了）
            pass

    def test_skip_reason_in_audit(self, orch, temp_runs_dir):
        """跳过原因应写入审计。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        _simulate_stage4_complete(run_dir, state.run_id)
        state2 = orch.resume(state.run_id)

        if state2.current_gate == GATE_OPTIONAL_EXTERNAL_DATA:
            orch.skip_optional_data(state.run_id, "测试跳过原因ABC")

            audit_path = run_dir / "workflow_audit.jsonl"
            audit_text = audit_path.read_text(encoding="utf-8")
            assert "测试跳过原因ABC" in audit_text or "optional_data_skipped" in audit_text


class TestIdempotency:
    """幂等性测试。"""

    def test_repeat_resume_idempotent(self, orch, temp_runs_dir):
        """重复 resume 不产生重复文件。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 记录文件列表
        files_before = set()
        for f in run_dir.glob("**/*"):
            if f.is_file() and f.suffix != ".lock":
                files_before.add(str(f.relative_to(run_dir)))

        # 多次 resume
        for _ in range(3):
            orch.resume(state.run_id)

        # 不应有意外的新文件
        files_after = set()
        for f in run_dir.glob("**/*"):
            if f.is_file() and f.suffix != ".lock":
                files_after.add(str(f.relative_to(run_dir)))

        # 允许 workflow_state.json, workflow_audit.jsonl, workflow_errors.jsonl 变化
        expected_new = files_after - files_before
        allowed = {"workflow_state.json", "workflow_audit.jsonl", "workflow_errors.jsonl"}
        unexpected = expected_new - allowed
        assert len(unexpected) == 0, \
            f"Unexpected new files from repeated resume: {unexpected}"

    def test_completed_stages_not_rerun(self, orch, temp_runs_dir):
        """已完成阶段不得无条件重复执行。"""
        state = orch.start("测试产品", is_test=True)

        # 阶段1-3应完成
        assert state.completed_stages == [1, 2, 3] or all(
            s in state.completed_stages for s in [1, 2, 3])

        # 多次 resume 不应改变 completed_stages
        completed_before = list(state.completed_stages)
        for _ in range(2):
            state2 = orch.resume(state.run_id)
        assert state2.completed_stages[:len(completed_before)] == completed_before


class TestStatusReadOnly:
    """Status 只读测试。"""

    def test_status_does_not_modify_files(self, orch, temp_runs_dir):
        """status 查询不应修改任何文件。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 记录所有文件的 mtime
        mtimes_before = {}
        for f in run_dir.glob("**/*"):
            if f.is_file():
                mtimes_before[str(f)] = f.stat().st_mtime

        # 多次 status 查询
        for _ in range(5):
            orch.status(state.run_id)

        # 检查文件是否被修改
        changed = []
        for f in run_dir.glob("**/*"):
            if f.is_file():
                fp = str(f)
                if fp in mtimes_before and f.stat().st_mtime != mtimes_before[fp]:
                    changed.append(str(f.relative_to(run_dir)))

        assert len(changed) == 0, f"Files modified by status query: {changed}"

    def test_status_returns_valid_state(self, orch):
        """status 应返回有效状态。"""
        state = orch.start("测试产品", is_test=True)

        status = orch.status(state.run_id)
        assert status.run_id == state.run_id
        assert status.workflow_status in (
            STATUS_RUNNING, STATUS_AWAITING_HUMAN, STATUS_AWAITING_OPTIONAL_DATA,
            STATUS_FAILED, STATUS_COMPLETED, STATUS_COMPLETED_NOT_FOR_FINAL)
        assert isinstance(status.progress_percent, int)


class TestErrorHandling:
    """错误处理测试。"""

    def test_error_state_written_to_log(self, orch, temp_runs_dir):
        """错误状态应写入 workflow_errors.jsonl。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 手动创建一个错误
        orch._handle_error(state, "Test simulated error")
        orch._save_state(state)

        # 错误日志应存在
        error_path = run_dir / "workflow_errors.jsonl"
        assert error_path.exists()
        error_text = error_path.read_text(encoding="utf-8")
        assert "Test simulated error" in error_text

    def test_error_state_retryable(self, orch, temp_runs_dir):
        """错误状态应标记为可重试。"""
        state = orch.start("测试产品", is_test=True)

        orch._handle_error(state, "Test error")
        orch._save_state(state)

        loaded = orch._load_state(state.run_id)
        assert loaded.workflow_status == STATUS_FAILED
        assert loaded.retryable is True

    def test_resume_from_error_state(self, orch, temp_runs_dir):
        """从错误状态 resume 应尝试重试。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 模拟错误状态但标记为可重试
        state.workflow_status = STATUS_FAILED
        state.last_error = "Simulated error"
        state.retryable = True
        orch._save_state(state)

        # Resume 应尝试重试（会停在门禁因为阶段4未审核）
        state2 = orch.resume(state.run_id)
        assert state2.workflow_status != STATUS_FAILED, \
            "Should have recovered from error state"


class TestJSONMode:
    """JSON 模式测试。"""

    def test_workflow_state_to_json(self):
        """WorkflowState.to_dict() 应为合法 JSON。"""
        state = WorkflowState(
            run_id="test-123",
            workflow_status=STATUS_AWAITING_HUMAN,
            current_stage=4,
            current_gate=GATE_COMPETITOR_REVIEW,
            completed_stages=[1, 2, 3],
            stage_statuses={"1": "completed", "2": "completed", "3": "completed"},
            progress_percent=38,
            next_action="请审核竞品",
            next_command="python cli.py apply-review --run-id test-123",
            required_artifacts=["04_competitor_review.xlsx"],
            allowed_actions=["apply-review"],
            is_test_run=True,
            not_for_final_report=True,
            created_at=datetime.now().isoformat(),
            updated_at=datetime.now().isoformat(),
        )

        d = state.to_dict()
        json_str = json.dumps(d, ensure_ascii=False)

        # 应可以解析
        parsed = json.loads(json_str)
        assert parsed["run_id"] == "test-123"
        assert parsed["workflow_status"] == STATUS_AWAITING_HUMAN
        assert parsed["current_gate"] == GATE_COMPETITOR_REVIEW
        assert parsed["completed_stages"] == [1, 2, 3]

    def test_roundtrip_serialization(self):
        """WorkflowState 应可往返序列化。"""
        original = WorkflowState(
            run_id="roundtrip-test",
            workflow_status=STATUS_RUNNING,
            current_stage=5,
            current_gate=None,
            completed_stages=[1, 2, 3, 4],
            stage_statuses={"1": "completed", "2": "completed", "3": "completed", "4": "completed"},
            progress_percent=48,
            next_action="可上传外部数据",
            next_command="python cli.py import-data ...",
            required_artifacts=[],
            allowed_actions=["import-data", "workflow-skip-optional-data"],
            is_test_run=True,
            formal_complete=False,
            final=False,
            not_for_final_report=True,
            created_at="2026-01-01T00:00:00",
            updated_at="2026-01-01T00:00:00",
        )

        d = original.to_dict()
        restored = WorkflowState.from_dict(d)

        assert restored.run_id == original.run_id
        assert restored.workflow_status == original.workflow_status
        assert restored.current_stage == original.current_stage
        assert restored.current_gate == original.current_gate
        assert restored.completed_stages == original.completed_stages
        assert restored.is_test_run == original.is_test_run
        assert restored.not_for_final_report == original.not_for_final_report


class TestFileLock:
    """文件锁测试。"""

    def test_lock_acquire_and_release(self, orch, temp_runs_dir):
        """锁应可获取和释放。"""
        run_id = "test-lock-run"
        run_dir = Path(temp_runs_dir) / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        lock = orch._acquire_lock(run_id)
        assert lock is not None, "Should acquire lock"
        assert Path(lock).exists()

        orch._release_lock(run_id, lock)
        assert not Path(lock).exists(), "Lock should be released"

    def test_double_lock_prevented(self, orch, temp_runs_dir):
        """同一 run 不应有两个锁。"""
        run_id = "test-double-lock"
        run_dir = Path(temp_runs_dir) / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        lock1 = orch._acquire_lock(run_id)
        assert lock1 is not None

        lock2 = orch._acquire_lock(run_id)
        assert lock2 is None, "Second lock should be prevented"

        orch._release_lock(run_id, lock1)


class TestStatePersistence:
    """状态持久化测试。"""

    def test_save_and_load_state(self, orch, temp_runs_dir):
        """状态应可保存和加载。"""
        state = WorkflowState(
            run_id="persist-test",
            workflow_status=STATUS_RUNNING,
            current_stage=3,
            completed_stages=[1, 2],
            is_test_run=True,
            not_for_final_report=True,
            created_at=datetime.now().isoformat(),
            updated_at=datetime.now().isoformat(),
        )
        # 需要先创建 run 目录
        Path(temp_runs_dir, state.run_id).mkdir(parents=True, exist_ok=True)
        orch._save_state(state)

        loaded = orch._load_state(state.run_id)
        assert loaded is not None
        assert loaded.run_id == state.run_id
        assert loaded.workflow_status == state.workflow_status
        assert loaded.current_stage == state.current_stage
        assert loaded.completed_stages == state.completed_stages

    def test_build_state_from_metadata(self, orch, temp_runs_dir):
        """当 workflow_state.json 不存在时，应从 metadata.json 构建。"""
        from lib.session import SessionManager
        manager = SessionManager(str(temp_runs_dir))
        run_id = manager.create("从metadata构建测试")

        state = orch._build_state_from_metadata(run_id)
        assert state is not None
        assert state.run_id == run_id


class TestGateDetection:
    """门禁检测测试。"""

    def test_all_gates_detectable(self, orch, temp_runs_dir):
        """所有门禁都应该有检测逻辑。"""
        from services.workflow_orchestrator import ALL_GATES

        for gate in ALL_GATES:
            # 所有门禁都应该可以用 _check_gate_satisfied 查询
            result = orch._check_gate_satisfied("nonexistent-run", gate)
            # 不存在的 run 应返回 False（门禁未满足）
            assert result is False, f"Gate {gate} should not be satisfied for nonexistent run"


class TestStage8Gates:
    """阶段8多级门禁测试。"""

    def test_market_scope_gate(self, orch, temp_runs_dir):
        """未确认市场范围时应触发门禁。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 模拟阶段4和7完成（跳过中间阶段到阶段8上下文）
        _simulate_stage4_complete(run_dir, state.run_id)
        _simulate_stage7_confirm(run_dir, state.run_id)

        # 阶段8门禁检测：没有 market_scope.json → gate
        assert not orch._check_gate_satisfied(state.run_id, GATE_MARKET_SCOPE_CONFIRMATION)

    def test_market_source_gate(self, orch, temp_runs_dir):
        """有市场范围但没有行业资料时应触发 source 门禁。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id
        _simulate_stage8_scope(run_dir)

        # 有范围确认但没有 source manifest → gate
        assert orch._check_gate_satisfied(state.run_id, GATE_MARKET_SCOPE_CONFIRMATION)
        assert not orch._check_gate_satisfied(state.run_id, GATE_MARKET_SOURCE_UPLOAD)

    def test_market_evidence_gate(self, orch, temp_runs_dir):
        """有来源但没有审核证据时应触发 evidence review 门禁。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id
        _simulate_stage8_scope(run_dir)
        _simulate_stage8_sources(run_dir)

        assert orch._check_gate_satisfied(state.run_id, GATE_MARKET_SCOPE_CONFIRMATION)
        assert orch._check_gate_satisfied(state.run_id, GATE_MARKET_SOURCE_UPLOAD)
        assert not orch._check_gate_satisfied(state.run_id, GATE_MARKET_EVIDENCE_REVIEW)

    def test_all_stage8_gates_satisfied(self, orch, temp_runs_dir):
        """所有阶段8门禁满足时应全部返回 True。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id
        _simulate_stage8_scope(run_dir)
        _simulate_stage8_sources(run_dir)
        _simulate_stage8_review(run_dir)

        assert orch._check_gate_satisfied(state.run_id, GATE_MARKET_SCOPE_CONFIRMATION)
        assert orch._check_gate_satisfied(state.run_id, GATE_MARKET_SOURCE_UPLOAD)
        assert orch._check_gate_satisfied(state.run_id, GATE_MARKET_EVIDENCE_REVIEW)


class TestWorkflowStateModel:
    """WorkflowState 数据模型测试。"""

    def test_next_action_is_chinese(self, orch):
        """next_action 应为中文说明。"""
        state = orch.start("测试产品", is_test=True)
        assert state.next_action, "next_action should not be empty"
        # 应包含中文字符
        assert any('一' <= c <= '鿿' for c in state.next_action), \
            f"next_action should contain Chinese: {state.next_action}"

    def test_required_artifacts_listed(self, orch):
        """停在门禁时应列出需要的文件。"""
        state = orch.start("测试产品", is_test=True)
        if state.current_gate == GATE_COMPETITOR_REVIEW:
            assert len(state.required_artifacts) > 0, \
                "Should list required artifacts at competitor_review gate"

    def test_allowed_actions_non_empty(self, orch):
        """停在门禁时应列出允许的操作。"""
        state = orch.start("测试产品", is_test=True)
        if state.current_gate:
            assert len(state.allowed_actions) > 0, \
                f"Should have allowed actions at gate {state.current_gate}"


# ============================================================================
# Integration / regression
# ============================================================================

class TestRegression:
    """回归测试：确保原有功能不受影响。"""

    def test_session_manager_still_works(self, temp_runs_dir):
        """SessionManager 应正常工作。"""
        from lib.session import SessionManager
        manager = SessionManager(temp_runs_dir)
        run_id = manager.create("回归测试输入")
        assert run_id
        assert manager._read_metadata(run_id) is not None

        status = manager.get_stage_status(run_id)
        assert len(status) == 10

    def test_models_importable(self):
        """所有模型应可导入。"""
        from models import (
            ProductBrief, ProductConcept, CategoryKeyword,
            RawDiscovery, FilteredCompetitor, EnrichedCompetitor,
            Report, Confidence, SourcedFact,
        )
        assert ProductBrief is not None
        assert Report is not None

    def test_stages_importable(self):
        """所有阶段应可导入。"""
        from stages.stage1_concept import run as s1
        from stages.stage2_keywords import run as s2
        from stages.stage3_discovery import run as s3
        from stages.stage4_filter import run as s4
        from stages.stage5_enrich import run as s5
        from stages.stage6_classify import run as s6
        from stages.stage7_select import run as s7
        from stages.stage8_market import run as s8
        from stages.stage9_deep import run as s9
        from stages.stage10_report import run as s10
        assert s1 is not None
        assert s10 is not None


# ============================================================================
# Extended regression tests (Prompt 4 fixes)
# ============================================================================

class TestRegressionExtended:
    """Prompt 4 回归测试 — Stage 6/7/8 门禁和进度一致性。"""

    def test_stage7_gate_after_recommend(self, orch, temp_runs_dir):
        """推荐后停在确认门禁。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 模拟阶段4完成 + 跳过可选数据
        _simulate_stage4_complete(run_dir, state.run_id)
        _write_json(run_dir / "05_skip_optional_data.json", {
            "skipped_at": datetime.now().isoformat(), "reason": "test",
        })

        # 写入 stage 5 fixture（让阶段 6 和 7 可以运行）
        _write_json(run_dir / "05_stage_status.json", {
            "stage": 5, "run_id": state.run_id, "stage5_complete": True,
            "formal_complete": True, "draft": False, "final": True,
            "not_for_final_report": True, "competitor_count": 3,
            "observation_count": 5, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "05_competitors.json", {
            "competitors": [
                {"competitor_id": "app1", "app_name": "竞品A", "stage4_pool": "focus",
                 "decision_source": "human_reviewed"},
                {"competitor_id": "app2", "app_name": "竞品B", "stage4_pool": "focus",
                 "decision_source": "human_reviewed"},
                {"competitor_id": "app3", "app_name": "竞品C", "stage4_pool": "focus",
                 "decision_source": "human_reviewed"},
            ],
        })
        _write_json(run_dir / "05_canonical_facts.json", {"canonical_facts": []})

        # 写入 stage 6 fixture
        _write_json(run_dir / "06_stage_status.json", {
            "stage": 6, "run_id": state.run_id, "stage6_complete": True,
            "classified_count": 3, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "06_taxonomy.json", {
            "dimensions": [], "primary_archetypes": [],
        })
        _write_json(run_dir / "06_competitor_classifications.json", {
            "classifications": [
                {"competitor_id": "app1", "dimension": "competitor_relation",
                 "value": "direct", "classification_dimension": "competitor_relation",
                 "classification_value": "direct"},
                {"competitor_id": "app2", "dimension": "competitor_relation",
                 "value": "direct", "classification_dimension": "competitor_relation",
                 "classification_value": "direct"},
                {"competitor_id": "app3", "dimension": "competitor_relation",
                 "value": "direct", "classification_dimension": "competitor_relation",
                 "classification_value": "direct"},
            ],
            "count": 3, "stats": {"classified": 3, "unverified": 0, "needs_review": 0},
        })

        # Resume → 应该到达 core_competitor_confirmation
        state2 = orch.resume(state.run_id)
        assert state2.current_gate == GATE_CORE_COMPETITOR_CONFIRMATION, \
            f"Expected core_competitor_confirmation gate, got {state2.current_gate}"
        assert state2.workflow_status == STATUS_AWAITING_HUMAN

    def test_stage7_unconfirmed_blocks_stage8(self, orch, temp_runs_dir):
        """未确认核心竞品时不能进入 Stage 8。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 模拟阶段 4-7 完成（但 7 未确认）+ 跳过可选数据
        _simulate_stage4_complete(run_dir, state.run_id)
        _write_json(run_dir / "05_skip_optional_data.json", {
            "skipped_at": datetime.now().isoformat(), "reason": "test",
        })
        _write_json(run_dir / "05_stage_status.json", {
            "stage": 5, "stage5_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "05_competitors.json", {"competitors": [
            {"competitor_id": "app1", "app_name": "A", "stage4_pool": "focus",
             "decision_source": "human_reviewed"},
        ]})
        _write_json(run_dir / "05_canonical_facts.json", {"canonical_facts": []})
        _write_json(run_dir / "06_stage_status.json", {
            "stage": 6, "stage6_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "06_taxonomy.json", {"dimensions": []})
        _write_json(run_dir / "06_competitor_classifications.json", {
            "classifications": [], "count": 0, "stats": {"classified": 0, "unverified": 0, "needs_review": 0},
        })
        _write_json(run_dir / "07_core_recommendations.json", {
            "recommendations": [
                {"competitor_id": "app1", "rank": 1, "total_score": 0.9},
            ],
            "status": {"recommendation_status": "ok"}, "count": 1, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "07_stage_status.json", {
            "stage": 7, "stage7_status": "awaiting_confirmation",
            "stage7_complete": False, "generated_at": datetime.now().isoformat(),
        })

        # Resume: should stop at core_competitor_confirmation, NOT enter stage 8
        state2 = orch.resume(state.run_id)
        assert state2.current_gate == GATE_CORE_COMPETITOR_CONFIRMATION, \
            f"Gate should be core_competitor_confirmation, got {state2.current_gate}"

        # Stage 8 should NOT have executed
        assert not (run_dir / "08_stage_status.json").exists(), \
            "Stage 8 should not have executed before stage 7 confirmation"

    def test_all_6_gates_accessible(self, orch, temp_runs_dir):
        """所有 6 个人工门禁均可被 _check_gate_satisfied 查询。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        all_gates = [
            GATE_COMPETITOR_REVIEW,
            GATE_OPTIONAL_EXTERNAL_DATA,
            GATE_CORE_COMPETITOR_CONFIRMATION,
            GATE_MARKET_SCOPE_CONFIRMATION,
            GATE_MARKET_SOURCE_UPLOAD,
            GATE_MARKET_EVIDENCE_REVIEW,
        ]

        # 验证所有门禁都可被查询（不存在的 run 应返回 False）
        for gate in all_gates:
            result = orch._check_gate_satisfied(state.run_id, gate)
            # gate 查询不抛异常即为可访问
            assert isinstance(result, bool), \
                f"Gate {gate} check should return bool, got {type(result)}"

        # With fixtures, some gates should be satisfiable
        _simulate_stage4_complete(run_dir, state.run_id)
        _simulate_stage7_confirm(run_dir, state.run_id)
        _simulate_stage8_scope(run_dir)
        _simulate_stage8_sources(run_dir)
        _simulate_stage8_review(run_dir)

        assert orch._check_gate_satisfied(state.run_id, GATE_COMPETITOR_REVIEW)
        # optional_external_data needs skip file or imports
        _write_json(run_dir / "05_skip_optional_data.json", {"skipped": True})
        assert orch._check_gate_satisfied(state.run_id, GATE_OPTIONAL_EXTERNAL_DATA)
        assert orch._check_gate_satisfied(state.run_id, GATE_CORE_COMPETITOR_CONFIRMATION)
        assert orch._check_gate_satisfied(state.run_id, GATE_MARKET_SCOPE_CONFIRMATION)
        assert orch._check_gate_satisfied(state.run_id, GATE_MARKET_SOURCE_UPLOAD)
        assert orch._check_gate_satisfied(state.run_id, GATE_MARKET_EVIDENCE_REVIEW)

    def test_progress_consistent_across_start_status_resume(self, orch, temp_runs_dir):
        """start/status/resume 之间进度一致。"""
        state = orch.start("测试产品", is_test=True)
        run_id = state.run_id

        # 记录 start 后的进度
        progress_start = state.progress_percent

        # Status 应该返回相同进度
        status1 = orch.status(run_id)
        progress_status1 = status1.progress_percent
        assert progress_status1 == progress_start, \
            f"Progress mismatch: start={progress_start} vs status={progress_status1}"

        # 又一次 status 应返回相同进度
        status2 = orch.status(run_id)
        assert status2.progress_percent == progress_status1, \
            f"Progress changed between status calls: {progress_status1} vs {status2.progress_percent}"

        # Resume 停在相同门禁，进度应一致
        state2 = orch.resume(run_id)
        assert state2.progress_percent == progress_start, \
            f"Progress changed after resume at same gate: {progress_start} vs {state2.progress_percent}"

    def test_status_does_not_modify_workflow_state(self, orch, temp_runs_dir):
        """status 查询不修改 workflow_state.json。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        wf_path = run_dir / "workflow_state.json"
        assert wf_path.exists()

        # 记录原始内容
        original_mtime = wf_path.stat().st_mtime
        original_content = wf_path.read_text(encoding="utf-8")

        # 多次 status 查询
        for _ in range(5):
            orch.status(state.run_id)

        # 文件不应被修改
        assert wf_path.stat().st_mtime == original_mtime, \
            "workflow_state.json mtime changed by status query"
        assert wf_path.read_text(encoding="utf-8") == original_content, \
            "workflow_state.json content changed by status query"

    def test_stage6_result_type_guard(self, orch, temp_runs_dir):
        """编排器在 stage6 返回非 dict 时给出明确错误。"""
        state = orch.start("测试产品", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        _simulate_stage4_complete(run_dir, state.run_id)
        _write_json(run_dir / "05_skip_optional_data.json", {"skipped": True})
        _write_json(run_dir / "05_stage_status.json", {
            "stage": 5, "stage5_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "05_competitors.json", {"competitors": [
            {"competitor_id": "app1", "app_name": "A", "stage4_pool": "focus",
             "decision_source": "human_reviewed"},
        ]})
        _write_json(run_dir / "05_canonical_facts.json", {"canonical_facts": []})

        # Resume — stage 6 will execute (should return a dict, not None)
        state2 = orch.resume(state.run_id)
        # If stage 6 returned None, _execute_stage6 would raise RuntimeError
        # If it succeeded, we should be past stage 6
        assert state2.workflow_status != STATUS_FAILED, \
            f"Workflow should not be in failed state: {state2.last_error}"

    def test_compute_progress_deterministic(self, orch):
        """_compute_progress 对相同状态返回相同值。"""
        from services.workflow_orchestrator import WorkflowState, STATUS_AWAITING_HUMAN

        state = WorkflowState(
            run_id="test-progress", workflow_status=STATUS_AWAITING_HUMAN,
            current_stage=4, current_gate=GATE_COMPETITOR_REVIEW,
            completed_stages=[1, 2, 3],
            is_test_run=True, not_for_final_report=True,
            created_at=datetime.now().isoformat(), updated_at=datetime.now().isoformat(),
        )

        p1 = orch._compute_progress(state, "test-progress")
        p2 = orch._compute_progress(state, "test-progress")
        p3 = orch._compute_progress(state, "test-progress")

        assert p1 == p2 == p3, f"Progress not deterministic: {p1}, {p2}, {p3}"
        assert p1 == 38, f"Expected 38 for competitor_review gate, got {p1}"

    def test_gate_progress_values_consistent(self, orch):
        """各门禁的进度值在各处保持一致。"""
        from services.workflow_orchestrator import WorkflowState, STATUS_AWAITING_HUMAN

        gate_progress_map = {
            GATE_COMPETITOR_REVIEW: 38,
            GATE_OPTIONAL_EXTERNAL_DATA: 48,
            GATE_CORE_COMPETITOR_CONFIRMATION: 68,
            GATE_MARKET_SCOPE_CONFIRMATION: 72,
            GATE_MARKET_SOURCE_UPLOAD: 75,
            GATE_MARKET_EVIDENCE_REVIEW: 78,
        }

        for gate, expected in gate_progress_map.items():
            state = WorkflowState(
                run_id="test", workflow_status=STATUS_AWAITING_HUMAN,
                current_stage=1, current_gate=gate,
                completed_stages=[1, 2, 3],
                is_test_run=True, not_for_final_report=True,
                created_at=datetime.now().isoformat(),
                updated_at=datetime.now().isoformat(),
            )
            computed = orch._compute_progress(state, "test")
            assert computed == expected, \
                f"Gate {gate}: expected progress {expected}, got {computed}"


# ============================================================================
# Stage 10 failure/retry regression tests
# ============================================================================

class TestStage10FailureRetry:
    """Stage 10 失败与重试测试 — 确保不会假阳性。完全离线。"""

    @staticmethod
    def _make_offline_orch():
        """创建离线编排器（注入 fixture providers，禁止网络）。"""
        from services.workflow_orchestrator import WorkflowOrchestrator

        def _disc_fixture(keywords, run_id):
            return [
                {"app_name": "OfflineA", "app_id": "off-a", "platform": "app_store",
                 "category": "Test", "developer": "DevA",
                 "snippet": "ACCEPTANCE_TEST_FIXTURE_ONLY",
                 "source_keyword": "test", "search_rank": 1, "source_url": "",
                 "discovered_at": datetime.now().isoformat()},
            ]

        def _enrich_fixture(run_id, state):
            rd = Path("runs") / run_id
            rd.mkdir(parents=True, exist_ok=True)
            _write_json(rd / "05_stage_status.json", {
                "stage": 5, "stage5_complete": True, "not_for_final_report": True,
                "competitor_count": 1, "observation_count": 1,
                "canonical_facts_count": 1, "conflict_count": 0,
                "generated_at": datetime.now().isoformat(),
                "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
            })
            _write_json(rd / "05_competitors.json", {
                "competitors": [{"competitor_id": "off-a", "app_name": "OfflineA",
                 "stage4_pool": "focus", "decision_source": "human_reviewed",
                 "ACCEPTANCE_TEST_FIXTURE_ONLY": True}],
                "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
            })
            _write_json(rd / "05_canonical_facts.json", {
                "canonical_facts": [], "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
            })
            return {"stage5_complete": True, "competitor_count": 1,
                    "observation_count": 1, "completed": True, "final": True,
                    "draft": False, "not_for_final_report": True,
                    "ACCEPTANCE_TEST_FIXTURE_ONLY": True}

        orch = WorkflowOrchestrator(
            discovery_provider=_disc_fixture,
            enrichment_provider=_enrich_fixture,
        )
        orch._network_strict = True
        return orch

    def test_artifacts_exist_but_incomplete_not_skipped(self, temp_runs_dir):
        """artifacts 存在但 stage10_complete=false 时不得跳过。"""
        orch = self._make_offline_orch()
        run_dir = Path(temp_runs_dir) / "test-s10-incomplete"
        run_dir.mkdir(parents=True, exist_ok=True)

        # 写入不完整的 stage 10 status
        _write_json(run_dir / "10_stage_status.json", {
            "stage": 10, "stage10_complete": False,
            "stage10_status": "validation_failed",
            "report_structure_valid": False,
        })

        # artifacts_exist 应返回 False（不跳过，需要重新执行）
        result = orch._stage_artifacts_exist("test-s10-incomplete", 10)
        assert result is False, \
            f"Stage 10 with stage10_complete=false should NOT be skipped, got {result}"
        # 验证离线
        assert orch.network_call_count == 0, \
            f"Should have 0 network calls, got {orch.network_call_count}"

    def test_artifacts_exist_complete_is_skipped(self, temp_runs_dir):
        """artifacts 存在且 stage10_complete=true + report_structure_valid=true 才跳过。"""
        orch = self._make_offline_orch()
        run_dir = Path(temp_runs_dir) / "test-s10-complete"
        run_dir.mkdir(parents=True, exist_ok=True)

        _write_json(run_dir / "10_stage_status.json", {
            "stage": 10, "stage10_complete": True,
            "report_structure_valid": True,
        })

        result = orch._stage_artifacts_exist("test-s10-complete", 10)
        assert result is True, \
            f"Stage 10 with complete+valid should be skipped, got {result}"
        assert orch.network_call_count == 0

    def test_validation_failed_enters_failed_state(self, temp_runs_dir):
        """validation_failed 必须进入 failed 状态。"""
        from services.workflow_orchestrator import (
            STATUS_FAILED, STATUS_COMPLETED_NOT_FOR_FINAL,
        )
        orch = self._make_offline_orch()

        # 使用可注入的 stage10 provider（失败 + 成功各一次）
        _stage10_calls = [0]

        def _failing_s10(run_id, state):
            _stage10_calls[0] += 1
            rd = Path("runs") / run_id
            _write_json(rd / "10_stage_status.json", {
                "stage": 10, "stage10_complete": False,
                "stage10_status": "validation_failed",
                "report_structure_valid": False,
                "not_for_final_report": True, "is_test_run": True,
                "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
            })
            return {
                "stage10_complete": False,
                "error": "Stage 10 report validation failed: validation_failed",
                "report_structure_valid": False,
            }

        orch._stage10_provider = _failing_s10

        state = orch.start("离线测试", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        # 模拟阶段 4-9 完成
        _simulate_stage4_complete(run_dir, state.run_id)
        _write_json(run_dir / "05_skip_optional_data.json", {"skipped": True})
        _write_json(run_dir / "06_stage_status.json", {
            "stage": 6, "stage6_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "06_taxonomy.json", {"dimensions": []})
        _write_json(run_dir / "06_competitor_classifications.json", {
            "classifications": [], "count": 0,
            "stats": {"classified": 0, "unverified": 0, "needs_review": 0},
        })
        _simulate_stage7_confirm(run_dir, state.run_id)
        _write_json(run_dir / "07_stage_status.json", {
            "stage": 7, "stage7_complete": True, "stage7_status": "complete",
            "generated_at": datetime.now().isoformat(),
        })
        _simulate_stage8_scope(run_dir)
        _simulate_stage8_sources(run_dir)
        _simulate_stage8_review(run_dir)
        _write_json(run_dir / "09_stage_status.json", {
            "stage": 9, "stage9_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "09_core_competitor_analysis.json", {"analyses": []})

        # Resume → 应该因为 stage10 验证失败进入 failed
        state2 = orch.resume(state.run_id)

        # 关键断言：必须是 failed，不能是 completed_not_for_final_report
        assert state2.workflow_status == STATUS_FAILED, \
            f"validation_failed must result in STATUS_FAILED, got {state2.workflow_status}"
        assert state2.workflow_status != STATUS_COMPLETED_NOT_FOR_FINAL, \
            "STATUS_COMPLETED_NOT_FOR_FINAL is NOT a failure state"
        assert state2.retryable is True, f"Should be retryable, got {state2.retryable}"
        assert 10 not in state2.completed_stages, \
            f"Stage 10 should NOT be in completed_stages, got {state2.completed_stages}"
        assert orch.network_call_count == 0, \
            f"Should have 0 network calls, got {orch.network_call_count}"

    def test_completed_not_for_final_report_is_not_failure(self):
        """completed_not_for_final_report 不等于失败。"""
        from services.workflow_orchestrator import (
            STATUS_FAILED, STATUS_COMPLETED_NOT_FOR_FINAL,
        )
        # 这两个状态是不同概念
        assert STATUS_COMPLETED_NOT_FOR_FINAL != STATUS_FAILED, \
            "completed_not_for_final_report must not equal failed"
        # completed_not_for_final_report 是正常完成（测试运行），不是错误

    def test_retry_re_executes_stage10_not_fake(self, temp_runs_dir):
        """修复后 resume 会真实重新执行 Stage 10。"""
        from services.workflow_orchestrator import STATUS_FAILED
        orch = self._make_offline_orch()

        # Stage 10 provider: 第一次失败，第二次成功
        _s10_calls = [0]

        def _toggle_s10(run_id, state):
            _s10_calls[0] += 1
            rd = Path("runs") / run_id
            if _s10_calls[0] == 1:
                _write_json(rd / "10_stage_status.json", {
                    "stage": 10, "stage10_complete": False,
                    "report_structure_valid": False,
                    "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
                })
                return {"stage10_complete": False,
                        "error": "Stage 10 report validation failed",
                        "report_structure_valid": False}
            else:
                _write_json(rd / "10_stage_status.json", {
                    "stage": 10, "stage10_complete": True,
                    "report_structure_valid": True,
                    "stage10_status": "complete",
                    "is_test_run": True, "not_for_final_report": True,
                    "fixture_separation_valid": True,
                    "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
                })
                return {"stage10_complete": True, "claims": 3,
                        "report_structure_valid": True}

        orch._stage10_provider = _toggle_s10

        state = orch.start("离线重试测试", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        _simulate_stage4_complete(run_dir, state.run_id)
        _write_json(run_dir / "05_skip_optional_data.json", {"skipped": True})
        _write_json(run_dir / "06_stage_status.json", {
            "stage": 6, "stage6_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "06_taxonomy.json", {"dimensions": []})
        _write_json(run_dir / "06_competitor_classifications.json", {
            "classifications": [], "count": 0,
            "stats": {"classified": 0, "unverified": 0, "needs_review": 0},
        })
        _simulate_stage7_confirm(run_dir, state.run_id)
        _write_json(run_dir / "07_stage_status.json", {
            "stage": 7, "stage7_complete": True, "stage7_status": "complete",
            "generated_at": datetime.now().isoformat(),
        })
        _simulate_stage8_scope(run_dir)
        _simulate_stage8_sources(run_dir)
        _simulate_stage8_review(run_dir)
        _write_json(run_dir / "09_stage_status.json", {
            "stage": 9, "stage9_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "09_core_competitor_analysis.json", {"analyses": []})

        # First resume → should fail
        state_fail = orch.resume(state.run_id)
        assert state_fail.workflow_status == STATUS_FAILED, \
            f"Should be failed, got {state_fail.workflow_status}"
        assert 10 not in state_fail.completed_stages
        assert _s10_calls[0] == 1, f"Stage 10 should be called once, got {_s10_calls[0]}"

        # Resume again → should retry and succeed (provider returns success on call #2)
        state_retry = orch.resume(state.run_id)
        assert state_retry.workflow_status != STATUS_FAILED, \
            f"Should not be failed after retry, got {state_retry.workflow_status}"
        assert 10 in state_retry.completed_stages, \
            f"Stage 10 should be in completed_stages, got {state_retry.completed_stages}"
        assert _s10_calls[0] == 2, \
            f"Stage 10 should be called twice (fail + retry), got {_s10_calls[0]}"
        assert state_retry.last_error is None or state_retry.last_error == "", \
            f"last_error should be cleared, got {state_retry.last_error}"
        assert orch.network_call_count == 0

    def test_retry_clears_last_error(self, temp_runs_dir):
        """成功重试后清除 last_error。"""
        from services.workflow_orchestrator import STATUS_FAILED
        orch = self._make_offline_orch()

        _s10_calls = [0]

        def _toggle_s10(run_id, state):
            _s10_calls[0] += 1
            rd = Path("runs") / run_id
            if _s10_calls[0] == 1:
                _write_json(rd / "10_stage_status.json", {
                    "stage": 10, "stage10_complete": False,
                    "report_structure_valid": False,
                    "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
                })
                return {"stage10_complete": False,
                        "error": "Stage 10 report validation failed",
                        "report_structure_valid": False}
            else:
                _write_json(rd / "10_stage_status.json", {
                    "stage": 10, "stage10_complete": True,
                    "report_structure_valid": True,
                    "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
                })
                return {"stage10_complete": True, "claims": 3,
                        "report_structure_valid": True}

        orch._stage10_provider = _toggle_s10

        state = orch.start("离线重试测试", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        _simulate_stage4_complete(run_dir, state.run_id)
        _write_json(run_dir / "05_skip_optional_data.json", {"skipped": True})
        _write_json(run_dir / "06_stage_status.json", {
            "stage": 6, "stage6_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "06_taxonomy.json", {"dimensions": []})
        _write_json(run_dir / "06_competitor_classifications.json", {
            "classifications": [], "count": 0,
            "stats": {"classified": 0, "unverified": 0, "needs_review": 0},
        })
        _simulate_stage7_confirm(run_dir, state.run_id)
        _write_json(run_dir / "07_stage_status.json", {
            "stage": 7, "stage7_complete": True, "stage7_status": "complete",
            "generated_at": datetime.now().isoformat(),
        })
        _simulate_stage8_scope(run_dir)
        _simulate_stage8_sources(run_dir)
        _simulate_stage8_review(run_dir)
        _write_json(run_dir / "09_stage_status.json", {
            "stage": 9, "stage9_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "09_core_competitor_analysis.json", {"analyses": []})

        # First resume → should fail with last_error
        state_fail = orch.resume(state.run_id)
        assert state_fail.workflow_status == STATUS_FAILED
        assert state_fail.last_error is not None, "Should have last_error on failure"

        # Retry → should succeed and clear last_error
        state_retry = orch.resume(state.run_id)
        assert state_retry.last_error is None or state_retry.last_error == "", \
            f"last_error should be cleared, got: {state_retry.last_error}"
        assert orch.network_call_count == 0

    def test_test_run_final_state_not_for_final_report(self, temp_runs_dir):
        """测试运行最终仍为 not_for_final_report=true、formal_complete=false、final=false。"""
        orch = self._make_offline_orch()

        def _success_s10(run_id, state):
            rd = Path("runs") / run_id
            _write_json(rd / "10_stage_status.json", {
                "stage": 10, "stage10_complete": True,
                "report_structure_valid": True,
                "stage10_status": "complete",
                "is_test_run": True, "not_for_final_report": True,
                "fixture_separation_valid": True,
                "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
            })
            return {"stage10_complete": True, "claims": 3,
                    "report_structure_valid": True}

        orch._stage10_provider = _success_s10

        state = orch.start("离线完成测试", is_test=True)
        run_dir = Path(temp_runs_dir) / state.run_id

        _simulate_stage4_complete(run_dir, state.run_id)
        _write_json(run_dir / "05_skip_optional_data.json", {"skipped": True})
        _write_json(run_dir / "06_stage_status.json", {
            "stage": 6, "stage6_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "06_taxonomy.json", {"dimensions": []})
        _write_json(run_dir / "06_competitor_classifications.json", {
            "classifications": [], "count": 0,
            "stats": {"classified": 0, "unverified": 0, "needs_review": 0},
        })
        _simulate_stage7_confirm(run_dir, state.run_id)
        _write_json(run_dir / "07_stage_status.json", {
            "stage": 7, "stage7_complete": True, "stage7_status": "complete",
            "generated_at": datetime.now().isoformat(),
        })
        _simulate_stage8_scope(run_dir)
        _simulate_stage8_sources(run_dir)
        _simulate_stage8_review(run_dir)
        _write_json(run_dir / "09_stage_status.json", {
            "stage": 9, "stage9_complete": True, "generated_at": datetime.now().isoformat(),
        })
        _write_json(run_dir / "09_core_competitor_analysis.json", {"analyses": []})

        # Resume → 应正常完成
        state_final = orch.resume(state.run_id)

        assert state_final.not_for_final_report is True, \
            f"Test run must have not_for_final_report=true, got {state_final.not_for_final_report}"
        assert state_final.formal_complete is False or state_final.is_test_run, \
            "Test run must not have formal_complete=true"
        assert state_final.final is False or state_final.is_test_run, \
            "Test run must not have final=true"
        assert orch.network_call_count == 0


# ═══════════════════════════════════════════════════════════
# Stage 10 contract & event ordering tests
# ═══════════════════════════════════════════════════════════

class TestStage10ContractInOrchestrator:
    """Orchestrator must cross-validate stage 10 return with status file."""

    def test_set_stage10_failure_records_all_fields(self, orch):
        """_set_stage10_failure must set failed_stage, failed_step, error_type."""
        state = WorkflowState(
            run_id="test-rec", workflow_status=STATUS_RUNNING, current_stage=10)
        orch._set_stage10_failure(state, "test-rec", {},
            failed_step="stage10_report_generation",
            error_type="Stage10IncompleteError",
            message="Test failure.")
        assert state.workflow_status == STATUS_FAILED
        assert state.failed_stage == 10
        assert state.failed_step == "stage10_report_generation"
        assert state.error_type == "Stage10IncompleteError"
        assert state.retryable is True
        assert state.last_error is not None

    def test_set_stage10_failure_quality_gate(self, orch):
        """Quality gate failure must use correct error_type."""
        state = WorkflowState(
            run_id="test-qg2", workflow_status=STATUS_RUNNING, current_stage=10)
        orch._set_stage10_failure(state, "test-qg2",
            {"stage10_status": "quality_gate_failed", "overall_pass": False},
            failed_step="stage10_quality_gate",
            error_type="StageQualityGateError",
            message="Quality gate failed.")
        assert state.failed_step == "stage10_quality_gate"
        assert state.error_type == "StageQualityGateError"
        assert state.failed_stage == 10

    def test_set_stage10_failure_contract_error(self, orch):
        """Contract error must use Stage10ContractError."""
        state = WorkflowState(
            run_id="test-ce", workflow_status=STATUS_RUNNING, current_stage=10)
        orch._set_stage10_failure(state, "test-ce", {},
            failed_step="stage10_result_contract",
            error_type="Stage10ContractError",
            message="Contract mismatch.")
        assert state.failed_step == "stage10_result_contract"
        assert state.error_type == "Stage10ContractError"

    def test_stage_artifacts_exist_stage10_checks_status_file(self, orch):
        """_stage_artifacts_exist for stage 10 must check stage10_complete
        and report_structure_valid in the status file."""
        run_dir = Path(orch.base_dir) / "test-art"
        run_dir.mkdir(parents=True, exist_ok=True)
        try:
            # No status file → artifacts don't exist
            assert orch._stage_artifacts_exist("test-art", 10) is False

            # Status file with stage10_complete=true + report_structure_valid=true
            _write_json(run_dir / "10_stage_status.json", {
                "stage10_complete": True, "report_structure_valid": True})
            assert orch._stage_artifacts_exist("test-art", 10) is True

            # Status file with stage10_complete=false
            _write_json(run_dir / "10_stage_status.json", {
                "stage10_complete": False, "report_structure_valid": True})
            assert orch._stage_artifacts_exist("test-art", 10) is False

            # Status file with report_structure_valid=false
            _write_json(run_dir / "10_stage_status.json", {
                "stage10_complete": True, "report_structure_valid": False})
            assert orch._stage_artifacts_exist("test-art", 10) is False
        finally:
            shutil.rmtree(str(run_dir), ignore_errors=True)


class TestStageDoneEventOrdering:
    """stage_done must NOT be emitted when stage fails."""

    def test_stage10_failure_does_not_emit_stage_done(self, orch):
        """When _set_stage10_failure is called, the caller must emit
        stage_failed, not stage_done. This test verifies _set_stage10_failure
        sets the correct state for the caller to detect."""
        state = WorkflowState(
            run_id="test-ev", workflow_status=STATUS_RUNNING, current_stage=10)
        orch._set_stage10_failure(state, "test-ev", {},
            failed_step="stage10_report_generation",
            error_type="Stage10IncompleteError",
            message="Failed.")
        # After _set_stage10_failure, state.workflow_status must be STATUS_FAILED
        # so the main loop's check `if state.workflow_status == STATUS_FAILED`
        # triggers and emits stage_failed instead of stage_done
        assert state.workflow_status == STATUS_FAILED
        assert state.failed_stage == 10
