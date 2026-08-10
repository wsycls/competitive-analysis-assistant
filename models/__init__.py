"""
数据模型包 — 通用竞品分析原型。

导出：
    基础类型：    Confidence, SourcedFact, unknown_fact, high_confidence, medium_confidence
    产品概要：    ProductBrief, AttributedValue, Attribution, PRODUCT_BRIEF_SCHEMA
    产品概念：    ProductConcept
    搜索关键词：  CategoryKeyword
    竞品模型：    RawDiscovery, FilteredCompetitor, EnrichedCompetitor,
                  CompetitorCategory, CoreCompetitor
    市场分析：    MarketAnalysis, PESTAnalysis
    深度分析：    DeepAnalysis, UserProfile
    报告：        Report, ReportSection, Citation
"""

from .base import Confidence, SourcedFact, unknown_fact, high_confidence, medium_confidence
from .brief import ProductBrief, AttributedValue, Attribution, PRODUCT_BRIEF_SCHEMA
from .concept import ProductConcept
from .keyword import CategoryKeyword
from .competitor import (
    RawDiscovery,
    FilteredCompetitor,
    EnrichedCompetitor,
    CompetitorCategory,
    CoreCompetitor,
)
from .market import MarketAnalysis, PESTAnalysis
from .analysis import DeepAnalysis, UserProfile
from .report import Report, ReportSection, Citation

__all__ = [
    # base
    "Confidence",
    "SourcedFact",
    "unknown_fact",
    "high_confidence",
    "medium_confidence",
    # brief
    "ProductBrief",
    "AttributedValue",
    "Attribution",
    "PRODUCT_BRIEF_SCHEMA",
    # concept
    "ProductConcept",
    # keyword
    "CategoryKeyword",
    # competitor
    "RawDiscovery",
    "FilteredCompetitor",
    "EnrichedCompetitor",
    "CompetitorCategory",
    "CoreCompetitor",
    # market
    "MarketAnalysis",
    "PESTAnalysis",
    # analysis
    "DeepAnalysis",
    "UserProfile",
    # report
    "Report",
    "ReportSection",
    "Citation",
]
