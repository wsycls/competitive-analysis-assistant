"""
Tests for Stage 8 quality gates: PDF extraction quality, evidence review gates,
PEST independence, and topic relevance checks.

Covers:
1. Chinese PDF quality detection (garbled chars, Chinese ratio)
2. Garbled evidence rejection
3. Navigation/menu text filtering
4. TOC text filtering
5. All-accept detection
6. extraction_quality field propagation
7. PEST dimension independence
8. Topic relevance for gaming community
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from stages.stage8_market import (
    _detect_pdf_text_quality,
    _is_low_value_text,
    _clean_source_title,
    _check_pest_independence,
    _check_topic_relevance,
    _build_pest_from_evidence,
    _stable_evidence_id,
    apply_market_review,
)
from lib.stage8_market import MarketEvidence, PESTEntry, MarketClaim


# ═══════════════════════════════════════════════════════════════
# PDF Quality Detection Tests
# ═══════════════════════════════════════════════════════════════

class TestPDFQualityDetection:
    """Test _detect_pdf_text_quality for various scenarios."""

    def test_good_chinese_text(self):
        """Good Chinese text should pass quality check."""
        text = """中国游戏市场在2024年继续保持增长态势，移动游戏市场规模达到2800亿元，
        同比增长15%。头部厂商腾讯、网易占据超过60%的市场份额。"""
        result = _detect_pdf_text_quality(text, page_num=1)
        assert result["quality"] == "good"
        assert result["garbled_ratio"] == 0.0
        assert result["chinese_ratio"] > 0.1

    def test_garbled_text_with_replacement_chars(self):
        """Text with � characters should fail."""
        text = "��56���й��������緢չ״��ͳ�Ʊ��� 2025��"
        result = _detect_pdf_text_quality(text, page_num=1)
        assert result["quality"] == "failed"
        assert result["garbled_ratio"] > 0.05

    def test_garbled_text_with_many_question_marks(self):
        """Text with many consecutive ?? should be flagged."""
        text = "????????????????????? some text ?????????????????"
        result = _detect_pdf_text_quality(text, page_num=1)
        assert result["quality"] == "failed"

    def test_toc_page_detection(self):
        """Table of contents page should be detected."""
        text = """第一章 概述...........................1
        第二章 市场分析.......................15
        第三章 竞争格局.......................42
        第四章 用户研究.......................78
        第五章 趋势预测......................105"""
        result = _detect_pdf_text_quality(text, page_num=2)
        assert result["is_toc_only"] is True
        assert result["quality"] in ("partial", "failed")

    def test_navigation_page_detection(self):
        """Navigation/menu pages should be flagged."""
        text = """登录 | 注册
        首页 | 产品 | 解决方案 | 关于我们
        搜索: 请输入关键词"""
        result = _detect_pdf_text_quality(text, page_num=1)
        assert result["quality"] in ("partial", "failed")

    def test_header_footer_only(self):
        """Pages with only header/footer should be flagged."""
        text = """第 1 页
        2025 年 3 月"""
        result = _detect_pdf_text_quality(text, page_num=1)
        assert result["quality"] in ("partial", "failed")

    def test_empty_page(self):
        """Empty page text should fail."""
        result = _detect_pdf_text_quality("", page_num=0)
        assert result["quality"] == "failed"

    def test_whitespace_only(self):
        """Whitespace-only page should fail."""
        result = _detect_pdf_text_quality("   \n  \t  \n  ", page_num=0)
        assert result["quality"] == "failed"

    def test_mixed_quality_partial(self):
        """Text with some good content but low Chinese ratio should be partial."""
        text = "Page 1: Introduction\nThis is a test document.\nIt contains very little actual data."
        result = _detect_pdf_text_quality(text, page_num=1)
        assert result["quality"] in ("partial", "good")


# ═══════════════════════════════════════════════════════════════
# Low-Value Text Detection Tests
# ═══════════════════════════════════════════════════════════════

class TestLowValueText:
    """Test _is_low_value_text for various low-value content patterns."""

    def test_navigation_text_rejected(self):
        """Navigation text should be identified as low-value."""
        assert _is_low_value_text("登录") is True
        assert _is_low_value_text("注册") is True
        assert _is_low_value_text("首页") is True
        assert _is_low_value_text("请输入关键词") is True

    def test_copyright_rejected(self):
        """Copyright text should be identified as low-value."""
        assert _is_low_value_text("版权所有 © 2025") is True
        assert _is_low_value_text("Copyright 2025 All Rights Reserved") is True

    def test_toc_line_rejected(self):
        """TOC entries should be identified as low-value."""
        assert _is_low_value_text("第一章 概述...........................1") is True
        assert _is_low_value_text("Chapter 1 Introduction..............15") is True

    def test_chapter_headers_rejected(self):
        """Chapter/section headers should be identified as low-value."""
        assert _is_low_value_text("第三章 竞争格局分析") is True

    def test_generic_placeholder_rejected(self):
        """Generic placeholders should be rejected."""
        assert _is_low_value_text("市场证据") is True
        assert _is_low_value_text("暂无数据") is True

    def test_substantive_content_passes(self):
        """Real market data should not be flagged as low-value."""
        assert _is_low_value_text("2024年中国移动游戏市场规模达到2800亿元，同比增长15%") is False
        assert _is_low_value_text("The mobile gaming market in China reached 280 billion CNY in 2024") is False

    def test_very_short_text_rejected(self):
        """Very short text without Chinese chars should be rejected."""
        assert _is_low_value_text("OK") is True
        assert _is_low_value_text("12") is True


# ═══════════════════════════════════════════════════════════════
# Source Title Tests
# ═══════════════════════════════════════════════════════════════

class TestSourceTitle:
    """Test _clean_source_title for filename handling."""

    def test_clean_filename_preserved(self):
        """Clean filename should be preserved."""
        assert _clean_source_title("中国游戏产业报告2025.pdf") == "中国游戏产业报告2025.pdf"

    def test_empty_filename(self):
        """Empty filename should return empty string."""
        assert _clean_source_title("") == ""

    def test_garbled_filename_flagged(self):
        """Garbled filename containing � should be preserved for traceability."""
        result = _clean_source_title("���报告.pdf")
        # Should still contain the filename for traceability
        assert "�" in result or "报告" in result


# ═══════════════════════════════════════════════════════════════
# PEST Independence Tests
# ═══════════════════════════════════════════════════════════════

class TestPESTIndependence:
    """Test _check_pest_independence and _build_pest_from_evidence."""

    def test_independent_dimensions_detected(self):
        """Dimensions with unique evidence should be counted as independent."""
        entries = [
            PESTEntry(dimension="political", verified_facts=["政策法规A"],
                     evidence_ids=["e1", "e2"], analysis="政治分析"),
            PESTEntry(dimension="economic", verified_facts=["经济数据B"],
                     evidence_ids=["e3"], analysis="经济分析"),
            PESTEntry(dimension="social", verified_facts=["用户行为C"],
                     evidence_ids=["e4"], analysis="社会分析"),
            PESTEntry(dimension="technological", verified_facts=["技术创新D"],
                     evidence_ids=["e5"], analysis="技术分析"),
        ]
        result = _check_pest_independence(entries, [])
        assert result["independent_dimensions"] == 4

    def test_shared_evidence_detected(self):
        """Evidence shared across dimensions should reduce independence count."""
        entries = [
            PESTEntry(dimension="political", verified_facts=["same fact"],
                     evidence_ids=["e1", "e2"]),
            PESTEntry(dimension="economic", verified_facts=["same fact"],
                     evidence_ids=["e1", "e2"]),  # Same evidence as political
            PESTEntry(dimension="social", verified_facts=["same fact"],
                     evidence_ids=["e1", "e2"]),  # Same evidence
            PESTEntry(dimension="technological", verified_facts=["same fact"],
                     evidence_ids=["e1", "e2"]),  # Same evidence
        ]
        result = _check_pest_independence(entries, [])
        assert result["independent_dimensions"] == 0
        assert len(result["shared_evidence_ids"]) > 0

    def test_empty_dimensions_count_as_independent(self):
        """Empty dimensions (no evidence) should count as independent."""
        entries = [
            PESTEntry(dimension="political", verified_facts=[], evidence_ids=[]),
            PESTEntry(dimension="economic", verified_facts=[], evidence_ids=[]),
            PESTEntry(dimension="social", verified_facts=[], evidence_ids=[]),
            PESTEntry(dimension="technological", verified_facts=[], evidence_ids=[]),
        ]
        result = _check_pest_independence(entries, [])
        assert result["independent_dimensions"] == 4

    def test_partial_independence(self):
        """Mix of shared and unique evidence."""
        entries = [
            PESTEntry(dimension="political", evidence_ids=["e1"]),
            PESTEntry(dimension="economic", evidence_ids=["e2"]),
            PESTEntry(dimension="social", evidence_ids=["e1", "e2"]),  # shares
            PESTEntry(dimension="technological", evidence_ids=["e3"]),
        ]
        result = _check_pest_independence(entries, [])
        # political has unique e1? No, social also has e1.
        # economic has unique e2? No, social also has e2.
        # technological has unique e3
        # So independent = 1
        assert result["independent_dimensions"] == 1

    def test_build_pest_semantic_assignment(self):
        """PEST builder should assign evidence to correct dimensions by keywords."""
        evidence = [
            {"evidence_id": "e_pol", "claim_type": "market_status",
             "evidence_snippet": "政府出台游戏版号新政策，加强内容监管",
             "value_text": "", "metric_name": "", "notes": "", "confidence": 0.8},
            {"evidence_id": "e_econ", "claim_type": "market_status",
             "evidence_snippet": "移动游戏市场规模2800亿元，同比增长15%",
             "value_text": "", "metric_name": "", "notes": "", "confidence": 0.8},
            {"evidence_id": "e_soc", "claim_type": "market_status",
             "evidence_snippet": "游戏用户规模达6.7亿，年轻用户占比提升",
             "value_text": "", "metric_name": "", "notes": "", "confidence": 0.8},
            {"evidence_id": "e_tech", "claim_type": "market_status",
             "evidence_snippet": "AI推荐算法在游戏分发中的应用加速",
             "value_text": "", "metric_name": "", "notes": "", "confidence": 0.8},
        ]
        pest = _build_pest_from_evidence(evidence)

        # Each dimension should have evidence
        pol = [p for p in pest if p.dimension == "political"][0]
        eco = [p for p in pest if p.dimension == "economic"][0]
        soc = [p for p in pest if p.dimension == "social"][0]
        tech = [p for p in pest if p.dimension == "technological"][0]

        # Check semantic assignment
        assert "e_pol" in pol.evidence_ids
        assert "e_econ" in eco.evidence_ids
        assert "e_soc" in soc.evidence_ids
        assert "e_tech" in tech.evidence_ids

    def test_pest_does_not_copy_all_evidence(self):
        """Same evidence should NOT be copied to all 4 dimensions unconditionally."""
        evidence = [
            {"evidence_id": "e1", "claim_type": "market_status",
             "evidence_snippet": "市场规模2800亿",
             "value_text": "", "metric_name": "", "notes": "", "confidence": 0.8},
        ]
        pest = _build_pest_from_evidence(evidence)
        # e1 has only economic keywords, should go to economic
        dims_with_e1 = sum(1 for p in pest if "e1" in p.evidence_ids)
        assert dims_with_e1 <= 2  # Should not be in all 4 at minimum


# ═══════════════════════════════════════════════════════════════
# Topic Relevance Tests
# ═══════════════════════════════════════════════════════════════

class TestTopicRelevance:
    """Test _check_topic_relevance for gaming community context."""

    def test_relevant_claims_pass(self):
        """Claims relevant to gaming community should pass."""
        claims = [
            MarketClaim(claim="游戏社区用户活跃度提升", claim_type="trend"),
        ]
        result = _check_topic_relevance(claims, [], "游戏社区")
        assert result["relevant"] is True

    def test_off_topic_short_video_in_gaming(self):
        """Short video claims without gaming connection should be flagged."""
        claims = [
            MarketClaim(claim="短视频市场持续增长", claim_type="trend"),
        ]
        result = _check_topic_relevance(claims, [], "游戏社区")
        # "短视频" is not the primary market topic
        assert result["relevant"] is False or len(result["flagged_claims"]) > 0

    def test_empty_market_passes(self):
        """No primary market specified should pass."""
        claims = [MarketClaim(claim="anything", claim_type="trend")]
        result = _check_topic_relevance(claims, [], "")
        assert result["relevant"] is True


# ═══════════════════════════════════════════════════════════════
# Evidence ID Generation Tests
# ═══════════════════════════════════════════════════════════════

class TestEvidenceID:
    """Test _stable_evidence_id generates deterministic IDs."""

    def test_same_input_same_id(self):
        """Same inputs should produce same evidence_id."""
        id1 = _stable_evidence_id("src-1", "p.5", "market_size", "metric", "snippet text")
        id2 = _stable_evidence_id("src-1", "p.5", "market_size", "metric", "snippet text")
        assert id1 == id2

    def test_different_input_different_id(self):
        """Different inputs should produce different evidence_ids."""
        id1 = _stable_evidence_id("src-1", "p.5", "market_size", "metric", "snippet A")
        id2 = _stable_evidence_id("src-1", "p.5", "market_size", "metric", "snippet B")
        assert id1 != id2


# ═══════════════════════════════════════════════════════════════
# MarketEvidence Model Tests
# ═══════════════════════════════════════════════════════════════

class TestMarketEvidenceModel:
    """Test MarketEvidence dataclass with new quality fields."""

    def test_new_quality_fields_exist(self):
        """MarketEvidence should have extraction_quality and requires_ocr fields."""
        ev = MarketEvidence(
            evidence_id="test-1",
            source_id="src-1",
            claim_type="market_size",
            metric_name="test_metric",
            value_text="2800亿",
            source_title="测试报告.pdf",
            locator="PDF: 测试报告.pdf, p.5",
            evidence_snippet="2024年市场规模2800亿",
            extraction_method="pdf_fitz_pymupdf",
            extraction_quality="good",
            quality_reason="Text quality acceptable (Chinese ratio=45%, garbled ratio=0%)",
            requires_ocr=False,
        )
        d = ev.to_dict()
        assert d["extraction_quality"] == "good"
        assert d["requires_ocr"] is False
        assert "quality_reason" in d

    def test_failed_quality_evidence(self):
        """Evidence with failed extraction should be marked appropriately."""
        ev = MarketEvidence(
            evidence_id="test-2",
            source_id="src-2",
            claim_type="rejected_garbled",
            metric_name="pdf_extraction_failed",
            value_text="[GARBLED PAGE 1 — NOT EVIDENCE]",
            source_title="测试.pdf",
            locator="PDF: 测试.pdf, p.1",
            evidence_snippet="Page 1 text extraction failed",
            extraction_method="pdf_text_pypdf",
            extraction_quality="failed",
            quality_reason="High garbled character ratio: garbled=25%",
            requires_ocr=True,
            confidence=0.0,
            data_type="failed_extraction",
        )
        d = ev.to_dict()
        assert d["extraction_quality"] == "failed"
        assert d["requires_ocr"] is True
        assert d["claim_type"] == "rejected_garbled"
        assert d["confidence"] == 0.0

    def test_to_dict_includes_all_fields(self):
        """to_dict() should include all new fields."""
        ev = MarketEvidence()
        d = ev.to_dict()
        for key in ["extraction_quality", "quality_reason", "requires_ocr",
                    "evidence_id", "source_id", "claim_type"]:
            assert key in d, f"Missing key: {key}"
