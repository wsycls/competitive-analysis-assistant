"""
测试 models/brief.py — ProductBrief、Attribution、JSON Schema。
"""

import json
from datetime import datetime

import pytest

from models.brief import (
    ProductBrief,
    AttributedValue,
    Attribution,
    PRODUCT_BRIEF_SCHEMA,
)
from lib.json_validator import JsonValidator


class TestAttribution:
    def test_enum_values(self):
        assert Attribution.USER_STATED.value == "user_stated"
        assert Attribution.MODEL_INFERRED.value == "model_inferred"
        assert Attribution.NEEDS_CONFIRMATION.value == "needs_confirmation"


class TestAttributedValue:
    def test_construction_user_stated(self):
        av = AttributedValue(
            value="游戏社区",
            attribution=Attribution.USER_STATED,
            evidence='用户原话："类似米游社的游戏社区"',
        )
        assert av.value == "游戏社区"
        assert av.attribution == Attribution.USER_STATED
        assert "类似米游社" in av.evidence

    def test_construction_inferred(self):
        av = AttributedValue(
            value=["iOS", "Android"],
            attribution=Attribution.MODEL_INFERRED,
            evidence="参照产品米游社支持iOS和Android",
        )
        assert av.value == ["iOS", "Android"]
        assert av.attribution == Attribution.MODEL_INFERRED

    def test_construction_needs_confirmation(self):
        av = AttributedValue(
            value=[],
            attribution=Attribution.NEEDS_CONFIRMATION,
            note="用户未提及差异化特点",
        )
        assert av.attribution == Attribution.NEEDS_CONFIRMATION

    def test_to_dict(self):
        av = AttributedValue("test", Attribution.USER_STATED, "evidence")
        d = av.to_dict()
        assert d["value"] == "test"
        assert d["attribution"] == "user_stated"
        assert d["evidence"] == "evidence"


class TestProductBrief:
    def _make_brief(self, **overrides) -> ProductBrief:
        """构建合法的 ProductBrief 供测试。"""
        defaults = dict(
            product_name="",
            one_liner=AttributedValue("描述", Attribution.USER_STATED, "用户说的"),
            category=AttributedValue("社交", Attribution.USER_STATED, "用户说的"),
            sub_category=None,
            target_users=AttributedValue(["用户"], Attribution.MODEL_INFERRED, "推断"),
            core_features=AttributedValue(["功能A"], Attribution.USER_STATED, "用户说的"),
            platforms=AttributedValue(["iOS"], Attribution.MODEL_INFERRED, "推断"),
            monetization=None,
            differentiators=AttributedValue([], Attribution.NEEDS_CONFIRMATION, "", "未提及"),
            reference_products=["参照产品A"],
            needs_clarification=["问题1"],
            parsed_at=datetime.now().isoformat(),
            raw_input="原始输入文本",
        )
        defaults.update(overrides)
        return ProductBrief(**defaults)

    def test_basic_construction(self):
        brief = self._make_brief()
        assert brief.product_name == ""
        assert brief.category.value == "社交"
        assert brief.needs_clarification == ["问题1"]

    def test_attribution_summary(self):
        brief = self._make_brief()
        summary = brief.attribution_summary()
        # one_liner: user_stated, category: user_stated, sub_category: None (skipped),
        # target_users: model_inferred, core_features: user_stated,
        # platforms: model_inferred, monetization: None (skipped),
        # differentiators: needs_confirmation
        assert summary["user_stated"] == 3
        assert summary["model_inferred"] == 2
        assert summary["needs_confirmation"] == 1

    def test_to_dict(self):
        brief = self._make_brief()
        d = brief.to_dict()
        assert d["category"]["attribution"] == "user_stated"
        assert d["needs_clarification"] == ["问题1"]
        assert d["raw_input"] == "原始输入文本"
        # 确保可 JSON 序列化
        json.dumps(d, ensure_ascii=False)

    def test_demo_mode_marker(self):
        """演示数据必须明确标记。"""
        d = self._make_brief().to_dict()
        # 真实解析应该从 LLM 获取 attribution=user_stated 等
        # 此处验证结构完整性
        required_keys = [
            "product_name", "one_liner", "category", "target_users",
            "core_features", "platforms", "differentiators",
            "reference_products", "needs_clarification", "parsed_at", "raw_input",
        ]
        for key in required_keys:
            assert key in d, f"Missing key: {key}"


class TestProductBriefSchema:
    """JSON Schema 校验测试。"""

    def setup_method(self):
        self.validator = JsonValidator()

    def _make_valid_dict(self) -> dict:
        return ProductBrief(
            product_name="",
            one_liner=AttributedValue("desc", Attribution.USER_STATED, "evidence"),
            category=AttributedValue("cat", Attribution.USER_STATED, "evidence"),
            sub_category=None,
            target_users=AttributedValue(["u"], Attribution.MODEL_INFERRED, "infer"),
            core_features=AttributedValue(["f"], Attribution.USER_STATED, "evidence"),
            platforms=AttributedValue(["p"], Attribution.USER_STATED, "evidence"),
            monetization=None,
            differentiators=AttributedValue([], Attribution.NEEDS_CONFIRMATION, "", "?"),
            reference_products=["ref"],
            needs_clarification=[],
            parsed_at=datetime.now().isoformat(),
            raw_input="input",
        ).to_dict()

    def test_valid_passes(self):
        r = self.validator.validate(self._make_valid_dict(), PRODUCT_BRIEF_SCHEMA)
        assert r.valid, r.error_summary()

    def test_missing_required_field_fails(self):
        d = self._make_valid_dict()
        del d["category"]
        r = self.validator.validate(d, PRODUCT_BRIEF_SCHEMA)
        assert not r.valid
        assert any("category" in e.path for e in r.errors)

    def test_bad_attribution_enum_fails(self):
        d = self._make_valid_dict()
        d["category"]["attribution"] = "guessed"
        r = self.validator.validate(d, PRODUCT_BRIEF_SCHEMA)
        assert not r.valid

    def test_null_category_fails(self):
        """category 是 required 的 attributed_value object，null 不允许。"""
        d = self._make_valid_dict()
        d["category"] = None
        r = self.validator.validate(d, PRODUCT_BRIEF_SCHEMA)
        assert not r.valid

    def test_additional_property_fails(self):
        d = self._make_valid_dict()
        d["made_up_field"] = "should not be here"
        r = self.validator.validate(d, PRODUCT_BRIEF_SCHEMA)
        assert not r.valid

    def test_invalid_json_syntax_fails(self):
        r = self.validator.validate("{not valid json", PRODUCT_BRIEF_SCHEMA)
        assert not r.valid
        assert any("JSON syntax" in e.message for e in r.errors)
