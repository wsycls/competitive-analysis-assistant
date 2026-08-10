"""
ProductBrief — 阶段1输出的结构化产品概要。

与 ProductConcept 的区别：
    ProductBrief 强调"归因透明"：每个字段必须标注是用户原话、
    模型推断还是待确认。同时附带 JSON Schema 用于自动校验。

JSON Schema 存放于模块级变量 PRODUCT_BRIEF_SCHEMA。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from typing import Any, Optional


class Attribution(str, Enum):
    """
    信息归因类型。

    USER_STATED        — 用户原话中明确提到，可直接引用用户措辞。
    MODEL_INFERRED     — 模型基于上下文、常识、行业知识推断。
    NEEDS_CONFIRMATION — 不确定，需要用户进一步确认或澄清。
    """

    USER_STATED = "user_stated"
    MODEL_INFERRED = "model_inferred"
    NEEDS_CONFIRMATION = "needs_confirmation"


@dataclass
class AttributedValue:
    """
    带归因标签的值。每个提取出的信息点都标注来源类型和证据。

    Attributes:
        value:       实际值。
        attribution: 归因类型。
        evidence:    证据 — 用户原话中的原句 或 模型推断依据。
        note:        补充说明。
    """

    value: Any
    attribution: Attribution
    evidence: str = ""
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "value": self.value,
            "attribution": self.attribution.value,
            "evidence": self.evidence,
            "note": self.note,
        }


@dataclass
class ProductBrief:
    """
    产品概要 — 从用户自然语言中解析的结构化产品描述。

    阶段1 输入：str（用户自然语言）
    阶段1 输出：ProductBrief

    每个字段都是 AttributedValue，明确标注信息来源。
    needs_clarification 列出需要用户进一步确认的问题。

    Attributes:
        product_name:        产品名称（可留空）。
        one_liner:           一句话产品描述。
        category:            产品大类。
        sub_category:        产品子类；未提及时 value=None。
        target_users:        目标用户群体。
        core_features:       核心功能列表。
        platforms:           目标平台列表。
        monetization:        变现模式。
        differentiators:     差异点/独特卖点。
        reference_products:  用户提到的参照产品。
        needs_clarification: 需要用户进一步确认的问题列表。
        parsed_at:           解析时间（ISO 8601）。
        raw_input:           用户原始输入。
    """

    product_name: str
    one_liner: AttributedValue
    category: AttributedValue
    sub_category: Optional[AttributedValue]
    target_users: AttributedValue
    core_features: AttributedValue
    platforms: AttributedValue
    monetization: Optional[AttributedValue]
    differentiators: AttributedValue
    reference_products: list[str]
    needs_clarification: list[str]
    parsed_at: str
    raw_input: str

    def to_dict(self) -> dict:
        """转为可 JSON 序列化的字典。"""
        return {
            "product_name": self.product_name,
            "one_liner": self.one_liner.to_dict() if isinstance(self.one_liner, AttributedValue) else self.one_liner,
            "category": self.category.to_dict() if isinstance(self.category, AttributedValue) else self.category,
            "sub_category": self.sub_category.to_dict() if self.sub_category else None,
            "target_users": self.target_users.to_dict() if isinstance(self.target_users, AttributedValue) else self.target_users,
            "core_features": self.core_features.to_dict() if isinstance(self.core_features, AttributedValue) else self.core_features,
            "platforms": self.platforms.to_dict() if isinstance(self.platforms, AttributedValue) else self.platforms,
            "monetization": self.monetization.to_dict() if self.monetization else None,
            "differentiators": self.differentiators.to_dict() if isinstance(self.differentiators, AttributedValue) else self.differentiators,
            "reference_products": self.reference_products,
            "needs_clarification": self.needs_clarification,
            "parsed_at": self.parsed_at,
            "raw_input": self.raw_input,
        }

    def attribution_summary(self) -> dict[str, int]:
        """统计各归因类型的字段数量。"""
        counts = {"user_stated": 0, "model_inferred": 0, "needs_confirmation": 0}
        for field_name in ["one_liner", "category", "sub_category", "target_users",
                           "core_features", "platforms", "monetization", "differentiators"]:
            val = getattr(self, field_name, None)
            if isinstance(val, AttributedValue):
                counts[val.attribution.value] += 1
        return counts


# ============================================================================
# JSON Schema for ProductBrief
# ============================================================================

PRODUCT_BRIEF_SCHEMA: dict = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://ccstudy/schemas/product_brief.json",
    "title": "ProductBrief",
    "description": "从用户自然语言中解析的产品概要，每个字段标注归因类型。",
    "type": "object",
    "required": [
        "product_name",
        "one_liner",
        "category",
        "target_users",
        "core_features",
        "platforms",
        "differentiators",
        "reference_products",
        "needs_clarification",
        "parsed_at",
        "raw_input",
    ],
    "properties": {
        "product_name": {
            "type": "string",
            "description": "产品名称（可为空字符串）",
        },
        "one_liner": {
            "$ref": "#/$defs/attributed_value",
            "description": "一句话产品描述",
        },
        "category": {
            "$ref": "#/$defs/attributed_value",
            "description": "产品大类",
        },
        "sub_category": {
            "oneOf": [
                {"$ref": "#/$defs/attributed_value"},
                {"type": "null"},
            ],
            "description": "产品子类",
        },
        "target_users": {
            "$ref": "#/$defs/attributed_value",
            "description": "目标用户群体（字符串列表）",
        },
        "core_features": {
            "$ref": "#/$defs/attributed_value",
            "description": "核心功能列表",
        },
        "platforms": {
            "$ref": "#/$defs/attributed_value",
            "description": "目标平台列表",
        },
        "monetization": {
            "oneOf": [
                {"$ref": "#/$defs/attributed_value"},
                {"type": "null"},
            ],
            "description": "变现模式",
        },
        "differentiators": {
            "$ref": "#/$defs/attributed_value",
            "description": "差异化特点",
        },
        "reference_products": {
            "type": "array",
            "items": {"type": "string"},
            "description": "用户提到的参照产品",
        },
        "needs_clarification": {
            "type": "array",
            "items": {"type": "string"},
            "description": "需要用户确认的问题",
        },
        "parsed_at": {
            "type": "string",
            "format": "date-time",
            "description": "解析时间（ISO 8601）",
        },
        "raw_input": {
            "type": "string",
            "description": "用户原始输入",
        },
    },
    "$defs": {
        "attributed_value": {
            "type": "object",
            "required": ["value", "attribution", "evidence"],
            "properties": {
                "value": {
                    "description": "实际值（字符串、数组或 null）",
                },
                "attribution": {
                    "type": "string",
                    "enum": ["user_stated", "model_inferred", "needs_confirmation"],
                    "description": "归因类型",
                },
                "evidence": {
                    "type": "string",
                    "description": "证据 — 用户原句或推断依据",
                },
                "note": {
                    "type": "string",
                    "description": "补充说明",
                },
            },
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}
