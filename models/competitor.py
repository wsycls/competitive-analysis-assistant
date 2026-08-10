"""
竞品模型 — 流水线中竞品经历的 5 种形态。

RawDiscovery       →  阶段3输出：应用商店搜索原始条目，广撒网未过滤。
FilteredCompetitor  →  阶段4输出：二次筛选后（去重+相关性+噪声排除）。
EnrichedCompetitor   →  阶段5输出：从数据平台采集的完整结构化字段。
ClassifiedCompetitor →  阶段6输出：按产品模式/盈利/人群分类后的竞品。
CoreCompetitor       →  阶段7输出：每类选1个的代表竞品。

每个阶段保留对上一阶段数据的引用，形成可追溯链。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .base import SourcedFact
from .keyword import CategoryKeyword


# ============================================================================
# 阶段3输出：原始发现（应用商店广撒网）
# ============================================================================

@dataclass
class RawDiscovery:
    """应用商店搜索返回的原始条目，未经任何过滤。

    阶段3 输入：list[CategoryKeyword]
    阶段3 输出：list[RawDiscovery]

    来源：App Store Search API / Google Play 搜索 / 第三方应用市场。

    Attributes:
        app_name:       App 名称。
        app_id:         应用商店唯一 ID（bundle_id / package_name）。
        platform:       来源平台 "app_store" / "google_play"。
        category:        应用商店中的分类标签。
        developer:       开发者名称。
        icon_url:       图标 URL。
        snippet:         搜索摘要 / 副标题。
        source_keyword:  由哪个关键词搜到的（可追溯）。
        search_rank:     在该关键词搜索结果中的排名（1-based）。
        discovered_at:   发现时间。
    """

    app_name: str
    app_id: str
    platform: str
    category: str
    developer: str
    icon_url: str
    snippet: str
    source_keyword: CategoryKeyword
    search_rank: int
    source_url: str
    discovered_at: datetime


# ============================================================================
# 阶段4输出：二次筛选后竞品
# ============================================================================

@dataclass
class FilteredCompetitor:
    """经过二次筛选的竞品：去重 + 相关性 + 噪声排除。

    阶段4 输入：list[RawDiscovery]
    阶段4 输出：list[FilteredCompetitor]

    筛选链：app_dedup → category_match → relevance_score → noise_filter

    Attributes:
        app_name:          竞品名称。
        app_id:            应用商店唯一 ID。
        platform:          来源平台。
        category:           所属分类。
        relevance_score:    相关性分数（0-1）。
        filter_passed:      通过的筛选器列表。
        filter_rejected_by: 被哪个筛选器拒绝；全部通过则为 None。
        source_discoveries: 合并的原始发现（同一 App 可能被多个关键词搜到）。
        filtered_at:        筛选时间。
    """

    app_name: str
    app_id: str
    platform: str
    category: str
    relevance_score: float
    filter_passed: list[str]
    filter_rejected_by: Optional[str]
    competitor_type: str
    filter_status: str
    filter_reason: str
    source_discoveries: list[RawDiscovery]
    filtered_at: datetime


# ============================================================================
# 阶段5输出：完整结构化数据（从数据平台采集）
# ============================================================================

@dataclass
class EnrichedCompetitor:
    """经过数据平台采集的完整竞品信息。

    阶段5 输入：FilteredCompetitor
    阶段5 输出：EnrichedCompetitor

    数据来源优先级：
        1. 七麦数据 (qimai.cn)  — App Store 数据、下载量、版本历史
        2. AppGrowing          — 广告投放数据、推广策略
        3. 艾瑞数据 (iresearch) — 行业报告、用户画像
        4. 易观千帆 (analysys)  — 用户行为、活跃度
        5. 百度指数             — 搜索热度趋势
        6. App Store / Google Play — 官方页面信息

    所有字段均为 SourcedFact。若某字段在所有平台都未找到 → value=None。

    Attributes:
        | 字段 | 说明 |
        |------|------|
        | competitor | 引用阶段4的筛选后竞品 |
        | app_name | 竞品名称 |
        | version | 当前版本号 |
        | last_updated | 最后更新时间 |
        | downloads | 下载量（累计/预估） |
        | daily_active_users | 日活（DAU） |
        | monthly_active_users | 月活（MAU） |
        | app_store_rating | 应用商店评分 |
        | rating_count | 评分数量 |
        | published_at | 首次发布时间 |
        | developer | 开发者/公司 |
        | funding | 融资情况 |
        | product_positioning | 产品定位 |
        | target_audience | 目标人群 |
        | core_features | 核心功能列表 |
        | revenue_model | 盈利模式 |
        | strengths | 优势列表 |
        | weaknesses | 劣势列表 |
        | baidu_index_trend | 百度指数趋势描述 |
        | enriched_at | 数据采集时间 |
        | data_sources | 成功获取到数据的平台列表 |
    """

    competitor: FilteredCompetitor

    # 基础信息
    app_name: SourcedFact[str]
    version: SourcedFact[str]
    last_updated: SourcedFact[str]  # ISO date string
    published_at: SourcedFact[Optional[str]]
    developer: SourcedFact[str]

    # 市场数据
    downloads: SourcedFact[Optional[str]]
    daily_active_users: SourcedFact[Optional[str]]
    monthly_active_users: SourcedFact[Optional[str]]
    app_store_rating: SourcedFact[Optional[float]]
    rating_count: SourcedFact[Optional[int]]

    # 商业数据
    funding: SourcedFact[Optional[str]]
    revenue_model: SourcedFact[Optional[str]]

    # 产品数据
    product_positioning: SourcedFact[str]
    target_audience: SourcedFact[list[str]]
    core_features: SourcedFact[list[str]]

    # 评价
    strengths: SourcedFact[list[str]]
    weaknesses: SourcedFact[list[str]]

    # 搜索趋势
    baidu_index_trend: SourcedFact[Optional[str]]

    # 元数据
    enriched_at: datetime
    data_sources: list[str] = field(default_factory=list)

    # ================================================================
    # 工具方法
    # ================================================================

    _all_sourced_fields: tuple[str, ...] = (
        "app_name", "version", "last_updated", "published_at", "developer",
        "downloads", "daily_active_users", "monthly_active_users",
        "app_store_rating", "rating_count", "funding", "revenue_model",
        "product_positioning", "target_audience", "core_features",
        "strengths", "weaknesses", "baidu_index_trend",
    )

    def _get_all_sourced_fields(self) -> list[SourcedFact]:
        """获取所有 SourcedFact 字段的值列表。"""
        return [getattr(self, name) for name in self._all_sourced_fields]

    def completeness_score(self) -> float:
        """计算数据完整度（0-1），统计有值字段比例。"""
        fields = self._get_all_sourced_fields()
        if not fields:
            return 0.0
        known = sum(1 for f in fields if not f.is_unknown())
        return known / len(fields)

    def list_unknown_fields(self) -> list[str]:
        """列出所有 value 为 None 的字段名。"""
        result = []
        for name in self._all_sourced_fields:
            f = getattr(self, name)
            if isinstance(f, SourcedFact) and f.is_unknown():
                result.append(name)
        return result

    def has_field(self, field_name: str) -> bool:
        """检查某个字段是否有值。"""
        f = getattr(self, field_name, None)
        if isinstance(f, SourcedFact):
            return not f.is_unknown()
        return False

    def get_data_source_summary(self) -> str:
        """获取数据来源摘要。"""
        if not self.data_sources:
            return "无数据来源记录"
        return "、".join(self.data_sources)


# ============================================================================
# 阶段6输出：分类竞品
# ============================================================================

@dataclass
class CompetitorCategory:
    """
    单个分类维度下的竞品分组。

    阶段6 输入：list[EnrichedCompetitor] + ProductConcept
    阶段6 输出：list[CompetitorCategory]

    分类维度：
        - product_model:   产品模式（工具型、内容社区型、平台型…）
        - revenue_model:   盈利模式（广告、内购、订阅、电商…）
        - target_audience: 目标人群（Z世代、二次元、职场人士…）

    Attributes:
        name:         分类名称，如"内容社区型"。
        dimension:    分类维度，"product_model" / "revenue_model" / "target_audience"。
        competitors:  该分类下的竞品列表。
        summary:      该分类的特征概述。
    """

    name: str
    dimension: str
    competitors: list[EnrichedCompetitor]
    summary: str


# ============================================================================
# 阶段7输出：核心竞品
# ============================================================================

@dataclass
class CoreCompetitor:
    """
    从每个分类中选出的代表性核心竞品。

    阶段7 输入：list[CompetitorCategory]
    阶段7 输出：list[CoreCompetitor]

    选择原则：每类选1个，优先下载量大、使用人数多、数据完整度高的产品。

    Attributes:
        enriched:            阶段5的富信息竞品。
        category_name:       所属分类名称。
        rank:                总排名（1-based）。
        selection_reason:    为什么选这个竞品作为核心竞品。
        downloads_rank:      在同类中的下载量排名。
        data_completeness:   数据完整度。
        selected_at:         选择时间。
    """

    enriched: EnrichedCompetitor
    category_name: str
    rank: int
    selection_reason: str
    downloads_rank: int
    data_completeness: float
    selected_at: datetime
