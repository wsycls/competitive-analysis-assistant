"""
测试阶段3：竞品发现 — App Store 搜索 + 手工添加。
"""

from datetime import datetime

from models.keyword import CategoryKeyword
from stages.stage3_discovery import run as discover


class TestDiscovery:
    """验证竞品发现功能。"""

    def _make_ctx(self):
        from dataclasses import dataclass

        @dataclass
        class Ctx:
            logs: list = None
            errors_list: list = None

            def __post_init__(self):
                self.logs = []
                self.errors_list = []

            def log(self, msg):
                self.logs.append(msg)

            def error(self, msg):
                self.errors_list.append(msg)

        return Ctx()

    def _make_keyword(self, kw: str, kw_type: str = "test") -> CategoryKeyword:
        return CategoryKeyword(
            keyword=kw, keyword_type=kw_type, category_path=[],
            platform="app_store", language="zh-CN",
            rationale="test", generated_from="test",
            confidence="high", generated_at=datetime.now(),
        )

    # ── 手工添加 ──
    def test_manual_add_entries(self):
        ctx = self._make_ctx()
        extra = [
            {"app_name": "TestApp", "app_id": "12345", "platform": "ios",
             "category": "Social", "developer": "TestCorp", "snippet": "test"},
        ]
        results = discover(ctx, [], extra_entries=extra)
        assert len(results) == 1
        assert results[0].app_name == "TestApp"
        assert results[0].app_id == "12345"
        assert results[0].source_keyword.keyword == "manual_add"

    # ── 手工添加保留来源 ──
    def test_manual_add_preserves_source(self):
        ctx = self._make_ctx()
        extra = [{"app_name": "X", "app_id": "1", "platform": "p",
                   "category": "c", "developer": "d"}]
        results = discover(ctx, [], extra_entries=extra)
        assert results[0].source_url == "manual_add"
        assert results[0].discovered_at is not None

    # ── 空关键词无结果 ──
    def test_no_keywords_no_results(self):
        ctx = self._make_ctx()
        results = discover(ctx, [])
        assert len(results) == 0

    # ── App Store 搜索有结果 ──
    def test_app_store_search_returns_results(self):
        """真实 App Store API 调用应返回非空结果。"""
        ctx = self._make_ctx()
        kw = self._make_keyword("社交")
        results = discover(ctx, [kw])
        assert len(results) >= 1, "App Store should return results for '社交'"
        r = results[0]
        assert r.app_name, "Should have app name"
        assert r.app_id, "Should have app ID"
        assert r.platform == "app_store"
        assert r.source_url, "Should have source URL"
        assert r.discovered_at is not None, "Should have discovery timestamp"

    # ── 搜索结果有来源链接 ──
    def test_search_results_have_source_urls(self):
        ctx = self._make_ctx()
        kw = self._make_keyword("游戏")
        results = discover(ctx, [kw])
        for r in results:
            assert r.source_url, f"Missing source_url for {r.app_name}"
            assert "apple.com" in r.source_url or r.platform == "app_store"

    # ── 多关键词搜索合并 ──
    def test_multiple_keywords_return_discoveries(self):
        ctx = self._make_ctx()
        kws = [self._make_keyword("游戏"), self._make_keyword("健身")]
        results = discover(ctx, kws)
        assert len(results) >= 1

    # ── 网络错误不抛异常 ──
    def test_network_error_handled_gracefully(self):
        """当搜索失败时不应抛异常，应继续处理。"""
        ctx = self._make_ctx()
        # 用一个极不可能有关键词结果的词
        kw = self._make_keyword("xyzzy_test_invalid_keyword_12345")
        results = discover(ctx, [kw])
        # 应该返回空列表而不是抛异常
        assert isinstance(results, list)
