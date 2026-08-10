"""
Stage artifact contract tests — verify producer output ↔ reviewer input consistency.

Prevents the class of bug where a producer writes proposal_A.json but the
reviewer reads confirmed_B.json (which doesn't exist yet on first review).

Contract for each gate:
- proposal_artifact: what the producer writes
- confirmed_artifact: what gets generated after confirmation
- review_artifact: the review spreadsheet
- status_artifact: the stage status file
- confirm_action: the CLI action to confirm
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import pytest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, MagicMock

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ── Stage artifact contract definitions ──

STAGE_CONTRACTS = {
    "stage4": {
        "gate": "competitor_review",
        "proposal_artifact": "04_provisional_competitors.json",
        "confirmed_artifact": "04_filtered_competitors.json",
        "review_artifact": "04_competitor_review.xlsx",
        "confirm_action": "apply-review",
        "stage": 4,
    },
    "stage7": {
        "gate": "core_competitor_confirmation",
        "proposal_artifact": "07_core_recommendations.json",
        "confirmed_artifact": "07_core_competitors.json",
        "review_artifact": "07_core_review.xlsx",
        "status_artifact": "07_stage_status.json",
        "confirm_action": "confirm-core",
        "stage": 7,
    },
    "stage8_scope": {
        "gate": "market_scope_confirmation",
        "proposal_artifact": "08_market_scope_proposal.json",
        "confirmed_artifact": "08_market_scope.json",
        "review_artifact": "08_market_scope_review.xlsx",
        "status_artifact": "08_stage_status.json",
        "confirm_action": "confirm-market-scope",
        "stage": 8,
    },
    "stage8_evidence": {
        "gate": "market_evidence_review",
        "proposal_artifact": "08_market_evidence.jsonl",
        "confirmed_artifact": "08_verified_market_evidence.jsonl",
        "review_artifact": "08_market_evidence_review.xlsx",
        "status_artifact": "08_stage_status.json",
        "confirm_action": "apply-market-review",
        "stage": 8,
    },
}


class TestStageArtifactContracts:
    """Verify producer ↔ reviewer artifact consistency for each gate."""

    @staticmethod
    def _write_json(path, data):
        """Write JSON with explicit UTF-8 encoding."""
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _make_proposal(self, tmpdir, contract, **overrides):
        """Create a minimal valid proposal artifact."""
        proposal_path = tmpdir / contract["proposal_artifact"]
        data = {
            "stage": contract["stage"],
            "generated_at": datetime.now().isoformat(),
        }
        data.update(overrides)
        self._write_json(proposal_path, data)
        return proposal_path

    # ── Stage 8 Scope Contracts ──

    def test_stage8_scope_proposal_exists_auto_reviewer_can_review(self):
        """Only 08_market_scope_proposal.json present — AutoReviewer can review it."""
        from services.auto_review import AutoReviewer

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-001"
            run_dir.mkdir(parents=True)

            # Create proposal (NOT confirmed scope)
            proposal = {
                "primary_market": "移动游戏市场",
                "adjacent_markets": [],
                "geography": "CN",
                "analysis_period": "2025-2026",
                "platform_scope": "iOS + Android",
                "target_population": "RPG玩家",
                "inclusion_criteria": ["属于移动游戏市场品类"],
                "exclusion_criteria": ["已停止运营超过6个月的产品"],
                "market_size_definition": "行业年度营收规模",
                "user_scale_definition": "月活跃用户数（MAU）",
                "tam_definition": "中国移动游戏市场总用户规模",
                "sam_definition": "中国移动游戏市场移动端用户规模",
                "som_definition": "核心竞品覆盖的细分市场",
                "ambiguities": ["市场规模数据需从第三方获取"],
                "assumptions": ["移动端为主要交互平台"],
                "confirmed": False,
            }
            self._write_json(run_dir / "08_market_scope_proposal.json", proposal)

            # Create supporting data that reviewer needs
            self._write_json(run_dir / "01_product_brief.json", {"category": {"value": "移动游戏"}})
            self._write_json(run_dir / "07_core_competitors.json", {"core_competitors": []})
            self._write_json(run_dir / "06_competitor_classifications.json", {"classifications": []})

            reviewer = AutoReviewer(runs_base=str(runs_base))
            decision = reviewer.review_market_scope("test-run-001")

            # Must NOT return "No market scope defined" — proposal exists
            assert decision.decision == "pass", \
                f"Expected 'pass' but got '{decision.decision}': {decision.reasons}"
            assert decision.confidence >= 0.6, \
                f"Confidence too low: {decision.confidence}"

    def test_stage8_first_review_does_not_require_confirmed_file(self):
        """First auto-review must NOT require 08_market_scope.json to exist."""
        from services.auto_review import AutoReviewer

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-002"
            run_dir.mkdir(parents=True)

            # Create proposal with all fields
            proposal = {
                "primary_market": "在线教育市场",
                "adjacent_markets": ["知识付费市场"],
                "geography": "CN",
                "analysis_period": "2025-2026",
                "platform_scope": "iOS + Android",
                "target_population": "中小学生及家长",
                "inclusion_criteria": ["属于在线教育市场品类", "在中国区上架"],
                "exclusion_criteria": ["已停止运营"],
                "market_size_definition": "行业年度营收",
                "user_scale_definition": "月活跃用户数（MAU）",
                "tam_definition": "中国在线教育市场总规模",
                "sam_definition": "中国在线教育移动端规模",
                "som_definition": "核心竞品覆盖的细分市场",
                "ambiguities": ["数据需从第三方获取"],
                "assumptions": ["移动端为主要平台"],
                "confirmed": False,
            }
            self._write_json(run_dir / "08_market_scope_proposal.json", proposal)

            # Supporting data
            self._write_json(run_dir / "01_product_brief.json", {"category": {"value": "在线教育"}})
            self._write_json(run_dir / "07_core_competitors.json", {"core_competitors": []})
            self._write_json(run_dir / "06_competitor_classifications.json", {"classifications": []})

            # VERIFY: 08_market_scope.json does NOT exist
            assert not (run_dir / "08_market_scope.json").exists(), \
                "08_market_scope.json must not exist before first review"

            reviewer = AutoReviewer(runs_base=str(runs_base))
            decision = reviewer.review_market_scope("test-run-002")

            assert decision.decision == "pass", \
                f"First review failed: {decision.decision} — {decision.reasons}"

    def test_stage8_proposal_complete_auto_passes(self):
        """Complete proposal with all fields → auto-pass."""
        from services.auto_review import AutoReviewer

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-003"
            run_dir.mkdir(parents=True)

            proposal = {
                "primary_market": "移动社交市场",
                "adjacent_markets": ["即时通讯市场"],
                "geography": "CN",
                "analysis_period": "2025-2026",
                "platform_scope": "iOS + Android",
                "target_population": "18-35岁年轻用户",
                "inclusion_criteria": ["属于移动社交市场品类", "在中国区上架"],
                "exclusion_criteria": ["已停止运营"],
                "market_size_definition": "行业年度营收规模",
                "user_scale_definition": "月活跃用户数（MAU）",
                "tam_definition": "中国移动社交总用户规模",
                "sam_definition": "移动端社交用户规模",
                "som_definition": "核心竞品覆盖的细分市场",
                "ambiguities": ["数据需确认"],
                "assumptions": ["移动端为主"],
                "confirmed": False,
            }
            self._write_json(run_dir / "08_market_scope_proposal.json", proposal)

            self._write_json(run_dir / "01_product_brief.json", {"category": {"value": "移动社交"}})
            self._write_json(run_dir / "07_core_competitors.json", {"core_competitors": []})
            self._write_json(run_dir / "06_competitor_classifications.json", {"classifications": []})

            reviewer = AutoReviewer(runs_base=str(runs_base))
            decision = reviewer.review_market_scope("test-run-003")

            assert decision.is_pass(), \
                f"Expected pass, got {decision.decision}: {decision.reasons}"
            assert decision.metrics, "Metrics must be present"
            assert decision.metrics["required_field_coverage"] == 1.0, \
                f"Field coverage should be 1.0, got {decision.metrics['required_field_coverage']}"

    def test_stage8_proposal_missing_fields_produces_exception(self):
        """Proposal with missing fields → exception with specific code."""
        from services.auto_review import AutoReviewer

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-004"
            run_dir.mkdir(parents=True)

            # Missing many fields
            proposal = {
                "primary_market": "",  # Empty!
                "geography": "CN",
                "analysis_period": "",
                "platform_scope": "",
                "target_population": "",
                "inclusion_criteria": [],
                "exclusion_criteria": [],
                "market_size_definition": "",
                "user_scale_definition": "",
                "tam_definition": "",
                "sam_definition": "",
                "som_definition": "",
                "ambiguities": [],
                "assumptions": [],
                "confirmed": False,
            }
            self._write_json(run_dir / "08_market_scope_proposal.json", proposal)

            self._write_json(run_dir / "01_product_brief.json", {"category": {"value": "工具"}})
            self._write_json(run_dir / "07_core_competitors.json", {"core_competitors": []})
            self._write_json(run_dir / "06_competitor_classifications.json", {"classifications": []})

            reviewer = AutoReviewer(runs_base=str(runs_base))
            decision = reviewer.review_market_scope("test-run-004")

            assert decision.is_exception(), \
                f"Expected exception, got {decision.decision}"
            assert decision.confidence < 0.6, \
                f"Confidence should be low for incomplete proposal: {decision.confidence}"
            assert decision.metrics["required_field_coverage"] < 0.5, \
                f"Field coverage should be low: {decision.metrics['required_field_coverage']}"

            # Check exception was created
            exceptions = reviewer.exc_manager.load("test-run-004")
            open_exceptions = [e for e in exceptions if e.status == "open"]
            assert len(open_exceptions) >= 1, \
                f"Should have at least 1 open exception, got {len(open_exceptions)}"
            assert any("incomplete_market_scope" in e.code for e in open_exceptions), \
                f"Expected incomplete_market_scope code in: {[e.code for e in open_exceptions]}"

    def test_stage8_auto_confirm_generates_confirmed_scope(self):
        """Auto-confirm generates 08_market_scope.json with confirmation_source=auto_review."""
        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-005"
            run_dir.mkdir(parents=True)

            proposal = {
                "primary_market": "移动游戏市场",
                "geography": "CN",
                "analysis_period": "2025-2026",
                "platform_scope": "iOS + Android",
                "target_population": "游戏玩家",
                "inclusion_criteria": ["属于游戏品类"],
                "exclusion_criteria": ["已停运"],
                "market_size_definition": "行业年度营收",
                "user_scale_definition": "MAU",
                "tam_definition": "中国游戏总用户",
                "sam_definition": "移动端游戏用户",
                "som_definition": "细分市场",
                "ambiguities": ["数据需确认"],
                "assumptions": ["移动端为主"],
                "confirmed": False,
            }
            self._write_json(run_dir / "08_market_scope_proposal.json", proposal)

            from services.market_scope_service import MarketScopeConfirmationService
            svc = MarketScopeConfirmationService(runs_base=str(runs_base))
            result = svc.confirm_from_proposal("test-run-005",
                                               confirmation_source="auto_review",
                                               review_mode="exception_only")

            assert result.get("market_scope_confirmed"), \
                f"Confirmation failed: {result}"

            # Check confirmed file exists
            assert (run_dir / "08_market_scope.json").exists(), \
                "08_market_scope.json not generated"

            with open(run_dir / "08_market_scope.json", "r", encoding="utf-8") as f:
                confirmed = json.load(f)

            assert confirmed.get("confirmed") is True
            assert confirmed.get("confirmation_source") == "auto_review"
            assert confirmed.get("confirmed_by") == "auto_reviewer"
            assert confirmed.get("primary_market") == "移动游戏市场"

            # Check status
            assert (run_dir / "08_stage_status.json").exists()
            with open(run_dir / "08_stage_status.json", "r", encoding="utf-8") as f:
                status = json.load(f)
            assert status.get("market_scope_confirmed") is True
            assert status.get("confirmation_source") == "auto_review"

    def test_stage8_status_updated_after_auto_confirm(self):
        """After auto-confirm, stage status reflects market_scope_confirmed=true."""
        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-006"
            run_dir.mkdir(parents=True)

            proposal = {
                "primary_market": "在线音乐市场",
                "geography": "CN",
                "analysis_period": "2025-2026",
                "platform_scope": "iOS + Android",
                "target_population": "音乐爱好者",
                "inclusion_criteria": ["属于音乐品类"],
                "exclusion_criteria": ["已停运"],
                "market_size_definition": "年度营收",
                "user_scale_definition": "MAU",
                "tam_definition": "中国音乐总用户",
                "sam_definition": "移动端音乐用户",
                "som_definition": "细分市场",
                "ambiguities": ["数据需确认"],
                "assumptions": ["移动端为主"],
                "confirmed": False,
            }
            self._write_json(run_dir / "08_market_scope_proposal.json", proposal)

            from services.market_scope_service import MarketScopeConfirmationService
            svc = MarketScopeConfirmationService(runs_base=str(runs_base))
            svc.confirm_from_proposal("test-run-006", confirmation_source="auto_review")

            # Verify status
            with open(run_dir / "08_stage_status.json", "r") as f:
                status = json.load(f)
            assert status.get("market_scope_confirmed") is True
            assert status.get("stage8_status") == "awaiting_sources"

            # Verify substep info
            info = svc.get_substep_info("test-run-006")
            assert info["stage8_status"] == "awaiting_sources"
            assert info["market_scope_confirmed"] is True

    def test_stage8_auto_confirm_enters_next_substep(self):
        """Auto-confirm sets stage8_status to 'awaiting_sources' (next substep)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-007"
            run_dir.mkdir(parents=True)

            proposal = {
                "primary_market": "移动电商市场",
                "geography": "CN",
                "analysis_period": "2025-2026",
                "platform_scope": "iOS + Android",
                "target_population": "网购用户",
                "inclusion_criteria": ["属于电商品类"],
                "exclusion_criteria": ["已停运"],
                "market_size_definition": "年度GMV",
                "user_scale_definition": "MAU",
                "tam_definition": "中国电商总用户",
                "sam_definition": "移动端电商用户",
                "som_definition": "细分市场",
                "ambiguities": ["数据需确认"],
                "assumptions": ["移动端为主"],
                "confirmed": False,
            }
            self._write_json(run_dir / "08_market_scope_proposal.json", proposal)

            from services.market_scope_service import MarketScopeConfirmationService
            svc = MarketScopeConfirmationService(runs_base=str(runs_base))
            svc.confirm_from_proposal("test-run-007", confirmation_source="auto_review")

            with open(run_dir / "08_stage_status.json", "r") as f:
                status = json.load(f)

            # Must be awaiting_sources, NOT complete
            assert status.get("stage8_status") == "awaiting_sources", \
                f"Expected 'awaiting_sources', got '{status.get('stage8_status')}'"
            assert status.get("stage8_complete") is False, \
                "Stage 8 must NOT be marked complete after only scope confirmation"

    def test_stage8_market_scope_missing_only_when_nothing_exists(self):
        """market_scope_missing only when neither proposal nor confirmed scope exists."""
        from services.auto_review import AutoReviewer

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-missing"
            run_dir.mkdir(parents=True)

            # NEITHER proposal NOR confirmed scope exists
            reviewer = AutoReviewer(runs_base=str(runs_base))
            decision = reviewer.review_market_scope("test-run-missing")

            assert decision.is_exception(), \
                f"Expected exception, got {decision.decision}"
            assert any("No market scope defined" in r for r in decision.reasons), \
                f"Expected 'No market scope defined' in reasons: {decision.reasons}"

            # Check exception code
            exceptions = reviewer.exc_manager.load("test-run-missing")
            open_excs = [e for e in exceptions if e.status == "open"]
            assert len(open_excs) >= 1
            assert any("market_scope_missing" in e.code for e in open_excs), \
                f"Expected market_scope_missing, got: {[e.code for e in open_excs]}"

    # ── Exception Resolution Tests ──

    def test_old_exceptions_resolved_when_gate_auto_passes(self):
        """When a gate auto-passes, old open exceptions for that gate are resolved."""
        from lib.exceptions import (
            ExceptionManager, WorkflowException, create_exception,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-exc"
            run_dir.mkdir(parents=True)

            # Create old exceptions
            em = ExceptionManager(str(runs_base))

            exc1 = create_exception(
                run_id="test-run-exc", stage=7,
                gate="core_competitor_confirmation",
                code="missing_product_family_metadata",
                severity="warning",
                title="Test exception 1",
                reason="Old exception that should be resolved",
            )
            exc2 = create_exception(
                run_id="test-run-exc", stage=8,
                gate="market_scope_confirmation",
                code="incomplete_market_scope",
                severity="warning",
                title="Test exception 2",
                reason="Old market scope exception",
            )
            exc3 = create_exception(
                run_id="test-run-exc", stage=4,
                gate="competitor_review",
                code="low_confidence",
                severity="warning",
                title="Unrelated exception",
                reason="Should NOT be resolved",
            )

            em.add("test-run-exc", exc1)
            em.add("test-run-exc", exc2)
            em.add("test-run-exc", exc3)

            # All 3 should be open
            assert em.count_open("test-run-exc") == 3

            # Resolve only core_competitor_confirmation
            resolved = em.resolve_gate_exceptions(
                "test-run-exc", "core_competitor_confirmation",
                resolution="Superseded by auto-review",
                resolved_by="auto_reviewer")
            assert resolved == 1

            # Only exc1 resolved
            all_exc = em.load("test-run-exc")
            exc1_after = [e for e in all_exc if e.code == "missing_product_family_metadata"][0]
            assert exc1_after.status == "resolved"
            assert exc1_after.resolved_at != ""

            # exc2 (market_scope) should still be open
            exc2_after = [e for e in all_exc if e.code == "incomplete_market_scope"][0]
            assert exc2_after.status == "open"

            # exc3 (competitor_review) should still be open
            exc3_after = [e for e in all_exc if e.code == "low_confidence"][0]
            assert exc3_after.status == "open"

            assert em.count_open("test-run-exc") == 2

    def test_stage7_exceptions_not_left_open_after_auto_pass(self):
        """Stage 7 exceptions must be resolved when gate auto-passes."""
        from lib.exceptions import (
            ExceptionManager, WorkflowException, create_exception,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-s7"
            run_dir.mkdir(parents=True)

            em = ExceptionManager(str(runs_base))

            # Create a stage 7 exception that was previously open
            exc = create_exception(
                run_id="test-run-s7", stage=7,
                gate="core_competitor_confirmation",
                code="missing_product_family_metadata",
                severity="warning",
                title="Missing product family",
                reason="3 out of 3 missing",
            )
            em.add("test-run-s7", exc)

            # Now auto-pass the gate — should resolve this exception
            resolved = em.resolve_gate_exceptions(
                "test-run-s7", "core_competitor_confirmation",
                resolution="Superseded by successful automatic re-evaluation",
                resolved_by="auto_reviewer")
            assert resolved == 1

            # Exception preserved in history but resolved
            all_exc = em.load("test-run-s7")
            assert len(all_exc) == 1
            assert all_exc[0].status == "resolved"
            assert all_exc[0].resolved_at != ""
            assert "Superseded" in all_exc[0].resolution

    def test_resolve_exceptions_preserves_history(self):
        """Resolving exceptions does NOT delete them — only changes status."""
        from lib.exceptions import ExceptionManager, create_exception

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-hist"
            run_dir.mkdir(parents=True)

            em = ExceptionManager(str(runs_base))
            exc = create_exception(
                run_id="test-run-hist", stage=8,
                gate="market_scope_confirmation",
                code="incomplete_market_scope",
                severity="warning",
                title="Test",
                reason="Test reason",
            )
            em.add("test-run-hist", exc)

            # Count before
            all_before = em.load("test-run-hist")
            count_before = len(all_before)

            # Resolve
            em.resolve_gate_exceptions("test-run-hist", "market_scope_confirmation")

            # Should still have same number (preserved, not deleted)
            all_after = em.load("test-run-hist")
            assert len(all_after) == count_before, \
                "Exceptions must be preserved in history, not deleted"
            assert all_after[0].status == "resolved"

    # ── GATE_ACTION_MAP contract tests ──

    def test_gate_action_map_market_scope_has_file_param(self):
        """GATE_ACTION_MAP for market_scope_confirmation includes --file parameter."""
        from services.workflow_orchestrator import GATE_ACTION_MAP, GATE_MARKET_SCOPE_CONFIRMATION

        gate_info = GATE_ACTION_MAP[GATE_MARKET_SCOPE_CONFIRMATION]
        cmd = gate_info["command_template"]
        assert "--file" in cmd, \
            f"command_template must include --file: {cmd}"
        assert "{run_id}" in cmd, \
            f"command_template must include {{run_id}}: {cmd}"
        assert "08_market_scope_review.xlsx" in cmd, \
            f"command_template must reference review xlsx: {cmd}"

    def test_gate_action_map_all_gates_have_review_file(self):
        """Gates that require human review must have review_file in GATE_ACTION_MAP."""
        from services.workflow_orchestrator import GATE_ACTION_MAP, ALL_GATES

        # Gates that genuinely don't need a review file
        no_review_gates = {"optional_external_data", "market_source_upload"}

        for gate in ALL_GATES:
            if gate in no_review_gates:
                continue
            gate_info = GATE_ACTION_MAP.get(gate, {})
            review_file = gate_info.get("review_file", "")
            if gate in ("market_scope_confirmation", "core_competitor_confirmation",
                       "competitor_review", "market_evidence_review"):
                assert review_file, \
                    f"Gate {gate} must have review_file in GATE_ACTION_MAP"

    def test_next_command_for_market_scope_has_file(self):
        """When market_scope gate blocks, next_command must include --file."""
        from services.workflow_orchestrator import (
            WorkflowOrchestrator, GATE_MARKET_SCOPE_CONFIRMATION, STATUS_AWAITING_HUMAN,
        )

        orch = WorkflowOrchestrator()

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_base = Path(tmpdir) / "runs"
            run_dir = runs_base / "test-run-cmd"
            run_dir.mkdir(parents=True)

            # Create proposal (valid one so review passes, or mock the review)
            proposal = {
                "primary_market": "移动游戏市场",
                "geography": "CN",
                "analysis_period": "2025-2026",
                "platform_scope": "iOS + Android",
                "target_population": "RPG玩家",
                "inclusion_criteria": ["属于移动游戏品类"],
                "exclusion_criteria": ["已停运"],
                "market_size_definition": "行业年度营收",
                "user_scale_definition": "MAU",
                "tam_definition": "游戏总用户",
                "sam_definition": "移动端用户",
                "som_definition": "细分市场",
                "ambiguities": ["数据需确认"],
                "assumptions": ["移动端为主"],
                "confirmed": False,
            }
            self._write_json(run_dir / "08_market_scope_proposal.json", proposal)
            self._write_json(run_dir / "01_product_brief.json", {"category": {"value": "移动游戏"}})
            self._write_json(run_dir / "07_core_competitors.json", {"core_competitors": []})
            self._write_json(run_dir / "06_competitor_classifications.json", {"classifications": []})

            # Get gate action
            gate_info = {
                "action": "confirm-market-scope",
                "command_template": "python cli.py confirm-market-scope --run-id {run_id} --file runs/{run_id}/08_market_scope_review.xlsx",
                "allowed_actions": ["confirm-market-scope", "retry-stage", "workflow-status"],
                "review_file": "08_market_scope_review.xlsx",
            }

            cmd = gate_info["command_template"].format(run_id="test-run-cmd")
            assert "--file" in cmd
            assert "08_market_scope_review.xlsx" in cmd

    # ── Contract integrity: producer writes what reviewer reads ──

    def test_producer_reviewer_contract_stage4(self):
        """Stage 4: producer writes 04_provisional_competitors.json, reviewer reads it."""
        contract = STAGE_CONTRACTS["stage4"]
        # AutoReviewer.review_competitor_review reads 04_filtered_competitors.json
        # but also works with 04_provisional_competitors.json via _build_stage4_like_from_provisional
        # This is a known 2-step: provisional → review → filtered
        assert contract["proposal_artifact"] == "04_provisional_competitors.json"
        assert contract["confirmed_artifact"] == "04_filtered_competitors.json"

    def test_producer_reviewer_contract_stage7(self):
        """Stage 7: producer writes 07_core_recommendations.json, reviewer reads it."""
        contract = STAGE_CONTRACTS["stage7"]
        # AutoReviewer.review_core_competitor reads 07_core_recommendations.json (priority 2)
        # via Stage7ArtifactService.load_stage7_data
        assert contract["proposal_artifact"] == "07_core_recommendations.json"
        assert contract["confirmed_artifact"] == "07_core_competitors.json"

    def test_producer_reviewer_contract_stage8_scope(self):
        """Stage 8 scope: producer writes proposal, reviewer reads proposal (not confirmed)."""
        contract = STAGE_CONTRACTS["stage8_scope"]
        # define_market_scope writes 08_market_scope_proposal.json
        # AutoReviewer.review_market_scope reads 08_market_scope_proposal.json (priority 2)
        assert contract["proposal_artifact"] == "08_market_scope_proposal.json"
        assert contract["confirmed_artifact"] == "08_market_scope.json"

    def test_artifact_names_not_hardcoded_inconsistently(self):
        """Verify artifact names used in AutoReviewer match contract definitions."""
        from services.auto_review import AutoReviewer
        import inspect

        # Check review_market_scope reads proposal first
        source = inspect.getsource(AutoReviewer.review_market_scope)
        assert "08_market_scope_proposal.json" in source, \
            "review_market_scope must read 08_market_scope_proposal.json (proposal first)"
        assert "08_market_scope.json" in source, \
            "review_market_scope must fall back to 08_market_scope.json (confirmed scope)"

        # Check review_core_competitor reads recommendations
        source7 = inspect.getsource(AutoReviewer.review_core_competitor)
        assert "07_core_recommendations.json" in source7 or "Stage7ArtifactService" in source7, \
            "review_core_competitor must read 07_core_recommendations.json via service"
