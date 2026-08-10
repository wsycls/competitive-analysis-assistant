"""
报告模型 — Report 和 ReportSection。

阶段10的输出：包含完整竞品分析报告，按4大部分组织：
    ① 市场竞争环境
    ② 基础数据分析
    ③ 分类分析 + 核心竞品重点分析
    ④ 总结与思考

所有数据点附带来源引用，数据缺口必须显式标注。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .base import SourcedFact, Confidence
from .concept import ProductConcept
from .competitor import EnrichedCompetitor, CoreCompetitor, CompetitorCategory
from .market import MarketAnalysis
from .analysis import DeepAnalysis


@dataclass
class Citation:
    """报告中引用的单个来源。

    Attributes:
        fact_ref:     引用的事实位置（如"§3.2 下载量"）。
        source:       来源 URL 或平台名称。
        collected_at: 数据采集时间。
        confidence:   可信度等级。
    """

    fact_ref: str
    source: str
    collected_at: datetime
    confidence: Confidence


@dataclass
class ReportSection:
    """报告的单个章节。

    Attributes:
        title:             章节标题。
        content:           章节正文（Markdown）。
        citations:         本节引用的所有来源。
        data_completeness: 本节数据完整度。
    """

    title: str
    content: str
    citations: list[Citation] = field(default_factory=list)
    data_completeness: float = 1.0


@dataclass
class Report:
    """竞品分析报告。

    阶段10 输入：ProductConcept + 全量数据
    阶段10 输出：Report

    报告结构（4大部分）：
        ① 市场竞争环境 — PEST分析 + 市场规模 + 用户规模 + 趋势
        ② 基础数据分析 — 汇总大表 + 排名 + 共性规律
        ③ 分类分析 + 核心竞品重点分析 — 按模式/盈利/人群分类 +
           每类选一个代表深度分析（定位/人群/需求/slogan/历程/用户画像/盈利/功能）
        ④ 总结与思考

    Attributes:
        title:             报告标题。
        generated_at:      生成时间。
        concept:           用户产品概念。
        market_analysis:   市场环境分析（阶段8）。
        categories:        竞品分类结果（阶段6）。
        core_competitors:  核心竞品（阶段7）。
        deep_analyses:     核心竞品深度分析（阶段9）。
        all_competitors:   所有竞品（阶段5，含过滤掉的）。
        enriched_competitors: 所有富信息竞品。
        sections:          报告章节。
        unknown_fields:    全局数据缺口汇总。
        summary:           总结与思考文本。
    """

    title: str
    generated_at: datetime
    concept: ProductConcept
    market_analysis: MarketAnalysis
    categories: list[CompetitorCategory]
    core_competitors: list[CoreCompetitor]
    deep_analyses: list[DeepAnalysis]
    all_competitors: list[EnrichedCompetitor]
    enriched_competitors: list[EnrichedCompetitor]
    sections: list[ReportSection] = field(default_factory=list)
    unknown_fields: list[str] = field(default_factory=list)
    summary: str = ""

    def render_markdown(self) -> str:
        """将报告渲染为 Markdown。"""
        parts: list[str] = []
        parts.append(f"# {self.title}\n")
        parts.append(f"> 生成时间：{self.generated_at.isoformat()}\n")
        parts.append(f"> 竞品总数：{len(self.all_competitors)}（核心：{len(self.core_competitors)}）\n")
        parts.append("\n---\n\n")

        for section in self.sections:
            parts.append(f"## {section.title}\n\n")
            parts.append(section.content)
            parts.append("\n\n")

        return "".join(parts)

    def completeness_summary(self) -> str:
        """生成数据完整度摘要。"""
        sections_score = (
            sum(s.data_completeness for s in self.sections) / len(self.sections)
            if self.sections else 0.0
        )
        return (
            f"报告完整度：{sections_score:.0%}\n"
            f"数据缺口：{len(self.unknown_fields)} 个字段未能获取"
        )
