"""
市场分析模型 — MarketAnalysis 和 PESTAnalysis。

阶段8的输出：行业市场环境分析，包含 PEST 分析和市场数据。
数据来源：艾瑞数据、易观千帆、行业报告、百度指数。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .base import SourcedFact


@dataclass
class PESTAnalysis:
    """
    PEST 宏观环境分析。

    阶段8 子分析，所有字段均为 SourcedFact。

    Attributes:
        political:      政治环境 — 政策法规、监管态度、数据安全法、游戏版号等。
        economic:       经济环境 — 市场规模、用户付费能力、广告市场、投融资热度。
        social:         社会环境 — 用户习惯、社交需求变化、Z世代特征、文化趋势。
        technological:  技术环境 — AI推荐、实时通讯、云游戏、AR/VR、5G等。
    """

    political: SourcedFact[str]
    economic: SourcedFact[str]
    social: SourcedFact[str]
    technological: SourcedFact[str]


@dataclass
class MarketAnalysis:
    """
    市场环境分析。

    阶段8 输入：ProductConcept + 行业数据
    阶段8 输出：MarketAnalysis

    Attributes:
        pest:             PEST 宏观环境分析。
        market_status:    市场现状描述。
        market_size:      市场规模（如"2026年中国游戏社区市场规模约XX亿"）。
        user_scale:       用户规模（如"手游社区用户约X亿"）。
        growth_rate:      年增长率。
        trends:           发展趋势列表。
        industry_reports: 引用的行业报告列表（均为 SourcedFact）。
        analyzed_at:      分析时间。
    """

    pest: PESTAnalysis
    market_status: SourcedFact[str]
    market_size: SourcedFact[Optional[str]]
    user_scale: SourcedFact[Optional[str]]
    growth_rate: SourcedFact[Optional[str]]
    trends: SourcedFact[list[str]]
    industry_reports: list[SourcedFact[str]] = field(default_factory=list)
    analyzed_at: datetime = field(default_factory=datetime.now)

    def completeness_score(self) -> float:
        """计算市场分析数据完整度。"""
        fields = [
            self.market_status,
            self.market_size,
            self.user_scale,
            self.growth_rate,
            self.trends,
        ]
        known = sum(1 for f in fields if not f.is_unknown())
        return known / len(fields) if fields else 0.0
