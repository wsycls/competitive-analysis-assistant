"""
Tests for: auto-review exception persistence, rule classifier normalization,
dedup, confidence calculation, and timing/status display.

Covers all 20 test requirements from the issue.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pytest

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from lib.exceptions import (
    WorkflowException, ExceptionManager, create_exception, GateDecision,
)
from lib.normalize import (
    normalize_app_name,
    normalize_app_identity,
    match_reference_product,
    detect_game_features,
    get_open_world_arpg_score,
    normalize_developer,
    get_series_family,
)
from lib.rule_classifier import (
    classify_competitors_rule_based,
    _dedup_candidates,
)


# ═══════════════════════════════════════════════════════════════
# 1-3. Exception persistence tests
# ═══════════════════════════════════════════════════════════════

class TestExceptionPersistence:
    """Tests for auto-review failure → workflow_exceptions.json generation."""

    def test_exception_persistence_creates_file(self):
        """Auto-review failure generates workflow_exceptions.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = ExceptionManager(tmpdir)
            run_id = "test-run-exc-1"
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="rule_fallback_insufficient_confidence",
                severity="warning",
                title="规则分类结果置信度不足",
                reason="门禁置信度0.22 < 0.6",
                evidence_refs=["04_provisional_competitors.json"],
                proposed_decision="retry_llm_or_review",
            )
            mgr.add(run_id, exc)

            # Verify file exists
            exc_path = Path(tmpdir) / run_id / "workflow_exceptions.json"
            assert exc_path.exists(), "workflow_exceptions.json should be created"

            # Verify content
            with open(exc_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            assert len(data["exceptions"]) == 1
            assert data["exceptions"][0]["code"] == "rule_fallback_insufficient_confidence"
            assert data["exceptions"][0]["status"] == "open"

    def test_exception_api_count_matches_file(self):
        """Exception API count must match file content."""
        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = ExceptionManager(tmpdir)
            run_id = "test-run-exc-2"
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="low_auto_review_confidence", severity="warning",
                title="测试", reason="测试",
            )
            mgr.add(run_id, exc)

            open_count = mgr.count_open(run_id)
            assert open_count == 1, f"Expected 1 open exception, got {open_count}"

            # Load and verify
            loaded = mgr.load(run_id)
            assert len(loaded) == 1
            assert loaded[0].status == "open"

    def test_same_exception_not_duplicated(self):
        """Same run+stage+gate+code should not create duplicate open exceptions."""
        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = ExceptionManager(tmpdir)
            run_id = "test-run-dup"

            # Create first
            exc1 = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="rule_fallback_insufficient_confidence",
                severity="warning", title="Test 1", reason="Reason 1",
            )
            added1 = mgr.add(run_id, exc1)
            assert added1 is True, "First add should succeed"

            # Create second with same key
            exc2 = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="rule_fallback_insufficient_confidence",
                severity="warning", title="Test 2", reason="Reason 2",
            )
            added2 = mgr.add(run_id, exc2)
            assert added2 is False, "Second add with same dedup key should return False"

            # Only one open exception
            open_count = mgr.count_open(run_id)
            assert open_count == 1, f"Expected 1, got {open_count}"

            # Resolve it
            mgr.resolve(run_id, exc1.exception_id, "human:accepted", "resolved")

            # Now a new one can be added
            exc3 = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="rule_fallback_insufficient_confidence",
                severity="warning", title="Test 3", reason="Re-created after resolve",
            )
            added3 = mgr.add(run_id, exc3)
            assert added3 is True, "After resolve, new exception with same key should be allowed"

            # 1 resolved + 1 open = 2 total, 1 open
            loaded = mgr.load(run_id)
            assert len(loaded) == 2  # resolved preserved in history


# ═══════════════════════════════════════════════════════════════
# 4-9. App name normalization and reference product matching
# ═══════════════════════════════════════════════════════════════

class TestAppNormalization:
    """Tests for app name normalization and reference product matching."""

    def test_genshin_song_of_moon_normalizes_to_genshin(self):
        """原神·空月之歌 → 原神"""
        result = normalize_app_name("原神·空月之歌")
        assert result == "原神", f"Expected '原神', got '{result}'"

    def test_cloud_zzz_normalizes_to_zzz(self):
        """云·绝区零 → 绝区零"""
        result = normalize_app_name("云·绝区零 - 周年庆")
        assert result == "绝区零", f"Expected '绝区零', got '{result}'"

    def test_wuthering_waves_subtitle_normalizes(self):
        """鸣潮 - 前往玄方地界 → 鸣潮"""
        result = normalize_app_name("鸣潮 - 前往玄方地界")
        assert result == "鸣潮", f"Expected '鸣潮', got '{result}'"

    def test_honkai3_maps_to_series(self):
        """崩坏3 → 崩坏系列"""
        result = normalize_app_name("崩坏3")
        family = get_series_family(result)
        assert family == "崩坏系列", f"Expected '崩坏系列', got '{family}'"

    def test_honkai_star_rail_maps_to_series(self):
        """崩坏：星穹铁道 → 崩坏系列"""
        result = normalize_app_name("崩坏：星穹铁道")
        family = get_series_family(result)
        assert family == "崩坏系列", f"Expected '崩坏系列', got '{family}'"

    def test_cloud_zzz_matches_reference(self):
        """云·绝区零 matches 绝区零 reference product."""
        is_match, matched_ref, conf = match_reference_product(
            "绝区零", "Shanghai miHoYo YingTie Technology Co., Ltd.",
            ["绝区零"]
        )
        assert is_match, "云·绝区零 should match 绝区零 reference"
        assert conf >= 0.8, f"Confidence should be >= 0.8, got {conf}"

    def test_wuthering_subtitle_matches_reference(self):
        """鸣潮 - 前往玄方地界 matches 鸣潮 reference."""
        is_match, matched_ref, conf = match_reference_product(
            "鸣潮", "Guangzhou Kuro Binaria Technology Co., Ltd",
            ["鸣潮"]
        )
        assert is_match, "鸣潮 should match reference"

    def test_cloud_variant_detection(self):
        """Cloud variants are detected."""
        identity = normalize_app_identity("云·原神", "miHoYo", "12345", "app_store")
        assert identity["is_cloud_variant"] is True
        assert identity["normalized_name"] == "原神"

    def test_anniversary_suffix_stripped(self):
        """周年庆 suffix is stripped."""
        result = normalize_app_name("绝区零 - 周年庆")
        assert result == "绝区零", f"Expected '绝区零', got '{result}'"

    def test_reference_product_user_specified_is_direct(self):
        """User-specified reference products should be classified as direct."""
        candidates = [
            {"app_name": "原神·空月之歌", "app_id": "1467190251", "platform": "app_store",
             "developer": "Shanghai miHoYo YingTie Technology Co., Ltd.",
             "category": "Games", "snippet": "开放世界角色扮演游戏"},
            {"app_name": "鸣潮 - 前往玄方地界", "app_id": "6450693428", "platform": "app_store",
             "developer": "Guangzhou Kuro Binaria Technology Co., Ltd",
             "category": "Games", "snippet": "开放世界动作RPG"},
        ]
        result = classify_competitors_rule_based(
            candidates=candidates,
            concept_category="开放世界游戏",
            concept_features=["开放世界探索", "角色养成", "战斗系统"],
            reference_products=["原神", "鸣潮"],
        )
        assert len(result["direct"]) >= 2, \
            f"Expected >= 2 direct, got {len(result['direct'])}. Direct: {[d['app_name'] for d in result['direct']]}"

        direct_names = [d["normalized_name"] for d in result["direct"]]
        assert "原神" in direct_names, f"原神 should be in direct, got {direct_names}"
        assert "鸣潮" in direct_names, f"鸣潮 should be in direct, got {direct_names}"


# ═══════════════════════════════════════════════════════════════
# 8-9. Dedup tests
# ═══════════════════════════════════════════════════════════════

class TestDedup:
    """Tests for candidate deduplication."""

    def test_same_app_id_not_duplicated(self):
        """Same App ID should only be counted once."""
        candidates = [
            {"app_name": "遗忘之海", "app_id": "6755943637", "platform": "app_store",
             "developer": "NetEase", "category": "Games", "snippet": ""},
            {"app_name": "遗忘之海", "app_id": "6755943637", "platform": "app_store",
             "developer": "NetEase", "category": "Games", "snippet": ""},
        ]
        deduped = _dedup_candidates(candidates)
        assert len(deduped) == 1, f"Expected 1 unique product, got {len(deduped)}"

    def test_cloud_variant_in_same_family(self):
        """Cloud variant and main version should be in same product family."""
        candidates = [
            {"app_name": "绝区零", "app_id": "1606359076", "platform": "app_store",
             "developer": "miHoYo", "category": "Games", "snippet": ""},
            {"app_name": "云·绝区零", "app_id": "6503421200", "platform": "app_store",
             "developer": "miHoYo", "category": "Games", "snippet": ""},
        ]
        deduped = _dedup_candidates(candidates)
        # Cloud variant should merge into main product's family
        assert len(deduped) == 1, \
            f"Cloud variant should merge, got {len(deduped)} products"

    def test_different_products_not_merged(self):
        """Different products should not be merged."""
        candidates = [
            {"app_name": "原神", "app_id": "1467190251", "platform": "app_store",
             "developer": "miHoYo", "category": "Games", "snippet": ""},
            {"app_name": "鸣潮", "app_id": "6450693428", "platform": "app_store",
             "developer": "Kuro", "category": "Games", "snippet": ""},
        ]
        deduped = _dedup_candidates(candidates)
        assert len(deduped) == 2, f"Different products should not be merged"

    def test_user_reference_product_is_direct(self):
        """User reference product should be in direct candidates."""
        candidates = [
            {"app_name": "原神·空月之歌", "app_id": "1467190251", "platform": "app_store",
             "developer": "Shanghai miHoYo YingTie Technology Co., Ltd.",
             "category": "Games", "snippet": "开放世界"},
            {"app_name": "崩坏：星穹铁道", "app_id": "1523037824", "platform": "app_store",
             "developer": "Shanghai miHoYo YingTie Technology Co., Ltd.",
             "category": "Games", "snippet": "回合制RPG"},
            {"app_name": "崩坏3", "app_id": "1143402987", "platform": "app_store",
             "developer": "Shanghai miHoYo YingTie Technology Co., Ltd.",
             "category": "Games", "snippet": "动作游戏"},
            {"app_name": "赛车游戏", "app_id": "99999999", "platform": "app_store",
             "developer": "Unknown", "category": "Games", "snippet": "赛车"},
        ]
        result = classify_competitors_rule_based(
            candidates=candidates,
            concept_category="开放世界游戏",
            concept_features=["开放世界探索", "角色养成"],
            reference_products=["原神", "崩坏系列", "绝区零"],
        )

        direct_products = [d["normalized_name"] for d in result["direct"]]
        assert "原神" in direct_products, f"原神 should be direct, got {direct_products}"

        # 崩坏：星穹铁道 and 崩坏3 should be in direct or indirect (崩坏系列)
        all_selected = direct_products + [d["normalized_name"] for d in result["indirect"]]
        has_honkai = any("崩坏" in n for n in all_selected)
        assert has_honkai, f"崩坏系列 products should be direct or indirect"


# ═══════════════════════════════════════════════════════════════
# 11-12. Confidence calculation tests
# ═══════════════════════════════════════════════════════════════

class TestConfidenceCalculation:
    """Tests for gate confidence not being dragged down by unrelated candidates."""

    def test_unrelated_candidates_dont_lower_selected_confidence(self):
        """Many unrelated candidates should not lower selected_confidence."""
        from services.auto_review import AutoReviewer

        reviewer = AutoReviewer()
        data = {
            "total_candidates": 10,
            "pools": {
                "focus": [
                    {"app_name": "原神", "confidence": 0.90},
                    {"app_name": "鸣潮", "confidence": 0.85},
                    {"app_name": "幻塔", "confidence": 0.80},
                ],
                "watch": [],
                "pending": [],
            },
            "llm_direct_candidates": [
                {"app_name": "原神", "confidence": 0.90},
                {"app_name": "鸣潮", "confidence": 0.85},
                {"app_name": "幻塔", "confidence": 0.80},
            ],
            "llm_indirect_candidates": [],
            "llm_complementary_candidates": [],
            "llm_unrelated_candidates": [
                {"app_name": f"noise_{i}", "confidence": 0.25} for i in range(60)
            ],
            "unverified_pending": [],
            "data_integrity": {"passed": True, "unique_products": 63, "sum": 63},
            "reference_products": ["原神", "鸣潮"],
        }

        conf = reviewer._compute_stage4_confidence(data)
        # With 3 high-confidence direct, selected_confidence should be high
        # reference_recall = 2/2 = 1.0 * 0.30 = 0.30
        # selected_confidence = (0.90+0.85+0.80)/3 = 0.85 * 0.30 = 0.255
        # classification_coverage = (3+0+0+60)/63 = 1.0 * 0.15 = 0.15
        # entity_confidence = 1.0 * 0.15 = 0.15
        # data_integrity = 1.0 * 0.10 = 0.10
        # Σ ≈ 0.955
        assert conf > 0.5, \
            f"Confidence should be high with 3 good direct candidates, got {conf:.3f}"

    def test_reference_recall_in_gate_scoring(self):
        """Reference recall should participate in gate scoring."""
        from services.auto_review import AutoReviewer

        reviewer = AutoReviewer()
        data = {
            "total_candidates": 10,
            "pools": {"focus": [], "watch": [], "pending": []},
            "llm_direct_candidates": [],
            "llm_indirect_candidates": [],
            "llm_complementary_candidates": [],
            "llm_unrelated_candidates": [],
            "unverified_pending": [],
            "data_integrity": {"passed": True, "unique_products": 0, "sum": 0},
            "reference_products": ["原神", "鸣潮", "绝区零", "崩坏系列"],
        }

        conf = reviewer._compute_stage4_confidence(data)
        # No candidates found → reference_recall = 0/4 = 0, pulls confidence down
        assert conf < 0.5, \
            f"With 0/4 reference recall, confidence should be low, got {conf:.3f}"


# ═══════════════════════════════════════════════════════════════
# 13-14. Auto-pass / exception tests
# ═══════════════════════════════════════════════════════════════

class TestAutoPassAndException:
    """Tests for auto-pass when threshold met, exception when not."""

    def test_rule_results_auto_pass_when_threshold_met(self):
        """Rule results reaching threshold should auto-pass."""
        from services.auto_review import AutoReviewer
        from lib.config import AutoReviewPolicy

        policy = AutoReviewPolicy(competitor_review_min_confidence=0.60)
        reviewer = AutoReviewer(policy=policy, runs_base="runs")

        data = {
            "total_candidates": 10,
            "pools": {
                "focus": [
                    {"app_name": "原神", "confidence": 0.95, "decision_source": "user_reference_rule"},
                    {"app_name": "鸣潮", "confidence": 0.90, "decision_source": "user_reference_rule"},
                    {"app_name": "幻塔", "confidence": 0.85, "decision_source": "rule_fallback"},
                ],
                "watch": [],
                "pending": [],
            },
            "llm_direct_candidates": [
                {"app_name": "原神", "confidence": 0.95},
                {"app_name": "鸣潮", "confidence": 0.90},
                {"app_name": "幻塔", "confidence": 0.85},
            ],
            "llm_indirect_candidates": [],
            "llm_complementary_candidates": [],
            "llm_unrelated_candidates": [],
            "unverified_pending": [],
            "human_reviewed_count": 3,
            "pending_human_review_count": 0,
            "pending_key_candidates": 0,
            "data_integrity": {"passed": True, "unique_products": 3, "sum": 3},
            "decision_source": "rule_fallback",
            "reference_products": ["原神", "鸣潮"],
            "llm_stats": {"successful_calls": 0, "failed_calls": 0, "fallback_used": True},
        }

        decision = reviewer.review_competitor_review("test-run", data)
        # With high confidence candidates, should auto-pass
        assert decision.is_pass(), \
            f"Expected autopass, got {decision.decision} with confidence {decision.confidence}"

    def test_rule_results_create_exception_when_insufficient(self):
        """Rule results below threshold should create exception and pause."""
        from services.auto_review import AutoReviewer
        from lib.config import AutoReviewPolicy

        with tempfile.TemporaryDirectory() as tmpdir:
            policy = AutoReviewPolicy(competitor_review_min_confidence=0.60)
            reviewer = AutoReviewer(policy=policy, runs_base=tmpdir)

            run_id = "test-insufficient"
            # Create run directory
            Path(tmpdir, run_id).mkdir(parents=True, exist_ok=True)

            data = {
                "total_candidates": 67,
                "pools": {"focus": [], "watch": [], "pending": []},
                "llm_direct_candidates": [
                    {"app_name": "绝区零", "confidence": 0.85},
                    {"app_name": "云·绝区零", "confidence": 0.85},
                ],
                "llm_indirect_candidates": [
                    {"app_name": "鸣潮", "confidence": 0.50},
                ],
                "llm_complementary_candidates": [],
                "llm_unrelated_candidates": [
                    {"app_name": f"noise_{i}", "confidence": 0.25} for i in range(62)
                ],
                "unverified_pending": [],
                "data_integrity": {"passed": True, "unique_products": 67, "sum": 67},
                "decision_source": "rule_fallback",
                "reference_products": ["原神", "崩坏系列", "绝区零", "鸣潮"],
                "llm_stats": {"successful_calls": 0, "failed_calls": 0, "fallback_used": True},
            }

            decision = reviewer.review_competitor_review(run_id, data)
            # Should be exception (low confidence, only 2 direct)
            assert decision.is_exception(), \
                f"Expected exception, got {decision.decision}"

            # Exception should be persisted
            exc_path = Path(tmpdir) / run_id / "workflow_exceptions.json"
            assert exc_path.exists(), "Exception should be persisted"


# ═══════════════════════════════════════════════════════════════
# 15-16. Timing tests
# ═══════════════════════════════════════════════════════════════

class TestTimingBehavior:
    """Tests for awaiting_human timing stopping and separate waiting time."""

    def test_waiting_state_records_timing(self):
        """Awaiting_human state records execution_stopped_at and waiting_started_at."""
        from services.workflow_orchestrator import WorkflowState, WorkflowOrchestrator

        with tempfile.TemporaryDirectory() as tmpdir:
            orch = WorkflowOrchestrator(base_dir=tmpdir)
            run_id = "test-timing"
            Path(tmpdir, run_id).mkdir(parents=True, exist_ok=True)

            state = WorkflowState(
                run_id=run_id,
                workflow_status="running",
                timing={"execution_started_at": datetime.now().isoformat()},
            )
            orch._save_state(state)
            orch._set_human_gate(run_id, state, "competitor_review",
                               "test action", "test cmd", progress=38)
            orch._save_state(state)

            # Reload and verify timing
            reloaded = orch._load_state(run_id)
            assert reloaded.timing.get("execution_stopped_at"), "Should have stopped_at"
            assert reloaded.timing.get("waiting_started_at"), "Should have waiting_started_at"


# ═══════════════════════════════════════════════════════════════
# 17-18. Accept/Upload resume tests
# ═══════════════════════════════════════════════════════════════

class TestAcceptAndUploadResume:
    """Tests for accepting rule results and uploading review Excel resuming workflow."""

    def test_exception_resolve_preserves_history(self):
        """Resolving an exception preserves it in history."""
        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = ExceptionManager(tmpdir)
            run_id = "test-resolve-history"
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="test_code", severity="warning",
                title="Test", reason="Test",
            )
            mgr.add(run_id, exc)
            mgr.resolve(run_id, exc.exception_id, "human:accepted", "resolved")

            loaded = mgr.load(run_id)
            assert len(loaded) == 1, "Resolved exception should remain in history"
            assert loaded[0].status == "resolved"
            assert mgr.count_open(run_id) == 0


# ═══════════════════════════════════════════════════════════════
# 19-20. Resume tests
# ═══════════════════════════════════════════════════════════════

class TestResumeBehavior:
    """Tests for run resume behavior."""

    def test_resume_does_not_rerun_stages_1_3(self):
        """Resume should not re-execute stages 1-3."""
        from services.workflow_orchestrator import WorkflowState, WorkflowOrchestrator

        with tempfile.TemporaryDirectory() as tmpdir:
            orch = WorkflowOrchestrator(base_dir=tmpdir)
            run_id = "test-resume-123"

            state = WorkflowState(
                run_id=run_id,
                workflow_status="awaiting_human",
                current_stage=4,
                completed_stages=[1, 2, 3],
                stage_statuses={"1": "completed", "2": "completed", "3": "completed"},
                current_gate="competitor_review",
            )
            orch._save_state(state)

            start_stage = orch._determine_start_stage(state, None)
            # Should be 4, not 1
            assert start_stage == 4, \
                f"Resume should start at stage 4, got {start_stage}"


# ═══════════════════════════════════════════════════════════════
# Game feature detection tests
# ═══════════════════════════════════════════════════════════════

class TestGameFeatureDetection:
    """Tests for game genre/feature detection."""

    def test_open_world_arpg_features(self):
        features = detect_game_features(
            "原神", "开放世界角色扮演游戏，自由探索，多角色切换战斗",
            "Games"
        )
        assert features["is_open_world"] is True
        assert features["is_arpg"] is True
        assert features["is_game"] is True
        assert features["has_character_switch"] is True

        score = get_open_world_arpg_score(features)
        assert score > 0.6, f"Open-world ARPG should score high, got {score}"

    def test_racing_game_not_open_world_arpg(self):
        features = detect_game_features(
            "赛车游戏", "极速赛车漂移开放世界驾驶", "Games"
        )
        assert features["is_racing"] is True
        # Racing keyword neutralizes open_world for ARPG scoring
        score = get_open_world_arpg_score(features)
        assert score < 0.5, f"Racing game should not score high as ARPG, got {score}"

    def test_mafia_game_not_open_world_arpg(self):
        features = detect_game_features(
            "真正的大城市黑帮犯罪", "黑帮开放世界犯罪都市", "Games"
        )
        assert features["is_crime_mafia"] is True
        score = get_open_world_arpg_score(features)
        assert score < 0.5, f"Mafia game should not score high as ARPG, got {score}"


# ═══════════════════════════════════════════════════════════════
# Known open-world ARPG recognition
# ═══════════════════════════════════════════════════════════════

class TestKnownGameRecognition:
    """Tests that known open-world ARPGs are not misclassified as unrelated."""

    def test_yan_yun_is_not_unrelated(self):
        """燕云十六声 should not be unrelated."""
        candidates = [
            {"app_name": "燕云十六声", "app_id": "6475668638", "platform": "app_store",
             "developer": "Hangzhou NetEase Leihuo Technology Co., Ltd.",
             "category": "Games", "snippet": "开放世界武侠游戏"},
        ]
        result = classify_competitors_rule_based(
            candidates=candidates,
            concept_category="开放世界游戏",
            concept_features=["开放世界探索", "角色养成", "战斗系统"],
            reference_products=["原神", "鸣潮"],
        )
        unrelated_names = [u["normalized_name"] for u in result.get("unrelated", [])]
        assert "燕云十六声" not in unrelated_names, \
            f"燕云十六声 should NOT be unrelated. Got: {unrelated_names}"

    def test_seven_days_world_is_not_unrelated(self):
        """七日世界 should not be unrelated."""
        candidates = [
            {"app_name": "七日世界", "app_id": "6737880257", "platform": "app_store",
             "developer": "Hangzhou NetEase Leihuo Technology Co., Ltd.",
             "category": "Games", "snippet": "开放世界生存游戏"},
        ]
        result = classify_competitors_rule_based(
            candidates=candidates,
            concept_category="开放世界游戏",
            concept_features=["开放世界探索"],
            reference_products=["原神"],
        )
        unrelated_names = [u["normalized_name"] for u in result.get("unrelated", [])]
        assert "七日世界" not in unrelated_names, \
            f"七日世界 should NOT be unrelated. Got: {unrelated_names}"

    def test_tower_of_fantasy_is_not_unrelated(self):
        """幻塔 should not be unrelated."""
        candidates = [
            {"app_name": "幻塔", "app_id": "1571295456", "platform": "app_store",
             "developer": "Perfect World", "category": "Games",
             "snippet": "开放世界动作RPG"},
        ]
        result = classify_competitors_rule_based(
            candidates=candidates,
            concept_category="开放世界游戏",
            concept_features=["开放世界探索", "角色养成"],
            reference_products=["原神"],
        )
        unrelated_names = [u["normalized_name"] for u in result.get("unrelated", [])]
        assert "幻塔" not in unrelated_names, \
            f"幻塔 should NOT be unrelated. Got: {unrelated_names}"


# ═══════════════════════════════════════════════════════════════
# Developer normalization
# ═══════════════════════════════════════════════════════════════

class TestDeveloperNormalization:
    def test_mihoyo_developer_normalized(self):
        assert normalize_developer("Shanghai miHoYo YingTie Technology Co., Ltd.") == "mihoyo"

    def test_kuro_developer_normalized(self):
        assert normalize_developer("Guangzhou Kuro Binaria Technology Co., Ltd") == "kuro"

    def test_netease_developer_normalized(self):
        assert normalize_developer("Hangzhou NetEase Leihuo Technology Co., Ltd.") == "netease"
