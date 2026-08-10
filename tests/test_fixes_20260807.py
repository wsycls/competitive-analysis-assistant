"""
Tests for fixes applied 2026-08-07:

Part 1: Step 5 pausing — workflow truly pauses at step 5
Part 2: LLM call fixes — correct client/cache API, no silent fallback
Part 3: Download/cleanup fixes — download endpoints, no destructive reset

All tests use mocks. NO real LLM / API calls.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).parent.parent))


# ═══════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════

@pytest.fixture
def temp_runs_dir():
    """Create a temporary directory with a runs/ subdirectory, chdir into it."""
    with tempfile.TemporaryDirectory() as td:
        runs = Path(td) / "runs"
        runs.mkdir()
        old_cwd = os.getcwd()
        os.chdir(td)
        yield runs
        os.chdir(old_cwd)


# Reusable minimal artifact writer — produces 3 products through steps 1–4
def _write_minimal_artifacts(runs_dir: Path, run_id: str):
    rd = runs_dir / run_id
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "01_competitor_candidates.json").write_text(json.dumps({
        "candidates": [
            {"app_id": "id001", "app_name": "AppOne", "matched_keywords": ["test"]},
            {"app_id": "id002", "app_name": "AppTwo"},
            {"app_id": "id003", "app_name": "AppThree"},
        ]
    }))
    (rd / "02_competitor_base_data.json").write_text(json.dumps({
        "competitors": [
            {"app_id": "id001", "app_name": "AppOne", "rating": 4.5, "rating_count": 1000,
             "primary_genre": "Social", "version": "1.0", "developer": "DevOne",
             "description": "A test app"},
            {"app_id": "id002", "app_name": "AppTwo", "rating": 4.2, "rating_count": 500,
             "primary_genre": "Social", "version": "2.0", "developer": "DevTwo",
             "description": "Another test app"},
            {"app_id": "id003", "app_name": "AppThree", "rating": 4.0, "rating_count": 300,
             "primary_genre": "Social", "version": "3.0", "developer": "DevThree",
             "description": "Third test app"},
        ]
    }))
    (rd / "03_basic_analysis.json").write_text(json.dumps({
        "shortlisted_products": [
            {"app_id": "id001", "app_name": "AppOne", "rating": 4.5, "rating_count": 1000,
             "version": "1.0", "developer": "DevOne",
             "primary_genre": "Social", "description": "A test app"},
            {"app_id": "id002", "app_name": "AppTwo", "rating": 4.2, "rating_count": 500,
             "version": "2.0", "developer": "DevTwo",
             "primary_genre": "Social", "description": "Another test app"},
            {"app_id": "id003", "app_name": "AppThree", "rating": 4.0, "rating_count": 300,
             "version": "3.0", "developer": "DevThree",
             "primary_genre": "Social", "description": "Third test app"},
        ]
    }))
    (rd / "04_product_classifications.json").write_text(json.dumps({
        "classifications": [
            {"app_id": "id001", "app_name": "AppOne",
             "product_mode_4p": {"product": {"positioning": "Test"}, "price": u"免费", "place": "App Store", "promotion": u"社交"},
             "monetization_models": [u"广告模式"], "customer_type": u"C端个人"},
            {"app_id": "id002", "app_name": "AppTwo",
             "product_mode_4p": {"product": {"positioning": "Test"}, "price": u"免费", "place": "App Store", "promotion": u"社交"},
             "monetization_models": [u"会员模式"], "customer_type": u"C端个人"},
            {"app_id": "id003", "app_name": "AppThree",
             "product_mode_4p": {"product": {"positioning": "Test"}, "price": u"免费", "place": "App Store", "promotion": u"社交"},
             "monetization_models": [u"产品模式"], "customer_type": u"C端个人"},
        ]
    }))


# ═══════════════════════════════════════════════════════════════
# Part 1 — Step 5 Pausing (3 tests)
# ═══════════════════════════════════════════════════════════════

class TestStep5Pausing:
    """Verify step 5 truly pauses the workflow."""

    def test_1_pauses_at_step_5_steps_6_7_not_executed(self, temp_runs_dir):
        """(1) Workflow pauses at step 5; steps 6/7 never execute."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        from stages_v2 import STATUS_AWAITING_CORE_SELECTION

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        # Skip to step 5
        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4]
        state.step_statuses = {"1": "completed", "2": "completed", "3": "completed", "4": "completed"}
        state.workflow_status = "classifying"
        orch._save_state(state)

        final = orch.start(run_id)

        assert final.workflow_status == STATUS_AWAITING_CORE_SELECTION
        assert 5 not in final.completed_steps
        assert 6 not in final.completed_steps
        assert 7 not in final.completed_steps
        assert final.completed_steps == [1, 2, 3, 4]

    def test_2_no_docx_xlsx_while_paused(self, temp_runs_dir):
        """(2) While paused at step 5, no DOCX/XLSX artifacts exist."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4]
        state.step_statuses = {"1": "completed", "2": "completed", "3": "completed", "4": "completed"}
        state.workflow_status = "classifying"
        orch._save_state(state)

        orch.start(run_id)

        rd = temp_runs_dir / run_id
        assert not (rd / "07_core_competitor_analysis.docx").exists()
        assert not (rd / "competitor_research.xlsx").exists()
        assert not (rd / "06_core_competitor_analysis.json").exists()

    def test_3_select_core_then_start_from_step_6(self, temp_runs_dir):
        """(3) After selecting ≥3 core competitors, start_step = 6."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        from stages_v2 import STATUS_DEEP_ANALYZING

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4]
        state.step_statuses = {"1": "completed", "2": "completed", "3": "completed", "4": "completed"}
        state.workflow_status = "classifying"
        orch._save_state(state)

        orch.start(run_id)  # pauses at step 5

        orch.select_core_competitors(run_id, ["id001", "id002", "id003"], selected_by="test")
        state = orch._load_state(run_id)

        assert 5 in state.completed_steps
        assert state.workflow_status == STATUS_DEEP_ANALYZING
        assert 6 not in state.completed_steps
        assert 7 not in state.completed_steps

        start = orch._determine_start_step(state)
        assert start == 6, f"Expected start step 6, got {start}"

    def test_4_reselect_clears_downstream(self, temp_runs_dir):
        """Re-selecting core competitors clears step 6/7 state and artifacts."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        # Set up stale state: steps 1-7 all "completed"
        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4, 5, 6, 7]
        state.step_statuses = {str(i): "completed" for i in range(1, 8)}
        state.workflow_status = "completed"
        orch._save_state(state)

        rd = temp_runs_dir / run_id
        (rd / "06_core_competitor_analysis.json").write_text("{}")
        (rd / "07_core_competitor_analysis.docx").write_text("fake docx")
        (rd / "competitor_research.xlsx").write_text("fake xlsx")

        orch.select_core_competitors(run_id, ["id001", "id002", "id003"], selected_by="test")

        state = orch._load_state(run_id)
        assert 6 not in state.completed_steps
        assert 7 not in state.completed_steps
        assert not (rd / "06_core_competitor_analysis.json").exists()
        assert not (rd / "07_core_competitor_analysis.docx").exists()
        assert not (rd / "competitor_research.xlsx").exists()


# ═══════════════════════════════════════════════════════════════
# Part 2 — LLM Call Fixes (4 tests)
# ═══════════════════════════════════════════════════════════════

class TestLLMCallFixes:
    """Verify correct LLM client/cache APIs and proper failure modes."""

    def test_5_step6_not_completed_when_llm_unavailable(self, temp_runs_dir):
        """(9) When LLM unavailable, step 6 is NOT marked completed."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        from stages_v2 import STATUS_FAILED

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        orch.select_core_competitors(run_id, ["id001", "id002", "id003"], selected_by="test")

        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4, 5]
        state.step_statuses = {str(i): "completed" for i in range(1, 6)}
        orch._save_state(state)

        # NoOpLLMClient has no complete() → LLM unavailable
        from lib.llm_client import NoOpLLMClient
        with patch('lib.llm_client.create_llm_client_from_env') as mock_factory:
            mock_factory.return_value = NoOpLLMClient("LLM_ENABLED=false")
            final = orch.start(run_id)

        assert 6 not in final.completed_steps
        assert final.workflow_status == STATUS_FAILED
        failed_artifact = orch._read_json_artifact(
            run_id, "06_core_competitor_analysis.json"
        )
        assert failed_artifact.get("error")
        assert "stats" in failed_artifact

    def test_6_mock_llm_produces_3_analyses(self, temp_runs_dir):
        """(4) Mock LLM success → step 6 produces exactly 3 analyses."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        from lib.llm_cache import CacheEntry, get_cache, reset_cache

        # Reset cache singleton so our mock is used
        reset_cache()

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        orch.select_core_competitors(run_id, ["id001", "id002", "id003"], selected_by="test")

        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4, 5]
        state.step_statuses = {str(i): "completed" for i in range(1, 6)}
        orch._save_state(state)

        # Build LLM responses: 3 individual analyses + 1 cross-comparison
        _single = json.dumps({
            "one_liner": "A test app", "slogan": "Test it",
            "target_audience": "Everyone", "needs_solved": "Testing",
            "development_history": [], "core_features": ["f1"],
            "product_mode": "SaaS", "monetization_model": "subscription",
            "user_profile": "General", "gender_distribution": "50/50",
            "age_distribution": "20-40", "region_distribution": "Global",
            "core_strengths": ["strong"], "core_weaknesses": ["weak"],
            "learnings": ["learn1"], "pitfalls_to_avoid": ["pitfall1"],
            "insights_for_target": "Good", "analysis_confidence": 0.8,
        })
        _cross = json.dumps({
            "common_patterns": ["p1"], "key_differences": ["d1"],
            "market_gaps": ["g1"], "competitive_landscape": "Competitive",
        })

        call_count = [0]

        def mock_complete(prompt):
            call_count[0] += 1
            return _cross if call_count[0] > 3 else _single

        mock_client = MagicMock()
        mock_client.complete = mock_complete

        # Patch the factory at the source (lib.llm_client) so both step6
        # and step7 see the mock.  Also patch get_cache so no disk I/O.
        with patch('lib.llm_client.create_llm_client_from_env', return_value=mock_client), \
             patch('lib.llm_cache.get_cache') as mock_get_cache:
            mock_cache = MagicMock()
            mock_cache.get.return_value = None
            mock_get_cache.return_value = mock_cache

            final = orch.start(run_id)

        # Step 6 must be completed
        assert 6 in final.completed_steps, f"Step 6 not completed. State: {final.workflow_status}"

        analysis_data = orch._read_json_artifact(run_id, "06_core_competitor_analysis.json")
        analyses = analysis_data.get("analyses", [])
        assert len(analyses) == 3, f"Expected 3 analyses, got {len(analyses)}"

    def test_7_step7_blocked_when_analyses_lt_3(self, temp_runs_dir):
        """Step 7 pre-flight blocks when analyses < 3."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        from stages_v2 import STATUS_FAILED

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        orch.select_core_competitors(run_id, ["id001", "id002", "id003"], selected_by="test")

        # Write insufficient step 6 result — only 1 analysis
        orch._save_json_artifact(run_id, "06_core_competitor_analysis.json", {
            "analyses": [{"app_id": "id001", "app_name": "AppOne"}],
            "cross_comparison": {},
        })

        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4, 5, 6]
        state.step_statuses = {str(i): "completed" for i in range(1, 7)}
        # Set a neutral status so _determine_start_step won't reset step 6
        state.workflow_status = "summarizing"
        orch._save_state(state)

        # Directly invoke step 7 via _execute_step — start() would re-run step 6
        result = orch._execute_step(7, state)
        # Pre-flight should block: returns None and sets state to failed
        assert result is None

        state = orch._load_state(run_id)
        assert 7 not in state.completed_steps
        assert state.workflow_status == STATUS_FAILED

    def test_8_step7_blocked_when_selected_not_in_analyses(self, temp_runs_dir):
        """Step 7 blocked when a selected competitor has no analysis."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        from stages_v2 import STATUS_FAILED

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        orch.select_core_competitors(run_id, ["id001", "id002", "id003"], selected_by="test")

        # id003 missing from analyses
        orch._save_json_artifact(run_id, "06_core_competitor_analysis.json", {
            "analyses": [
                {"app_id": "id001", "app_name": "AppOne"},
                {"app_id": "id002", "app_name": "AppTwo"},
            ],
            "cross_comparison": {},
        })

        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4, 5, 6]
        state.step_statuses = {str(i): "completed" for i in range(1, 7)}
        state.workflow_status = "summarizing"
        orch._save_state(state)

        # Directly invoke step 7
        result = orch._execute_step(7, state)
        assert result is None

        state = orch._load_state(run_id)
        assert 7 not in state.completed_steps
        assert state.workflow_status == STATUS_FAILED


# ═══════════════════════════════════════════════════════════════
# Part 3 — Download / Reset / Guard (5 tests)
# ═══════════════════════════════════════════════════════════════

class TestDownloadAndCleanup:
    """Verify download endpoints and non-destructive reset."""

    def _setup_run_with_state(self, runs_dir, run_id):
        """Create a run directory with workflow_state_v2.json so check_run_exists_v2 passes."""
        from services.workflow_orchestrator_v2 import WorkflowStateV2
        rd = runs_dir / run_id
        rd.mkdir(parents=True, exist_ok=True)
        state = WorkflowStateV2(
            run_id=run_id, task_description="test",
            created_at=datetime.now().isoformat(),
        )
        (rd / "workflow_state_v2.json").write_text(
            json.dumps(state.to_dict()), encoding="utf-8")
        return rd

    def test_9_download_docx_xlsx_200(self, temp_runs_dir):
        """(6) Download endpoint returns 200 with correct artifact content."""
        from fastapi.testclient import TestClient
        from api.app import app

        run_id = "test-dl-run"
        rd = self._setup_run_with_state(temp_runs_dir, run_id)
        (rd / "07_core_competitor_analysis.docx").write_text("FAKE DOCX CONTENT", encoding="utf-8")
        (rd / "competitor_research.xlsx").write_text("FAKE XLSX CONTENT", encoding="utf-8")

        old_cwd = os.getcwd()
        try:
            os.chdir(temp_runs_dir.parent)
            client = TestClient(app)

            resp = client.get(f"/api/v2/agent-runs/{run_id}/artifacts/07_core_competitor_analysis.docx")
            assert resp.status_code == 200, f"DOCX: {resp.status_code}"
            assert "FAKE DOCX CONTENT" in resp.text
            assert resp.headers["content-type"] == (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            )

            resp2 = client.get(f"/api/v2/agent-runs/{run_id}/artifacts/competitor_research.xlsx")
            assert resp2.status_code == 200, f"XLSX: {resp2.status_code}"
            assert "FAKE XLSX CONTENT" in resp2.text
        finally:
            os.chdir(old_cwd)

    def test_10_download_404_missing(self, temp_runs_dir):
        """Download returns 404 for non-existent files."""
        from fastapi.testclient import TestClient
        from api.app import app

        run_id = "test-404-run"
        self._setup_run_with_state(temp_runs_dir, run_id)

        old_cwd = os.getcwd()
        try:
            os.chdir(temp_runs_dir.parent)
            client = TestClient(app)
            resp = client.get(f"/api/v2/agent-runs/{run_id}/artifacts/nonexistent.docx")
            assert resp.status_code == 404
        finally:
            os.chdir(old_cwd)

    def test_11_path_traversal_blocked(self, temp_runs_dir):
        """(8) Path traversal requests are rejected (422 or 400)."""
        from fastapi.testclient import TestClient
        from api.app import app

        run_id = "test-traversal"
        self._setup_run_with_state(temp_runs_dir, run_id)

        old_cwd = os.getcwd()
        try:
            os.chdir(temp_runs_dir.parent)
            client = TestClient(app)

            r1 = client.get(f"/api/v2/agent-runs/{run_id}/artifacts/../../../etc/passwd")
            assert r1.status_code in (400, 422, 404), f"Unexpected: {r1.status_code}"

            r2 = client.get(f"/api/v2/agent-runs/{run_id}/artifacts/C:/Windows/System32/config/SAM")
            assert r2.status_code in (400, 422, 404), f"Unexpected: {r2.status_code}"
        finally:
            os.chdir(old_cwd)

    def test_12_reset_preserves_runs_files(self, temp_runs_dir):
        """(7) POST /api/v2/reset does NOT delete runs/ files."""
        from fastapi.testclient import TestClient
        from api.app import app

        run_id = "test-keep-run"
        rd = self._setup_run_with_state(temp_runs_dir, run_id)
        docx = rd / "07_core_competitor_analysis.docx"
        docx.write_text("KEEP ME", encoding="utf-8")

        old_cwd = os.getcwd()
        try:
            os.chdir(temp_runs_dir.parent)
            client = TestClient(app)

            resp = client.post("/api/v2/reset")
            assert resp.status_code == 200

            assert rd.exists(), "Run directory was deleted!"
            assert docx.exists(), "DOCX was deleted!"
        finally:
            os.chdir(old_cwd)

    def test_13_never_shows_step7_log(self, temp_runs_dir):
        """(10) After core selection, _determine_start_step never returns 7."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        from stages_v2 import STATUS_AWAITING_CORE_SELECTION

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        # Simulate: steps 6 & 7 erroneously completed, step 5 NOT completed
        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4, 6, 7]
        state.step_statuses = {"1": "completed", "2": "completed", "3": "completed",
                               "4": "completed", "6": "completed", "7": "completed"}
        state.workflow_status = STATUS_AWAITING_CORE_SELECTION
        orch._save_state(state)

        orch.select_core_competitors(run_id, ["id001", "id002", "id003"], selected_by="test")

        state = orch._load_state(run_id)
        start = orch._determine_start_step(state)
        assert start == 6, f"Expected 6, got {start} (must never return 7)"
        assert 6 not in state.completed_steps
        assert 7 not in state.completed_steps

    def test_14_step6_blocked_lt_3_core(self, temp_runs_dir):
        """Step 6 guard: < 3 core competitors → fail, not completed."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        from stages_v2 import STATUS_FAILED

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        # Only 2 selections
        orch._save_json_artifact(run_id, "05_selected_core_competitors.json", {
            "selections": [
                {"app_id": "id001", "app_name": "AppOne"},
                {"app_id": "id002", "app_name": "AppTwo"},
            ]
        })

        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4, 5]
        state.step_statuses = {str(i): "completed" for i in range(1, 6)}
        orch._save_state(state)

        final = orch.start(run_id)

        assert 6 not in final.completed_steps
        assert final.workflow_status in (STATUS_FAILED, "awaiting_core_selection")

    def test_15_step7_blocked_no_analysis_file(self, temp_runs_dir):
        """Step 7 blocked when 06 analysis file doesn't exist."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        from stages_v2 import STATUS_FAILED

        orch = WorkflowOrchestratorV2(base_dir=str(temp_runs_dir))
        run_id, _ = orch.prepare("Test task", keywords=["test"], country="cn")
        _write_minimal_artifacts(temp_runs_dir, run_id)

        orch.select_core_competitors(run_id, ["id001", "id002", "id003"], selected_by="test")

        # Do NOT create a 06 analysis file

        state = orch._load_state(run_id)
        state.completed_steps = [1, 2, 3, 4, 5, 6]
        state.step_statuses = {str(i): "completed" for i in range(1, 7)}
        state.workflow_status = "summarizing"
        orch._save_state(state)

        # Directly invoke step 7
        result = orch._execute_step(7, state)
        assert result is None

        state = orch._load_state(run_id)
        assert 7 not in state.completed_steps
        assert state.workflow_status == STATUS_FAILED
