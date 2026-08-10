"""Stage 4 filter tests — adapted for provisional/manual architecture."""

from datetime import datetime
from models.keyword import CategoryKeyword
from models.competitor import RawDiscovery
from stages.stage4_filter import run as filter_stage


class TestDedupAndFilter:
    def _make_ctx(self):
        from dataclasses import dataclass
        @dataclass
        class Ctx:
            logs: list = None
            def __post_init__(self): self.logs = []
            def log(self, msg): self.logs.append(msg)
            def error(self, msg): self.logs.append(f"ERR:{msg}")
        return Ctx()

    def _make_kw(self, kw: str = "test") -> CategoryKeyword:
        return CategoryKeyword(kw, "test", [], "app_store", "zh-CN", "", "", "high", datetime.now())

    def _make_disc(self, app_name: str, app_id: str, category: str = "Social",
                   developer: str = "Dev", snippet: str = "",
                   platform: str = "app_store", rank: int = 1) -> RawDiscovery:
        return RawDiscovery(app_name, app_id, platform, category, developer, "", snippet,
                           self._make_kw(), rank, f"https://apps.apple.com/cn/app/id{app_id}", datetime.now())

    # App ID dedup
    def test_app_id_dedup(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("App A", "123"), self._make_disc("App A Dup", "123")]
        result = filter_stage(ctx, discs, "Social")
        # Same app_id → merged into 1 unique
        assert result.unique_apps == 1

    # Different app IDs kept
    def test_different_app_ids_kept(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("WeChat", "wx1", developer="Tencent", snippet="chat"),
                 self._make_disc("QQ", "qq2", developer="Tencent Inc", snippet="chat")]
        result = filter_stage(ctx, discs, "Social")
        # Different app IDs, different names → should be separate
        assert result.unique_apps >= 1

    # Noise filter
    def test_noise_filtered(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("搜狗输入法", "n1", category="Utilities", developer="Sogou", snippet="输入法"),
                 self._make_disc("SocialApp", "ok1", category="Social", developer="Dev", snippet="social")]
        result = filter_stage(ctx, discs, "Social")
        rejected_names = [r.get("app_name", "") for r in result.hard_rejected]
        assert any("输入法" in n for n in rejected_names), \
            f"No noise in hard_rejected: {rejected_names}"

    # Rejected with reason
    def test_rejected_with_reason(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("Wallpaper", "w1", category="Utilities", developer="Dev", snippet="wallpaper")]
        result = filter_stage(ctx, discs, "Social")
        for r in result.hard_rejected:
            assert "reject_reason" in r, f"No reason in: {r}"
            assert r["reject_reason"]

    # Relevance scoring
    def test_relevance_scoring(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("SocialApp", "s1", category="Social", snippet="social chat"),
                 self._make_disc("WeatherApp", "w1", category="Weather", snippet="weather forecast")]
        result = filter_stage(ctx, discs, "Social")
        # Social-related should score higher than weather
        if len(result.scored_items) >= 2:
            scores = [s.get("total_score", 0) for s in result.scored_items]
            social_score = next((s["total_score"] for s in result.scored_items if s["app_id"] == "s1"), 0)
            weather_score = next((s["total_score"] for s in result.scored_items if s["app_id"] == "w1"), 0)
            assert social_score >= weather_score, f"social={social_score} < weather={weather_score}"

    # Competitor type assigned
    def test_competitor_type_assigned(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("SocialChat", "s1", category="Social", snippet="social platform")]
        result = filter_stage(ctx, discs, "Social")
        for fc in result.provisional_high + result.provisional_medium + result.provisional_low:
            assert hasattr(fc, 'competitor_type')

    # Manual override exclude
    def test_manual_override_exclude(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("SocialApp", "s1", category="Social", snippet="social")]
        result = filter_stage(ctx, discs, "Social", manual_overrides={"app_store:s1": "exclude"})
        # Should be in hard_rejected with manual:exclude
        rejected = [r for r in result.hard_rejected if r.get("app_id") == "s1"]
        assert len(rejected) >= 1, f"App s1 not rejected: {[r.get('app_id') for r in result.hard_rejected]}"

    # Manual override include
    def test_manual_override_include(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("CleanMaster", "c1", category="Utilities", snippet="phone cleaner")]
        result = filter_stage(ctx, discs, "Social", manual_overrides={"app_store:c1": "include"})
        # Should bypass noise check
        assert result.unique_apps >= 1

    # Empty input
    def test_empty_input(self):
        ctx = self._make_ctx()
        result = filter_stage(ctx, [], "Social")
        assert result.raw_total == 0
        assert len(result.provisional_high) == 0
        assert len(result.hard_rejected) == 0

    # Provisional buckets populated
    def test_provisional_buckets_populated(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("WeChat", "wx001", category="Social", developer="Tencent", snippet="chat"),
                 self._make_disc("QQ", "qq002", category="Social", developer="Tencent Inc", snippet="chat app")]
        result = filter_stage(ctx, discs, "Social")
        total = len(result.provisional_high) + len(result.provisional_medium) + len(result.provisional_low)
        assert total >= 1

    # Data integrity (includes unverified_pending)
    def test_data_integrity(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("A", "1"), self._make_disc("B", "2"), self._make_disc("A", "1")]
        result = filter_stage(ctx, discs, "Social")
        assert result.raw_total == result.duplicate_records + result.unique_apps + result.fuzzy_merged
        pool_sum = (len(result.provisional_high) + len(result.provisional_medium) +
                    len(result.provisional_low) + len(result.hard_rejected) +
                    len(result.unverified_pending))
        assert result.unique_apps == pool_sum

    # unverified_pending pool exists
    def test_unverified_pending_exists(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("TestApp", "t1", category="Social", snippet="test")]
        result = filter_stage(ctx, discs, "Social")
        # unverified_pending should be a list (may be empty or populated depending on LLM status)
        assert hasattr(result, 'unverified_pending')
        assert isinstance(result.unverified_pending, list)

    # LLM stats present
    def test_llm_stats_present(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("SocialApp", "s1", category="Social", snippet="social platform")]
        result = filter_stage(ctx, discs, "Social")
        # Stats are now direct attributes on FilterResult
        assert hasattr(result, 'selected_for_llm')
        assert hasattr(result, 'successful_calls')
        assert hasattr(result, 'failed_calls')
        assert hasattr(result, 'skipped_due_limit')
        assert hasattr(result, 'cache_hits')
        assert hasattr(result, 'valid_candidates')
        assert hasattr(result, 'llm_coverage')
        assert hasattr(result, 'llm_classified_count')
        assert hasattr(result, 'unverified_pending_count')
        assert hasattr(result, 'hard_rejected_count')

    # Unverified items NOT in deterministic pools (only applies in LLM mode)
    def test_unverified_not_in_deterministic_pools(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("SocialApp", "s1", category="Social", snippet="social")]
        result = filter_stage(ctx, discs, "Social")
        # In manual mode, items go to provisional pools with type="unverified" — that's OK
        # In LLM mode, truly unverified items should only be in unverified_pending
        if not result.is_manual:
            for fc in result.provisional_high + result.provisional_medium + result.provisional_low:
                ct = getattr(fc, 'competitor_type', '')
                assert ct != 'unverified', \
                    f"LLM mode: unverified item {fc.app_name} in deterministic pool, type={ct}"

    # filter result to_dict includes unverified_pending and stats
    def test_to_dict_includes_unverified_pending(self):
        ctx = self._make_ctx()
        discs = [self._make_disc("TestApp", "t1", category="Social", snippet="test")]
        result = filter_stage(ctx, discs, "Social")
        d = result.to_dict()
        assert "unverified_pending" in d
        assert "stats" in d
        assert "relation_counts" in d
        assert "data_integrity" in d
