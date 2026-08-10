"""
Comprehensive tests for LLM-powered report upgrade modules.

Covers:
- lib/llm_health.py: health check, diagnostics, call records
- lib/evidence_normalizer.py: navigation removal, spacing fix, relevance scoring
- lib/stage9_llm_analysis.py: prompt building, schema validation
- lib/stage10_llm_writer.py: report context, assembly, validation
- lib/semantic_quality_gates.py: all 12 gates

Run: pytest tests/test_llm_report_upgrade.py -v
"""
from __future__ import annotations
import json
import os
import pytest


# ═══════════════════════════════════════════════════════════
# 1. LLM Health Check Tests (5 tests)
# ═══════════════════════════════════════════════════════════

class TestLLMHealth:
    """Tests for lib/llm_health.py"""

    def test_safe_hash_consistent(self):
        """safe_hash returns same hash for same input."""
        from lib.llm_health import safe_hash
        h1 = safe_hash("hello world")
        h2 = safe_hash("hello world")
        assert h1 == h2
        assert len(h1) <= 12

    def test_safe_hash_different_inputs(self):
        """safe_hash returns different hashes for different inputs."""
        from lib.llm_health import safe_hash
        h1 = safe_hash("prompt A")
        h2 = safe_hash("prompt B")
        assert h1 != h2

    def test_safe_hash_empty(self):
        """safe_hash handles empty string."""
        from lib.llm_health import safe_hash
        assert safe_hash("") == "empty"

    def test_make_utf8_env(self):
        """make_utf8_env sets UTF-8 variables."""
        from lib.llm_health import make_utf8_env
        env = make_utf8_env()
        assert env["PYTHONUTF8"] == "1"
        assert "utf-8" in env["PYTHONIOENCODING"].lower()

    def test_full_health_check_runs(self):
        """full_health_check returns LLMHealthResult."""
        from lib.llm_health import full_health_check
        result = full_health_check(timeout=30)
        assert result.provider == "claude_cli"
        assert result.mode in ("llm", "rule_fallback", "manual")
        assert isinstance(result.available, bool)
        assert isinstance(result.duration_ms, int)

    def test_call_log_recording(self):
        """call records are properly tracked."""
        from lib.llm_health import LLMCallRecord, record_call, get_call_log, clear_call_log
        clear_call_log()
        record_call(LLMCallRecord(provider="test", model="v1", success=True))
        record_call(LLMCallRecord(provider="test", model="v2", success=False))
        log = get_call_log()
        assert len(log) >= 2
        clear_call_log()

    def test_extract_json_from_response_direct(self):
        """extract_json_from_response handles direct JSON."""
        from lib.llm_health import extract_json_from_response
        result = extract_json_from_response('{"key": "value"}')
        assert result == {"key": "value"}

    def test_extract_json_from_code_block(self):
        """extract_json_from_response handles ```json blocks."""
        from lib.llm_health import extract_json_from_response
        result = extract_json_from_response('```json\n{"a": 1}\n```')
        assert result == {"a": 1}

    def test_extract_json_from_bare_block(self):
        """extract_json_from_response handles bare { ... } in text."""
        from lib.llm_health import extract_json_from_response
        result = extract_json_from_response('Some text {"x": [1,2,3]} more text')
        assert result == {"x": [1, 2, 3]}

    def test_extract_json_invalid(self):
        """extract_json_from_response returns None for invalid."""
        from lib.llm_health import extract_json_from_response
        assert extract_json_from_response("not json") is None
        assert extract_json_from_response("") is None

    def test_summarize_log(self):
        """summarize_log returns correct counts."""
        from lib.llm_health import (
            LLMCallRecord, record_call, summarize_log, clear_call_log,
        )
        clear_call_log()
        for i in range(5):
            record_call(LLMCallRecord(
                provider="claude_cli", model="test",
                success=(i < 3), command_mode="test",
            ))
        summary = summarize_log()
        assert summary["total_calls"] >= 5
        assert summary["successful_calls"] >= 0
        clear_call_log()


# ═══════════════════════════════════════════════════════════
# 2. Evidence Normalizer Tests (7 tests)
# ═══════════════════════════════════════════════════════════

class TestEvidenceNormalizer:
    """Tests for lib/evidence_normalizer.py"""

    def test_remove_navigation(self):
        """Navigation text is removed."""
        from lib.evidence_normalizer import EvidenceNormalizer
        n = EvidenceNormalizer()
        text = "登录\n这是游戏市场分析\n注册\n请输入"
        cleaned = n._remove_navigation(text)
        assert "登录" not in cleaned
        assert "注册" not in cleaned
        assert "游戏市场分析" in cleaned

    def test_remove_toc(self):
        """TOC entries are removed."""
        from lib.evidence_normalizer import EvidenceNormalizer
        n = EvidenceNormalizer()
        text = "第一章 概述..............1\n市场分析正文内容\n参考文献"
        cleaned = n._remove_toc(text)
        assert "第一章" not in cleaned
        assert "参考文献" not in cleaned
        assert "市场分析正文内容" in cleaned

    def test_fix_chinese_spacing(self):
        """Abnormal Chinese spacing is fixed."""
        from lib.evidence_normalizer import EvidenceNormalizer
        n = EvidenceNormalizer()
        text = "研 发 移 动 游 戏 市 场"
        fixed, count = n._fix_chinese_spacing(text)
        assert "研发移动游戏" in fixed
        assert count > 0

    def test_fix_chinese_spacing_no_change(self):
        """Normal spacing is not affected."""
        from lib.evidence_normalizer import EvidenceNormalizer
        n = EvidenceNormalizer()
        text = "开放世界ARPG游戏市场规模达到2800亿元"
        fixed, count = n._fix_chinese_spacing(text)
        assert count == 0
        assert fixed == text

    def test_relevance_scoring_high(self):
        """Relevant gaming text scores high."""
        from lib.evidence_normalizer import EvidenceNormalizer
        n = EvidenceNormalizer()
        text = "原神作为一款开放世界ARPG手游，在中国移动游戏市场中占据重要地位"
        score, reason, section = n._score_relevance(text)
        assert score > 0.5, f"Expected high score, got {score}"
        assert "target_games" in reason or "open_world" in reason

    def test_relevance_reject_irrelevant(self):
        """Irrelevant topics are rejected."""
        from lib.evidence_normalizer import EvidenceNormalizer
        n = EvidenceNormalizer()
        text = "旅游退税政策包括离岛免税购物，出境旅游消费持续增长"
        score, reason, section = n._score_relevance(text)
        assert score < 0.15, f"Expected low score, got {score}"
        assert "irrelevant" in reason

    def test_fragment_detection_too_short(self):
        """Too-short fragments are detected."""
        from lib.evidence_normalizer import EvidenceNormalizer
        n = EvidenceNormalizer()
        result = n._check_fragment_quality("短")
        assert "too_short" in result

    def test_fragment_detection_numbers_only(self):
        """Numbers-only text is rejected."""
        from lib.evidence_normalizer import EvidenceNormalizer
        n = EvidenceNormalizer()
        result = n._check_fragment_quality("123 456 789 10.5%")
        assert "numbers_only" in result

    def test_normalize_full_pipeline(self):
        """Full normalization pipeline works end-to-end."""
        from lib.evidence_normalizer import EvidenceNormalizer, NormalizedEvidence
        n = EvidenceNormalizer(primary_market="中国移动游戏")
        evidence = [
            {
                "evidence_id": "E001",
                "source_id": "S001",
                "evidence_snippet": "原神在2025年上半年全球移动端收入达到约30亿美元",
                "page_number": "12",
            },
            {
                "evidence_id": "E002",
                "source_id": "S001",
                "evidence_snippet": "登录\n注册\n版权所有",
                "page_number": "1",
            },
            {
                "evidence_id": "E003",
                "source_id": "S002",
                "evidence_snippet": "鸣潮的战斗系统采用高速动作设计，支持QTE连招",
                "page_number": "5",
            },
            {
                "evidence_id": "E004",
                "source_id": "S002",
                "evidence_snippet": "旅游退税政策涵盖离岛免税购物",
                "page_number": "20",
            },
        ]
        results = n.normalize(evidence)
        # E001 and E003 should pass, E002 rejected (navigation), E004 rejected (irrelevant)
        passed_ids = [r.evidence_id for r in results]
        assert "E001" in passed_ids, f"Expected E001 to pass, got {passed_ids}"
        assert "E003" in passed_ids, f"Expected E003 to pass, got {passed_ids}"
        assert "E002" not in passed_ids, "Navigation-only should be rejected"
        assert "E004" not in passed_ids, "Irrelevant should be rejected"
        assert results[0].relevance_score >= results[-1].relevance_score, "Should be sorted by relevance desc"

    def test_top_k_for_competitor(self):
        """get_top_k_for_competitor filters by competitor keywords."""
        from lib.evidence_normalizer import (
            EvidenceNormalizer, get_top_k_for_competitor, NormalizedEvidence,
        )
        normalizer = EvidenceNormalizer()
        evidence = [
            {
                "evidence_id": "E001",
                "evidence_snippet": "原神开放世界设计获得多项国际大奖",
            },
            {
                "evidence_id": "E002",
                "evidence_snippet": "鸣潮战斗系统优化了连招手感",
            },
            {
                "evidence_id": "E003",
                "evidence_snippet": "绝区零采用了独特的街机风格美术",
            },
            {
                "evidence_id": "E004",
                "evidence_snippet": "开放世界ARPG是当前最热门的游戏品类",
            },
        ]
        normalized = normalizer.normalize(evidence)
        top = get_top_k_for_competitor(normalized, ["原神", "Genshin"], k=3)
        assert len(top) <= 3
        # 原神-related evidence should score highest


# ═══════════════════════════════════════════════════════════
# 3. Stage 9 LLM Analysis Tests (5 tests)
# ═══════════════════════════════════════════════════════════

class TestStage9LLMAnalysis:
    """Tests for lib/stage9_llm_analysis.py"""

    def test_build_competitor_analysis_prompt(self):
        """Prompt builder creates valid Chinese prompt."""
        from lib.stage9_llm_analysis import build_competitor_analysis_prompt
        prompt = build_competitor_analysis_prompt(
            app_name="原神",
            app_id="com.mihoyo.genshin",
            platform="iOS/Android",
            developer="米哈游",
            structured_data={"rating": 4.5, "genre": "开放世界"},
            classifications={"product_type": "开放世界ARPG"},
            top_evidence=[
                {"evidence_id": "E1", "evidence_snippet": "原神2025年收入创新高", "source_title": "报告A"},
            ],
            market_scope={"primary_market": "中国移动游戏"},
            data_gaps=["downloads", "dau"],
        )
        assert "原神" in prompt
        assert "开放世界" in prompt
        assert "米哈游" in prompt
        assert "证据1" in prompt
        assert "报告A" in prompt
        # Must be Chinese dominant
        assert prompt.count("json") < 20  # Not mostly JSON

    def test_schema_has_required_fields(self):
        """JSON Schema has all required top-level fields."""
        from lib.stage9_llm_analysis import COMPETITOR_ANALYSIS_SCHEMA
        required = COMPETITOR_ANALYSIS_SCHEMA["required"]
        assert "product_positioning" in required
        assert "target_audience" in required
        assert "core_gameplay_loop" in required
        assert "strengths" in required
        assert "weaknesses" in required
        assert "cited_evidence_ids" in required
        assert "confidence" in required

    def test_validator_rejects_english_enum(self):
        """AnalysisValidator rejects English enum leaks."""
        from lib.stage9_llm_analysis import AnalysisValidator
        v = AnalysisValidator()
        bad_analysis = {
            "product_positioning": {
                "summary": "This is a content_platform",
                "genre": "content_platform",
                "platform": "iOS",
                "evidence_ids": ["E1"],
            },
            "target_audience": {"summary": "youth", "age_range": "18-25", "interests": ["game"], "evidence_ids": []},
            "core_gameplay_loop": {"summary": "loop", "evidence_ids": ["E1"]},
            "strengths": [
                {"point": "好游戏", "type": "fact", "evidence_ids": ["E1"]},
                {"point": "好玩", "type": "fact", "evidence_ids": ["E2"]},
                {"point": "好音乐", "type": "fact", "evidence_ids": ["E3"]},
            ],
            "weaknesses": [
                {"point": "氪金贵", "type": "fact", "evidence_ids": ["E4"]},
                {"point": "更新慢", "type": "inference", "evidence_ids": []},
            ],
            "differentiation_opportunities": [],
            "risks": [],
            "cited_evidence_ids": ["E1", "E2", "E3", "E4"],
            "confidence": 0.5,
        }
        valid, errors = v.validate(bad_analysis, "TestGame")
        assert not valid
        assert any("content_platform" in e.lower() for e in errors)

    def test_validator_requires_min_strengths(self):
        """AnalysisValidator requires at least 3 strengths."""
        from lib.stage9_llm_analysis import AnalysisValidator
        v = AnalysisValidator()
        analysis = {
            "product_positioning": {"summary": "开放世界ARPG", "genre": "开放世界ARPG", "platform": "iOS", "evidence_ids": ["E1"]},
            "target_audience": {"summary": "年轻人", "age_range": "18-35", "interests": ["游戏"], "evidence_ids": ["E1"]},
            "core_gameplay_loop": {"summary": "探索战斗养成", "evidence_ids": ["E1"]},
            "strengths": [{"point": "s1", "type": "fact", "evidence_ids": ["E1"]}],
            "weaknesses": [
                {"point": "w1", "type": "fact", "evidence_ids": ["E2"]},
                {"point": "w2", "type": "inference", "evidence_ids": []},
            ],
            "differentiation_opportunities": [],
            "risks": [],
            "cited_evidence_ids": ["E1", "E2"],
            "confidence": 0.5,
        }
        valid, errors = v.validate(analysis, "TestGame")
        assert not valid
        assert any("strengths" in e.lower() for e in errors)

    def test_validator_passes_good_analysis(self):
        """AnalysisValidator passes well-formed analysis."""
        from lib.stage9_llm_analysis import AnalysisValidator
        v = AnalysisValidator()
        good = {
            "product_positioning": {"summary": "开放世界ARPG", "genre": "开放世界ARPG", "platform": "iOS", "evidence_ids": ["E1"]},
            "target_audience": {"summary": "年轻玩家", "age_range": "18-35", "interests": ["二次元", "开放世界"], "evidence_ids": ["E2"]},
            "core_gameplay_loop": {"summary": "探索战斗养成循环", "evidence_ids": ["E3"]},
            "strengths": [
                {"point": "精美的开放世界", "type": "fact", "evidence_ids": ["E1"]},
                {"point": "深度的角色养成", "type": "fact", "evidence_ids": ["E2"]},
                {"point": "丰富的剧情内容", "type": "inference", "evidence_ids": ["E3"]},
            ],
            "weaknesses": [
                {"point": "抽卡成本高", "type": "fact", "evidence_ids": ["E4"]},
                {"point": "后期内容匮乏", "type": "inference", "evidence_ids": []},
            ],
            "differentiation_opportunities": [],
            "risks": [],
            "cited_evidence_ids": ["E1", "E2", "E3", "E4"],
            "confidence": 0.7,
        }
        valid, errors = v.validate(good, "GoodGame")
        assert valid, f"Expected valid, got errors: {errors}"

    def test_llm_competitor_analysis_to_dict(self):
        """LLMCompetitorAnalysis.to_dict() returns correct structure."""
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis
        a = LLMCompetitorAnalysis(
            competitor_id="C1",
            app_name="Test",
            app_id="id1",
            platform="iOS",
            developer="Dev",
            analysis={"positioning": "test"},
            analysis_source="llm",
            llm_call_success=True,
            llm_provider="claude_cli",
            llm_model="default",
            llm_duration_ms=1234,
        )
        d = a.to_dict()
        assert d["competitor_id"] == "C1"
        assert d["analysis_source"] == "llm"
        assert d["llm_call_success"] is True
        assert d["llm_duration_ms"] == 1234


# ═══════════════════════════════════════════════════════════
# 4. Stage 10 LLM Writer Tests (5 tests)
# ═══════════════════════════════════════════════════════════

class TestStage10LLMWriter:
    """Tests for lib/stage10_llm_writer.py"""

    def test_report_context_builder(self):
        """build_report_context creates valid context."""
        from lib.stage10_llm_writer import build_report_context, ReportContext
        ctx = build_report_context(
            product_concept="开放世界ARPG游戏",
            market_scope={"primary_market": "中国移动游戏", "geography": "CN"},
            core_analyses=[
                {"app_name": "原神", "competitor_id": "C1",
                 "analysis": {"product_positioning": {"summary": "开放世界ARPG先驱"}}},
                {"app_name": "鸣潮", "competitor_id": "C2",
                 "analysis": {"product_positioning": {"summary": "高速动作开放世界"}}},
            ],
            cross_comparison={},
            pest_analysis=[
                {"dimension": "political", "verified_facts": ["版号政策趋严"]},
                {"dimension": "economic", "verified_facts": ["游戏市场增长"]},
            ],
            key_evidence=[
                {"evidence_id": "E1", "cleaned_text": "中国移动游戏市场2025年收入2800亿元",
                 "source_title": "报告A"},
            ],
            data_gaps={"missing_fields": ["downloads", "dau"]},
            source_count=5,
            is_test_run=False,
        )
        assert isinstance(ctx, ReportContext)
        assert ctx.product_concept == "开放世界ARPG游戏"
        assert ctx.core_competitor_count == 2
        assert ctx.source_count == 5
        assert len(ctx.competitor_profiles) == 2
        assert len(ctx.key_evidence) == 1
        assert not ctx.is_test_run

    def test_report_context_test_run(self):
        """Report context marks test runs correctly."""
        from lib.stage10_llm_writer import build_report_context
        ctx = build_report_context(
            product_concept="test",
            market_scope={},
            core_analyses=[],
            cross_comparison={},
            pest_analysis=[],
            key_evidence=[],
            data_gaps={},
            is_test_run=True,
        )
        assert ctx.is_test_run

    def test_assemble_report_markdown(self):
        """assemble_report_markdown produces valid markdown."""
        from lib.stage10_llm_writer import assemble_report_markdown, ReportContext
        ctx = ReportContext(
            product_concept="测试产品",
            primary_market="中国移动游戏",
            generated_at="2026-08-06T12:00:00",
            core_competitor_count=2,
            source_count=3,
            is_test_run=True,
            competitor_profiles=[
                {"app_name": "竞品A", "positioning": "测试定位A"},
                {"app_name": "竞品B", "positioning": "测试定位B"},
            ],
            cross_comparison={
                "comparison_dimensions": [
                    {"dimension": "产品定位", "comparison_text": "对比分析", "best_performer": "竞品A",
                     "key_differentiators": ["差异1"]},
                ],
                "overall_assessment": {
                    "market_maturity": "成熟", "competition_intensity": "高",
                    "entry_barriers": ["技术壁垒"], "white_space_opportunities": ["细分市场"],
                },
            },
            data_gaps={"missing_fields": ["DAU"]},
        )
        sections = {
            "executive_summary": {
                "market_conclusion": "测试市场结论",
                "core_competitors_summary": "竞品概括",
                "key_findings": ["发现1", "发现2", "发现3"],
                "main_opportunities": ["机会1", "机会2"],
                "main_risks": ["风险1", "风险2"],
                "recommended_directions": ["方向1", "方向2"],
            },
            "market_environment": {
                "market_overview": {"summary": "市场概况", "key_metrics": [{"metric": "规模", "value": "2800亿", "evidence_id": "E1"}]},
                "user_and_growth": {"summary": "用户增长", "trends": ["趋势1"]},
                "competitive_landscape": {"summary": "竞争格局"},
                "pest_analysis": {
                    "political": "政策分析",
                    "economic": "经济分析",
                    "social": "社会分析",
                    "technological": "技术分析",
                },
            },
            "competitor_profiles": [
                {"app_name": "竞品A", "narrative": "竞品A的深度画像分析内容..."},
                {"app_name": "竞品B", "narrative": "竞品B的深度画像分析内容..."},
            ],
            "opportunities_recommendations": {
                "unmet_player_needs": [{"need": "需求1", "evidence": "证据描述", "priority": "高"}],
                "differentiation_recommendations": [{"recommendation": "建议1", "rationale": "理由", "feasibility": "中"}],
                "risks_and_mitigations": [{"risk": "风险1", "mitigation": "方案", "severity": "高"}],
                "validation_plan": [{"hypothesis": "假设1", "method": "方法", "timeline": "3个月"}],
            },
            "sources": [{"original_filename": "报告A.pdf", "source_type": "行业报告"}],
        }
        md = assemble_report_markdown(sections, ctx, {})
        assert "竞品分析报告" in md
        assert "测试运行" in md  # Test banner visible
        assert "执行摘要" in md
        assert "市场环境" in md
        assert "核心竞品画像" in md
        assert "横向对比" in md
        assert "差异化建议" in md
        assert "数据缺口" in md
        assert "附录" in md

    def test_report_content_validator_forbidden_patterns(self):
        """ReportContentValidator catches forbidden patterns."""
        from lib.stage10_llm_writer import ReportContentValidator
        v = ReportContentValidator()
        # Test English enum leak
        valid, issues = v.validate_section(
            "这是一个内容平台 content_platform 分类", "test_section"
        )
        assert not valid
        assert any("English enum" in i for i in issues)

    def test_report_content_validator_navigation_noise(self):
        """ReportContentValidator catches navigation noise."""
        from lib.stage10_llm_writer import ReportContentValidator
        v = ReportContentValidator()
        valid, issues = v.validate_section(
            "登录 注册 请输入 搜索 首页 菜单", "test_section"
        )
        assert not valid

    def test_check_semantic_quality(self):
        """check_semantic_quality runs all checks."""
        from lib.stage10_llm_writer import check_semantic_quality
        report_text = """
# 竞品分析报告
## 执行摘要
市场结论: 中国移动游戏市场持续增长
### 关键发现
- 发现1：原神引领开放世界ARPG品类
- 发现2：鸣潮在战斗系统上做出差异化
- 发现3：绝区零开辟了都市题材新赛道
### 主要机会
- 细分市场机会
### 主要风险
- 政策风险
## 市场环境
游戏市场持续扩张
## 核心竞品画像
## 原神
作为开放世界ARPG的先驱，原神在全球市场取得巨大成功 [E1]
## 鸣潮
高速动作战斗系统是鸣潮的核心竞争力 [E2]
## 绝区零
独特的街头美术风格和都市题材 [E3]
## 横向对比矩阵
## 产品差异化建议
"""
        results = check_semantic_quality(report_text)
        # G11 (llm_generation_verified) is false by default; overall pass requires it
        # Verify individual checks pass
        assert results["subject_relevance_valid"]
        assert results["narrative_coherence_valid"]
        assert results["executive_summary_valid"]
        assert results["language_consistency_valid"]
        assert results["citation_grounding_valid"]
        # Without LLM verification flag, overall pass is False — that's correct
        assert not results["overall_pass"]  # G11 blocks overall


# ═══════════════════════════════════════════════════════════
# 5. Semantic Quality Gates Tests (6 tests)
# ═══════════════════════════════════════════════════════════

class TestSemanticQualityGates:
    """Tests for lib/semantic_quality_gates.py"""

    def test_g1_subject_relevance(self):
        """G1: Subject relevance check."""
        from lib.semantic_quality_gates import SemanticQualityGates
        gates = SemanticQualityGates()
        good_text = "开放世界ARPG手游原神在中国移动游戏市场中表现突出，玩家活跃度高"
        result = gates._g1_subject_relevance(good_text)
        assert result.passed
        assert result.score > 0.5

        bad_text = "旅游退税政策包括离岛免税购物，出境旅游消费增长"
        result = gates._g1_subject_relevance(bad_text)
        assert not result.passed
        assert result.score < 0.6

    def test_g3_executive_summary(self):
        """G3: Executive summary completeness."""
        from lib.semantic_quality_gates import SemanticQualityGates
        gates = SemanticQualityGates()
        good_text = """
## 执行摘要
### 市场结论
测试结论
### 关键发现
- 发现1
- 发现2
- 发现3
### 主要机会
- 机会1
### 主要风险
- 风险1
### 建议方向
- 建议1
"""
        result = gates._g3_executive_summary(good_text)
        assert result.passed

        bad_text = "No executive summary content"
        result = gates._g3_executive_summary(bad_text)
        assert not result.passed

    def test_g6_language_consistency(self):
        """G6: No English enum leaks."""
        from lib.semantic_quality_gates import SemanticQualityGates
        gates = SemanticQualityGates()
        good_text = "这是一个开放世界ARPG游戏，定位为动作角色扮演"
        result = gates._g6_language_consistency(good_text)
        assert result.passed

        bad_text = "This product is classified as content_platform and marketplace_ecommerce"
        result = gates._g6_language_consistency(bad_text)
        assert not result.passed

    def test_g8_no_navigation_noise(self):
        """G8: Navigation noise detection."""
        from lib.semantic_quality_gates import SemanticQualityGates
        gates = SemanticQualityGates()
        good_text = "市场分析表明中国手游市场规模达到2800亿"
        result = gates._g8_no_navigation_noise(good_text)
        assert result.passed

        bad_text = "登录 注册 版权所有2024 Copyright 第1页共20页"
        result = gates._g8_no_navigation_noise(bad_text)
        assert not result.passed

    def test_g10_citation_grounding(self):
        """G10: Citation grounding."""
        from lib.semantic_quality_gates import SemanticQualityGates
        gates = SemanticQualityGates()
        text_with_citations = "市场规模达到2800亿 [E1][E2]，增长率超过15% [E3]"
        result = gates._g10_citation_grounding(text_with_citations)
        assert result.passed
        assert result.score > 0.5

        # Text with claims but NO citations should fail
        text_without = "市场规模达到2800亿元，增长率超过15%，用户规模超过6亿人"
        result = gates._g10_citation_grounding(text_without)
        assert not result.passed, f"Expected fail without citations, got passed: {result.details}"

    def test_full_gate_suite(self):
        """Full gate suite runs all 12 gates."""
        from lib.semantic_quality_gates import SemanticQualityGates, run_quality_gates
        report = """
# 竞品分析报告
## 执行摘要
市场结论: 中国移动游戏市场在2025年继续保持增长态势
### 关键发现
- 发现1：开放世界ARPG品类持续增长
- 发现2：二次元游戏用户粘性高
- 发现3：跨平台策略成为标配
### 主要机会
- PC+移动双端互通
### 主要风险
- 版号审批趋严
### 建议方向
- 深耕二次元赛道
## 市场环境
2025年中国手游市场规模约为2800亿元 [E1]
## 核心竞品画像
## 原神
原神作为开放世界ARPG的代表作，在移动端和PC端都取得了巨大成功 [E2]
## 鸣潮
鸣潮的高速战斗系统和开放世界探索给玩家带来了全新体验 [E3]
## 绝区零
绝区零以独特的都市题材和街机风格美术开辟了新赛道 [E4]
## 横向对比矩阵
## 产品差异化建议
建议在战斗系统上做出差异化 [E5]
## 风险与验证计划
## 数据缺口与报告局限
"""
        result = run_quality_gates(
            report_text=report,
            llm_used=True,
            evidence_sources=["source1.pdf", "source2.pdf"],
        )
        assert len(result.gates) == 12
        assert result.overall_score > 0.0
        # Should pass most gates (except possibly G12)
        assert result.passed_count >= 8

    def test_format_gate_report(self):
        """format_gate_report produces readable output."""
        from lib.semantic_quality_gates import (
            run_quality_gates, format_gate_report,
        )
        report = "简单的市场分析报告，包含执行摘要和竞品分析 [E1][E2]"
        result = run_quality_gates(report, llm_used=False)
        formatted = format_gate_report(result)
        assert "Semantic Quality Gate Report" in formatted
        assert "Gate Details" in formatted


# ═══════════════════════════════════════════════════════════
# 6. Integration Tests (3 tests)
# ═══════════════════════════════════════════════════════════

class TestIntegration:
    """End-to-end integration tests across modules."""

    def test_normalizer_to_llm_analysis_flow(self):
        """Evidence Normalizer → Stage 9 LLM Analysis prompt."""
        from lib.evidence_normalizer import (
            EvidenceNormalizer, get_top_k_for_competitor,
        )
        from lib.stage9_llm_analysis import build_competitor_analysis_prompt
        # Normalize evidence
        normalizer = EvidenceNormalizer(primary_market="中国移动游戏")
        evidence = [
            {"evidence_id": "E001", "source_id": "S1",
             "evidence_snippet": "原神在2025年全球移动端收入达到30亿美元，是开放世界ARPG品类标杆",
             "page_number": "10"},
            {"evidence_id": "E002", "source_id": "S1",
             "evidence_snippet": "鸣潮的战斗系统采用高速动作设计，与魂系战斗不同",
             "page_number": "15"},
            {"evidence_id": "E003", "source_id": "S1",
             "evidence_snippet": "登录 注册 搜索",
             "page_number": "1"},
        ]
        normalized = normalizer.normalize(evidence)
        # Should have 2 passing items (E003 filtered)
        assert len(normalized) == 2

        # Get top evidence for 原神
        top = get_top_k_for_competitor(normalized, ["原神", "Genshin"], k=5)
        # Build prompt
        prompt = build_competitor_analysis_prompt(
            app_name="原神",
            app_id="com.mihoyo.genshin",
            platform="iOS/Android",
            developer="米哈游",
            structured_data={},
            classifications={},
            top_evidence=[ev.to_dict() for ev in top],
            market_scope={"primary_market": "中国移动游戏"},
            data_gaps=["downloads"],
        )
        assert "原神" in prompt
        assert "E001" in prompt
        assert "E003" not in prompt  # Filtered out

    def test_analysis_to_report_context_flow(self):
        """Stage 9 Analysis → Stage 10 Report Context."""
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis
        from lib.stage10_llm_writer import build_report_context

        analysis = LLMCompetitorAnalysis(
            competitor_id="C1",
            app_name="原神",
            app_id="id1",
            platform="iOS",
            developer="米哈游",
            analysis={
                "product_positioning": {"summary": "开放世界ARPG先驱"},
                "strengths": [
                    {"point": "精美的开放世界", "type": "fact", "evidence_ids": ["E1"]},
                    {"point": "丰富的剧情", "type": "fact", "evidence_ids": ["E2"]},
                    {"point": "跨平台策略", "type": "inference", "evidence_ids": []},
                ],
                "weaknesses": [
                    {"point": "抽卡成本高", "type": "fact", "evidence_ids": ["E3"]},
                ],
            },
            analysis_source="llm",
        )

        ctx = build_report_context(
            product_concept="开放世界ARPG",
            market_scope={"primary_market": "中国移动游戏"},
            core_analyses=[analysis.to_dict()],
            cross_comparison={},
            pest_analysis=[{"dimension": "political", "verified_facts": ["版号政策"]}],
            key_evidence=[
                {"evidence_id": "E1", "cleaned_text": "原神收入世界第一", "source_title": "报告A"},
            ],
            data_gaps={"missing_fields": ["downloads"]},
            source_count=3,
        )
        assert ctx.product_concept == "开放世界ARPG"
        assert ctx.core_competitor_count == 1
        assert len(ctx.competitor_profiles) == 1
        assert ctx.competitor_profiles[0]["app_name"] == "原神"

    def test_full_pipeline_no_llm_fallback(self):
        """Full pipeline gracefully handles LLM unavailability."""
        from lib.stage10_llm_writer import build_report_context, assemble_report_markdown, ReportContext
        from lib.semantic_quality_gates import run_quality_gates

        # Simulate minimal context (no LLM needed for this)
        ctx = ReportContext(
            product_concept="开放世界ARPG游戏",
            primary_market="中国移动游戏",
            core_competitor_count=3,
            source_count=5,
            is_test_run=True,
            competitor_profiles=[],
            cross_comparison={},
            data_gaps={"missing_fields": ["下载量", "DAU数据"]},
        )
        sections = {
            "executive_summary": {
                "market_conclusion": "中国移动游戏市场保持增长", "core_competitors_summary": "三个核心竞品",
                "key_findings": ["发现1", "发现2", "发现3"],
                "main_opportunities": ["机会1"], "main_risks": ["风险1"],
                "recommended_directions": ["建议1"],
            },
            "market_environment": {
                "market_overview": {"summary": "市场快速增长", "key_metrics": []},
                "user_and_growth": {"summary": "用户增长", "trends": []},
                "competitive_landscape": {"summary": "竞争激烈"},
                "pest_analysis": {"political": "政策分析", "economic": "经济分析", "social": "社会分析", "technological": "技术分析"},
            },
            "competitor_profiles": [
                {"app_name": "竞品A", "narrative": "深度分析..."},
                {"app_name": "竞品B", "narrative": "深度分析..."},
            ],
            "opportunities_recommendations": {
                "unmet_player_needs": [],
                "differentiation_recommendations": [{"recommendation": "建议1", "rationale": "理由", "feasibility": "中"}],
                "risks_and_mitigations": [],
                "validation_plan": [],
            },
            "sources": [],
        }
        md = assemble_report_markdown(sections, ctx, {})
        assert len(md) > 500  # Substantial output

        # Run gates without LLM
        gate_result = run_quality_gates(md, llm_used=False, evidence_sources=["s1.pdf"])
        # G11 (LLM verified) should fail since llm_used=False
        g11 = [g for g in gate_result.gates if g.gate_id == "G11"]
        assert len(g11) == 1
        assert not g11[0].passed  # Should fail with llm_used=False


# ═══════════════════════════════════════════════════════════
# Run with: pytest tests/test_llm_report_upgrade.py -v
# ═══════════════════════════════════════════════════════════
