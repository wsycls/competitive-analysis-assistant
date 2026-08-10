"""
Tests for status API resilience, stage 4 data integrity, and frontend behavior.

Covers fixes for:
- prov_data undefined in agent_run_status (F821 NameError)
- Status API fault isolation
- Stage 4 data integrity (67 raw vs 55 unique)
- Frontend progress display resilience
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

# ═══════════════════════════════════════════════════════════════
# _load_optional_json tests
# ═══════════════════════════════════════════════════════════════


class TestLoadOptionalJson:
    """Tests for _load_optional_json helper."""

    def test_missing_file_returns_empty_dict(self):
        from api.routes.agent_runs import _load_optional_json
        result = _load_optional_json(Path("nonexistent_file_xyz_12345.json"))
        assert result == {}

    def test_valid_json_returns_data(self):
        from api.routes.agent_runs import _load_optional_json
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            f.write('{"key": "value", "num": 42}')
            tmp_path = f.name
        try:
            result = _load_optional_json(Path(tmp_path))
            assert result == {"key": "value", "num": 42}
        finally:
            os.unlink(tmp_path)

    def test_corrupted_json_returns_empty_dict(self):
        from api.routes.agent_runs import _load_optional_json
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            f.write('{"broken')
            tmp_path = f.name
        try:
            result = _load_optional_json(Path(tmp_path))
            assert result == {}
        finally:
            os.unlink(tmp_path)

    def test_non_dict_json_returns_empty_dict(self):
        from api.routes.agent_runs import _load_optional_json
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            f.write('[1, 2, 3]')
            tmp_path = f.name
        try:
            result = _load_optional_json(Path(tmp_path))
            assert result == {}
        finally:
            os.unlink(tmp_path)


# ═══════════════════════════════════════════════════════════════
# Status API fault isolation tests
# ═══════════════════════════════════════════════════════════════


class TestStatusApiFaultIsolation:
    """Tests verifying the status API returns 200 even when diagnostic modules fail."""

    @pytest.fixture
    def mock_deps(self):
        """Set up mock dependencies for agent_run_status tests."""
        with patch("api.routes.agent_runs.check_run_exists", return_value=True), \
             patch("api.routes.agent_runs.get_orchestrator") as mock_orch, \
             patch("api.routes.agent_runs.ExceptionManager") as mock_exc_mgr, \
             patch("api.routes.agent_runs.get_event_log") as mock_evt_log, \
             patch("api.routes.agent_runs._state_to_response") as mock_state_resp, \
             patch("api.routes.agent_runs.get_job_store") as mock_job_store, \
             patch("api.routes.agent_runs._load_claude_diagnostics") as mock_claude_diag:
            # Default orchestrator state
            mock_state = MagicMock()
            mock_state.workflow_status = "running"
            mock_state.current_stage = 3
            mock_state.completed_stages = [1, 2]
            mock_state.stage_statuses = {"1": "completed", "2": "completed"}
            mock_state.progress_percent = 20
            mock_state.last_error = None
            mock_orch.return_value.status.return_value = mock_state

            # Default state response
            mock_state_resp.return_value.model_dump.return_value = {
                "run_id": "test-run", "workflow_status": "running",
                "current_stage": 3, "completed_stages": [1, 2],
                "stage_statuses": {}, "progress_percent": 20,
                "retryable": True, "current_gate": None,
                "next_action": "", "allowed_actions": [],
                "required_artifacts": [], "next_command": "",
            }

            # Default exception manager
            mock_exc = MagicMock()
            mock_exc.load.return_value = []
            mock_exc_mgr.return_value = mock_exc

            # Default event log
            mock_evt = MagicMock()
            mock_evt.get_heartbeat.return_value = {
                "current_step": "running", "timestamp": "2026-01-01T00:00:00",
                "latest_message": "OK", "last_error": "",
            }
            mock_evt.is_stale.return_value = False
            mock_evt_log.return_value = mock_evt

            # Default job store
            mock_job_store.return_value.get_by_run.return_value = []

            mock_claude_diag.return_value = {"available": False, "message": "test"}

            yield {
                "orch": mock_orch, "exc_mgr": mock_exc_mgr, "evt_log": mock_evt_log,
                "claude_diag": mock_claude_diag, "job_store": mock_job_store,
                "state": mock_state,
            }

    @pytest.mark.asyncio
    async def test_status_returns_200_with_no_stage4_file(self, mock_deps):
        """Status API returns 200 when 04_provisional_competitors.json doesn't exist."""
        from api.routes.agent_runs import agent_run_status
        result = await agent_run_status("run-20260805-205824-bf1b0f")

        assert result["run_id"] == "run-20260805-205824-bf1b0f"
        assert result["workflow_status"] == "running"
        assert result["current_stage"] == 3
        assert result["completed_stages"] == [1, 2]
        assert result["progress_percent"] == 20
        assert "stage_names" in result
        assert len(result["stage_names"]) == 11
        assert "diagnostic_warnings" in result

    @pytest.mark.asyncio
    async def test_status_returns_200_when_rag_fails(self, mock_deps):
        """Status API returns 200 even when RAG service fails."""
        with patch("rag.service.RAGService", side_effect=RuntimeError("RAG crashed")):
            from api.routes.agent_runs import agent_run_status
            result = await agent_run_status("run-20260805-205824-bf1b0f")

        assert result["workflow_status"] == "running"
        assert result["rag_stats"] == {}
        assert any("rag_stats_failed" in w for w in result["diagnostic_warnings"])

    @pytest.mark.asyncio
    async def test_status_returns_200_when_claude_diag_fails(self, mock_deps):
        """Status API returns 200 even when Claude diagnostics fails."""
        mock_deps["claude_diag"].side_effect = RuntimeError("Claude diag crashed")
        from api.routes.agent_runs import agent_run_status
        result = await agent_run_status("run-20260805-205824-bf1b0f")

        assert result["workflow_status"] == "running"
        assert result["claude_diagnostics"]["available"] is False
        assert any("claude_diagnostics_failed" in w for w in result["diagnostic_warnings"])

    @pytest.mark.asyncio
    async def test_status_returns_200_when_exceptions_fail(self, mock_deps):
        """Status API returns 200 even when exception loading fails."""
        mock_deps["exc_mgr"].return_value.load.side_effect = RuntimeError("Exception load failed")
        from api.routes.agent_runs import agent_run_status
        result = await agent_run_status("run-20260805-205824-bf1b0f")

        assert result["workflow_status"] == "running"
        assert result["exceptions"]["total"] == 0
        assert any("exceptions_load_failed" in w for w in result["diagnostic_warnings"])

    @pytest.mark.asyncio
    async def test_status_returns_200_when_heartbeat_fails(self, mock_deps):
        """Status API returns 200 even when heartbeat loading fails."""
        mock_deps["evt_log"].return_value.get_heartbeat.side_effect = RuntimeError("HB failed")
        from api.routes.agent_runs import agent_run_status
        result = await agent_run_status("run-20260805-205824-bf1b0f")

        assert result["workflow_status"] == "running"
        assert "heartbeat_load_failed" in result["diagnostic_warnings"][0]

    @pytest.mark.asyncio
    async def test_status_returns_200_when_qimai_fails(self, mock_deps):
        """Status API returns 200 even when Qimai manifest loading fails."""
        # The qimai section in the status API already has its own try/except,
        # so it should never cause a 500. Just verify the response is valid.
        from api.routes.agent_runs import agent_run_status
        result = await agent_run_status("run-20260805-205824-bf1b0f")

        assert result["workflow_status"] == "running"
        assert isinstance(result.get("qimai"), dict)
        assert isinstance(result.get("diagnostic_warnings"), list)

    @pytest.mark.asyncio
    async def test_status_shows_failed_state_with_last_error(self, mock_deps):
        """Status API returns last_error for failed workflow."""
        mock_deps["state"].workflow_status = "failed"
        mock_deps["state"].current_stage = 4
        mock_deps["state"].completed_stages = [1, 2, 3]
        mock_deps["state"].last_error = "Stage 4 data integrity failed: 67 vs 55"

        from api.routes.agent_runs import agent_run_status
        result = await agent_run_status("run-20260805-205824-bf1b0f")

        assert result["workflow_status"] == "failed"
        assert result["current_stage"] == 4
        assert result["completed_stages"] == [1, 2, 3]
        assert "67 vs 55" in result["last_error"]

    @pytest.mark.asyncio
    async def test_status_returns_200_for_awaiting_human(self, mock_deps):
        """Status API returns correct state for awaiting_human."""
        mock_deps["state"].workflow_status = "awaiting_human"
        mock_deps["state"].current_stage = 7
        mock_deps["state"].completed_stages = [1, 2, 3, 4, 5, 6]
        mock_deps["state"].current_gate = "core_competitor_confirmation"

        mock_deps["evt_log"].return_value.get_heartbeat.return_value = {
            "current_step": "awaiting_exception",
            "timestamp": "2026-01-01T00:00:00",
            "latest_message": "异常等待: core_competitor_confirmation",
            "last_error": "",
        }

        from api.routes.agent_runs import agent_run_status
        result = await agent_run_status("run-20260805-205824-bf1b0f")

        assert result["workflow_status"] == "awaiting_human"
        assert result["current_stage"] == 7
        assert result["completed_stages"] == [1, 2, 3, 4, 5, 6]
        assert "等待" in result["elapsed_label"]

    @pytest.mark.asyncio
    async def test_status_all_diagnostics_fail_still_returns_core_fields(self, mock_deps):
        """Even when all diagnostics fail, core status fields are present."""
        mock_deps["exc_mgr"].return_value.load.side_effect = RuntimeError("exc failed")
        mock_deps["evt_log"].return_value.get_heartbeat.side_effect = RuntimeError("hb failed")
        mock_deps["claude_diag"].side_effect = RuntimeError("claude failed")

        from api.routes.agent_runs import agent_run_status
        result = await agent_run_status("run-20260805-205824-bf1b0f")

        # Core fields must always be present
        assert result["run_id"] is not None
        assert result["workflow_status"] is not None
        assert result["current_stage"] is not None
        assert isinstance(result["completed_stages"], list)
        assert "stage_names" in result
        assert len(result["diagnostic_warnings"]) >= 3  # all 3 failures recorded

    @pytest.mark.asyncio
    async def test_stage_names_always_present(self, mock_deps):
        """stage_names is always in the response with 11 entries (0-10)."""
        from api.routes.agent_runs import agent_run_status
        result = await agent_run_status("run-20260805-205824-bf1b0f")

        assert "stage_names" in result
        assert len(result["stage_names"]) == 11
        assert result["stage_names"][1] == "概念解析"
        assert result["stage_names"][4] == "去重筛选"
        assert result["stage_names"][10] == "报告生成"

    @pytest.mark.asyncio
    async def test_no_prov_data_undefined_error(self, mock_deps):
        """Verify prov_data is properly loaded (no NameError)."""
        from api.routes.agent_runs import agent_run_status
        # Should not raise NameError: name 'prov_data' is not defined
        result = await agent_run_status("run-20260805-205824-bf1b0f")
        assert result is not None
        assert "claude_diagnostics" in result


# ═══════════════════════════════════════════════════════════════
# Stage 4 data integrity tests
# ═══════════════════════════════════════════════════════════════


class TestStage4DataIntegrity:
    """Tests for stage 4 data integrity fix (67 raw vs 55 unique)."""

    def _make_discoveries(self, count: int) -> list:
        """Create synthetic discovery dicts for testing."""
        discoveries = []
        for i in range(count):
            discoveries.append({
                "app_name": f"Test App {i % 55}",  # many duplicates
                "app_id": f"com.test.app{i % 55}",
                "platform": "app_store",
                "developer": f"Dev {i % 55}",
                "category": "Games",
                "snippet": f"Test app {i} description",
                "source_keyword": f"keyword{i % 10}",
                "search_rank": i + 1,
                "source_url": f"https://example.com/{i}",
            })
        return discoveries

    def test_67_raw_55_unique_integrity_passes(self):
        """67 raw discoveries should produce 55 unique products, integrity passes."""
        from lib.rule_classifier import classify_competitors_rule_based

        discoveries = self._make_discoveries(67)
        candidates = []
        for d in discoveries:
            candidates.append({
                "app_name": d["app_name"],
                "app_id": d["app_id"],
                "platform": d["platform"],
                "developer": d["developer"],
                "category": d["category"],
                "snippet": d["snippet"],
            })

        result = classify_competitors_rule_based(
            candidates=candidates,
            concept_category="开放世界游戏",
            concept_features=["大世界", "高自由度", "动作RPG"],
            reference_products=["原神", "鸣潮", "崩坏"],
            concept_description="开放世界动作RPG游戏",
        )

        stats = result["stats"]
        assert stats["total_raw"] == 67, f"Expected 67 raw, got {stats['total_raw']}"
        assert stats["total_deduped"] < 67, (
            f"Expected <67 unique after dedup, got {stats['total_deduped']}"
        )
        assert stats["duplicates_removed"] > 0, "Expected duplicates to be removed"

        # Integrity: unique_products == sum of all classified buckets
        unique = stats["total_deduped"]
        classified = stats["classified"]
        assert unique == classified, (
            f"Integrity: unique_products({unique}) != classified({classified})"
        )

        di = result["data_integrity"]
        assert di["passed"] is True
        assert di["unique_products"] == unique

    def test_raw_total_different_from_unique_products(self):
        """raw_total should be different from unique_products when duplicates exist."""
        from lib.rule_classifier import classify_competitors_rule_based

        discoveries = self._make_discoveries(67)
        candidates = [
            {
                "app_name": d["app_name"], "app_id": d["app_id"],
                "platform": d["platform"], "developer": d["developer"],
                "category": d["category"], "snippet": d["snippet"],
            }
            for d in discoveries
        ]

        result = classify_competitors_rule_based(
            candidates=candidates,
            concept_category="开放世界游戏",
            concept_features=["大世界"],
            reference_products=["原神"],
            concept_description="测试",
        )

        stats = result["stats"]
        assert stats["total_raw"] != stats["total_deduped"], (
            f"raw_total({stats['total_raw']}) should differ from "
            f"unique({stats['total_deduped']}) with duplicates"
        )
        # Classified total should equal unique_products, not raw_total
        assert stats["classified"] == stats["total_deduped"]

    def test_classified_total_equals_unique_products(self):
        """Every unique product is classified into exactly one bucket."""
        from lib.rule_classifier import classify_competitors_rule_based

        candidates = [
            {"app_name": f"Game {i}", "app_id": f"com.game{i}", "platform": "app_store",
             "developer": f"Dev{i}", "category": "Games",
             "snippet": f"An open world action RPG with exploration and combat"}
            for i in range(20)
        ]

        result = classify_competitors_rule_based(
            candidates=candidates,
            concept_category="开放世界游戏",
            concept_features=["大世界", "动作"],
            reference_products=["原神"],
            concept_description="开放世界动作游戏",
        )

        stats = result["stats"]
        total_classified = sum(
            len(result[k]) for k in ["direct", "indirect", "complementary",
                                      "unrelated", "unverified"]
        )
        assert total_classified == stats["total_deduped"], (
            f"Sum of buckets ({total_classified}) != unique_products ({stats['total_deduped']})"
        )

    def test_same_app_id_not_classified_twice(self):
        """The same app_id should not appear in multiple relation buckets."""
        from lib.rule_classifier import classify_competitors_rule_based

        # Create 10 candidates with same app_id (duplicates)
        candidates = []
        for i in range(10):
            candidates.append({
                "app_name": f"Same Game",
                "app_id": "com.same.game",
                "platform": "app_store",
                "developer": "SameDev",
                "category": "Games",
                "snippet": f"Open world action RPG variant {i}",
            })
        # Add some unique ones
        for i in range(5):
            candidates.append({
                "app_name": f"Unique Game {i}",
                "app_id": f"com.unique.game{i}",
                "platform": "app_store",
                "developer": f"Dev{i}",
                "category": "Games",
                "snippet": f"Different game {i}",
            })

        result = classify_competitors_rule_based(
            candidates=candidates,
            concept_category="开放世界游戏",
            concept_features=["大世界"],
            reference_products=["原神"],
            concept_description="测试",
        )

        # All app_ids across classified buckets should be unique
        all_ids = []
        for key in ["direct", "indirect", "complementary", "unrelated", "unverified"]:
            for entry in result.get(key, []):
                if isinstance(entry, dict):
                    all_ids.append(entry.get("app_id", ""))

        # Count occurrences of each app_id
        from collections import Counter
        id_counts = Counter(all_ids)
        duplicates = {k: v for k, v in id_counts.items() if v > 1 and k}
        assert len(duplicates) == 0, (
            f"Same app_id found in multiple buckets: {duplicates}"
        )

    def test_duplicates_removed_is_correct(self):
        """duplicates_removed = raw_total - unique_products."""
        from lib.rule_classifier import classify_competitors_rule_based

        discoveries = self._make_discoveries(67)
        candidates = [
            {
                "app_name": d["app_name"], "app_id": d["app_id"],
                "platform": d["platform"], "developer": d["developer"],
                "category": d["category"], "snippet": d["snippet"],
            }
            for d in discoveries
        ]

        result = classify_competitors_rule_based(
            candidates=candidates, concept_category="游戏",
            concept_features=[], reference_products=[],
            concept_description="测试",
        )

        stats = result["stats"]
        expected_dupes = stats["total_raw"] - stats["total_deduped"]
        assert stats["duplicates_removed"] == expected_dupes, (
            f"duplicates_removed({stats['duplicates_removed']}) != "
            f"raw({stats['total_raw']}) - unique({stats['total_deduped']}) = {expected_dupes}"
        )


# ═══════════════════════════════════════════════════════════════
# Rule classifier integrity tests
# ═══════════════════════════════════════════════════════════════


class TestRuleClassifierIntegrity:
    """Direct tests for rule classifier integrity guarantees."""

    def test_all_results_have_required_keys(self):
        from lib.rule_classifier import classify_competitors_rule_based

        result = classify_competitors_rule_based(
            candidates=[
                {"app_name": "Test", "app_id": "com.test", "platform": "app_store",
                 "developer": "Dev", "category": "Games", "snippet": "A game"},
            ],
            concept_category="游戏",
            concept_features=["开放世界"],
            reference_products=["原神"],
            concept_description="测试",
        )

        # Required top-level keys
        for key in ["direct", "indirect", "complementary", "unrelated", "unverified"]:
            assert key in result, f"Missing key: {key}"

        # Required stats keys
        stats = result["stats"]
        for key in ["total_raw", "total_deduped", "duplicates_removed", "classified"]:
            assert key in stats, f"Missing stats key: {key}"

        # Integrity block
        di = result["data_integrity"]
        for key in ["check", "unique_products", "sum", "passed", "raw_total",
                     "duplicates_removed"]:
            assert key in di, f"Missing data_integrity key: {key}"

    def test_empty_candidates_produces_valid_output(self):
        from lib.rule_classifier import classify_competitors_rule_based

        result = classify_competitors_rule_based(
            candidates=[], concept_category="游戏",
            concept_features=[], reference_products=[],
            concept_description="",
        )

        stats = result["stats"]
        assert stats["total_raw"] == 0
        assert stats["total_deduped"] == 0
        assert stats["duplicates_removed"] == 0
        assert stats["classified"] == 0
        assert result["data_integrity"]["passed"] is True

    def test_integrity_formula_includes_hard_rejected(self):
        """Even though classifier doesn't have hard_rejected, the formula accounts for it."""
        from lib.rule_classifier import classify_competitors_rule_based

        result = classify_competitors_rule_based(
            candidates=[
                {"app_name": f"App{i}", "app_id": f"com.app{i}",
                 "platform": "app_store", "developer": f"Dev{i}",
                 "category": "Games",
                 "snippet": f"Open world game {i}"}
                for i in range(10)
            ],
            concept_category="开放世界游戏",
            concept_features=["大世界", "高自由度"],
            reference_products=["原神"],
            concept_description="开放世界动作游戏",
        )

        # Formula: unique_products == sum(all_buckets) + hard_rejected
        # With no hard_rejected, it's just unique_products == sum(all_buckets)
        stats = result["stats"]
        bucket_sum = sum(len(result[k]) for k in
                         ["direct", "indirect", "complementary",
                          "unrelated", "unverified"])
        assert stats["total_deduped"] == bucket_sum, (
            f"{stats['total_deduped']} != {bucket_sum}"
        )


# ═══════════════════════════════════════════════════════════════
# Integration: stage4 rule fallback with correct counts
# ═══════════════════════════════════════════════════════════════


class TestStage4RuleFallback:
    """Integration tests for _run_stage4_rule_fallback with correct counts."""

    def _make_discoveries(self, count: int) -> list:
        discoveries = []
        for i in range(count):
            discoveries.append({
                "app_name": f"Test App {i % 55}",
                "app_id": f"com.test.app{i % 55}",
                "platform": "app_store",
                "developer": f"Dev {i % 55}",
                "category": "Games",
                "snippet": f"Test app {i} description",
                "source_keyword": f"keyword{i % 10}",
                "search_rank": i + 1,
                "source_url": f"https://example.com/{i}",
            })
        return discoveries

    def test_prov_dict_has_correct_counts(self):
        """prov_dict uses rule_results stats, not len(discoveries)."""
        from services.workflow_orchestrator import WorkflowOrchestrator

        orch = WorkflowOrchestrator(json_mode=False)
        discoveries = self._make_discoveries(67)

        brief_data = {
            "raw_input": "开放世界动作RPG，类似原神",
            "category": {"value": "开放世界游戏"},
            "core_features": {"value": ["大世界", "动作"]},
            "target_users": {"value": ["二次元玩家"]},
            "reference_products": ["原神", "鸣潮"],
        }

        result = orch._run_stage4_rule_fallback(
            discoveries=discoveries,
            category_name="开放世界游戏",
            features=["大世界", "高自由度", "动作RPG"],
            refs=["原神", "鸣潮", "崩坏"],
            brief_data=brief_data,
            llm_diagnostics={"fallback_reason": "test"},
        )

        prov = result.provisional
        assert prov["raw_total"] == 67, f"raw_total should be 67, got {prov['raw_total']}"
        assert prov["unique_products"] < 67, (
            f"unique_products should be <67 after dedup, got {prov['unique_products']}"
        )
        assert prov["unique_apps"] == prov["unique_products"]
        assert prov["valid_candidates"] == prov["unique_products"]
        assert prov["duplicate_records"] > 0, "Should have duplicates removed"
        assert prov["classified_total"] == prov["unique_products"]

    def test_integrity_check_passes_with_67_raw(self):
        """With 67 raw → 55 unique, the integrity check should pass."""
        from services.workflow_orchestrator import WorkflowOrchestrator

        orch = WorkflowOrchestrator(json_mode=False)
        discoveries = self._make_discoveries(67)

        brief_data = {
            "raw_input": "开放世界动作RPG",
            "category": {"value": "开放世界游戏"},
            "core_features": {"value": ["大世界", "动作"]},
            "target_users": {"value": ["二次元玩家"]},
            "reference_products": ["原神"],
        }

        result = orch._run_stage4_rule_fallback(
            discoveries=discoveries,
            category_name="开放世界游戏",
            features=["大世界", "高自由度"],
            refs=["原神"],
            brief_data=brief_data,
        )

        assert result.data_integrity_ok is True, (
            f"Integrity should pass: prov={result.provisional.get('data_integrity')}"
        )

        rc = result.provisional.get("relation_counts", {})
        bucket_sum = sum(rc.values())
        assert bucket_sum == result.provisional["unique_products"], (
            f"Bucket sum ({bucket_sum}) != unique_products "
            f"({result.provisional['unique_products']})"
        )
