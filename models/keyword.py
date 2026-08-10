"""
分类关键词模型 — CategoryKeyword。

阶段2的输出：动态生成的多类型搜索关键词。
10 种关键词类型，行业无关。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class CategoryKeyword:
    """
    动态生成的搜索关键词。

    Attributes:
        keyword:        搜索关键词。
        keyword_type:   关键词类型（10种之一）。
        category_path:  分类路径。
        platform:       目标平台 "app_store" / "google_play"。
        language:       搜索语言。
        rationale:      生成理由。
        generated_from: 派生自 ProductBrief 的哪个字段。
        confidence:     关键词质量可信度 "high" / "medium" / "low"。
        generated_at:   生成时间。
    """

    keyword: str
    keyword_type: str
    category_path: list[str]
    platform: str
    language: str
    rationale: str
    generated_from: str
    confidence: str
    generated_at: datetime
