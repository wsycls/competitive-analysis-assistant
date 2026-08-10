"""
产品概念模型 — ProductConcept。

阶段1的输出：将用户的自然语言描述解析为结构化的产品概念。
所有维度字段均为 SourcedFact，source 标记为 "user_input"。
用户未提及的维度设为 value=None，不编造。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from .base import SourcedFact


@dataclass
class ProductConcept:
    """
    从用户自然语言输入中解析出的结构化产品概念。

    阶段1 输入：str（用户自然语言描述）
    阶段1 输出：ProductConcept

    Attributes:
        product_name:       用户设想的产品名称（可留空）。
        one_liner:          一句话产品描述。
        category:           产品大类，如"游戏社区"、"短视频平台"。
        sub_category:       产品子类，如"手游UGC社区"；未提及时为 None。
        target_users:       目标用户群体。
        core_features:      核心功能列表（用户提到的）。
        platform:           目标平台列表。
        monetization:       变现模式；未提及时为 None。
        differentiators:    差异点/独特卖点。
        reference_products: 用户提到的参照产品（如"类似米游社"中的"米游社"）。
        raw_input:          用户原始输入文本。
        parsed_at:          解析时间。
        parser_version:     解析器版本号。
    """

    product_name: str
    one_liner: str
    category: SourcedFact[str]
    sub_category: SourcedFact[Optional[str]]

    target_users: SourcedFact[list[str]]
    core_features: SourcedFact[list[str]]
    platform: SourcedFact[list[str]]
    monetization: SourcedFact[Optional[str]]
    differentiators: SourcedFact[list[str]]
    reference_products: SourcedFact[list[str]]

    raw_input: str
    parsed_at: datetime
    parser_version: str = "0.2.0"

    def category_path(self) -> list[str]:
        """返回分类路径，如 ["社交", "游戏社区"]。"""
        path = [self.category.value] if self.category.value else []
        if self.sub_category.value:
            path.append(self.sub_category.value)
        return path
