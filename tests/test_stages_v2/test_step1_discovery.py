"""
Targeted tests for Step 1 discovery fix.

Verifies:
  - entity="software" is NOT passed to AppStoreAdapter.search()
  - mock returns data → candidates generated
  - mock raises exception → error NOT converted to empty list
  - all-keywords-return-empty → RuntimeError raised
"""
from __future__ import annotations

from unittest.mock import patch, MagicMock
import pytest

from stages_v2.step1_discovery import _search_app_store, run


# ── Mock Context ──
class MockCtx:
    def __init__(self):
        self.logs = []
        self.errors = []

    def log(self, msg: str):
        self.logs.append(msg)

    def error(self, msg: str):
        self.errors.append(msg)


# ── mock result helper ──
def _make_mock_result(app_id="123456", app_name="TestApp",
                      developer="TestDev", genre="Social Networking",
                      desc="A social app for testing"):
    return [{
        "app_name": app_name,
        "app_id": app_id,
        "platform": "app_store",
        "category": genre,
        "developer": developer,
        "icon_url": "",
        "snippet": desc,
        "search_rank": 1,
        "version": "2.0.0",
        "last_updated": "2026-01-15T00:00:00Z",
        "rating": 4.5,
        "rating_count": 1000,
        "bundle_id": "com.test.app",
    }]


class TestSearchAppStoreSignature:
    """Verify _search_app_store does NOT pass entity to adapter.search()."""

    def test_no_entity_passed(self):
        """The adapter.search() is called with exact signature: keyword, limit, country."""
        mock_adapter = MagicMock()
        mock_adapter.search.return_value = _make_mock_result()

        with patch(
            "adapters.app_store.AppStoreAdapter",
            return_value=mock_adapter,
        ):
            results = _search_app_store("社交", country="cn", limit=20)

        # Verify call signature: NO entity parameter
        mock_adapter.search.assert_called_once_with("社交", limit=20, country="cn")

        # Verify results returned
        assert len(results) == 1
        assert results[0]["app_id"] == "123456"


class TestSearchAppStorePropagatesException:
    """Verify _search_app_store does NOT silently convert exceptions to [].

    Previously the except Exception: return [] swallowed all errors.
    Now exceptions propagate to run() which logs them via ctx.error().
    """

    def test_exception_propagates(self):
        """When adapter.search() raises, _search_app_store lets it through."""
        mock_adapter = MagicMock()
        mock_adapter.search.side_effect = ConnectionError("API unreachable")

        with patch(
            "adapters.app_store.AppStoreAdapter",
            return_value=mock_adapter,
        ):
            with pytest.raises(ConnectionError, match="API unreachable"):
                _search_app_store("社交", country="cn", limit=20)


class TestRunGeneratesCandidates:
    """Verify run() generates candidate when adapter returns data."""

    def test_single_keyword_produces_candidate(self):
        mock_adapter = MagicMock()
        mock_adapter.search.return_value = _make_mock_result(
            app_id="999", app_name="WeChat",
            developer="Tencent", genre="Social Networking",
            desc="Messaging app",
        )

        ctx = MockCtx()
        with patch(
            "adapters.app_store.AppStoreAdapter",
            return_value=mock_adapter,
        ):
            output = run(
                ctx,
                task_description="社交应用竞品分析",
                keywords=["社交"],
                country="cn",
                limit_per_keyword=20,
            )

        assert output["stats"]["final_candidate_count"] == 1
        assert output["stats"]["total_raw_results"] == 1
        assert output["candidates"][0]["app_name"] == "WeChat"
        assert output["candidates"][0]["app_id"] == "999"
        assert "社交" in output["candidates"][0]["matched_keywords"]


class TestRunExceptionLoggedNotSwallowed:
    """Verify run() logs errors via ctx.error() instead of crashing on
    individual keyword failures, but does NOT silently produce 0 candidates
    from a failed search.
    """

    def test_error_logged_for_failed_keyword(self):
        """When one keyword fails, ctx.error() records it, other keywords still work."""
        mock_adapter = MagicMock()

        # First call fails, second call succeeds
        call_results = {
            ("bad_keyword",): Exception("timeout"),
        }

        def side_effect(keyword, limit=20, country="cn"):
            key = (keyword,)
            if key in call_results:
                result = call_results[key]
                if isinstance(result, Exception):
                    raise result
                return result
            # Default: return mock result
            return _make_mock_result(
                app_id="111", app_name="GoodApp",
                developer="Dev", genre="Social",
            )

        mock_adapter.search.side_effect = side_effect

        ctx = MockCtx()
        with patch(
            "adapters.app_store.AppStoreAdapter",
            return_value=mock_adapter,
        ):
            output = run(
                ctx,
                task_description="test",
                keywords=["bad_keyword", "good_keyword"],
                country="cn",
                limit_per_keyword=20,
            )

        # Error logged for the failed keyword
        assert len(ctx.errors) == 1
        assert "bad_keyword" in ctx.errors[0]
        assert "timeout" in ctx.errors[0]

        # Good keyword should still produce results
        assert output["stats"]["total_raw_results"] == 1
        assert output["stats"]["final_candidate_count"] == 1


class TestRunFailureProtection:
    """Verify the new failure-protection checks after all keywords searched."""

    def test_all_keywords_error_raises_runtime_error(self):
        """When every keyword search fails, run() raises RuntimeError."""
        mock_adapter = MagicMock()
        mock_adapter.search.side_effect = ConnectionError("API down")

        ctx = MockCtx()
        with patch(
            "adapters.app_store.AppStoreAdapter",
            return_value=mock_adapter,
        ):
            with pytest.raises(RuntimeError, match="Step 1"):
                run(
                    ctx,
                    task_description="test",
                    keywords=["kw1", "kw2"],
                    country="cn",
                )

    def test_all_keywords_empty_results_raises_runtime_error(self):
        """When every keyword succeeds but returns 0 results, raise RuntimeError."""
        mock_adapter = MagicMock()
        mock_adapter.search.return_value = []  # all empty

        ctx = MockCtx()
        with patch(
            "adapters.app_store.AppStoreAdapter",
            return_value=mock_adapter,
        ):
            with pytest.raises(RuntimeError, match="Step 1"):
                run(
                    ctx,
                    task_description="test",
                    keywords=["kw1", "kw2"],
                    country="cn",
                )
