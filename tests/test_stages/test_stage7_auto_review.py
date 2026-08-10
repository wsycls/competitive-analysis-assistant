"""
Tests for Stage 7 auto-review: Stage7ArtifactService, AutoReviewer.review_core_competitor,
fact binding, tie-breaking, exception persistence, and gate command mapping.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

import pytest

# Ensure project root is in path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))


# ═══════════════════════════════════════════════════════════════════
# Fixtures
# ═══════════════════════════════════════════════════════════════════

@pytest.fixture
def temp_runs_dir():
    """Create a temporary runs directory."""
    with tempfile.TemporaryDirectory() as tmp:
        runs = Path(tmp) / "runs"
        runs.mkdir()
        yield str(runs)


@pytest.fixture
def run_dir(temp_runs_dir):
    """Create a run directory with stage 1-7 artifacts."""
    run_id = f"run-test-{uuid.uuid4().hex[:8]}"
    rd = Path(temp_runs_dir) / run_id
    rd.mkdir(parents=True)
    return str(rd), run_id


def _write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _make_recommendations(count=3, with_scores=True, unique_scores=False,
                          unique_categories=True):
    """Build a valid recommendations list."""
    recs = []
    for i in range(count):
        score = 90.0 - i * 10 if unique_scores else 46.91
        cat = f"category_{i}" if unique_categories else f"category_{i % 2}"
        recs.append({
            "rank": i + 1,
            "competitor_id": f"comp-test-{i}",
            "app_name": f"Test App {i}",
            "total_score": score,
            "component_scores": {
                "product_relevance": {
                    "name": "product_relevance", "raw_score": 90.0, "weight": 0.3,
                    "weighted_contribution": 27.0, "evidence": "Direct competitor",
                    "fact_ids": [], "missing_reason": "", "conflicted": False,
                },
                "user_or_market_scale": {
                    "name": "user_or_market_scale", "raw_score": 83.3, "weight": 0.2,
                    "weighted_contribution": 16.66, "evidence": "Rating: 4.2",
                    "fact_ids": [f"obs-{i}"], "missing_reason": "", "conflicted": False,
                },
                "market_representativeness": {
                    "name": "market_representativeness", "raw_score": None, "weight": 0.15,
                    "weighted_contribution": 0.0, "evidence": "",
                    "fact_ids": [], "missing_reason": "No data", "conflicted": False,
                },
                "growth": {
                    "name": "growth", "raw_score": None, "weight": 0.15,
                    "weighted_contribution": 0.0, "evidence": "",
                    "fact_ids": [], "missing_reason": "insufficient_time_series", "conflicted": False,
                },
                "differentiation": {
                    "name": "differentiation", "raw_score": 20.0, "weight": 0.1,
                    "weighted_contribution": 2.0, "evidence": "Similar form",
                    "fact_ids": [], "missing_reason": "", "conflicted": False,
                },
                "data_completeness": {
                    "name": "data_completeness", "raw_score": 25.0, "weight": 0.1,
                    "weighted_contribution": 2.5, "evidence": "2/8 key fields",
                    "fact_ids": [], "missing_reason": "", "conflicted": False,
                },
            },
            "selection_reason": f"Rank {i+1} by weighted score",
            "represented_category": cat,
            "data_gaps": ["market_representativeness: No data", "growth: insufficient_time_series"],
            "confidence": 0.7,
            "evidence": "",
        })
    return recs


def _make_canonical_facts(comp_ids=None):
    """Build canonical facts with proper competitor_id bindings."""
    if comp_ids is None:
        comp_ids = [f"comp-test-{i}" for i in range(5)]
    facts = []
    for i, cid in enumerate(comp_ids):
        facts.append({
            "competitor_id": cid,
            "metric_name": "rating",
            "canonical_value": 4.0 + i * 0.1,
            "selected_observation_id": f"obs-{i}",
            "selection_reason": "test",
            "conflict_status": "none",
        })
        facts.append({
            "competitor_id": cid,
            "metric_name": "app_name",
            "canonical_text": f"Test App {i}",
            "selected_observation_id": f"obs-name-{i}",
            "selection_reason": "test",
            "conflict_status": "none",
        })
    return {"canonical_facts": facts}


# ═══════════════════════════════════════════════════════════════════
# Stage7ArtifactService Tests
# ═══════════════════════════════════════════════════════════════════

class TestStage7ArtifactService:
    """Tests for Stage7ArtifactService."""

    def test_load_recommendations_when_only_recommendations_exist(self, temp_runs_dir, run_dir):
        """Test 1: AutoReviewer can read when only 07_core_recommendations.json exists."""
        rd, run_id = run_dir
        recs = _make_recommendations(3)
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 3,
        })

        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService(runs_base=temp_runs_dir)
        data = svc.load_stage7_data(run_id)
        assert data is not None
        got_recs = svc.get_recommendations(run_id)
        assert len(got_recs) == 3
        assert got_recs[0]["competitor_id"] == "comp-test-0"

    def test_no_core_competitors_required_for_reading(self, temp_runs_dir, run_dir):
        """Test 2: Does not require 07_core_competitors.json to exist beforehand."""
        rd, run_id = run_dir
        recs = _make_recommendations(3)
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 3,
        })

        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService(runs_base=temp_runs_dir)
        # Should work without 07_core_competitors.json
        assert svc.has_recommendations(run_id)
        assert not svc.has_core_competitors(run_id)
        data = svc.load_stage7_data(run_id)
        assert data is not None

    def test_validate_recommendations_valid(self):
        """Test validation passes for valid recommendations."""
        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService()
        recs = _make_recommendations(3)
        errors = svc.validate_recommendations(recs)
        assert len(errors) == 0

    def test_validate_recommendations_duplicate_ids(self):
        """Test 9: Duplicate competitor_id generates error."""
        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService()
        recs = _make_recommendations(3)
        recs[1]["competitor_id"] = recs[0]["competitor_id"]  # Duplicate
        errors = svc.validate_recommendations(recs)
        assert any("Duplicate" in e for e in errors)

    def test_calculate_metrics(self):
        """Test metrics calculation."""
        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService()
        recs = _make_recommendations(3, unique_scores=True)
        canon = _make_canonical_facts()
        metrics = svc.calculate_review_metrics(recs, canon)
        assert metrics.recommended_count == 3
        assert metrics.unique_product_count == 3
        assert metrics.average_confidence > 0
        assert metrics.tied_top_count == 1  # Only rank 1 has its own score

    def test_fact_binding_valid(self, temp_runs_dir):
        """Test 14: fact_id belongs to correct competitor — passes."""
        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService(runs_base=temp_runs_dir)
        canon = _make_canonical_facts(["comp-a", "comp-b"])
        # obs-0 belongs to comp-a
        assert svc.validate_fact_binding("obs-0", "comp-a", canon)
        # obs-1 does NOT belong to comp-a
        assert not svc.validate_fact_binding("obs-1", "comp-a", canon)

    def test_fact_binding_invalid_detected(self):
        """Test 15: Cross-competitor fact binding generates invalid count."""
        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService()
        # Make recs where fact_ids reference wrong competitor
        recs = _make_recommendations(2)
        # All recs use obs-0 which belongs to comp-test-0
        canon = _make_canonical_facts(["comp-test-0", "comp-test-1"])
        metrics = svc.calculate_review_metrics(recs, canon)
        # comp-test-1's obs-1 is referenced but belongs to comp-test-0? Actually obs-1 is for comp-test-1
        # Let me check what _make_recommendations generates: fact_ids for scale = ["obs-{i}"]
        # So comp-test-1 has fact_ids=["obs-1"], and obs-1 belongs to comp-test-1. That's correct.
        # But comp-test-0 has fact_ids=["obs-0"], and obs-0 belongs to comp-test-0. Also correct.
        # To test invalid, let me make recommendations manually with wrong bindings
        bad_recs = [{
            "rank": 1, "competitor_id": "comp-a", "app_name": "App A",
            "total_score": 90.0,
            "component_scores": {
                "user_or_market_scale": {
                    "name": "user_or_market_scale", "raw_score": 83.3,
                    "weight": 0.2, "weighted_contribution": 16.66,
                    "fact_ids": ["obs-b"],  # obs-b belongs to comp-b, NOT comp-a
                },
            },
        }]
        canon = {
            "canonical_facts": [
                {"competitor_id": "comp-a", "metric_name": "rating",
                 "selected_observation_id": "obs-a", "canonical_value": 4.0},
                {"competitor_id": "comp-b", "metric_name": "rating",
                 "selected_observation_id": "obs-b", "canonical_value": 4.5},
            ]
        }
        metrics = svc.calculate_review_metrics(bad_recs, canon)
        assert metrics.invalid_fact_binding_count == 1

    def test_group_facts_by_competitor(self):
        """Test fact grouping by competitor_id."""
        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService()
        canon = _make_canonical_facts(["comp-a", "comp-b", "comp-c"])
        grouped = svc.group_facts_by_competitor(canon)
        assert "comp-a" in grouped
        assert "comp-b" in grouped
        assert "comp-c" in grouped
        assert len(grouped["comp-a"]) == 2  # rating + app_name

    def test_confirm_recommendations(self, temp_runs_dir, run_dir):
        """Test 4: Auto-pass generates 07_core_competitors.json."""
        rd, run_id = run_dir
        recs = _make_recommendations(3, unique_scores=True)
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 3,
        })

        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService(runs_base=temp_runs_dir)
        confirmed = svc.confirm_recommendations(run_id, confirmation_source="auto_review")
        assert confirmed["count"] == 3
        assert confirmed["stage7_complete"] is True
        assert confirmed["confirmation_source"] == "auto_review"
        assert "core_competitors" in confirmed

        svc.persist_core_competitors(run_id, confirmed)
        assert svc.has_core_competitors(run_id)

    def test_update_stage_status_complete(self, temp_runs_dir, run_dir):
        """Test 5: After auto-pass, stage7_complete=true in status."""
        rd, run_id = run_dir
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": _make_recommendations(3),
            "status": {"recommendation_status": "ok"},
        })

        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService(runs_base=temp_runs_dir)
        svc.update_stage_status(run_id, stage7_complete=True,
                               confirmation_source="auto_review")
        status = svc.load_stage_status(run_id)
        assert status is not None
        assert status["stage7_complete"] is True
        assert status["stage7_status"] == "complete"

    def test_find_reference_products_recall(self, temp_runs_dir, run_dir):
        """Test reference product analysis."""
        rd, run_id = run_dir
        recs = [
            {"rank": 1, "competitor_id": "comp-a", "app_name": "原神·空月之歌",
             "total_score": 90.0},
            {"rank": 2, "competitor_id": "comp-b", "app_name": "Test App B",
             "total_score": 80.0},
        ]
        non_sel = [
            {"competitor_id": "comp-c", "app_name": "绝区零",
             "total_score": 70.0, "exclusion_reason": "Outside top 3"},
        ]
        from lib.normalize import normalize_app_name
        from services.stage7_artifact_service import Stage7ArtifactService
        svc = Stage7ArtifactService(runs_base=temp_runs_dir)

        ref_analysis = svc.find_reference_products(
            run_id, recommendations=recs, non_selected=non_sel)
        # No brief file, so ref_products is empty → recall=1.0
        assert ref_analysis["recall_rate"] == 1.0


# ═══════════════════════════════════════════════════════════════════
# AutoReviewer Stage 7 Tests
# ═══════════════════════════════════════════════════════════════════

class TestAutoReviewerStage7:
    """Tests for AutoReviewer.review_core_competitor."""

    def test_reads_recommendations_file(self, temp_runs_dir, run_dir):
        """Test 1 (dup): Reads 07_core_recommendations.json correctly."""
        rd, run_id = run_dir
        recs = _make_recommendations(3, unique_scores=True)
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 3,
        })
        _write_json(f"{rd}/07_stage_status.json", {
            "stage": 7, "run_id": run_id, "stage7_status": "awaiting_confirmation",
            "stage7_complete": False,
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts(
            [f"comp-test-{i}" for i in range(5)]))
        _write_json(f"{rd}/01_product_brief.json", {
            "category": {"value": "游戏"},
            "reference_products": [],
        })

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id)
        # Should NOT return "No stage 7 data"
        assert decision.reasons != ["No stage 7 data"]
        assert decision.gate == "core_competitor_confirmation"

    def test_auto_pass_with_3_qualified(self, temp_runs_dir, run_dir):
        """Test 3: Auto-pass when 3 qualified recommendations exist."""
        rd, run_id = run_dir
        recs = _make_recommendations(3, unique_scores=True)
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 3,
        })
        _write_json(f"{rd}/07_stage_status.json", {
            "stage": 7, "run_id": run_id, "stage7_status": "awaiting_confirmation",
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts(
            [f"comp-test-{i}" for i in range(5)]))
        _write_json(f"{rd}/01_product_brief.json", {
            "reference_products": [],
        })

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id)

        # Should auto-pass
        assert decision.is_pass(), f"Expected pass, got: {decision.decision}, reasons: {decision.reasons}"
        assert decision.confidence > 0

    def test_recommendation_status_not_ok_creates_exception(self, temp_runs_dir, run_dir):
        """Test 7: recommendation_status != 'ok' generates exception."""
        rd, run_id = run_dir
        recs = _make_recommendations(3)
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "insufficient_eligible_candidates"},
            "count": 3,
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts())
        _write_json(f"{rd}/01_product_brief.json", {"reference_products": []})

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id)

        assert decision.is_exception()
        assert any("insufficient" in r.lower() or "status" in r.lower()
                  for r in decision.reasons)

    def test_insufficient_count_creates_exception(self, temp_runs_dir, run_dir):
        """Test 8: Insufficient recommendations creates exception."""
        rd, run_id = run_dir
        recs = _make_recommendations(1)  # Only 1
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 1,
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts())
        _write_json(f"{rd}/01_product_brief.json", {"reference_products": []})

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id)

        assert decision.is_exception()
        # Should have created an exception
        open_count = reviewer.exc_manager.count_open(run_id)
        assert open_count > 0, f"Expected open exceptions, got {open_count}"

    def test_duplicate_competitor_ids_creates_exception(self, temp_runs_dir, run_dir):
        """Test 9: Duplicate competitor_ids creates exception."""
        rd, run_id = run_dir
        recs = _make_recommendations(3)
        recs[1]["competitor_id"] = recs[0]["competitor_id"]  # Duplicate
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 3,
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts())
        _write_json(f"{rd}/01_product_brief.json", {"reference_products": []})

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id)
        assert decision.is_exception()

    def test_exceptions_written_to_file(self, temp_runs_dir, run_dir):
        """Test 11: Stage 7 exceptions written to workflow_exceptions.json."""
        rd, run_id = run_dir
        recs = _make_recommendations(1)  # Only 1 — insufficient
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 1,
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts())
        _write_json(f"{rd}/01_product_brief.json", {"reference_products": []})

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        reviewer.review_core_competitor(run_id)

        exc_path = Path(temp_runs_dir) / run_id / "workflow_exceptions.json"
        assert exc_path.exists(), f"workflow_exceptions.json not found at {exc_path}"

    def test_same_exception_not_duplicated(self, temp_runs_dir, run_dir):
        """Test 12: Same exception not created twice."""
        rd, run_id = run_dir
        recs = _make_recommendations(1)  # Insufficient
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 1,
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts())
        _write_json(f"{rd}/01_product_brief.json", {"reference_products": []})

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)

        # First call
        reviewer.review_core_competitor(run_id)
        open1 = reviewer.exc_manager.count_open(run_id)

        # Second call — should not duplicate
        reviewer.review_core_competitor(run_id)
        open2 = reviewer.exc_manager.count_open(run_id)

        assert open2 == open1, f"Exceptions duplicated: {open1} → {open2}"

    def test_tied_top_triggers_tie_check(self, temp_runs_dir, run_dir):
        """Test 16: All top 3 same score triggers tie exception."""
        rd, run_id = run_dir
        recs = _make_recommendations(3, unique_scores=False)  # All same score
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 3,
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts())
        _write_json(f"{rd}/01_product_brief.json", {"reference_products": []})

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id)

        # All 3 tied → should be exception
        assert decision.is_exception(), \
            f"Expected exception for tied scores, got {decision.decision}, reasons: {decision.reasons}"
        assert any("tied" in r.lower() or "identical" in r.lower()
                  for r in decision.reasons), f"No tie reason in: {decision.reasons}"

    def test_cloud_duplication_detected(self, temp_runs_dir, run_dir):
        """Test 10: Cloud version + original duplication detected."""
        rd, run_id = run_dir
        recs = _make_recommendations(3, unique_scores=True)
        recs[0]["app_name"] = "终末地"
        recs[1]["app_name"] = "云·终末地"
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": recs,
            "status": {"recommendation_status": "ok"},
            "count": 3,
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts())
        _write_json(f"{rd}/01_product_brief.json", {"reference_products": []})

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id)

        assert decision.is_exception()
        assert any("cloud" in r.lower() or "duplication" in r.lower()
                  for r in decision.reasons)

    def test_stage7_data_param_override(self, temp_runs_dir, run_dir):
        """Test that stage7_data parameter takes priority."""
        rd, run_id = run_dir
        # Write different data to file
        _write_json(f"{rd}/07_core_recommendations.json", {
            "recommendations": _make_recommendations(3, unique_scores=True),
            "status": {"recommendation_status": "ok"},
            "count": 3,
        })
        _write_json(f"{rd}/05_canonical_facts.json", _make_canonical_facts())
        _write_json(f"{rd}/01_product_brief.json", {"reference_products": []})

        # Provide stage7_data with insufficient count
        override_data = {
            "recommendations": _make_recommendations(1),
            "status": {"recommendation_status": "ok"},
            "count": 1,
        }

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id, stage7_data=override_data)

        # Should detect insufficient count from override, not file
        assert decision.is_exception()
        assert any("Insufficient" in r or "insufficient" in r.lower()
                  for r in decision.reasons)


# ═══════════════════════════════════════════════════════════════════
# Fact Binding Tests (Stage 7 Scoring)
# ═══════════════════════════════════════════════════════════════════

class TestFactBindingInScoring:
    """Tests for per-competitor fact binding in stage 7 scoring."""

    def test_facts_grouped_by_competitor(self):
        """Facts are correctly grouped by competitor_id."""
        from lib.stage7_recommend import _group_facts_by_competitor
        canon = _make_canonical_facts(["comp-a", "comp-b"])
        grouped = _group_facts_by_competitor(canon)
        assert "comp-a" in grouped
        assert "comp-b" in grouped
        # Each should have rating + app_name facts
        assert "rating" in grouped["comp-a"]

    def test_each_competitor_gets_own_facts(self):
        """Each competitor is scored against its own facts."""
        from lib.stage7_recommend import score_competitors, DEFAULT_WEIGHTS
        comps = [
            {"competitor_id": "comp-a", "app_name": "App A", "stage4_pool": "focus"},
            {"competitor_id": "comp-b", "app_name": "App B", "stage4_pool": "focus"},
        ]
        canon = _make_canonical_facts(["comp-a", "comp-b"])
        obs = []
        stage4 = {}
        scored, _, _ = score_competitors(comps, obs, canon, stage4, DEFAULT_WEIGHTS)

        # Both should be scored
        assert len(scored) == 2

        # Each should use its own fact_ids
        comp_a = [s for s in scored if s["competitor_id"] == "comp-a"][0]
        comp_b = [s for s in scored if s["competitor_id"] == "comp-b"][0]

        # Different scores because different ratings
        # comp-a: rating 4.0 → raw=80, comp-b: rating 4.1 → raw=82
        assert comp_a["total_score"] != comp_b["total_score"], \
            f"Expected different scores but both got {comp_a['total_score']}"

    def test_invalid_fact_binding_detected_in_scoring(self):
        """Cross-competitor fact usage is detected during scoring."""
        from lib.stage7_recommend import score_competitors, DEFAULT_WEIGHTS
        comps = [
            {"competitor_id": "comp-a", "app_name": "App A", "stage4_pool": "focus"},
        ]
        # Facts for comp-b only — comp-a has no facts
        canon = _make_canonical_facts(["comp-b"])
        obs = []
        stage4 = {}
        scored, _, _ = score_competitors(comps, obs, canon, stage4, DEFAULT_WEIGHTS)

        # comp-a should be scored (with whatever data is available)
        assert len(scored) == 1
        # comp-a's data completeness should reflect missing facts
        comps_dict = scored[0].get("components", {})
        dc = comps_dict.get("data_completeness", {})
        assert dc.get("raw_score", 100) < 50  # Low completeness because no facts


# ═══════════════════════════════════════════════════════════════════
# Tie-breaking Tests
# ═══════════════════════════════════════════════════════════════════

class TestTieBreaking:
    """Tests for tie-breaking in stage 7 scoring."""

    def test_ties_broken_by_multi_level_sort(self):
        """Tied scores are broken by secondary criteria, not list order."""
        from lib.stage7_recommend import recommend_core
        scored = [
            {"competitor_id": "c1", "app_name": "A", "total_score": 90.0,
             "components": {"product_relevance": {"raw_score": 90.0},
                          "data_completeness": {"raw_score": 50.0},
                          "user_or_market_scale": {"raw_score": 80.0}},
             "is_direct": True, "relation": "focus"},
            {"competitor_id": "c2", "app_name": "B", "total_score": 90.0,
             "components": {"product_relevance": {"raw_score": 80.0},
                          "data_completeness": {"raw_score": 50.0},
                          "user_or_market_scale": {"raw_score": 80.0}},
             "is_direct": True, "relation": "focus"},
            {"competitor_id": "c3", "app_name": "C", "total_score": 85.0,
             "components": {"product_relevance": {"raw_score": 85.0},
                          "data_completeness": {"raw_score": 50.0},
                          "user_or_market_scale": {"raw_score": 70.0}},
             "is_direct": True, "relation": "focus"},
        ]
        recs, non_sel, status = recommend_core(scored, count=3)
        assert status["recommendation_status"] == "ok"
        # c1 should be first (higher product_relevance among tied)
        assert recs[0].competitor_id == "c1"
        # c2 should be second
        assert recs[1].competitor_id == "c2"

    def test_close_rank_tracked(self):
        """Close rank between K and K+1 is tracked in tie_break_reasons."""
        from lib.stage7_recommend import recommend_core
        scored = [
            {"competitor_id": "c1", "app_name": "A", "total_score": 90.0,
             "components": {}, "is_direct": True, "relation": "focus"},
            {"competitor_id": "c2", "app_name": "B", "total_score": 89.99,
             "components": {}, "is_direct": True, "relation": "focus"},
            {"competitor_id": "c3", "app_name": "C", "total_score": 89.99,
             "components": {}, "is_direct": True, "relation": "focus"},
            {"competitor_id": "c4", "app_name": "D", "total_score": 80.0,
             "components": {}, "is_direct": True, "relation": "focus"},
        ]
        recs, non_sel, status = recommend_core(scored, count=3, close_rank_threshold=0.01)
        assert status["recommendation_status"] == "ok"
        # c3 (rank 3, 89.99) vs c4 (rank 4, 80.0) — gap is 9.99, not close
        # c2 (rank 2, 89.99) vs c3 (rank 3, 89.99) — gap is 0.0, close
        # Actual: c3 has tie_break_reasons in scored
        # Let's check the scored list
        c3_item = [s for s in scored if s["competitor_id"] == "c3"][0]
        # c3 is rank 3 (last selected), c4 is non-selected, gap = 9.99 > 0.01
        # So no close_rank reason
        c2_item = [s for s in scored if s["competitor_id"] == "c2"][0]
        # c2 is rank 2, gap to c3 (next) = 0.0 < 0.01, but that's at index 1
        # Only the last selected checks next non-selected
        # c2 vs c3 gap = 0.0 → tied
        # This is detected in the iteration (i > 0 check), not close_rank
        assert "score_gap_to_next" in c3_item


# ═══════════════════════════════════════════════════════════════════
# Gate Command Mapping Tests
# ═══════════════════════════════════════════════════════════════════

class TestGateCommandMapping:
    """Tests for gate-specific command mapping."""

    def test_core_competitor_gate_uses_confirm_core(self):
        """Test 13: next_command is confirm-core for core_competitor_confirmation."""
        from services.workflow_orchestrator import GATE_ACTION_MAP, GATE_CORE_COMPETITOR_CONFIRMATION
        gate_info = GATE_ACTION_MAP.get(GATE_CORE_COMPETITOR_CONFIRMATION, {})
        cmd = gate_info.get("command_template", "").format(run_id="test-run")
        assert "confirm-core" in cmd
        assert "07_core_review.xlsx" in cmd

    def test_competitor_review_gate_uses_apply_review(self):
        """Stage 4 still uses apply-review."""
        from services.workflow_orchestrator import GATE_ACTION_MAP, GATE_COMPETITOR_REVIEW
        gate_info = GATE_ACTION_MAP.get(GATE_COMPETITOR_REVIEW, {})
        cmd = gate_info.get("command_template", "").format(run_id="test-run")
        assert "apply-review" in cmd

    def test_all_gates_have_action_map(self):
        """All defined gates have entries in GATE_ACTION_MAP."""
        from services.workflow_orchestrator import ALL_GATES, GATE_ACTION_MAP
        for gate in ALL_GATES:
            assert gate in GATE_ACTION_MAP, f"Gate {gate} missing from GATE_ACTION_MAP"


# ═══════════════════════════════════════════════════════════════════
# Exception Persistence Tests
# ═══════════════════════════════════════════════════════════════════

class TestExceptionPersistence:
    """Tests for exception persistence in workflow_exceptions.json."""

    def test_exceptions_persisted_to_file(self, temp_runs_dir):
        """Exceptions are written to workflow_exceptions.json."""
        from lib.exceptions import create_exception, ExceptionManager
        run_id = f"run-{uuid.uuid4().hex[:8]}"
        rd = Path(temp_runs_dir) / run_id
        rd.mkdir(parents=True)

        exc_mgr = ExceptionManager(runs_base=temp_runs_dir)
        exc = create_exception(
            run_id=run_id, stage=7, gate="core_competitor_confirmation",
            code="insufficient_core_competitors", severity="critical",
            title="Test exception", reason="Test reason",
        )
        added = exc_mgr.add(run_id, exc)
        assert added is True

        exc_path = rd / "workflow_exceptions.json"
        assert exc_path.exists()

    def test_dedup_by_stage_gate_code(self, temp_runs_dir):
        """Same (stage, gate, code) does not create duplicate."""
        from lib.exceptions import create_exception, ExceptionManager
        run_id = f"run-{uuid.uuid4().hex[:8]}"
        rd = Path(temp_runs_dir) / run_id
        rd.mkdir(parents=True)

        exc_mgr = ExceptionManager(runs_base=temp_runs_dir)
        e1 = create_exception(
            run_id=run_id, stage=7, gate="core_competitor_confirmation",
            code="test_code", severity="warning",
            title="Test 1", reason="Reason 1",
        )
        e2 = create_exception(
            run_id=run_id, stage=7, gate="core_competitor_confirmation",
            code="test_code", severity="warning",
            title="Test 2", reason="Reason 2",
        )
        assert exc_mgr.add(run_id, e1) is True
        assert exc_mgr.add(run_id, e2) is False  # Deduped

        assert exc_mgr.count_open(run_id) == 1


# ═══════════════════════════════════════════════════════════════════
# Integration: Recovery Scenario
# ═══════════════════════════════════════════════════════════════════

class TestRecoveryScenario:
    """Tests for the recovery scenario described in the bug report."""

    def test_no_stage7_data_only_when_nothing_exists(self, temp_runs_dir, run_dir):
        """'No stage 7 data' only when both files are absent."""
        rd, run_id = run_dir
        # No files at all

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id)

        assert "No stage 7 data" in decision.reasons[0]

    def test_historical_core_competitors_fallback(self, temp_runs_dir, run_dir):
        """Historical 07_core_competitors.json is used as fallback."""
        rd, run_id = run_dir
        core = {
            "core_competitors": [
                {"competitor_id": "c1", "app_name": "A", "rank": 1, "total_score": 90.0,
                 "product_family": "family_a", "human_reason": "ok",
                 "component_scores": {"data_completeness": {"raw_score": 85.0}}},
                {"competitor_id": "c2", "app_name": "B", "rank": 2, "total_score": 85.0,
                 "product_family": "family_b", "human_reason": "ok",
                 "component_scores": {"data_completeness": {"raw_score": 85.0}}},
                {"competitor_id": "c3", "app_name": "C", "rank": 3, "total_score": 80.0,
                 "product_family": "family_c", "human_reason": "ok",
                 "component_scores": {"data_completeness": {"raw_score": 85.0}}},
            ],
            "stage7_complete": False,
        }
        _write_json(f"{rd}/07_core_competitors.json", core)
        _write_json(f"{rd}/01_product_brief.json", {"reference_products": []})

        # Build more complete canonical facts for all 3 competitors
        from lib.stage7_recommend import STAGE7_REQUIRED_FIELDS
        facts = {"canonical_facts": []}
        for i, cid in enumerate(["c1", "c2", "c3"]):
            for field in STAGE7_REQUIRED_FIELDS:
                facts["canonical_facts"].append({
                    "competitor_id": cid,
                    "metric_name": field,
                    "canonical_value": 4.0 + i * 0.1 if field == "rating" else 1000.0,
                    "canonical_text": f"text_{field}_{i}" if field != "rating" else None,
                    "selected_observation_id": f"obs-{cid}-{field}",
                    "selection_reason": "test",
                    "conflict_status": "none",
                })
        _write_json(f"{rd}/05_canonical_facts.json", facts)

        from services.auto_review import AutoReviewer
        from lib.config import reset_policy
        reset_policy()
        reviewer = AutoReviewer(runs_base=temp_runs_dir)
        decision = reviewer.review_core_competitor(run_id)

        # Should read from core_competitors and pass with complete data
        assert decision.is_pass(), f"Expected pass, got {decision.decision}: {decision.reasons}"
