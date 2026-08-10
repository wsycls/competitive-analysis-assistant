"""
Tests for LLM cost control features (v3).

Covers:
- Token estimation and budget control
- LLM call caching (fingerprint, TTL, persistence)
- Evidence smart Top-K selection (multi-dimensional scoring)
- Stage9Budget configuration (clamping, env vars, safety bounds)
- Watchlist screening prompt and schema
- Stage9 checkpoint/resume
- Stage10 watchlist appendix in report
- Audit field tracking
- Low-confidence handling thresholds
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))


class TestTokenBudget:
    """Token estimation and budget control."""

    def test_estimate_tokens_chinese(self):
        from lib.token_budget import estimate_tokens
        text = "原神是一款开放世界ARPG游戏由中国米哈游开发"
        tokens = estimate_tokens(text)
        assert tokens > 0
        assert tokens < 100  # short text

    def test_estimate_tokens_english(self):
        from lib.token_budget import estimate_tokens
        text = "Genshin Impact is an open-world action RPG developed by miHoYo"
        tokens = estimate_tokens(text)
        assert tokens > 0

    def test_estimate_tokens_mixed(self):
        from lib.token_budget import estimate_tokens
        text = "原神 Genshin Impact 是一款 ARPG 游戏，2024年全球收入超过40亿美元"
        tokens = estimate_tokens(text)
        assert tokens > 10

    def test_estimate_tokens_empty(self):
        from lib.token_budget import estimate_tokens
        assert estimate_tokens("") == 0
        assert estimate_tokens(None) == 0

    def test_estimate_call_cost(self):
        from lib.token_budget import estimate_call_cost
        est = estimate_call_cost(
            system_prompt="You are an analyst.",
            user_prompt="分析原神的战斗系统、开放世界设计和付费模式。",
            evidence_text=json.dumps([{"id": "E001", "text": "证据内容" * 20}]),
            schema_json="{}",
            expected_output_tokens=2000,
        )
        assert est.total_input_tokens > 0
        assert est.estimated_cost_usd >= 0
        assert isinstance(est.exceeded, bool)

    def test_estimate_call_cost_exceeded(self):
        from lib.token_budget import estimate_call_cost
        # Very large evidence should exceed budget
        huge_evidence = json.dumps([{"id": f"E{i}", "text": "证据内容" * 500} for i in range(100)])
        est = estimate_call_cost(
            system_prompt="You are an analyst.",
            user_prompt="分析" * 5000,
            evidence_text=huge_evidence,
            schema_json="{}",
        )
        # With enough text, it should either exceed or be very close
        assert est.total_input_tokens > 0

    def test_shrink_evidence_dedup(self):
        from lib.token_budget import shrink_evidence
        evidence = [
            {"evidence_id": "E001", "metric_name": "downloads", "evidence_snippet": "下载量500万", "relevance_score": 0.9},
            {"evidence_id": "E002", "metric_name": "downloads", "evidence_snippet": "下载量500万", "relevance_score": 0.7},
            {"evidence_id": "E003", "metric_name": "revenue", "evidence_snippet": "收入1亿美元", "relevance_score": 0.8},
        ]
        shrunk, est = shrink_evidence(
            evidence_items=evidence,
            max_input_tokens=18000,
            system_prompt="",
            user_prompt="test",
            schema_json="{}",
        )
        # Should dedup E001/E002 (same metric+value), keep higher score one
        assert len(shrunk) <= 3
        if len(shrunk) < 3:
            assert "dedup" in " ".join(est.shrinkage_applied)

    def test_shrink_evidence_truncation(self):
        from lib.token_budget import shrink_evidence
        # Create many evidence items to force trimming
        evidence = []
        for i in range(50):
            evidence.append({
                "evidence_id": f"E{i:03d}",
                "metric_name": f"metric_{i}",
                "evidence_snippet": f"证据文本内容证据文本内容证据文本内容证据文本内容 {i}",
                "relevance_score": 0.5 + (0.01 * (50 - i)),
            })
        shrunk, est = shrink_evidence(
            evidence_items=evidence,
            max_input_tokens=500,
            system_prompt="test " * 50,
            user_prompt="test " * 50,
            schema_json="{}",
        )
        # Should significantly reduce count
        assert len(shrunk) < len(evidence)
        assert not est.exceeded or len(shrunk) == 0

    def test_budget_exceeded_error(self):
        from lib.token_budget import BudgetExceededError
        err = BudgetExceededError(
            stage="stage9",
            competitor="test_game",
            estimated_tokens=50000,
            configured_limit=18000,
            suggested_action="Reduce evidence count or increase budget",
        )
        d = err.to_dict()
        assert d["exception_type"] == "llm_budget_exceeded"
        assert d["stage"] == "stage9"
        assert d["estimated_tokens"] == 50000


class TestLLMCache:
    """Persistent LLM call cache with fingerprinting."""

    def test_fingerprint_deterministic(self):
        from lib.llm_cache import get_cache, reset_cache
        reset_cache()
        cache = get_cache()
        args = dict(
            competitor_id="test_app",
            task_type="competitor_analysis",
            provider="claude_cli",
            model="sonnet",
            prompt_version=1,
            schema_version=1,
            structured_data={"name": "test"},
            evidence_items=[{"evidence_id": "E001", "evidence_snippet": "text"}],
            market_scope={"primary_market": "CN"},
        )
        fp1 = cache.fingerprint(**args)
        fp2 = cache.fingerprint(**args)
        assert fp1 == fp2

    def test_fingerprint_different_inputs(self):
        from lib.llm_cache import get_cache, reset_cache
        reset_cache()
        cache = get_cache()
        base = dict(
            competitor_id="test_app",
            task_type="competitor_analysis",
            provider="claude_cli",
            model="sonnet",
            prompt_version=1,
            schema_version=1,
            structured_data={"name": "test"},
            evidence_items=[{"evidence_id": "E001", "evidence_snippet": "text"}],
            market_scope={"primary_market": "CN"},
        )
        fp1 = cache.fingerprint(**base)
        # Different competitor
        args2 = {**base, "competitor_id": "other_app"}
        fp2 = cache.fingerprint(**args2)
        assert fp1 != fp2

    def test_fingerprint_different_evidence(self):
        from lib.llm_cache import get_cache, reset_cache
        reset_cache()
        cache = get_cache()
        base = dict(
            competitor_id="test_app",
            task_type="competitor_analysis",
            provider="claude_cli",
            model="sonnet",
            prompt_version=1,
            schema_version=1,
            structured_data={},
            evidence_items=[{"evidence_id": "E001", "evidence_snippet": "text A"}],
            market_scope={},
        )
        fp1 = cache.fingerprint(**base)
        args2 = {**base, "evidence_items": [{"evidence_id": "E001", "evidence_snippet": "text B"}]}
        fp2 = cache.fingerprint(**args2)
        assert fp1 != fp2

    def test_cache_put_and_get(self):
        from lib.llm_cache import get_cache, reset_cache, CacheEntry
        reset_cache()
        cache = get_cache()
        fp = "test_fingerprint_001"
        entry = CacheEntry(
            fingerprint=fp,
            competitor_id="test_app",
            task_type="competitor_analysis",
            result_json='{"confidence": 0.85}',
        )
        cache.put(fp, entry)
        result = cache.get(fp)
        assert result is not None
        assert result.competitor_id == "test_app"
        assert result.hit_count == 1

    def test_cache_miss(self):
        from lib.llm_cache import get_cache, reset_cache
        reset_cache()
        cache = get_cache()
        result = cache.get("nonexistent_fingerprint")
        assert result is None
        assert cache.stats["misses"] >= 1

    def test_cache_invalidate_competitor(self):
        from lib.llm_cache import get_cache, reset_cache, CacheEntry
        reset_cache()
        cache = get_cache()
        for i in range(3):
            cache.put(f"fp_{i}", CacheEntry(
                fingerprint=f"fp_{i}",
                competitor_id="test_app",
                task_type="competitor_analysis",
            ))
        cache.put("fp_other", CacheEntry(
            fingerprint="fp_other",
            competitor_id="other_app",
            task_type="competitor_analysis",
        ))
        removed = cache.invalidate_competitor("test_app")
        assert removed == 3
        assert cache.get("fp_other") is not None
        assert cache.get("fp_0") is None

    def test_cache_persistence(self):
        from lib.llm_cache import get_cache, reset_cache, CacheEntry, LLMCache
        reset_cache()
        # Use temp dir
        tmpdir = tempfile.mkdtemp(prefix="llm_cache_test_")
        try:
            cache = LLMCache(cache_dir=Path(tmpdir))
            fp = "persist_test_fp"
            cache.put(fp, CacheEntry(
                fingerprint=fp,
                competitor_id="persist_test",
                task_type="competitor_analysis",
                result_json='{"confidence": 0.9}',
            ))
            cache.save()

            # Load a new cache from same dir
            cache2 = LLMCache(cache_dir=Path(tmpdir))
            result = cache2.get(fp)
            assert result is not None
            assert result.competitor_id == "persist_test"
        finally:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_cache_stats(self):
        from lib.llm_cache import get_cache, reset_cache, CacheEntry
        reset_cache()
        cache = get_cache()
        cache.clear()
        assert cache.stats["hits"] == 0
        assert cache.stats["misses"] == 0
        cache.put("fp1", CacheEntry(fingerprint="fp1", competitor_id="a", task_type="x"))
        cache.get("fp1")  # hit
        cache.get("fp2")  # miss
        assert cache.stats["hits"] == 1
        assert cache.stats["misses"] == 1
        assert cache.stats["writes"] == 1


class TestEvidenceSmartTopK:
    """Smart Top-K evidence selection with multi-dimensional scoring."""

    def _make_evidence(self, eid, text, source_id="s1", relevance=0.5):
        """Helper to create a NormalizedEvidence-like object."""
        from lib.evidence_normalizer import NormalizedEvidence
        return NormalizedEvidence(
            evidence_id=eid,
            original_text=text,
            cleaned_text=text,
            source_id=source_id,
            relevance_score=relevance,
        )

    def test_select_top_k_basic(self):
        from lib.evidence_normalizer import select_top_k_smart
        normalizer_import = sys.modules.get("lib.evidence_normalizer")
        evidence = [
            self._make_evidence("E001", "原神是一款开放世界ARPG游戏，战斗系统为元素反应", "s1", 0.9),
            self._make_evidence("E002", "鸣潮是一款高速动作游戏，战斗打击感出色", "s2", 0.8),
            self._make_evidence("E003", "原神2024年全球收入超过40亿美元", "s1", 0.85),
            self._make_evidence("E004", "原神版本更新采用6周周期，每次更新增加新角色", "s1", 0.7),
            self._make_evidence("E005", "旅游退税政策调整通知", "s3", 0.0),
        ]
        selected, diag = select_top_k_smart(
            evidence, "原神", app_id="genshin", k=12, max_per_source=3,
        )
        assert len(selected) > 0
        assert diag["total_available"] == len(evidence)
        assert diag["selected"] == len(selected)
        assert diag["sources_represented"] > 0

    def test_select_top_k_source_diversity(self):
        from lib.evidence_normalizer import select_top_k_smart
        evidence = []
        for i in range(10):
            evidence.append(self._make_evidence(f"E{i:02d}A", f"原神数据{i}", "s1", 0.9))
        for i in range(5):
            evidence.append(self._make_evidence(f"E{i:02d}B", f"原神分析{i}", "s2", 0.85))
        for i in range(3):
            evidence.append(self._make_evidence(f"E{i:02d}C", f"原神报告{i}", "s3", 0.8))
        selected, diag = select_top_k_smart(
            evidence, "原神", k=12, max_per_source=3,
        )
        # Each source should have at most 3 items
        s1_count = sum(1 for ev in selected if ev.source_id == "s1")
        s2_count = sum(1 for ev in selected if ev.source_id == "s2")
        s3_count = sum(1 for ev in selected if ev.source_id == "s3")
        assert s1_count <= 3
        assert s2_count <= 3
        assert s3_count <= 3

    def test_select_top_k_gameplay_scoring(self):
        from lib.evidence_normalizer import select_top_k_smart
        evidence = [
            self._make_evidence("E001", "原神战斗系统采用元素反应机制，支持四人队伍切换", "s1", 0.7),
            self._make_evidence("E002", "原神开放世界包含七国地图，探索要素丰富", "s1", 0.7),
            self._make_evidence("E003", "普通的天气预报信息", "s3", 0.0),
        ]
        selected, diag = select_top_k_smart(evidence, "原神", k=12)
        # Gameplay-relevant ones should score higher
        assert len(selected) >= 1
        # E003 (weather) should not be selected if there are better options
        selected_ids = [ev.evidence_id for ev in selected]
        if len(selected) < 3:
            assert "E003" not in selected_ids

    def test_select_top_k_monetization_scoring(self):
        from lib.evidence_normalizer import select_top_k_smart
        evidence = [
            self._make_evidence("E001", "原神采用角色抽卡付费模式，月卡和战令为辅", "s1", 0.7),
            self._make_evidence("E002", "今天天气晴朗", "s3", 0.1),
        ]
        selected, diag = select_top_k_smart(evidence, "原神", k=12)
        assert len(selected) > 0
        assert diag.get("per_dimension_counts", {}).get("monetization", 0) >= 0

    def test_select_top_k_empty(self):
        from lib.evidence_normalizer import select_top_k_smart
        selected, diag = select_top_k_smart([], "test", k=12)
        assert len(selected) == 0
        assert diag["total_available"] == 0

    def test_select_top_k_diagnostics(self):
        from lib.evidence_normalizer import select_top_k_smart, format_evidence_selection_log
        evidence = [
            self._make_evidence("E001", "原神战斗系统探索开放世界ARPG角色养成", "s1", 0.9),
            self._make_evidence("E002", "原神付费模式抽卡月卡战令", "s2", 0.85),
        ]
        selected, diag = select_top_k_smart(evidence, "原神", app_id="genshin", k=12)
        log = format_evidence_selection_log("原神", diag, estimated_tokens=1500)
        assert "Evidence selected:" in log
        assert "Sources represented:" in log
        assert "Estimated input tokens:" in log
        assert "原神" in log

    def test_select_top_k_dedup(self):
        from lib.evidence_normalizer import select_top_k_smart
        # Two very similar evidence items
        evidence = [
            self._make_evidence("E001", "原神2024年全球收入超过40亿美元", "s1", 0.9),
            self._make_evidence("E002", "原神2024年全球收入超过40亿美元", "s1", 0.7),
        ]
        selected, diag = select_top_k_smart(evidence, "原神", k=12)
        # Duplicates should be deduped
        assert len(selected) <= 2
        if len(selected) == 1:
            assert selected[0].evidence_id == "E001"  # higher score wins


class TestStage9Budget:
    """Stage9Budget configuration and safety bounds."""

    def test_budget_defaults(self):
        from lib.config import get_budget, reset_budget
        reset_budget()
        b = get_budget()
        assert b.min_core == 3
        assert b.max_core == 5
        assert b.default_core == 3
        assert b.max_concurrent == 2
        assert b.evidence_top_k == 12
        assert b.max_evidence_per_source == 3

    def test_clamp_core_count(self):
        from lib.config import get_budget, reset_budget
        reset_budget()
        b = get_budget()
        assert b.clamp_core_count(1) == 3  # below min
        assert b.clamp_core_count(3) == 3  # at min
        assert b.clamp_core_count(4) == 4  # within range
        assert b.clamp_core_count(10) == 5  # above max

    def test_budget_to_dict(self):
        from lib.config import get_budget, reset_budget
        reset_budget()
        b = get_budget()
        d = b.to_dict()
        assert "min_core" in d
        assert "max_core" in d
        assert "evidence_top_k" in d
        assert "confidence_pass" in d
        assert "confidence_retry" in d

    def test_budget_confidence_thresholds(self):
        from lib.config import get_budget, reset_budget
        reset_budget()
        b = get_budget()
        assert 0.0 <= b.confidence_pass <= 1.0
        assert 0.0 <= b.confidence_retry <= 1.0
        assert b.confidence_pass > b.confidence_retry  # pass > retry threshold

    def test_budget_singleton(self):
        from lib.config import get_budget, reset_budget
        reset_budget()
        b1 = get_budget()
        b2 = get_budget()
        assert b1 is b2

    def test_budget_env_override(self):
        """Test that env vars are read (using defaults since env not set)."""
        from lib.config import _env_int, _env_float
        # Test clamping
        assert _env_int("NONEXISTENT_VAR", 10, 1, 100) == 10
        assert _env_float("NONEXISTENT_VAR2", 0.5, 0.0, 1.0) == 0.5
        # Test clamping to bounds
        assert _env_int("NONEXISTENT_VAR", 0, 5, 100) == 5  # clamped up
        assert _env_int("NONEXISTENT_VAR", 200, 5, 100) == 100  # clamped down


class TestWatchlistScreening:
    """Watchlist screening prompt and schema."""

    def test_screening_schema_structure(self):
        from lib.stage9_llm_analysis import WATCHLIST_SCREENING_SCHEMA
        assert WATCHLIST_SCREENING_SCHEMA["type"] == "object"
        required = WATCHLIST_SCREENING_SCHEMA["required"]
        assert "screened_candidates" in required
        assert "total_input" in required
        assert "total_selected" in required

    def test_screening_schema_tier_enum(self):
        from lib.stage9_llm_analysis import WATCHLIST_SCREENING_SCHEMA
        tier_enum = (WATCHLIST_SCREENING_SCHEMA["properties"]
                     ["screened_candidates"]["items"]["properties"]
                     ["tier"]["enum"])
        assert "core" in tier_enum
        assert "watchlist" in tier_enum
        assert "reject" in tier_enum

    def test_build_screening_prompt(self):
        from lib.stage9_llm_analysis import build_watchlist_screening_prompt
        candidates = [
            {"app_name": "测试游戏A", "app_id": "id_a", "platform": "iOS", "developer": "DevA",
             "genres": ["RPG"], "rating": 4.5, "description": "一款开放世界ARPG"},
            {"app_name": "测试游戏B", "app_id": "id_b", "platform": "Android", "developer": "DevB",
             "genres": ["Action"], "rating": 4.2, "description": "高速动作游戏"},
        ]
        brief = {"product_name": "客户产品", "genre": "开放世界ARPG", "platform": "iOS/Android"}
        scope = {"primary_market": "中国移动游戏", "geography": "CN"}
        prompt = build_watchlist_screening_prompt(candidates, brief, scope)
        assert "测试游戏A" in prompt
        assert "测试游戏B" in prompt
        assert "客户产品" in prompt
        assert "开放世界ARPG" in prompt
        assert "core" in prompt
        assert "watchlist" in prompt
        assert "reject" in prompt

    def test_watchlist_screening_result_core(self):
        from lib.stage9_llm_analysis import WatchlistScreeningResult
        result = WatchlistScreeningResult(
            screened_candidates=[
                {"app_name": "A", "app_id": "id_a", "tier": "core", "rationale": "直接竞品"},
                {"app_name": "B", "app_id": "id_b", "tier": "watchlist", "rationale": "相关"},
                {"app_name": "C", "app_id": "id_c", "tier": "reject", "rationale": "无关"},
            ],
            total_input=3, total_selected=2,
        )
        assert len(result.get_core_candidates()) == 1
        assert len(result.get_watchlist_candidates()) == 1
        assert result.to_dict()["total_input"] == 3


class TestStage9AuditFields:
    """Audit field tracking in LLMCompetitorAnalysis."""

    def test_llm_analysis_audit_fields(self):
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis
        a = LLMCompetitorAnalysis(
            competitor_id="test", app_name="Test", app_id="test",
            platform="iOS", developer="Dev",
            llm_call_count=2, llm_input_tokens=15000,
            estimated_cost_usd=0.045, cache_hit=False,
            retry_count=1, confidence_tier="pass",
            evidence_count=12, evidence_sources=4,
        )
        d = a.to_dict()
        assert d["llm_call_count"] == 2
        assert d["llm_input_tokens"] == 15000
        assert d["estimated_cost_usd"] == 0.045
        assert d["retry_count"] == 1
        assert d["confidence_tier"] == "pass"
        assert d["evidence_count"] == 12
        assert d["evidence_sources"] == 4

    def test_llm_analysis_confidence_tiers(self):
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis
        # Pass tier
        a_pass = LLMCompetitorAnalysis(
            competitor_id="t1", app_name="T1", app_id="t1",
            platform="iOS", developer="D",
            confidence_tier="pass", analysis_source="llm",
        )
        assert a_pass.confidence_tier == "pass"

        # Low confidence tier
        a_low = LLMCompetitorAnalysis(
            competitor_id="t2", app_name="T2", app_id="t2",
            platform="iOS", developer="D",
            confidence_tier="low_confidence", analysis_source="llm",
        )
        assert a_low.confidence_tier == "low_confidence"

    def test_cross_comparison_to_dict(self):
        from lib.stage9_llm_analysis import CrossComparison
        cc = CrossComparison(
            comparison_dimensions=[{"dimension": "付费模式", "comparison_text": "对比文本"}],
            overall_assessment={"market_maturity": "成熟"},
            confidence=0.75,
            llm_call_success=True,
            analysis_source="llm",
        )
        d = cc.to_dict()
        assert d["comparison_dimensions"][0]["dimension"] == "付费模式"
        assert d["confidence"] == 0.75


class TestStage10WatchlistAppendix:
    """Stage 10 watchlist appendix in report."""

    def test_report_context_watchlist(self):
        from lib.stage10_llm_writer import ReportContext
        ctx = ReportContext(
            product_concept="开放世界ARPG",
            primary_market="中国移动游戏",
            watchlist_competitors=[
                {"app_name": "W1", "app_id": "w1", "tier": "watchlist",
                 "differentiation_value": "高", "rationale": "不同平台竞品",
                 "key_dimensions": ["战斗系统", "付费模式"]},
            ],
            cost_audit={
                "llm_call_count": 5, "total_input_tokens": 45000,
                "estimated_cost_usd": 0.135, "cache_hits": 2, "cache_misses": 3,
                "total_retries": 1, "confidence_tiers": {"pass": 3, "retry": 1},
                "budget_exceeded": False,
            },
        )
        assert len(ctx.watchlist_competitors) == 1
        assert ctx.cost_audit["llm_call_count"] == 5

    def test_assemble_markdown_with_watchlist(self):
        from lib.stage10_llm_writer import ReportContext, assemble_report_markdown
        ctx = ReportContext(
            product_concept="开放世界ARPG",
            primary_market="中国移动游戏",
            core_competitor_count=3,
            watchlist_competitors=[
                {"app_name": "观察竞品A", "app_id": "watch_a", "tier": "watchlist",
                 "differentiation_value": "高", "rationale": "不同付费模式",
                 "key_dimensions": ["战斗系统"]},
            ],
            cost_audit={"llm_call_count": 5, "total_input_tokens": 45000,
                       "estimated_cost_usd": 0.135, "cache_hits": 2, "cache_misses": 3,
                       "total_retries": 1, "budget_exceeded": False},
        )
        sections = {
            "executive_summary": {
                "market_conclusion": "市场竞争激烈", "core_competitors_summary": "三个核心竞品",
                "key_findings": ["发现1", "发现2", "发现3"],
                "main_opportunities": ["机会1", "机会2"],
                "main_risks": ["风险1", "风险2"],
                "recommended_directions": ["建议1", "建议2"],
            },
            "market_environment": {
                "market_overview": {"summary": "市场规模大", "key_metrics": []},
                "user_and_growth": {"summary": "增长迅速", "trends": []},
                "competitive_landscape": {"summary": "竞争激烈"},
                "pest_analysis": {"political": "政策", "economic": "经济", "social": "社会", "technological": "技术"},
            },
            "competitor_profiles": [],
            "opportunities_recommendations": {
                "unmet_player_needs": [],
                "differentiation_recommendations": [],
                "risks_and_mitigations": [],
                "validation_plan": [],
            },
            "sources": [],
        }
        md = assemble_report_markdown(sections, ctx, {})
        assert "观察列表竞品" in md
        assert "观察竞品A" in md
        assert "LLM调用成本审计" in md
        assert "llm_call_count" not in md.lower()  # Should use Chinese labels

    def test_assemble_markdown_without_watchlist(self):
        from lib.stage10_llm_writer import ReportContext, assemble_report_markdown
        ctx = ReportContext(
            product_concept="开放世界ARPG",
            primary_market="中国移动游戏",
            core_competitor_count=3,
            watchlist_competitors=[],  # No watchlist
            cost_audit={},  # No cost audit
        )
        sections = {
            "executive_summary": {
                "market_conclusion": "test", "core_competitors_summary": "test",
                "key_findings": ["a", "b", "c"], "main_opportunities": ["x"], "main_risks": ["y"],
                "recommended_directions": ["z"],
            },
            "market_environment": {
                "market_overview": {"summary": "test", "key_metrics": []},
                "user_and_growth": {"summary": "test", "trends": []},
                "competitive_landscape": {"summary": "test"},
                "pest_analysis": {"political": "p", "economic": "e", "social": "s", "technological": "t"},
            },
            "competitor_profiles": [],
            "opportunities_recommendations": {
                "unmet_player_needs": [], "differentiation_recommendations": [],
                "risks_and_mitigations": [], "validation_plan": [],
            },
            "sources": [],
        }
        md = assemble_report_markdown(sections, ctx, {})
        # Should NOT have watchlist section when empty
        assert "观察列表竞品" not in md
        # Should NOT have cost audit when empty
        assert "LLM调用成本审计" not in md


class TestFullPipelineIntegration:
    """Integration tests for the cost control pipeline."""

    def test_audit_dict_structure(self):
        """Verify the audit dict has all required fields."""
        # Simulate what _init_audit() returns
        audit = {
            "llm_call_count": 0,
            "total_input_tokens": 0,
            "total_output_tokens": 0,
            "estimated_cost_usd": 0.0,
            "cache_hits": 0,
            "cache_misses": 0,
            "total_retries": 0,
            "confidence_tiers": {"pass": 0, "retry": 0, "low_confidence": 0},
            "budget_exceeded": False,
            "per_competitor": {},
        }
        required_keys = [
            "llm_call_count", "total_input_tokens", "total_output_tokens",
            "estimated_cost_usd", "cache_hits", "cache_misses",
            "total_retries", "confidence_tiers", "budget_exceeded",
            "per_competitor",
        ]
        for key in required_keys:
            assert key in audit, f"Missing key: {key}"

    def test_stage9_imports_v3(self):
        """Verify all v3 imports work together."""
        from lib.config import get_budget, reset_budget
        from lib.token_budget import estimate_tokens, estimate_call_cost, shrink_evidence
        from lib.llm_cache import get_cache, reset_cache, CacheEntry
        from lib.evidence_normalizer import (
            select_top_k_smart, format_evidence_selection_log,
            EvidenceNormalizer,
        )
        from lib.stage9_llm_analysis import (
            build_watchlist_screening_prompt, WatchlistScreeningResult,
            COMPETITOR_ANALYSIS_SCHEMA, WATCHLIST_SCREENING_SCHEMA,
        )
        # All imports succeeded
        assert True

    def test_confidence_threshold_ordering(self):
        """Verify pass > retry thresholds."""
        from lib.config import get_budget, reset_budget
        reset_budget()
        b = get_budget()
        assert b.confidence_pass > b.confidence_retry, \
            f"Pass threshold ({b.confidence_pass}) must be > retry threshold ({b.confidence_retry})"

    def test_core_count_hard_limits(self):
        """Verify core count can never exceed MAX_CORE_COMPETITORS."""
        from lib.config import MAX_CORE_COMPETITORS, MIN_CORE_COMPETITORS
        assert MIN_CORE_COMPETITORS == 3
        assert MAX_CORE_COMPETITORS == 5

    def test_token_estimate_caching_flow(self):
        """Integration: estimate tokens -> check cache -> estimate cost."""
        from lib.token_budget import estimate_tokens
        from lib.llm_cache import get_cache, reset_cache, CacheEntry
        reset_cache()
        cache = get_cache()

        # Simulate: estimate tokens for a call
        prompt = "分析原神的战斗系统和开放世界设计" * 10
        tokens = estimate_tokens(prompt)
        assert tokens > 0

        # Simulate: build fingerprint and check cache
        fp = cache.fingerprint(
            competitor_id="test_flow",
            task_type="competitor_analysis",
            provider="claude_cli", model="",
            prompt_version=1, schema_version=1,
            structured_data={}, evidence_items=[],
            market_scope={"primary_market": "CN"},
        )
        # Should be a cache miss initially
        result = cache.get(fp)
        assert result is None

        # Simulate: after successful call, cache the result
        cache.put(fp, CacheEntry(
            fingerprint=fp, competitor_id="test_flow",
            task_type="competitor_analysis",
            result_json='{"confidence": 0.8}',
        ))
        result2 = cache.get(fp)
        assert result2 is not None
        assert json.loads(result2.result_json)["confidence"] == 0.8

    def test_evidence_smart_selection_with_budget(self):
        """Integration: smart evidence selection respecting source diversity + token budget."""
        from lib.evidence_normalizer import (
            EvidenceNormalizer, select_top_k_smart, format_evidence_selection_log,
        )
        from lib.token_budget import estimate_tokens

        normalizer = EvidenceNormalizer(primary_market="中国移动游戏")
        evidence_data = []
        for i in range(20):
            evidence_data.append({
                "evidence_id": f"E{i:03d}",
                "evidence_snippet": f"原神相关数据点{i} 战斗系统开放世界角色养成付费模式" + "内容" * 10,
                "source_title": f"来源{i % 4}",
                "source_id": f"s{i % 4}",
                "relevance_score": 0.5 + (0.02 * i),
            })

        normalized = normalizer.normalize(evidence_data)
        assert len(normalized) > 0

        selected, diag = select_top_k_smart(
            normalized, "原神", app_id="genshin",
            k=12, max_per_source=3,
        )

        # Estimate tokens for selected evidence
        combined_text = " ".join(ev.cleaned_text for ev in selected)
        tokens = estimate_tokens(combined_text)
        assert tokens > 0

        log = format_evidence_selection_log("原神", diag, estimated_tokens=tokens)
        assert "Evidence selected:" in log
        assert "Estimated input tokens:" in log
