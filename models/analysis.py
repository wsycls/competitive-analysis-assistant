"""
核心竞品深度分析模型 — DeepAnalysis, UserProfile。

阶段9的输出：对每个核心竞品进行深度剖析，包括用户画像、
发展历程、产品模式等详细维度。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .base import SourcedFact
from .competitor import CoreCompetitor


@dataclass
class UserProfile:
    """核心竞品的用户画像。

    Attributes:
        gender_distribution:   性别分布，如"男性65%，女性35%"。
        age_distribution:      年龄分布，如"18-25岁占50%，26-35岁占30%"。
        region_distribution:   地域分布，如"一线城市40%，新一线30%"。
        interest_tags:         兴趣标签列表。
    """

    gender_distribution: SourcedFact[Optional[str]]
    age_distribution: SourcedFact[Optional[str]]
    region_distribution: SourcedFact[Optional[str]]
    interest_tags: SourcedFact[list[str]]

    def completeness_score(self) -> float:
        fields = [
            self.gender_distribution,
            self.age_distribution,
            self.region_distribution,
            self.interest_tags,
        ]
        known = sum(1 for f in fields if not f.is_unknown())
        return known / len(fields) if fields else 0.0


@dataclass
class DeepAnalysis:
    """
    核心竞品深度分析。

    阶段9 输入：CoreCompetitor
    阶段9 输出：DeepAnalysis

    Attributes:
        core_competitor:       阶段7选出的核心竞品。
        product_positioning:   产品定位。
        target_audience:       目标人群。
        user_needs:            解决的用户需求。
        slogan:                产品 Slogan。
        development_history:   发展历程（按时间排列的关键事件）。
        user_profile:          用户画像。
        revenue_model:         盈利模式详细分析。
        product_model:         产品模式（工具型/社区型/平台型等）。
        core_features_detail:  核心功能详细说明。
        competitive_advantage: 核心竞争壁垒。
        analyzed_at:           分析时间。
    """

    core_competitor: CoreCompetitor

    product_positioning: SourcedFact[str]
    target_audience: SourcedFact[list[str]]
    user_needs: SourcedFact[list[str]]
    slogan: SourcedFact[Optional[str]]
    development_history: SourcedFact[list[str]]
    user_profile: UserProfile
    revenue_model: SourcedFact[str]
    product_model: SourcedFact[str]
    core_features_detail: SourcedFact[list[str]]
    competitive_advantage: SourcedFact[str]

    analyzed_at: datetime = field(default_factory=datetime.now)

    def completeness_score(self) -> float:
        fields = [
            self.product_positioning,
            self.target_audience,
            self.user_needs,
            self.slogan,
            self.development_history,
            self.revenue_model,
            self.product_model,
            self.core_features_detail,
            self.competitive_advantage,
        ]
        known = sum(1 for f in fields if not f.is_unknown())
        total = len(fields) + 1  # +1 for user_profile
        known += self.user_profile.completeness_score()
        return known / total if total > 0 else 0.0
