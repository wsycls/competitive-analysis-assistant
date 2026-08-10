"""
Targeted tests for three fixes:
  1. App Store base data fields — fetch_app_info with country, field presence tracking
  2. Classification system — new taxonomy, cache via lib.llm_cache, batch LLM
  3. Core selection — at least 3, no hard upper limit
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch, ANY
import pytest

from dataclasses import asdict


# ═══════════════════════════════════════════════════════════════
# Mock Helpers
# ═══════════════════════════════════════════════════════════════

class MockCtx:
    def __init__(self):
        self.logs = []
        self.errors = []

    def log(self, msg: str):
        self.logs.append(msg)

    def error(self, msg: str):
        self.errors.append(msg)


def _mock_adapter_result(success=True, data=None, error=""):
    """Create a mock AdapterResult."""
    from adapters.base import AdapterResult
    return AdapterResult(success=success, data=data or {}, error=error)


# ═══════════════════════════════════════════════════════════════
# Fix 1: App Store base data fields
# ═══════════════════════════════════════════════════════════════

class TestAppStoreFetchAppInfo:
    """Verify fetch_app_info accepts country and returns AdapterResult."""

    def test_fetch_app_info_accepts_country(self):
        """fetch_app_info should accept country parameter."""
        from adapters.app_store import AppStoreAdapter
        adapter = AppStoreAdapter()
        # Signature check: country param exists
        import inspect
        sig = inspect.signature(adapter.fetch_app_info)
        params = sig.parameters
        assert "country" in params
        assert params["country"].default == "cn"

    def test_fetch_app_info_uses_country_in_url(self):
        """When called with country='us', URL contains country=us."""
        from adapters.app_store import AppStoreAdapter
        adapter = AppStoreAdapter()

        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({
            "results": [{"trackId": 123, "trackName": "TestApp",
                         "version": "1.0", "averageUserRating": 4.5,
                         "userRatingCount": 1000}]
        }).encode()
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            result = adapter.fetch_app_info("123", country="us")
            request_obj = mock_urlopen.call_args[0][0]
            url = request_obj.full_url if hasattr(request_obj, 'full_url') else str(request_obj)
            assert "country=us" in url

    def test_lookup_app_store_handles_success(self):
        """_lookup_app_store returns data on success."""
        from stages_v2.step2_base_data import _lookup_app_store
        mock_adapter = MagicMock()
        mock_adapter.fetch_app_info.return_value = _mock_adapter_result(
            success=True,
            data={"trackId": 999, "trackName": "TestApp",
                  "version": "2.0", "averageUserRating": 4.5,
                  "userRatingCount": 2000,
                  "currentVersionReleaseDate": "2026-01-15T00:00:00Z",
                  "releaseDate": "2025-06-01T00:00:00Z",
                  "primaryGenreName": "Social Networking",
                  "price": 0.0}
        )
        with patch("adapters.app_store.AppStoreAdapter", return_value=mock_adapter):
            result = _lookup_app_store("999", country="cn")
        assert result is not None
        assert result["trackName"] == "TestApp"
        assert result["averageUserRating"] == 4.5

    def test_lookup_app_store_handles_failure(self):
        """_lookup_app_store returns None on AdapterResult failure."""
        from stages_v2.step2_base_data import _lookup_app_store
        mock_adapter = MagicMock()
        mock_adapter.fetch_app_info.return_value = _mock_adapter_result(
            success=False, error="App not found"
        )
        with patch("adapters.app_store.AppStoreAdapter", return_value=mock_adapter):
            result = _lookup_app_store("999", country="cn")
        assert result is None

    def test_lookup_app_store_handles_exception(self):
        """_lookup_app_store returns None on network exception."""
        from stages_v2.step2_base_data import _lookup_app_store
        mock_adapter = MagicMock()
        mock_adapter.fetch_app_info.side_effect = ConnectionError("timeout")
        with patch("adapters.app_store.AppStoreAdapter", return_value=mock_adapter):
            result = _lookup_app_store("999", country="cn")
        assert result is None

    def test_run_writes_correct_fields(self):
        """Step 2 run() correctly maps version, rating, rating_count, date fields."""
        from stages_v2.step2_base_data import run
        mock_adapter = MagicMock()
        mock_adapter.fetch_app_info.return_value = _mock_adapter_result(
            success=True,
            data={
                "trackId": 888, "trackName": "WeChat",
                "artistName": "Tencent",
                "version": "8.0.0",
                "averageUserRating": 4.8,
                "userRatingCount": 500000,
                "currentVersionReleaseDate": "2026-07-15T00:00:00Z",
                "releaseDate": "2011-01-15T00:00:00Z",
                "primaryGenreName": "Social Networking",
                "price": 0.0,
            }
        )
        ctx = MockCtx()
        candidates = [{"app_id": "888", "app_name": "WeChat", "developer": "Tencent",
                        "primary_genre": "Social Networking", "app_store_url": "https://..."}]
        with patch("adapters.app_store.AppStoreAdapter", return_value=mock_adapter):
            output = run(ctx, candidates=candidates, country="cn")

        comp = output["competitors"][0]
        assert comp["app_name"] == "WeChat"
        assert comp["version"] == "8.0.0"
        assert comp["rating"] == 4.8
        assert comp["rating_count"] == 500000
        assert comp["current_version_release_date"] == "2026-07-15T00:00:00Z"
        assert comp["primary_genre"] == "Social Networking"
        assert output["stats"]["successful_lookups"] == 1
        assert output["stats"]["failed_lookups"] == 0

    def test_run_tracks_missing_fields(self):
        """When rating is absent from API response, field_present should be False."""
        from stages_v2.step2_base_data import run
        mock_adapter = MagicMock()
        mock_adapter.fetch_app_info.return_value = _mock_adapter_result(
            success=True,
            data={
                "trackId": 888, "trackName": "NewApp",
                "version": "1.0",
                # averageUserRating and userRatingCount absent
                "primaryGenreName": "Utilities",
            }
        )
        ctx = MockCtx()
        candidates = [{"app_id": "888", "app_name": "NewApp", "developer": "Dev",
                        "primary_genre": "Utilities", "app_store_url": "https://..."}]
        with patch("adapters.app_store.AppStoreAdapter", return_value=mock_adapter):
            output = run(ctx, candidates=candidates, country="cn")

        comp = output["competitors"][0]
        field_present = comp.get("_field_present", {})
        # averageUserRating was not in the response
        assert field_present.get("averageUserRating") is False or field_present.get("averageUserRating") is None
        # version was present
        assert field_present.get("version") is True

    def test_run_logs_failure_count(self):
        """Step 2 logs successful and failed lookup counts."""
        from stages_v2.step2_base_data import run
        mock_adapter = MagicMock()
        mock_adapter.fetch_app_info.return_value = _mock_adapter_result(
            success=False, error="Not found"
        )
        ctx = MockCtx()
        candidates = [{"app_id": "111", "app_name": "BadApp", "developer": "Dev",
                        "primary_genre": "Social", "app_store_url": "https://..."}]
        with patch("adapters.app_store.AppStoreAdapter", return_value=mock_adapter):
            output = run(ctx, candidates=candidates, country="cn")
        assert output["stats"]["failed_lookups"] == 1
        assert output["stats"]["successful_lookups"] == 0
        # Failure reasons should be recorded
        assert len(output["stats"]["failure_reasons"]) == 1


# ═══════════════════════════════════════════════════════════════
# Fix 2: Classification system
# ═══════════════════════════════════════════════════════════════

class TestNewTaxonomy:
    """Verify the new classification taxonomy is in use."""

    def test_archetypes_not_old_modes(self):
        """New archetypes should not contain old modes like '即时通讯'."""
        from stages_v2.step4_classification import PRODUCT_ARCHETYPES
        assert "工具/效率" in PRODUCT_ARCHETYPES
        assert "社交/社区" in PRODUCT_ARCHETYPES
        assert "娱乐/互动体验" in PRODUCT_ARCHETYPES
        # Old taxonomy should NOT be present
        assert "即时通讯" not in PRODUCT_ARCHETYPES
        assert "其他" not in PRODUCT_ARCHETYPES

    def test_monetization_includes_unconfirmed(self):
        """Monetization models should include '未确认'."""
        from stages_v2.step4_classification import MONETIZATION_MODELS
        assert "未确认" in MONETIZATION_MODELS
        assert "订阅/会员" in MONETIZATION_MODELS
        # Old items should NOT be present
        assert "暂无明确商业化" not in MONETIZATION_MODELS

    def test_rule_fallback_not_fixed_confidence(self):
        """Rule-based fallback confidence should vary by keyword hits, not fixed 0.5."""
        from stages_v2.step4_classification import _rule_based_classify

        # Product with rich description
        rich = {
            "app_id": "1", "app_name": "微信",
            "primary_genre": "Social Networking",
            "description": "社交聊天通讯即时通讯 会员订阅VIP 付费 premium 年轻用户 社交互动 高频使用",
        }
        result_rich = _rule_based_classify(rich)

        # Product with minimal info
        minimal = {
            "app_id": "2", "app_name": "Unknown",
            "primary_genre": "",
            "description": "",
        }
        result_minimal = _rule_based_classify(minimal)

        # Rich product should have higher confidence
        assert result_rich.confidence != 0.5  # not fixed
        assert result_rich.confidence > result_minimal.confidence
        # Minimal product with empty description should get low confidence
        assert result_minimal.confidence < 0.5

    def test_rule_fallback_uses_rule_fallback_source(self):
        """Rule fallback must mark classification_source='rule_fallback'."""
        from stages_v2.step4_classification import _rule_based_classify
        result = _rule_based_classify({
            "app_id": "1", "app_name": "Test",
            "primary_genre": "", "description": "",
        })
        assert result.classification_source == "rule_fallback"

    def test_target_audiences_not_broad_tags(self):
        """Target audiences should not be '泛大众' or '年轻用户'."""
        from stages_v2.step4_classification import _rule_based_classify
        result = _rule_based_classify({
            "app_id": "1", "app_name": "SocialApp",
            "primary_genre": "Social Networking",
            "description": "社交聊天 community 付费订阅 premium 学生 年轻 高频使用",
        })
        # Should have specific tags, not broad ones
        assert "泛大众" not in result.target_audiences
        assert len(result.target_audiences) >= 2
        # Should include customer type
        has_customer_type = any(
            tag in ["C端个人", "B端组织", "创作者", "商家", "开发者"]
            for tag in result.target_audiences
        )
        assert has_customer_type, f"Expected customer type tag, got {result.target_audiences}"


class TestCacheIntegration:
    """Verify classification uses lib.llm_cache, not non-existent get_llm_cache."""

    def test_try_llm_batch_uses_get_cache(self):
        """_try_llm_batch_classify should import get_cache from lib.llm_cache."""
        from stages_v2.step4_classification import _try_llm_batch_classify
        import inspect
        source = inspect.getsource(_try_llm_batch_classify)
        assert "from lib.llm_cache import get_cache" in source
        assert "get_llm_cache" not in source  # old non-existent function
        assert "CacheEntry" in source

    def test_batch_llm_single_call(self):
        """Classification should make at most one LLM call for all products."""
        from stages_v2.step4_classification import run, _try_llm_batch_classify
        import inspect
        source = inspect.getsource(run)
        # Only one call to _try_llm_batch_classify
        assert source.count("_try_llm_batch_classify") == 1

    def test_run_no_llm_uses_rule_fallback(self):
        """When LLM unavailable, all products classified via rule fallback."""
        from stages_v2.step4_classification import run
        products = [
            {"app_id": "1", "app_name": "App1", "primary_genre": "Social",
             "description": "A social app", "developer": "Dev1"},
            {"app_id": "2", "app_name": "App2", "primary_genre": "Games",
             "description": "A game app", "developer": "Dev2"},
        ]
        ctx = MockCtx()
        # Mock LLM to fail completely
        with patch("stages_v2.step4_classification._try_llm_batch_classify", return_value=None):
            output = run(ctx, shortlisted_products=products, task_description="test")

        assert output["stats"]["total_classified"] == 2
        assert output["stats"]["llm_used"] is False
        # All should be rule_fallback
        for c in output["classifications"]:
            assert c["classification_source"] == "rule_fallback"

    def test_llm_batch_cache_hit(self):
        """When cache has entry, LLM call is skipped."""
        from stages_v2.step4_classification import _try_llm_batch_classify

        mock_cache = MagicMock()
        # Simulate cache hit: get() returns a CacheEntry
        from lib.llm_cache import CacheEntry
        cached_entry = CacheEntry(
            fingerprint="test", competitor_id="batch",
            task_type="classification",
            result_json='[{"app_id":"1","app_name":"CachedApp","product_archetype":"社交/社区","product_mechanisms":[],"monetization_models":["广告"],"target_audiences":["C端个人","18-24岁学生"],"classification_basis":"cached","confidence":0.8}]',
        )
        mock_cache.get.return_value = cached_entry

        mock_client = MagicMock()

        products = [{"app_id": "1", "app_name": "Test", "developer": "Dev",
                      "primary_genre": "Social", "description": "test"}]
        ctx = MockCtx()

        with patch("lib.llm_cache.get_cache", return_value=mock_cache):
            with patch("lib.llm_client.LLMClient", return_value=mock_client):
                result = _try_llm_batch_classify(products, "test task", ctx)

        # LLM should NOT be called (cache hit)
        mock_client.complete.assert_not_called()
        # Cache get was called
        mock_cache.get.assert_called_once()
        # Result returned
        assert result is not None
        assert len(result) == 1
        assert result[0].app_name == "CachedApp"


# ═══════════════════════════════════════════════════════════════
# Fix 3: Core selection — at least 3
# ═══════════════════════════════════════════════════════════════

class TestCoreSelectionMin3:
    """Verify at-least-3 core selection logic."""

    def test_step5_selection_rule_min3_no_max(self):
        """Selection rule: min=3, no max, exact_count_required=False."""
        from stages_v2.step5_core_selection import run
        ctx = MockCtx()
        output = run(ctx, classifications=[], shortlisted_products=[])
        rule = output["selection_rule"]
        assert rule["min"] == 3
        assert rule["max"] is None
        assert rule["exact_count_required"] is False

    def test_orchestrator_core_selection_ready_at_least_3(self):
        """_core_selection_ready returns True for >= 3, False for < 3."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        orch = WorkflowOrchestratorV2(base_dir="runs")

        # Mock _read_json_artifact
        def mock_read(path):
            count = int(path.split("_")[-1]) if path else 0
            return {"selections": [{"app_id": str(i)} for i in range(count)]}

        result_map = {
            "05_selected_core_competitors.json": {"selections": [{"app_id": "1"}, {"app_id": "2"}]},
        }
        with patch.object(orch, "_read_json_artifact", side_effect=lambda rid, fn: result_map.get(fn, {})):
            # 2 selections → not ready
            assert orch._core_selection_ready("test") is False

        result_map = {
            "05_selected_core_competitors.json": {"selections": [{"app_id": "1"}, {"app_id": "2"}, {"app_id": "3"}]},
        }
        with patch.object(orch, "_read_json_artifact", side_effect=lambda rid, fn: result_map.get(fn, {})):
            # 3 selections → ready
            assert orch._core_selection_ready("test") is True

        result_map = {
            "05_selected_core_competitors.json": {"selections": [{"app_id": str(i)} for i in range(5)]},
        }
        with patch.object(orch, "_read_json_artifact", side_effect=lambda rid, fn: result_map.get(fn, {})):
            # 5 selections → ready
            assert orch._core_selection_ready("test") is True

    def test_orchestrator_select_core_rejects_lt_3(self):
        """select_core_competitors raises ValueError for < 3 IDs."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        orch = WorkflowOrchestratorV2(base_dir="runs")

        # Patch _read_json_artifact and _save_json_artifact
        with patch.object(orch, "_read_json_artifact", return_value={"products_for_selection": [], "entries": {}}):
            with patch.object(orch, "_save_json_artifact"):
                with patch.object(orch, "_load_state", return_value=None):
                    with patch.object(orch, "_save_state"):
                        # 2 IDs → should fail
                        with pytest.raises(ValueError, match="At least 3"):
                            orch.select_core_competitors("test", ["1", "2"])

    def test_orchestrator_select_core_accepts_3(self):
        """select_core_competitors accepts exactly 3 IDs."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        orch = WorkflowOrchestratorV2(base_dir="runs")

        products = {"products_for_selection": [
            {"app_id": "1", "app_name": "A"}, {"app_id": "2", "app_name": "B"}, {"app_id": "3", "app_name": "C"}
        ]}
        entries = {"entries": {}}
        combined = {**products, **entries}

        with patch.object(orch, "_read_json_artifact", return_value=combined):
            with patch.object(orch, "_save_json_artifact"):
                with patch.object(orch, "_load_state", return_value=None):
                    with patch.object(orch, "_save_state"):
                        result = orch.select_core_competitors("test", ["1", "2", "3"])
        assert result["count"] == 3
        assert result["status"] == "selected"

    def test_orchestrator_select_core_accepts_5(self):
        """select_core_competitors accepts 5 IDs."""
        from services.workflow_orchestrator_v2 import WorkflowOrchestratorV2
        orch = WorkflowOrchestratorV2(base_dir="runs")

        products = {"products_for_selection": [
            {"app_id": str(i), "app_name": f"App{i}"} for i in range(1, 6)
        ]}
        entries = {"entries": {}}
        combined = {**products, **entries}

        with patch.object(orch, "_read_json_artifact", return_value=combined):
            with patch.object(orch, "_save_json_artifact"):
                with patch.object(orch, "_load_state", return_value=None):
                    with patch.object(orch, "_save_state"):
                        result = orch.select_core_competitors(
                            "test", ["1", "2", "3", "4", "5"]
                        )
        assert result["count"] == 5
        assert result["status"] == "selected"

    def test_step6_analyzes_all_selected(self):
        """Step 6 should prepare to analyze all 5 selected competitors, not truncate to 3."""
        from stages_v2.step6_deep_analysis import run
        ctx = MockCtx()
        cores = [{"app_id": str(i), "app_name": f"App{i}"} for i in range(1, 6)]

        # Mock LLM to return rule-based fallback for each
        with patch("stages_v2.step6_deep_analysis._try_llm_analysis", return_value=None):
            output = run(ctx, selected_core_competitors=cores)

        # Should produce 5 analyses, not 3
        assert output["stats"]["competitors_analyzed"] == 5

    def test_step6_rejects_lt_3_but_proceeds(self):
        """Step 6 with 1 competitor proceeds with analysis, logs a warning."""
        from stages_v2.step6_deep_analysis import run
        ctx = MockCtx()
        # Mock LLM to return rule-based fallback
        with patch("stages_v2.step6_deep_analysis._try_llm_analysis", return_value=None):
            output = run(ctx, selected_core_competitors=[
                {"app_id": "1", "app_name": "OnlyOne"}
            ])
        # Should still produce analysis for the one competitor
        assert output["stats"]["competitors_analyzed"] == 1
        # Warning should be in logs
        assert any("at least 3" in log for log in ctx.logs)
