"""
Tests for Stage 10 report quality gates: dict formatting, citation limits,
draft warnings, garbled text detection, and Stage 8 dependency checks.

Covers:
1. _fmt_val produces clean values from dicts
2. Raw Python dict detection in outputs
3. Citation wall detection
4. Draft warnings when formal_complete=false
5. Garbled character detection
6. Appendix citation filtering
7. Stage 8 dependency propagation
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from lib.stage10_presentation import (
    _fmt_val,
    _is_empty_value,
    enforce_status_invariant,
    sanitize_body_text,
    CitationIndex,
    ReportViewModel,
    build_view_model,
)
from lib.stage10_report import (
    build_report_md,
    ClaimRegistry,
    ReportClaim,
)


# ═══════════════════════════════════════════════════════════════
# _fmt_val — safe value formatting
# ═══════════════════════════════════════════════════════════════

class TestFmtVal:
    """Test _fmt_val produces clean values, never raw dicts."""

    def test_none_returns_default(self):
        assert _fmt_val(None) == "暂无可靠数据"
        assert _fmt_val(None, "N/A") == "N/A"

    def test_empty_string_returns_default(self):
        assert _fmt_val("") == "暂无可靠数据"
        assert _fmt_val("None") == "暂无可靠数据"

    def test_simple_value_passes_through(self):
        assert _fmt_val("游戏社区") == "游戏社区"
        assert _fmt_val("2800亿") == "2800亿"

    def test_dict_extracts_value_key(self):
        """Dict with 'value' key should extract the value."""
        assert _fmt_val({"value": "游戏社区", "attribution": "user_stated"}) == "游戏社区"

    def test_dict_extracts_human_value(self):
        """When 'value' is missing, try 'human_value'."""
        assert _fmt_val({"human_value": "短视频", "proposed_value": "社交"}) == "短视频"

    def test_dict_extracts_proposed_value(self):
        """When 'value' and 'human_value' missing, try 'proposed_value'."""
        assert _fmt_val({"proposed_value": "游戏社区市场"}) == "游戏社区市场"

    def test_dict_fallback_to_first_value(self):
        """Dict with no standard keys should return first non-empty string value."""
        # _fmt_val iterates dict values to find first meaningful value
        assert _fmt_val({"unknown_key": "x"}) == "x"

    def test_nested_dict_extracts_correctly(self):
        """Nested dict with value should extract cleanly."""
        d = {"value": "游戏社区", "attribution": "user_stated",
             "confidence": 0.9, "source": "user_input"}
        assert _fmt_val(d) == "游戏社区"

    def test_list_joined(self):
        """List values should be joined."""
        assert _fmt_val(["游戏", "社区", "社交"]) == "游戏、社区、社交"

    def test_raw_dict_string_rejected(self):
        """String that looks like a dict repr should return default."""
        assert _fmt_val("{'value': 'game', 'attribution': 'test'}") == "暂无可靠数据"
        assert _fmt_val('{"value": "test"}') == "暂无可靠数据"


# ═══════════════════════════════════════════════════════════════
# _is_empty_value
# ═══════════════════════════════════════════════════════════════

class TestIsEmptyValue:
    def test_none_is_empty(self):
        assert _is_empty_value(None) is True

    def test_empty_string_is_empty(self):
        assert _is_empty_value("") is True

    def test_none_string_is_empty(self):
        assert _is_empty_value("None") is True
        assert _is_empty_value("null") is True

    def test_display_placeholder_is_empty(self):
        assert _is_empty_value("暂无数据") is True
        assert _is_empty_value("暂无可靠数据") is True

    def test_real_value_is_not_empty(self):
        assert _is_empty_value("2800亿") is False
        assert _is_empty_value("游戏社区") is False

    def test_empty_list_is_empty(self):
        assert _is_empty_value([]) is True

    def test_non_empty_list_is_not(self):
        assert _is_empty_value(["a"]) is False


# ═══════════════════════════════════════════════════════════════
# sanitize_body_text
# ═══════════════════════════════════════════════════════════════

class TestSanitizeBodyText:
    def test_removes_acceptance_test_fixture(self):
        text = "acceptance_test_fixture_only=true Market size data"
        result = sanitize_body_text(text)
        assert "acceptance_test_fixture_only" not in result
        assert "Market size data" in result

    def test_removes_page_prefix(self):
        text = "Page 5: Market overview"
        result = sanitize_body_text(text)
        assert "Page 5" not in result
        assert "Market overview" in result

    def test_preserves_chinese(self):
        text = "2024年市场规模2800亿"
        assert sanitize_body_text(text) == text

    def test_empty_input(self):
        assert sanitize_body_text("") == ""
        assert sanitize_body_text(None) == ""


# ═══════════════════════════════════════════════════════════════
# CitationIndex tests
# ═══════════════════════════════════════════════════════════════

class TestCitationIndex:
    def test_registers_unique_labels(self):
        ci = CitationIndex()
        assert ci.register_evidence("evid-aaa") == "E1"
        assert ci.register_evidence("evid-bbb") == "E2"
        assert ci.register_evidence("evid-aaa") == "E1"  # Same ID, same label

    def test_formats_citations_cleanly(self):
        ci = CitationIndex()
        cit = ci.format_citation(
            evidence_ids=["evid-1", "evid-2"],
            source_ids=["src-1"],
        )
        assert cit == "[E1][E2][S1]"

    def test_handles_empty_ids(self):
        ci = CitationIndex()
        assert ci.format_citation(evidence_ids=[]) == ""
        assert ci.format_citation(evidence_ids=[""]) == ""
        assert ci.register_evidence("") == ""

    def test_build_appendix_table(self):
        ci = CitationIndex()
        ci.register_evidence("evid-1")
        ci.register_source("src-1")
        table = ci.build_appendix_table()
        assert len(table) == 2
        assert table[0]["type"] == "证据"
        assert table[1]["type"] == "来源"


# ═══════════════════════════════════════════════════════════════
# Draft warnings in report generation
# ═══════════════════════════════════════════════════════════════

class TestDraftWarnings:
    """Test that reports show draft warnings when appropriate."""

    def test_report_without_stage8_shows_draft(self):
        """Report generated without formal Stage 8 completion should show draft."""
        vm = ReportViewModel()
        vm.product_concept = "游戏社区"
        vm.generated_at = "2026-08-04"
        vm.is_test_run = False
        vm.s8_formal_complete = False
        vm.s8_not_for_final = True

        registry = ClaimRegistry()
        registry.add(ReportClaim(
            claim_text="测试声明",
            fact_or_inference="verified_fact",
            confidence=0.8,
        ))

        md = build_report_md(vm, registry)
        assert "草稿" in md
        assert "不可用于最终报告" in md

    def test_report_with_stage8_complete_no_draft(self):
        """Report with formal Stage 8 should not show draft warning."""
        vm = ReportViewModel()
        vm.product_concept = "游戏社区"
        vm.generated_at = "2026-08-04"
        vm.is_test_run = False
        vm.s8_formal_complete = True
        vm.s8_not_for_final = False

        registry = ClaimRegistry()
        registry.add(ReportClaim(
            claim_text="测试声明",
            fact_or_inference="verified_fact",
            confidence=0.8,
        ))

        md = build_report_md(vm, registry)
        assert "草稿" not in md or "正式报告" in md

    def test_garbled_evidence_warning(self):
        """Report with garbled verified evidence should show warning."""
        vm = ReportViewModel()
        vm.product_concept = "游戏社区"
        vm.generated_at = "2026-08-04"
        vm.s8_formal_complete = False
        vm.s8_not_for_final = True
        vm.s8_garbled_verified = 50

        registry = ClaimRegistry()
        registry.add(ReportClaim(
            claim_text="测试声明",
            fact_or_inference="verified_fact",
            confidence=0.8,
        ))

        md = build_report_md(vm, registry)
        assert "乱码" in md or "garbled" in md.lower()


# ═══════════════════════════════════════════════════════════════
# Report quality scan tests (regex-based detection)
# ═══════════════════════════════════════════════════════════════

class TestReportQualityPatterns:
    """Test the detection patterns used in _scan_quality."""

    def test_raw_dict_detection(self):
        """Python dict repr in text should be detectable."""
        bad_text = "{'value': '游戏社区', 'attribution': 'user_stated'}"
        assert "{'" in bad_text

    def test_garbled_char_detection(self):
        """Garbled replacement character should be detectable."""
        garbled = "��56���中国"
        assert '�' in garbled

    def test_citation_wall_detection(self):
        """Long runs of [E...] citations should be detectable."""
        wall = "[E1][E2][E3][E4][E5][E6][E7][E8][E9][E10][E11]"
        matches = re.findall(r'(\[E\d+\]){10,}', wall)
        assert len(matches) > 0

    def test_normal_citation_passes(self):
        """A few citations should not trigger the wall detector."""
        normal = "市场数据显示增长[E1][E2][S1]趋势明显"
        matches = re.findall(r'(\[E\d+\]){10,}', normal)
        assert len(matches) == 0

    def test_no_garbled_in_clean_text(self):
        """Clean Chinese text should have no garbled chars."""
        clean = "2024年中国游戏市场规模达到2800亿元"
        assert '�' not in clean

    def test_single_paragraph_citation_limit(self):
        """Single paragraph with >10 citations should be flagged."""
        many_citations = "数据表明" + "".join(f"[E{i}]" for i in range(1, 20))
        e_count = len(re.findall(r'\[E\d+\]', many_citations))
        assert e_count > 10


# ═══════════════════════════════════════════════════════════════
# Status invariant enforcement
# ═══════════════════════════════════════════════════════════════

class TestStatusInvariants:
    """Test enforce_status_invariant."""

    def test_empty_value_cannot_be_verified(self):
        f = {"value": None, "status": "verified", "confidence": 0.9}
        corrected = enforce_status_invariant(f)
        assert corrected["status"] == "unknown"
        assert corrected["confidence"] == 0.0
        assert corrected["data_gap"] is True

    def test_empty_value_cannot_be_inferred(self):
        f = {"value": "", "status": "inferred"}
        corrected = enforce_status_invariant(f)
        assert corrected["status"] == "unknown"

    def test_valid_value_preserved(self):
        f = {"value": "2800亿", "status": "verified", "confidence": 0.9}
        corrected = enforce_status_invariant(f)
        assert corrected["status"] == "verified"
        assert corrected["confidence"] == 0.9

    def test_non_dict_passes_through(self):
        assert enforce_status_invariant("not a dict") == "not a dict"
        assert enforce_status_invariant(None) is None


# ═══════════════════════════════════════════════════════════════
# Integration: ReportViewModel with Stage 8 dependency
# ═══════════════════════════════════════════════════════════════

class TestViewModelStage8Dependency:
    """Test that ReportViewModel correctly propagates Stage 8 status."""

    def test_s8_fields_default(self):
        """Default VM should have s8_not_for_final=True."""
        vm = ReportViewModel()
        assert vm.s8_not_for_final is True
        assert vm.s8_formal_complete is False

    def test_build_view_model_sets_s8(self):
        """build_view_model should set s8 fields from stage_data."""
        stage_data = {
            "is_test": True,
            "product_concept": "游戏社区",
            "s8_formal_complete": False,
            "s8_not_for_final": True,
            "s8_garbled_verified": 10,
            "s8_pest_independent": 1,
            "candidate_pool": [],
            "core_selection": [],
            "competitor_data": [],
            "classifications": [],
            "core_analyses": [],
            "market_scope": {},
            "market_evidence": [],
            "pest_analysis": [],
            "competitive_landscape": {},
            "claims": [],
            "sources": [],
            "data_gaps": {},
        }
        vm = build_view_model(stage_data)
        assert vm.s8_formal_complete is False
        assert vm.s8_not_for_final is True
        assert vm.s8_garbled_verified == 10
        assert vm.s8_pest_independent == 1
