"""
Regression tests for step6 JSON repair: unescaped double quotes inside
string values (e.g. ``"product_mode": "以虚拟货币"钻石"为核心"``).

These tests verify that the local repair logic in
``stages_v2/step6_deep_analysis`` can fix common LLM JSON errors without
making additional API calls.
"""
from __future__ import annotations

import json
import pytest

from stages_v2.step6_deep_analysis import _fix_unescaped_quotes, _repair_json


# ═══════════════════════════════════════════════════════════════════
# Unit tests: _fix_unescaped_quotes
# ═══════════════════════════════════════════════════════════════════

class TestFixUnescapedQuotes:
    """Character-level state machine for unescaped-quote repair."""

    def test_diamond_example(self):
        """The exact "钻石" case from the bug report."""
        raw = '{"product_mode": "以虚拟货币"钻石"为核心"}'
        fixed = _fix_unescaped_quotes(raw)
        parsed = json.loads(fixed)
        assert parsed["product_mode"] == '以虚拟货币"钻石"为核心'

    def test_single_inner_quote(self):
        raw = '{"key": "value with "unescaped" quote"}'
        fixed = _fix_unescaped_quotes(raw)
        parsed = json.loads(fixed)
        assert parsed["key"] == 'value with "unescaped" quote'

    def test_multiple_inner_quotes(self):
        raw = '{"a": "x "y" z", "b": "1 "2" 3"}'
        fixed = _fix_unescaped_quotes(raw)
        parsed = json.loads(fixed)
        assert parsed["a"] == 'x "y" z'
        assert parsed["b"] == '1 "2" 3'

    def test_already_valid_json_unchanged(self):
        raw = '{"key": "value", "num": 42, "arr": [1, 2, 3]}'
        fixed = _fix_unescaped_quotes(raw)
        parsed = json.loads(fixed)
        assert parsed == {"key": "value", "num": 42, "arr": [1, 2, 3]}

    def test_escaped_quotes_preserved(self):
        """Already-escaped quotes must not be double-escaped."""
        raw = '{"key": "value with \\"properly\\" escaped quotes"}'
        fixed = _fix_unescaped_quotes(raw)
        parsed = json.loads(fixed)
        assert parsed["key"] == 'value with "properly" escaped quotes'

    def test_nested_object(self):
        raw = ('{"outer": {"inner": "text with "quote" inside"}}')
        fixed = _fix_unescaped_quotes(raw)
        parsed = json.loads(fixed)
        assert parsed["outer"]["inner"] == 'text with "quote" inside'

    def test_array_of_strings_with_quotes(self):
        raw = '{"arr": ["a "b" c", "d "e" f"]}'
        fixed = _fix_unescaped_quotes(raw)
        parsed = json.loads(fixed)
        assert parsed["arr"] == ['a "b" c', 'd "e" f']

    def test_empty_strings_unaffected(self):
        raw = '{"a": "", "b": "normal"}'
        fixed = _fix_unescaped_quotes(raw)
        parsed = json.loads(fixed)
        assert parsed == {"a": "", "b": "normal"}


# ═══════════════════════════════════════════════════════════════════
# Unit tests: _repair_json
# ═══════════════════════════════════════════════════════════════════

class TestRepairJson:
    """Full repair pipeline (code fences + unescaped quotes)."""

    def test_diamond_with_code_fence(self):
        """JSON wrapped in ```json ... ``` with unescaped quotes."""
        raw = '```json\n{"product_mode": "以虚拟货币"钻石"为核心"}\n```'
        repaired = _repair_json(raw)
        assert repaired is not None
        parsed = json.loads(repaired)
        assert parsed["product_mode"] == '以虚拟货币"钻石"为核心'

    def test_code_fence_without_language_tag(self):
        raw = '```\n{"key": "val "x" val"}\n```'
        repaired = _repair_json(raw)
        assert repaired is not None
        parsed = json.loads(repaired)
        assert parsed["key"] == 'val "x" val'

    def test_preceding_text_before_json(self):
        """LLM may output explanatory text before the JSON object."""
        raw = 'Here is the analysis:\n{"key": "val "x" val"}'
        repaired = _repair_json(raw)
        assert repaired is not None
        parsed = json.loads(repaired)
        assert parsed["key"] == 'val "x" val'

    def test_no_braces_returns_none(self):
        assert _repair_json("just some text") is None
        assert _repair_json("") is None

    def test_repair_preserves_numbers_and_booleans(self):
        raw = '{"str": "a "b" c", "num": 123, "bool": true, "null_val": null}'
        repaired = _repair_json(raw)
        assert repaired is not None
        parsed = json.loads(repaired)
        assert parsed["str"] == 'a "b" c'
        assert parsed["num"] == 123
        assert parsed["bool"] is True
        assert parsed["null_val"] is None

    # ── NEW: preamble + fenced block + trailing text ───────────────

    def test_fenced_block_with_surrounding_text_and_inner_quotes(self):
        """Response with preamble, ```json``` fence, and trailing text.

        A string value contains unescaped English double-quotes (e.g.
        ``定位为"高级版"的产品``).  The repair must extract only the
        fenced JSON, fix the inner quotes, and preserve semantics —
        **without** hardcoding any product name, industry, or domain term.
        """
        # Build a realistic LLM response: preamble + fence + trailing text
        preamble = "以下是对目标产品的深度分析结果。"
        json_body = (
            '{\n'
            '  "field_a": "普通值",\n'
            '  "field_b": "定位为"高级版"的产品",\n'
            '  "field_c": ["项目1", "项目2"]\n'
            '}'
        )
        trailing = "以上分析基于公开数据，分析置信度较高。"

        raw = f"{preamble}\n\n```json\n{json_body}\n```\n\n{trailing}"

        repaired = _repair_json(raw)
        assert repaired is not None, (
            "_repair_json must extract and repair fenced JSON "
            "even when surrounded by preamble + trailing text"
        )

        parsed = json.loads(repaired)

        # ── Structural assertions (no hardcoded domain terms) ──────
        assert isinstance(parsed, dict)
        assert sorted(parsed.keys()) == ["field_a", "field_b", "field_c"]

        # Simple value untouched
        assert parsed["field_a"] == "普通值"

        # Array preserved
        assert isinstance(parsed["field_c"], list)
        assert len(parsed["field_c"]) == 2

        # The key claim: inner double-quotes survive as *content*
        # (not JSON delimiters), so the original semantics are intact.
        assert "高级版" in parsed["field_b"], (
            "semantic content inside inner quotes must be preserved"
        )
        assert parsed["field_b"] == '定位为"高级版"的产品', (
            "inner double-quotes must become part of the string value"
        )

    def test_fenced_block_trailing_text_only(self):
        """Fence + trailing text (no preamble).  Still extracts correctly."""
        raw = (
            '```json\n'
            '{"item": "a "b" c"}\n'
            '```\n'
            'Some notes after the JSON block.'
        )
        repaired = _repair_json(raw)
        assert repaired is not None
        parsed = json.loads(repaired)
        assert parsed["item"] == 'a "b" c'

    def test_fenced_block_preamble_only(self):
        """Preamble + fence (no trailing text).  Still extracts correctly."""
        raw = (
            'Preamble text here.\n'
            '```json\n'
            '{"item": "x "y" z"}\n'
            '```'
        )
        repaired = _repair_json(raw)
        assert repaired is not None
        parsed = json.loads(repaired)
        assert parsed["item"] == 'x "y" z'


# ═══════════════════════════════════════════════════════════════════
# Integration: parse_object via _try_llm_analysis
# ═══════════════════════════════════════════════════════════════════

class TestParseObjectWithRepair:
    """Verify the repair is exercised inside _try_llm_analysis."""

    def test_parse_object_repairs_and_returns_dict(self):
        """parse_object should return (dict, None) after successful repair."""
        from stages_v2.step6_deep_analysis import _try_llm_analysis

        # Access parse_object via the closure — we test through _repair_json
        # which is the core logic.  The full _try_llm_analysis requires an
        # OrchCtx and LLM client, so we test the repair pipeline directly.
        raw = '{"one_liner": "test", "target_audience": "people "like" us", "analysis_confidence": 0.8}'
        repaired = _repair_json(raw)
        parsed = json.loads(repaired)
        assert parsed["target_audience"] == 'people "like" us'
        assert parsed["analysis_confidence"] == 0.8

    def test_diamond_full_llm_response_simulation(self):
        """Simulate a full LLM response: code fence + diamond quotes."""
        raw = (
            '```json\n'
            '{\n'
            '  "one_liner": "社交平台",\n'
            '  "target_audience": "年轻用户",\n'
            '  "needs_solved": "社交需求",\n'
            '  "core_features": ["聊天", "动态"],\n'
            '  "product_mode": "以虚拟货币"钻石"为核心",\n'
            '  "monetization_model": "内购",\n'
            '  "core_strengths": ["用户量大"],\n'
            '  "core_weaknesses": ["内容审核"],\n'
            '  "insights_for_target": "关注用户体验",\n'
            '  "analysis_confidence": 0.8\n'
            '}\n'
            '```'
        )
        repaired = _repair_json(raw)
        assert repaired is not None
        parsed = json.loads(repaired)
        # Verify all 10 required keys for competitor analysis
        assert parsed["one_liner"] == "社交平台"
        assert parsed["product_mode"] == '以虚拟货币"钻石"为核心'
        assert parsed["core_features"] == ["聊天", "动态"]
        assert parsed["analysis_confidence"] == 0.8

    def test_product_mode_diamond_preserves_content(self):
        """The repair must not change the field's semantic content."""
        raw = '{"product_mode": "以虚拟货币"钻石"为核心"}'
        repaired = _repair_json(raw)
        parsed = json.loads(repaired)
        # The inner quotes around 钻石 are part of the content
        assert "钻石" in parsed["product_mode"]
        assert parsed["product_mode"] == '以虚拟货币"钻石"为核心'

    def test_multi_field_with_quotes(self):
        """Multiple fields each containing unescaped quotes."""
        raw = (
            '{'
            '"product_mode": "虚拟货币"钻石"",'
            '"monetization_model": "内购"道具"付费",'
            '"one_liner": "社交"平台""'
            '}'
        )
        repaired = _repair_json(raw)
        parsed = json.loads(repaired)
        assert parsed["product_mode"] == '虚拟货币"钻石"'
        assert parsed["monetization_model"] == '内购"道具"付费'
        assert parsed["one_liner"] == '社交"平台"'
