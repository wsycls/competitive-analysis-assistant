"""
测试 stages/stage1_concept.py — _brief_to_concept 桥接逻辑。

这是当前唯一有实际实现代码的阶段函数。
"""

from datetime import datetime

import pytest

from models.brief import ProductBrief, AttributedValue, Attribution
from models.base import Confidence
from models.concept import ProductConcept
from stages.stage1_concept import _brief_to_concept


class TestBriefToConceptBridge:
    """测试 ProductBrief → ProductConcept 的映射逻辑。"""

    def _make_brief(self, **overrides) -> ProductBrief:
        defaults = dict(
            product_name="TestProduct",
            one_liner=AttributedValue("一句话描述", Attribution.USER_STATED, "用户说的"),
            category=AttributedValue("游戏社区", Attribution.USER_STATED, '用户原话："游戏社区"'),
            sub_category=None,
            target_users=AttributedValue(["游戏玩家"], Attribution.MODEL_INFERRED, "游戏社区→游戏玩家"),
            core_features=AttributedValue(["攻略", "社区"], Attribution.USER_STATED, '用户原话："看攻略、发帖"'),
            platforms=AttributedValue(["iOS", "Android"], Attribution.MODEL_INFERRED, "类似产品双平台"),
            monetization=None,
            differentiators=AttributedValue([], Attribution.NEEDS_CONFIRMATION, "", "未提及"),
            reference_products=["米游社"],
            needs_clarification=["需要Web端吗？"],
            parsed_at=datetime.now().isoformat(),
            raw_input="原始输入文本",
        )
        defaults.update(overrides)
        return ProductBrief(**defaults)

    def test_user_stated_maps_to_high_confidence(self):
        brief = self._make_brief()
        concept = _brief_to_concept(brief)

        assert concept.category.confidence == Confidence.HIGH
        assert concept.category.source == "user_input"
        assert concept.category.value == "游戏社区"

    def test_model_inferred_maps_to_medium_confidence(self):
        brief = self._make_brief()
        concept = _brief_to_concept(brief)

        assert concept.platform.confidence == Confidence.MEDIUM
        assert concept.platform.source == "model_inference"
        assert concept.platform.value == ["iOS", "Android"]

    def test_needs_confirmation_maps_to_low_confidence(self):
        brief = self._make_brief()
        concept = _brief_to_concept(brief)

        assert concept.differentiators.confidence == Confidence.LOW
        assert concept.differentiators.source == "model_inference"
        assert concept.differentiators.value == []

    def test_null_attributed_value_maps_to_unknown_fact(self):
        """sub_category 和 monetization 为 None 时，映射为空 SourcedFact。"""
        brief = self._make_brief()
        concept = _brief_to_concept(brief)

        assert concept.sub_category.confidence == Confidence.LOW
        assert concept.sub_category.value is None
        assert "未提及" in concept.sub_category.note

        assert concept.monetization.confidence == Confidence.LOW
        assert concept.monetization.value is None

    def test_reference_products_preserved(self):
        brief = self._make_brief()
        concept = _brief_to_concept(brief)

        assert concept.reference_products.value == ["米游社"]
        assert concept.reference_products.confidence == Confidence.HIGH

    def test_empty_reference_products_low_confidence(self):
        brief = self._make_brief(reference_products=[])
        concept = _brief_to_concept(brief)

        assert concept.reference_products.value == []
        assert concept.reference_products.confidence == Confidence.LOW

    def test_raw_input_preserved(self):
        brief = self._make_brief()
        concept = _brief_to_concept(brief)

        assert concept.raw_input == "原始输入文本"

    def test_roundtrip_fields_complete(self):
        """确保所有 ProductConcept 字段均从 ProductBrief 映射，无遗漏。"""
        brief = self._make_brief()
        concept = _brief_to_concept(brief)

        # 每个核心字段都有值（可能是 None）
        assert concept.category is not None
        assert concept.target_users is not None
        assert concept.core_features is not None
        assert concept.platform is not None
        assert concept.differentiators is not None
        assert concept.reference_products is not None
