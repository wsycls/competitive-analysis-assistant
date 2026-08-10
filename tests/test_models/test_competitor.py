"""
测试 models/competitor.py — 竞品5形态数据模型。
"""

from datetime import datetime

import pytest

from models.base import SourcedFact, Confidence, unknown_fact
from models.keyword import CategoryKeyword
from models.competitor import (
    RawDiscovery,
    FilteredCompetitor,
    EnrichedCompetitor,
    CompetitorCategory,
    CoreCompetitor,
)


# ============================================================================
# Helpers
# ============================================================================

def _make_keyword() -> CategoryKeyword:
    return CategoryKeyword(
        keyword="测试词",
        keyword_type="test",
        category_path=["社交"],
        platform="app_store",
        language="zh-CN",
        rationale="test",
        generated_from="test",
        confidence="high",
        generated_at=datetime.now(),
    )


def _make_raw_discovery() -> RawDiscovery:
    return RawDiscovery(
        app_name="TestApp",
        app_id="12345",
        platform="app_store",
        category="Social",
        developer="TestCorp",
        icon_url="",
        snippet="A test app",
        source_keyword=_make_keyword(),
        search_rank=1,
        source_url="https://apps.apple.com/cn/app/id12345",
        discovered_at=datetime.now(),
    )


def _make_filtered() -> FilteredCompetitor:
    return FilteredCompetitor(
        app_name="TestApp",
        app_id="12345",
        platform="app_store",
        category="Social",
        relevance_score=0.9,
        filter_passed=["app_dedup", "relevance_gate"],
        filter_rejected_by=None,
        competitor_type="direct",
        filter_status="included",
        filter_reason="",
        source_discoveries=[_make_raw_discovery()],
        filtered_at=datetime.now(),
    )


def _make_enriched(**sourced_overrides) -> EnrichedCompetitor:
    """构建合法的 EnrichedCompetitor。所有字段由调用方显式指定。"""
    now = datetime.now()
    defaults = {
        "competitor": _make_filtered(),
        "app_name": SourcedFact("TestApp", "app_store", now, Confidence.HIGH),
        "version": SourcedFact("1.0.0", "app_store", now, Confidence.HIGH),
        "last_updated": SourcedFact("2026-07-01", "app_store", now, Confidence.HIGH),
        "published_at": SourcedFact("2020-01-01", "app_store", now, Confidence.HIGH),
        "developer": SourcedFact("TestCorp", "app_store", now, Confidence.HIGH),
        "downloads": SourcedFact("100万+", "qimai", now, Confidence.MEDIUM),
        "daily_active_users": SourcedFact(None, "analysys", now, Confidence.LOW, note="数据未收录"),
        "monthly_active_users": SourcedFact("50万", "analysys", now, Confidence.MEDIUM),
        "app_store_rating": SourcedFact(4.5, "app_store", now, Confidence.HIGH),
        "rating_count": SourcedFact(10000, "app_store", now, Confidence.HIGH),
        "funding": SourcedFact(None, "crunchbase", now, Confidence.LOW, note="未找到融资信息"),
        "revenue_model": SourcedFact("广告+内购", "app_store", now, Confidence.MEDIUM),
        "product_positioning": SourcedFact("游戏社区平台", "app_store", now, Confidence.HIGH),
        "target_audience": SourcedFact(["游戏玩家"], "app_store", now, Confidence.MEDIUM),
        "core_features": SourcedFact(["攻略", "社区"], "app_store", now, Confidence.HIGH),
        "strengths": SourcedFact(["品牌"], "llm_analysis", now, Confidence.LOW),
        "weaknesses": SourcedFact(["变现弱"], "llm_analysis", now, Confidence.LOW),
        "baidu_index_trend": SourcedFact(None, "baidu_index", now, Confidence.LOW, note="CSV未导入"),
        "enriched_at": now,
        "data_sources": ["app_store", "qimai", "analysys"],
    }
    defaults.update(sourced_overrides)
    return EnrichedCompetitor(**defaults)


# ============================================================================
# Tests
# ============================================================================

class TestRawDiscovery:
    def test_construction(self):
        rd = _make_raw_discovery()
        assert rd.app_name == "TestApp"
        assert rd.platform == "app_store"
        assert rd.source_keyword.keyword == "测试词"

    def test_traceability(self):
        """RawDiscovery 必须可追溯到搜索词。"""
        rd = _make_raw_discovery()
        assert rd.source_keyword is not None
        assert rd.source_keyword.keyword == "测试词"
        assert rd.search_rank == 1


class TestFilteredCompetitor:
    def test_construction(self):
        fc = _make_filtered()
        assert fc.app_name == "TestApp"
        assert fc.relevance_score == 0.9
        assert "app_dedup" in fc.filter_passed
        assert fc.filter_rejected_by is None

    def test_rejected(self):
        fc = FilteredCompetitor(
            app_name="Bad",
            app_id="bad",
            platform="app_store",
            category="Other",
            relevance_score=0.1,
            filter_passed=[],
            filter_rejected_by="relevance_gate",
            competitor_type="alternative",
            filter_status="excluded",
            filter_reason="relevance_gate",
            source_discoveries=[],
            filtered_at=datetime.now(),
        )
        assert fc.filter_rejected_by == "relevance_gate"


class TestEnrichedCompetitor:
    def test_completeness_score(self):
        """3个字段为None(daily_active_users, funding, baidu_index_trend)，
        其余15个有值，共18字段。"""
        e = _make_enriched()
        score = e.completeness_score()
        assert 0.75 < score < 0.90, f"Expected ~0.83, got {score}"

    def test_list_unknown_fields(self):
        e = _make_enriched()
        unknown = e.list_unknown_fields()
        assert "daily_active_users" in unknown
        assert "funding" in unknown
        assert "baidu_index_trend" in unknown
        assert "app_name" not in unknown

    def test_fully_unknown_enriched(self):
        """所有字段为None时，完整度为0。"""
        now = datetime.now()
        e = _make_enriched(
            app_name=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            version=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            last_updated=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            published_at=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            developer=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            downloads=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            daily_active_users=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            monthly_active_users=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            app_store_rating=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            rating_count=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            funding=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            revenue_model=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            product_positioning=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            target_audience=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            core_features=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            strengths=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            weaknesses=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
            baidu_index_trend=SourcedFact(None, "none", now, Confidence.LOW, "无数据"),
        )
        assert e.completeness_score() == 0.0

    def test_data_source_summary(self):
        e = _make_enriched()
        summary = e.get_data_source_summary()
        assert "app_store" in summary
        assert "qimai" in summary

    def test_has_field(self):
        e = _make_enriched()
        assert e.has_field("app_name") is True
        assert e.has_field("daily_active_users") is False

    def test_field_notes_preserved(self):
        """缺失字段的 note 说明必须保留。"""
        e = _make_enriched()
        assert e.daily_active_users.note == "数据未收录"
        assert e.funding.note == "未找到融资信息"


class TestCompetitorCategory:
    def test_construction(self):
        e = _make_enriched()
        cat = CompetitorCategory(
            name="内容社区型",
            dimension="product_model",
            competitors=[e],
            summary="以UGC内容为核心的社区产品",
        )
        assert cat.name == "内容社区型"
        assert cat.dimension == "product_model"
        assert len(cat.competitors) == 1


class TestCoreCompetitor:
    def test_construction(self):
        e = _make_enriched()
        cc = CoreCompetitor(
            enriched=e,
            category_name="内容社区型",
            rank=1,
            selection_reason="下载量最高，功能最匹配",
            downloads_rank=1,
            data_completeness=e.completeness_score(),
            selected_at=datetime.now(),
        )
        assert cc.rank == 1
        assert cc.category_name == "内容社区型"
        assert "下载量" in cc.selection_reason
