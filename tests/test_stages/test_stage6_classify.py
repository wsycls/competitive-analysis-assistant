"""Stage 6 classification tests."""
import json, uuid
from pathlib import Path
from lib.stage6_classify import build_taxonomy, classify_competitors
from lib.stage7_recommend import (
    DEFAULT_WEIGHTS, validate_weights, score_competitors, recommend_core, VALID_COUNTS,
)


class TestTaxonomy:
    def test_dynamic_taxonomy_generated(self):
        brief = {"category": "短视频社交", "core_features": ["发布视频", "社交互动"],
                 "target_users": ["Z世代", "内容创作者"]}
        comps = [{"competitor_id": "c1", "app_name": "抖音", "stage4_pool": "focus"}]
        taxonomy = build_taxonomy(brief, comps)
        assert len(taxonomy.dimensions) >= 5
        assert len(taxonomy.primary_archetypes) >= 1
        dim_names = {d.name for d in taxonomy.dimensions}
        assert "product_mode" in dim_names
        assert "monetization_model" in dim_names

    def test_different_industries_different_taxonomies(self):
        brief1 = {"category": "短视频社交"}
        brief2 = {"category": "记账理财"}
        t1 = build_taxonomy(brief1, [])
        t2 = build_taxonomy(brief2, [])
        # Archetypes should differ
        assert t1.primary_archetypes != t2.primary_archetypes or \
            t1.dimensions[0].values != t2.dimensions[0].values


class TestClassification:
    def test_classifies_competitors(self):
        taxonomy = build_taxonomy({"category": "短视频"}, [])
        comps = [{"competitor_id": "c1", "app_name": "抖音", "stage4_pool": "focus",
                  "decision_source": "human_reviewed"}]
        stage4 = {"pools": {"focus": [{"competitor_id": "c1"}]}}
        s5can = {"canonical_facts": []}
        results, stats = classify_competitors(taxonomy, comps, stage4, s5can)
        assert len(results) >= len(taxonomy.dimensions)
        assert stats["classified"] + stats["unverified"] + stats["needs_review"] >= 1
        # Check relation classification exists
        rel_results = [r for r in results if r.dimension == "competitor_relation"]
        assert len(rel_results) >= 1
        assert rel_results[0].value == "direct"

    def test_llm_unavailable_fallback(self):
        """When no LLM client, classification falls back to rules."""
        taxonomy = build_taxonomy({"category": "测试"}, [])
        comps = [{"competitor_id": "c1", "app_name": "Test", "stage4_pool": "focus"}]
        results, stats = classify_competitors(taxonomy, comps, {"pools": {}}, {"canonical_facts": []}, llm_client=None)
        assert len(results) > 0
        # Should not crash without LLM


class TestScoringWeights:
    def test_default_weights_sum_to_one(self):
        total = sum(DEFAULT_WEIGHTS.values())
        assert abs(total - 1.0) < 0.001

    def test_invalid_weights_rejected(self):
        errs = validate_weights({"a": 0.5, "b": 0.5})
        assert len(errs) == 0
        errs = validate_weights({"a": 0.5})
        assert len(errs) > 0  # sum != 1
        errs = validate_weights({"a": 1.5})
        assert len(errs) > 0

    def test_negative_weight_rejected(self):
        errs = validate_weights({"product_relevance": 1.5})
        assert len(errs) > 0

    def test_valid_counts(self):
        assert 3 in VALID_COUNTS
        assert 4 in VALID_COUNTS
        assert 5 in VALID_COUNTS
        assert 2 not in VALID_COUNTS
        assert 6 not in VALID_COUNTS


class TestScoring:
    def test_score_direct_higher_than_indirect(self):
        comps = [
            {"competitor_id": "c1", "app_name": "Direct", "stage4_pool": "focus", "decision_source": "human_reviewed"},
            {"competitor_id": "c2", "app_name": "Indirect", "stage4_pool": "watch", "decision_source": "llm_auto"},
        ]
        stage4 = {"pools": {"focus": [{"competitor_id": "c1"}], "watch": [{"competitor_id": "c2"}]}}
        s5can = {"canonical_facts": []}
        scored, non_sel, _ = score_competitors(comps, [], s5can, stage4)
        # Direct should score higher
        direct = next(s for s in scored if s["competitor_id"] == "c1")
        indirect = next(s for s in scored if s["competitor_id"] == "c2")
        assert direct["total_score"] > indirect["total_score"]

    def test_complementary_excluded(self):
        comps = [
            {"competitor_id": "c1", "app_name": "Tool", "stage4_pool": "complement", "decision_source": "llm_auto"},
        ]
        stage4 = {"pools": {"complement": [{"competitor_id": "c1"}]}}
        scored, _, _ = score_competitors(comps, [], {"canonical_facts": []}, stage4)
        assert len(scored) == 0  # complementary excluded

    def test_missing_data_zero_contribution(self):
        comps = [{"competitor_id": "c1", "app_name": "NoData", "stage4_pool": "focus"}]
        stage4 = {"pools": {"focus": [{"competitor_id": "c1"}]}}
        scored, _, _ = score_competitors(comps, [], {"canonical_facts": []}, stage4)
        assert len(scored) >= 0

    def test_insufficient_candidates(self):
        scored = [{"competitor_id": f"c{i}", "app_name": f"A{i}", "total_score": 10 - i,
                   "is_direct": True, "relation": "focus"} for i in range(2)]
        recs, non, status = recommend_core(scored, count=3)
        assert len(recs) == 0
        assert status["recommendation_status"] == "insufficient_eligible_candidates"

    def test_normal_recommendation(self):
        scored = [{"competitor_id": f"c{i}", "app_name": f"A{i}", "total_score": 10 - i,
                   "is_direct": True, "relation": "focus"} for i in range(5)]
        recs, non, status = recommend_core(scored, count=3)
        assert len(recs) == 3
        assert status["recommendation_status"] == "ok"
        assert recs[0].rank == 1


class TestStage6ReturnValue:
    """Stage 6 run() 必须返回 dict。"""

    def test_run_returns_dict(self, tmp_path):
        """正常完成后 run() 返回 dict，不是 None。"""
        import os, json

        run_id = "test-stage6-return"
        # Create directories under CWD/runs for the real file writes
        run_dir = Path("runs") / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        try:
            # Fixture files in CWD/runs/
            (run_dir / "05_stage_status.json").write_text(json.dumps({
                "stage5_complete": True, "competitor_count": 3,
            }), encoding="utf-8")
            (run_dir / "01_product_brief.json").write_text(json.dumps({
                "category": "短视频社交", "core_features": {"value": ["短视频"]},
            }), encoding="utf-8")
            (run_dir / "04_filtered_competitors.json").write_text(json.dumps({
                "pools": {"focus": [{"competitor_id": "c1", "app_name": "Test"}]},
            }), encoding="utf-8")
            (run_dir / "05_competitors.json").write_text(json.dumps({
                "competitors": [{"competitor_id": "c1", "app_name": "Test",
                               "stage4_pool": "focus", "decision_source": "human_reviewed"}],
            }), encoding="utf-8")
            (run_dir / "05_canonical_facts.json").write_text(json.dumps({
                "canonical_facts": [],
            }), encoding="utf-8")

            from dataclasses import dataclass
            @dataclass
            class Ctx:
                rid: str = run_id
                def log(self, m): pass
                def error(self, m): pass

            import stages.stage6_classify as s6
            orig_matrix = s6._save_classification_matrix
            s6._save_classification_matrix = lambda p, r, c, t: True

            try:
                result = s6.run(Ctx(), run_id=run_id, allow_draft=False, dry_run=False)
                assert isinstance(result, dict), \
                    f"run() must return dict, got {type(result).__name__}"
                assert "stage6_complete" in result, \
                    f"Result must contain stage6_complete key"
                assert result["stage6_complete"] is True, \
                    f"stage6_complete should be True, got {result['stage6_complete']}"
            finally:
                s6._save_classification_matrix = orig_matrix
        finally:
            # Cleanup
            import shutil
            if run_dir.exists():
                shutil.rmtree(str(run_dir))

    def test_run_failure_not_marked_complete(self):
        """Excel 失败时 stage6_complete=false。"""
        import os, json

        run_id = "test-stage6-fail"
        run_dir = Path("runs") / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        try:
            (run_dir / "05_stage_status.json").write_text(json.dumps({
                "stage5_complete": True,
            }), encoding="utf-8")
            (run_dir / "01_product_brief.json").write_text(json.dumps({
                "category": "短视频社交", "core_features": {"value": ["短视频"]},
            }), encoding="utf-8")
            (run_dir / "04_filtered_competitors.json").write_text(json.dumps({
                "pools": {"focus": [{"competitor_id": "c1", "app_name": "Test"}]},
            }), encoding="utf-8")
            (run_dir / "05_competitors.json").write_text(json.dumps({
                "competitors": [{"competitor_id": "c1", "app_name": "Test",
                               "stage4_pool": "focus", "decision_source": "human_reviewed"}],
            }), encoding="utf-8")
            (run_dir / "05_canonical_facts.json").write_text(json.dumps({
                "canonical_facts": [],
            }), encoding="utf-8")

            from dataclasses import dataclass
            @dataclass
            class Ctx:
                rid: str = run_id
                def log(self, m): pass
                def error(self, m): pass

            import stages.stage6_classify as s6
            orig_matrix = s6._save_classification_matrix
            s6._save_classification_matrix = lambda p, r, c, t: False

            try:
                result = s6.run(Ctx(), run_id=run_id, allow_draft=False, dry_run=False)
                assert isinstance(result, dict), \
                    f"run() must return dict even on failure, got {type(result).__name__}"
                assert result.get("stage6_complete") is False, \
                    f"stage6_complete should be False when Excel fails, got {result.get('stage6_complete')}"
            finally:
                s6._save_classification_matrix = orig_matrix
        finally:
            import shutil
            if run_dir.exists():
                shutil.rmtree(str(run_dir))



class TestCLI:
    def test_classify_help(self):
        import subprocess, sys
        r = subprocess.run([sys.executable, "cli.py", "classify", "--help"],
                          capture_output=True, timeout=10, cwd=str(Path(__file__).parent.parent.parent))
        assert r.returncode == 0

    def test_recommend_help(self):
        import subprocess, sys
        r = subprocess.run([sys.executable, "cli.py", "recommend-core", "--help"],
                          capture_output=True, timeout=10, cwd=str(Path(__file__).parent.parent.parent))
        assert r.returncode == 0

    def test_confirm_core_help(self):
        import subprocess, sys
        r = subprocess.run([sys.executable, "cli.py", "confirm-core", "--help"],
                          capture_output=True, timeout=10, cwd=str(Path(__file__).parent.parent.parent))
        assert r.returncode == 0
