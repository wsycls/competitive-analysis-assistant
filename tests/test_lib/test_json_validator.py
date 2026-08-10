"""
测试 lib/json_validator.py — JSON Schema 校验器与自动重试。
"""

import json
from datetime import datetime

import pytest

from models.brief import PRODUCT_BRIEF_SCHEMA, ProductBrief, AttributedValue, Attribution
from lib.json_validator import JsonValidator, ValidationResult, ValidationError


def _make_valid_brief_dict() -> dict:
    return ProductBrief(
        product_name="",
        one_liner=AttributedValue("desc", Attribution.USER_STATED, "证据"),
        category=AttributedValue("cat", Attribution.USER_STATED, "证据"),
        sub_category=None,
        target_users=AttributedValue(["u"], Attribution.MODEL_INFERRED, "推断"),
        core_features=AttributedValue(["f"], Attribution.USER_STATED, "证据"),
        platforms=AttributedValue(["p"], Attribution.USER_STATED, "证据"),
        monetization=None,
        differentiators=AttributedValue([], Attribution.NEEDS_CONFIRMATION, "", "?"),
        reference_products=["ref"],
        needs_clarification=[],
        parsed_at=datetime.now().isoformat(),
        raw_input="原始输入",
    ).to_dict()


class TestJsonValidator:
    def setup_method(self):
        self.validator = JsonValidator()

    # ── 基本校验 ──

    def test_valid_json_passes(self):
        r = self.validator.validate(_make_valid_brief_dict(), PRODUCT_BRIEF_SCHEMA)
        assert r.valid is True
        assert len(r.errors) == 0

    def test_invalid_json_syntax_fails(self):
        r = self.validator.validate("{bad json", PRODUCT_BRIEF_SCHEMA)
        assert r.valid is False
        assert any("JSON syntax" in e.message for e in r.errors)

    def test_missing_required_fails(self):
        d = _make_valid_brief_dict()
        del d["one_liner"]
        r = self.validator.validate(d, PRODUCT_BRIEF_SCHEMA)
        assert r.valid is False

    def test_type_mismatch_fails(self):
        """category 应该是 object，给 string 应失败。"""
        d = _make_valid_brief_dict()
        d["category"] = "not an object"
        r = self.validator.validate(d, PRODUCT_BRIEF_SCHEMA)
        assert r.valid is False

    # ── ValidationResult ──

    def test_error_summary(self):
        d = _make_valid_brief_dict()
        del d["category"]
        r = self.validator.validate(d, PRODUCT_BRIEF_SCHEMA)
        summary = r.error_summary()
        assert "category" in summary
        assert "failed" in summary

    # ── 重试机制 ──

    def test_validate_with_retry_success_first_try(self):
        """数据本身合法，不应触发重试。"""
        call_count = [0]

        def callback(errors, prev_json):
            call_count[0] += 1
            return prev_json

        r = self.validator.validate_with_retry(
            _make_valid_brief_dict(),
            PRODUCT_BRIEF_SCHEMA,
            llm_callback=callback,
            max_retries=2,
        )
        assert r.valid is True
        assert r.retry_count == 0
        assert call_count[0] == 0  # 没触发重试

    def test_validate_with_retry_eventual_success(self):
        """第一次失败，回调修正后成功。"""
        bad_json = json.dumps(_make_valid_brief_dict())  # valid
        # 先改成不合法的
        d = json.loads(bad_json)
        d["category"]["attribution"] = "guessed"
        bad_json = json.dumps(d, ensure_ascii=False)

        def callback(errors, prev_json):
            # 修正：把 attribution 改回合法值
            data = json.loads(prev_json)
            data["category"]["attribution"] = "user_stated"
            data["category"]["evidence"] = "修正后"
            return json.dumps(data, ensure_ascii=False)

        r = self.validator.validate_with_retry(
            bad_json, PRODUCT_BRIEF_SCHEMA, llm_callback=callback, max_retries=2
        )
        assert r.valid is True
        assert r.retry_count == 1  # 重试了一次

    def test_validate_with_retry_all_fail(self):
        """所有重试都失败时返回明确错误。"""
        d = _make_valid_brief_dict()
        d["category"]["attribution"] = "guessed"

        def callback(errors, prev_json):
            # 回调什么也不改
            return prev_json

        r = self.validator.validate_with_retry(
            d, PRODUCT_BRIEF_SCHEMA, llm_callback=callback, max_retries=2
        )
        assert r.valid is False
        assert r.retry_count == 2  # 重试了最大次数
        assert len(r.errors) > 0

    def test_validate_with_retry_callback_exception(self):
        """回调函数崩溃时不阻塞，返回已有错误。"""
        d = _make_valid_brief_dict()
        d["category"]["attribution"] = "guessed"

        def callback(errors, prev_json):
            raise RuntimeError("LLM call failed")

        r = self.validator.validate_with_retry(
            d, PRODUCT_BRIEF_SCHEMA, llm_callback=callback, max_retries=1
        )
        assert r.valid is False
        assert any("LLM retry callback failed" in e.message for e in r.errors)

    # ── oneOf 校验 ──

    def test_oneof_null_or_attributed_value(self):
        """sub_category 和 monetization 允许 null 或 attributed_value。"""
        d = _make_valid_brief_dict()
        # None 应该通过 oneOf
        assert d["sub_category"] is None
        r = self.validator.validate(d, PRODUCT_BRIEF_SCHEMA)
        assert r.valid

        # 填入合法值也应该通过
        d2 = _make_valid_brief_dict()
        d2["sub_category"] = {
            "value": "手游社区",
            "attribution": "model_inferred",
            "evidence": "推断",
            "note": "",
        }
        r2 = self.validator.validate(d2, PRODUCT_BRIEF_SCHEMA)
        assert r2.valid

    # ── additionalProperties ──

    def test_additional_property_rejected(self):
        d = _make_valid_brief_dict()
        d["extra_field"] = "should be rejected"
        r = self.validator.validate(d, PRODUCT_BRIEF_SCHEMA)
        assert r.valid is False
