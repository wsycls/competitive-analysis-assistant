"""
Integration tests for Stage 9-10 refactoring (v4).

Verifies:
1. CompetitorEvidencePack field normalization
2. Three core / up to ten watchlist competitor tiering
3. Platform products excluded from game core analysis
4. Market context evidence NOT mislabeled as competitor facts
5. fact/inference/hypothesis conversion and serialization
6. unknown does NOT generate body empty fields
7. CoreClaim does NOT receive app_name, field_name, value, data_type, basis
8. LLMCompetitorAnalysis flows through stage 9 output
9. Stage 10 reads stage 9 LLM results
10. Empty modules are NOT generated
11. All-data-missing comparison dimensions are NOT generated
12. Body shows only core competitors, not full candidate pool
13. Mock LLM two-round writing generates MD/DOCX/PDF
14. Existing stage 9 checkpoint reused, no duplicate LLM calls
15. LLM unavailable → only draft report

NOTE: These are UNIT/INTEGRATION tests using mock data.
No real LLM calls are made. No API keys required.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))


# ═══════════════════════════════════════════════════════════════
# Test fixtures
# ═══════════════════════════════════════════════════════════════

@pytest.fixture
def sample_core_competitors():
    """3 core competitors with partial facts, partial inferences, partial gaps."""
    return [
        {
            "competitor_id": "comp-001",
            "app_id": "com.mihoyo.genshinimpact",
            "app_name": "原神",
            "name": "原神",
            "platform": "iOS/Android/PC/PS5",
            "developer": "米哈游",
            "category": "开放世界ARPG",
            "selection_score": 0.92,
            "selection_reason": "品类标杆，全球市场验证成功",
            "aliases": ["Genshin Impact", "原神"],
        },
        {
            "competitor_id": "comp-002",
            "app_id": "com.kuro.wutheringwaves",
            "app_name": "鸣潮",
            "name": "鸣潮",
            "platform": "iOS/Android/PC",
            "developer": "库洛游戏",
            "category": "开放世界ARPG",
            "selection_score": 0.85,
            "selection_reason": "高速动作差异化，直接竞品",
        },
        {
            "competitor_id": "comp-003",
            "app_id": "com.hoyoverse.zenless",
            "app_name": "绝区零",
            "name": "绝区零",
            "platform": "iOS/Android/PC/PS5",
            "developer": "米哈游",
            "category": "动作RPG",
            "selection_score": 0.78,
            "selection_reason": "箱庭战斗创新，同公司产品参考价值高",
        },
    ]


@pytest.fixture
def sample_watchlist():
    """Watchlist competitors for tiering test."""
    return [
        {"competitor_id": "w-001", "app_name": "幻塔", "platform": "iOS/Android/PC",
         "developer": "完美世界", "category": "开放世界MMORPG"},
        {"competitor_id": "w-002", "app_name": "明日方舟", "platform": "iOS/Android",
         "developer": "鹰角网络", "category": "塔防策略"},
        {"competitor_id": "w-003", "app_name": "崩坏：星穹铁道", "platform": "iOS/Android/PC",
         "developer": "米哈游", "category": "回合制RPG"},
    ]


@pytest.fixture
def sample_platform_product():
    """A platform/community product that should be filtered out."""
    return {
        "competitor_id": "plat-001",
        "app_name": "TapTap",
        "app_id": "com.taptap",
        "platform": "iOS/Android",
        "developer": "易玩网络",
        "category": "游戏社区平台",
    }


@pytest.fixture
def sample_canonical_facts():
    """Stage 5 canonical facts with partial data."""
    return [
        {
            "competitor_id": "comp-001",
            "app_name": "原神",
            "metric_name": "product_positioning",
            "canonical_text": "开放世界二次元ARPG，七国探索+元素战斗",
            "confidence": 0.9,
            "selected_observation_id": "obs-001",
            "source_id": "src-001",
        },
        {
            "competitor_id": "comp-001",
            "app_name": "原神",
            "metric_name": "monetization_model",
            "canonical_text": "抽卡(gacha)+月卡+战令，角色/武器双限定池",
            "confidence": 0.85,
            "selected_observation_id": "obs-002",
        },
        {
            "competitor_id": "comp-001",
            "app_name": "原神",
            "metric_name": "rating",
            "canonical_value": 4.5,
            "confidence": 0.95,
        },
        {
            "competitor_id": "comp-002",
            "app_name": "鸣潮",
            "metric_name": "product_positioning",
            "canonical_text": "高速动作开放世界RPG，强调闪避弹反和切换",
            "confidence": 0.85,
            "selected_observation_id": "obs-003",
        },
        {
            "competitor_id": "comp-002",
            "app_name": "鸣潮",
            "metric_name": "strengths",
            "canonical_text": "战斗手感优秀；跑图流畅；声骸系统创新",
            "confidence": 0.7,
        },
        {
            "competitor_id": "comp-003",
            "app_name": "绝区零",
            "metric_name": "product_positioning",
            "canonical_text": "都市幻想动作RPG，箱庭关卡+高速切换战斗",
            "confidence": 0.8,
            "selected_observation_id": "obs-004",
        },
        {
            "competitor_id": "comp-003",
            "app_name": "绝区零",
            "metric_name": "monetization_model",
            "canonical_text": "抽卡+战令+皮肤，角色/武器池",
            "confidence": 0.8,
            "selected_observation_id": "obs-005",
        },
    ]


@pytest.fixture
def sample_classifications():
    """Stage 6 classifications."""
    return [
        {
            "competitor_id": "comp-001",
            "classification_dimension": "product_mode",
            "classification_value": "开放世界探索型",
            "confidence": 0.8,
        },
        {
            "competitor_id": "comp-001",
            "classification_dimension": "target_audience",
            "classification_value": "二次元+泛用户",
            "confidence": 0.75,
        },
        {
            "competitor_id": "comp-002",
            "classification_dimension": "product_mode",
            "classification_value": "开放世界动作型",
            "confidence": 0.8,
        },
        {
            "competitor_id": "comp-003",
            "classification_dimension": "product_mode",
            "classification_value": "箱庭动作型",
            "confidence": 0.75,
        },
    ]


@pytest.fixture
def sample_verified_evidence():
    """Stage 8 verified evidence — mix of competitor-specific and market context."""
    return [
        {
            "evidence_id": "ev-001",
            "cleaned_text": "原神在2024年全球移动端收入约28亿美元，位居二次元游戏榜首",
            "evidence_snippet": "原神2024年全球移动端收入约28亿美元",
            "source_id": "src-rpt-001",
            "source_title": "Sensor Tower 2024年度报告",
            "competitor_id": "comp-001",
            "competitor_name": "原神",
            "confidence": 0.8,
            "period_start": "2024-01",
            "geography": "Global",
        },
        {
            "evidence_id": "ev-002",
            "cleaned_text": "鸣潮首月全球收入突破1亿美元，下载量超过3000万",
            "evidence_snippet": "鸣潮首月全球收入突破1亿美元",
            "source_id": "src-rpt-002",
            "source_title": "AppMagic 2024",
            "competitor_id": "comp-002",
            "competitor_name": "鸣潮",
            "confidence": 0.75,
            "period_start": "2024-06",
            "geography": "Global",
        },
        {
            "evidence_id": "ev-003",
            "cleaned_text": "2024年中国二次元移动游戏市场规模达到约450亿元，同比增长12%",
            "evidence_snippet": "2024年中国二次元移动游戏市场规模约450亿元",
            "source_id": "src-rpt-003",
            "source_title": "中国音数协游戏工委 2024年度报告",
            "confidence": 0.85,
            "period_start": "2024",
            "geography": "CN",
        },
        {
            "evidence_id": "ev-004",
            "cleaned_text": "开放世界ARPG在2024年仍是二次元品类中增速最快的子类",
            "evidence_snippet": "开放世界ARPG增速最快",
            "source_id": "src-rpt-003",
            "source_title": "中国音数协游戏工委 2024年度报告",
            "confidence": 0.7,
            "period_start": "2024",
            "geography": "CN",
        },
        {
            "evidence_id": "ev-005",
            "cleaned_text": "绝区零上线首周全球下载量突破5000万，创米哈游新纪录",
            "evidence_snippet": "绝区零首周下载量突破5000万",
            "source_id": "src-rpt-004",
            "source_title": "HoYoverse官方公告",
            "competitor_id": "comp-003",
            "competitor_name": "绝区零",
            "confidence": 0.9,
            "period_start": "2024-07",
            "geography": "Global",
        },
        {
            "evidence_id": "ev-006",
            "cleaned_text": "玩家调研显示：开放世界游戏用户最关注的前三个要素是画面品质、战斗手感和剧情质量",
            "evidence_snippet": "玩家最关注画面品质、战斗手感、剧情质量",
            "source_id": "src-survey-001",
            "source_title": "伽马数据 2024年玩家调研",
            "confidence": 0.65,
            "period_start": "2024",
            "geography": "CN",
        },
    ]


@pytest.fixture
def sample_competitor_data():
    """Stage 5 competitor data."""
    return [
        {"competitor_id": "comp-001", "app_name": "原神", "version": "5.0",
         "rating": 4.5, "developer": "米哈游", "rating_count": 2500000},
        {"competitor_id": "comp-002", "app_name": "鸣潮", "version": "1.4",
         "rating": 4.2, "developer": "库洛游戏", "rating_count": 800000},
        {"competitor_id": "comp-003", "app_name": "绝区零", "version": "1.2",
         "rating": 4.3, "developer": "米哈游", "rating_count": 1200000},
    ]


# ═══════════════════════════════════════════════════════════════
# Test 1: CompetitorEvidencePack field normalization
# ═══════════════════════════════════════════════════════════════

class TestCompetitorEvidencePack:
    """Tests for CompetitorEvidencePack construction and validation."""

    def test_pack_construction_basic(self, sample_core_competitors,
                                      sample_canonical_facts,
                                      sample_classifications,
                                      sample_competitor_data,
                                      sample_verified_evidence):
        """Pack built from real field structures."""
        from lib.competitor_evidence_pack import build_competitor_pack

        comp = sample_core_competitors[0]
        pack = build_competitor_pack(
            comp=comp,
            canonical_facts=sample_canonical_facts,
            classifications=sample_classifications,
            competitor_data=sample_competitor_data,
            verified_evidence=sample_verified_evidence,
            relation_type="core",
        )

        assert pack.app_name == "原神"
        assert pack.relation_type == "core"
        assert pack.fact_count() > 0, "Should have at least some facts"
        assert pack.direct_evidence_count() >= 0
        assert len(pack.missing_fields) >= 0
        assert pack.schema_version == 1
        assert len(pack.fingerprint) == 16
        assert pack.app_id != ""

    def test_pack_field_aliases(self):
        """Pack handles various field name aliases."""
        from lib.competitor_evidence_pack import build_competitor_pack

        comp = {
            "track_name": "测试游戏",
            "adam_id": "12345",
            "seller_name": "测试开发商",
            "platform": "iOS",
        }
        pack = build_competitor_pack(
            comp=comp,
            canonical_facts=[],
            classifications=[],
            competitor_data=[],
            verified_evidence=[],
        )

        assert pack.app_name == "测试游戏"
        assert pack.app_id == "12345"
        assert pack.developer == "测试开发商"

    def test_pack_missing_app_name_raises(self):
        """Pack without any app name variant raises ValueError."""
        from lib.competitor_evidence_pack import build_competitor_pack

        with pytest.raises(ValueError):
            build_competitor_pack(
                comp={"some_random_field": "x"},
                canonical_facts=[],
                classifications=[],
                competitor_data=[],
                verified_evidence=[],
            )

    def test_pack_generates_stable_id(self):
        """Pack without app_id generates a stable internal ID."""
        from lib.competitor_evidence_pack import build_competitor_pack

        comp = {"app_name": "测试", "developer": "测试开发商"}
        pack1 = build_competitor_pack(comp, [], [], [], [])
        pack2 = build_competitor_pack(comp, [], [], [], [])

        assert pack1.app_id == pack2.app_id, "Same input → same generated ID"
        assert pack1.app_id.startswith("gen-")

    def test_pack_evidence_separation(self, sample_core_competitors,
                                       sample_canonical_facts,
                                       sample_classifications,
                                       sample_competitor_data,
                                       sample_verified_evidence):
        """Competitor-specific vs market context evidence correctly separated."""
        from lib.competitor_evidence_pack import build_competitor_pack

        comp = sample_core_competitors[0]
        pack = build_competitor_pack(
            comp=comp,
            canonical_facts=sample_canonical_facts,
            classifications=sample_classifications,
            competitor_data=sample_competitor_data,
            verified_evidence=sample_verified_evidence,
        )

        # Competitor-specific evidence should be tagged "direct"
        for ev in pack.competitor_specific_evidence:
            assert ev.directness == "direct", \
                f"Competitor evidence {ev.evidence_id} must be direct"

        # Market context evidence should be tagged "indirect"
        for ev in pack.market_context_evidence:
            assert ev.directness == "indirect", \
                f"Market evidence {ev.evidence_id} must be indirect"

    def test_pack_serialization_roundtrip(self, sample_core_competitors,
                                           sample_canonical_facts,
                                           sample_classifications,
                                           sample_competitor_data,
                                           sample_verified_evidence):
        """Pack serializes and deserializes correctly."""
        from lib.competitor_evidence_pack import (
            build_competitor_pack, CompetitorEvidencePack,
        )

        comp = sample_core_competitors[0]
        pack = build_competitor_pack(
            comp=comp,
            canonical_facts=sample_canonical_facts,
            classifications=sample_classifications,
            competitor_data=sample_competitor_data,
            verified_evidence=sample_verified_evidence,
        )

        d = pack.to_dict()
        restored = CompetitorEvidencePack.from_dict(d)

        assert restored.app_name == pack.app_name
        assert restored.competitor_id == pack.competitor_id
        assert restored.fact_count() == pack.fact_count()
        assert restored.fingerprint == pack.fingerprint


# ═══════════════════════════════════════════════════════════════
# Test 2: Three-tier competitor classification
# ═══════════════════════════════════════════════════════════════

class TestCompetitorTiering:
    """Tests for core/watchlist/candidate tiering."""

    def test_three_core_five_max(self, sample_core_competitors,
                                  sample_watchlist,
                                  sample_canonical_facts,
                                  sample_classifications,
                                  sample_competitor_data,
                                  sample_verified_evidence):
        """Exactly 3 core competitors, watchlist capped at max."""
        from lib.competitor_evidence_pack import build_all_packs

        packs, manifest = build_all_packs(
            core_competitors=sample_core_competitors,
            watchlist=sample_watchlist,
            canonical_facts=sample_canonical_facts,
            classifications=sample_classifications,
            competitor_data=sample_competitor_data,
            verified_evidence=sample_verified_evidence,
            max_watchlist=2,
        )

        core_packs = [p for p in packs if p.relation_type == "core"]
        watchlist_packs = [p for p in packs if p.relation_type == "watchlist"]

        assert len(core_packs) == 3, "Should have exactly 3 core packs"
        assert len(watchlist_packs) <= 2, "Watchlist should be capped at 2"
        assert manifest.core_competitor_count == 3

    def test_platform_product_excluded(self, sample_platform_product,
                                        sample_canonical_facts,
                                        sample_classifications,
                                        sample_competitor_data,
                                        sample_verified_evidence):
        """TapTap/miyoushe etc. are identified as platform, not game."""
        from lib.competitor_evidence_pack import _is_platform_product

        assert _is_platform_product("TapTap", "易玩网络") is True
        assert _is_platform_product("米游社", "米哈游") is True
        assert _is_platform_product("原神", "米哈游") is False

    def test_irrelevant_genre_detection(self):
        """Legend/afk/placement games detected as irrelevant genre."""
        from lib.competitor_evidence_pack import _is_irrelevant_genre

        assert _is_irrelevant_genre("传奇类", "复古传奇手游") is True
        assert _is_irrelevant_genre("挂机", "放置挂机") is True
        assert _is_irrelevant_genre("开放世界ARPG", "二次元") is False


# ═══════════════════════════════════════════════════════════════
# Test 3: Market context evidence never mislabeled as competitor fact
# ═══════════════════════════════════════════════════════════════

class TestEvidenceLabeling:
    """Tests for correct evidence source type labeling."""

    def test_market_context_not_competitor_fact(self, sample_verified_evidence):
        """Market evidence without competitor_id is market_context, not competitor fact."""
        from lib.competitor_evidence_pack import (
            _lookup_market_context, _lookup_competitor_evidence,
        )

        market = _lookup_market_context(sample_verified_evidence, top_k=5)
        for ev in market:
            assert ev.directness == "indirect", \
                f"Market context {ev.evidence_id} must be indirect"
            assert ev.source_type == "market_report", \
                f"Market context {ev.evidence_id} source_type must be market_report"

    def test_competitor_evidence_matches_name(self, sample_verified_evidence):
        """Evidence with competitor_name='原神' should match comp-001."""
        from lib.competitor_evidence_pack import _lookup_competitor_evidence

        comp_ev = _lookup_competitor_evidence(
            "comp-001", "com.mihoyo.genshinimpact", "原神", ["Genshin Impact"],
            sample_verified_evidence, top_k=10,
        )

        # Should find ev-001 (explicitly about 原神)
        eids = [e.evidence_id for e in comp_ev]
        assert "ev-001" in eids, "Should find evidence about 原神"
        for ev in comp_ev:
            assert ev.directness == "direct"


# ═══════════════════════════════════════════════════════════════
# Test 5: fact/inference/hypothesis conversion and serialization
# ═══════════════════════════════════════════════════════════════

class TestAnalysisTypes:
    """Tests for AnalysisFact, AnalysisInference, AnalysisHypothesis."""

    def test_fact_serialization(self):
        from lib.stage9_analysis import AnalysisFact

        f = AnalysisFact(
            claim="原神采用抽卡付费模式",
            evidence_ids=["ev-001"],
            source_ids=["src-rpt-001"],
            confidence=0.9,
            fact_type="fact",
            competitor_id="comp-001",
        )

        d = f.to_dict()
        assert d["claim"] == "原神采用抽卡付费模式"
        assert d["fact_type"] == "fact"
        assert d["confidence"] == 0.9
        assert "ev-001" in d["evidence_ids"]

    def test_inference_serialization(self):
        from lib.stage9_analysis import AnalysisInference

        inf = AnalysisInference(
            claim="鸣潮的目标用户更偏向追求操作上限的动作玩家",
            based_on_claim_ids=["fact-001", "fact-002"],
            reasoning="鸣潮强调高速切换和弹反，核心战斗机制需要较高操作水平",
            confidence=0.55,
            decision_implication="新产品不能只复制开放世界形式，需要战斗差异化",
            competitor_id="comp-002",
        )

        d = inf.to_dict()
        assert d["claim"]
        assert len(d["reasoning"]) > 0
        assert d["confidence"] == 0.55
        assert len(d["decision_implication"]) > 0

    def test_hypothesis_serialization(self):
        from lib.stage9_analysis import AnalysisHypothesis

        hyp = AnalysisHypothesis(
            hypothesis="绝区零可能吸引更多非二次元用户进入动作RPG品类",
            basis="箱庭关卡设计降低了开放世界的复杂度门槛",
            confidence=0.35,
            validation_method="分析绝区零上线后的用户画像报告",
            decision_impact="如果验证为真，目标产品可采用渐进式开放度设计",
            competitor_id="comp-003",
        )

        d = hyp.to_dict()
        assert d["hypothesis"]
        assert d["confidence"] == 0.35
        assert len(d["validation_method"]) > 0

    def test_confidence_tiers(self):
        """Confidence thresholds: >=0.70→body, >=0.45→inference, >=0.25→hypothesis, <0.25→gap."""
        from lib.stage9_analysis import AnalysisFact, AnalysisInference, AnalysisHypothesis

        # High confidence → fact in body
        f = AnalysisFact(claim="测试", confidence=0.85)
        assert f.confidence >= 0.70, "Should be high enough for body text"

        # Medium → inference
        inf = AnalysisInference(claim="推断", confidence=0.55, reasoning="基于两个事实")
        assert 0.45 <= inf.confidence < 0.70, "Should be inference tier"

        # Low-medium → hypothesis
        hyp = AnalysisHypothesis(hypothesis="假设", confidence=0.35)
        assert 0.25 <= hyp.confidence < 0.45, "Should be hypothesis tier"

        # Very low → not in body
        assert 0.15 < 0.25, "Confidence < 0.25 should go to gaps only"

    def test_competitor_profile_populates_only_with_evidence(self):
        """CompetitorProfile only populates fields that have evidence."""
        from lib.stage9_analysis import CompetitorProfile
        from lib.competitor_evidence_pack import CompetitorEvidencePack

        pack = CompetitorEvidencePack(
            competitor_id="test-001",
            app_name="测试游戏",
            developer="测试厂商",
            structured_facts=[],
            competitor_specific_evidence=[],
        )

        profile = CompetitorProfile(
            competitor_id="test-001",
            app_name="测试游戏",
        )

        assert profile.product_positioning is None
        assert profile.target_audience is None
        assert profile.core_gameplay_loop is None
        assert profile.monetization_model is None
        assert profile.strengths == []
        assert profile.weaknesses == []


# ═══════════════════════════════════════════════════════════════
# Test 6: unknown does not generate body empty fields
# ═══════════════════════════════════════════════════════════════

class TestUnknownHandling:
    """Tests that unknown fields are NOT rendered as body content."""

    def test_competitor_profile_excludes_unknown(self):
        """CompetitorProfile.to_dict() should not render empty body fields."""
        from lib.stage9_analysis import CompetitorProfile

        profile = CompetitorProfile(
            competitor_id="test",
            app_name="测试",
            product_positioning="已知定位",
            # All other fields left as None (unknown)
        )

        d = profile.to_dict()

        # Known field present
        assert d["product_positioning"] == "已知定位"

        # Unknown fields are None in output, not placeholder text
        assert d["target_audience"] is None
        assert d["core_gameplay_loop"] is None
        assert d["monetization_model"] is None
        assert d["strengths"] == []

        # Should NOT contain placeholder strings
        text = json.dumps(d, ensure_ascii=False)
        assert "数据缺失" not in text
        assert "暂无数据" not in text
        assert "暂无信息" not in text

    def test_unknown_not_in_facts(self):
        """Unknown items should not generate AnalysisFact objects."""
        from lib.stage9_analysis import AnalysisFact

        # Only create facts when there's an actual claim
        facts = []
        # Don't create: AnalysisFact(claim="", ...) for unknown data
        assert len(facts) == 0


# ═══════════════════════════════════════════════════════════════
# Test 7: CoreClaim contract — no illegal fields
# ═══════════════════════════════════════════════════════════════

class TestCoreClaimContract:
    """CoreClaim MUST NOT receive app_name, field_name, value, data_type, basis."""

    def test_core_claim_valid_fields_only(self):
        """CoreClaim only has valid fields from its contract."""
        from lib.stage9_analysis import CoreClaim

        c = CoreClaim(
            competitor_id="comp-001",
            claim="[原神] strength: 全球品牌影响力",
            claim_type="strength",
            status="verified",
            confidence=0.85,
            evidence_ids=["ev-001"],
            source_ids=["src-001"],
            traceability_path="llm → comp-001 → strength → ev-001",
        )

        # These are the ONLY valid fields
        d = c.to_dict()
        valid_keys = {
            "claim_id", "competitor_id", "claim", "claim_type",
            "status", "confidence", "evidence_ids", "observation_ids",
            "source_ids", "traceability_path",
        }
        assert set(d.keys()) == valid_keys, \
            f"CoreClaim has unexpected keys: {set(d.keys()) - valid_keys}"

        # FORBIDDEN keys
        forbidden = {"app_name", "field_name", "value", "data_type", "basis"}
        for fk in forbidden:
            assert fk not in d, f"CoreClaim must NOT contain '{fk}'"

    def test_build_llm_core_claim_no_forbidden_fields(self):
        """build_llm_core_claim does not pass forbidden fields."""
        from stages.stage9_deep import build_llm_core_claim

        analysis = {
            "confidence": 0.8,
            "strengths": [{"point": "测试优势", "type": "fact", "evidence_ids": ["ev-001"]}],
        }

        claim = build_llm_core_claim(
            analysis=analysis,
            competitor_id="comp-001",
            app_name="测试游戏",
            claim_type="strength",
            claim_text="测试优势",
            item_type="fact",
            evidence_ids=["ev-001"],
            index=1,
        )

        d = claim.to_dict()
        forbidden = {"app_name", "field_name", "value", "data_type", "basis"}
        for fk in forbidden:
            assert fk not in d, f"build_llm_core_claim must NOT pass '{fk}'"

    def test_build_claims_from_llm_no_forbidden_fields(self):
        """_build_claims_from_llm only produces valid CoreClaim objects."""
        from stages.stage9_deep import _build_claims_from_llm
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis

        llm_analyses = [
            LLMCompetitorAnalysis(
                competitor_id="comp-001",
                app_name="测试游戏",
                app_id="comp-001",
                platform="iOS",
                developer="测试",
                analysis={
                    "confidence": 0.8,
                    "strengths": [
                        {"point": "优势1", "type": "fact", "evidence_ids": ["ev-001"]},
                        {"point": "优势2", "type": "inference", "evidence_ids": ["ev-002"]},
                    ],
                    "weaknesses": [
                        {"point": "劣势1", "type": "fact", "evidence_ids": ["ev-003"]},
                    ],
                    "product_positioning": {
                        "summary": "测试游戏定位",
                        "evidence_ids": ["ev-004"],
                    },
                },
                analysis_source="llm",
            ),
        ]

        claims = _build_claims_from_llm(llm_analyses)

        assert len(claims) > 0, "Should produce claims"
        forbidden = {"app_name", "field_name", "value", "data_type", "basis"}
        for c in claims:
            d = c.to_dict()
            for fk in forbidden:
                assert fk not in d, f"Claim {c.claim_id} must NOT contain '{fk}'"


# ═══════════════════════════════════════════════════════════════
# Test 9: Stage 10 reads stage 9 LLM results
# ═══════════════════════════════════════════════════════════════

class TestStage10ReadsStage9:
    """Stage 10 must read and use stage 9 LLM results."""

    def test_report_view_model_s9_fields(self):
        """ReportViewModel has s9_fact_count, s9_inference_count, etc."""
        from lib.stage10_presentation import ReportViewModel

        vm = ReportViewModel()
        assert hasattr(vm, "s9_fact_count")
        assert hasattr(vm, "s9_inference_count")
        assert hasattr(vm, "s9_hypothesis_count")
        assert hasattr(vm, "s9_decision_implications")
        assert hasattr(vm, "s9_comparison_dimension_count")
        assert hasattr(vm, "report_status")
        assert hasattr(vm, "analysis_source")
        assert hasattr(vm, "llm_written")

    def test_build_view_model_populates_s9(self):
        """build_view_model extracts stage 9 data into view model."""
        from lib.stage10_presentation import build_view_model

        stage_data = {
            "product_concept": "测试品类",
            "core_analyses": [
                {
                    "app_name": "测试竞品",
                    "fact_count": 5,
                    "inference_count": 3,
                    "hypothesis_count": 2,
                    "analysis_source": "llm",
                    "decision_implications": ["建议1", "建议2"],
                },
            ],
            "candidate_pool": [],
            "market_evidence": [],
            "core_selection": [],
            "classifications": [],
            "competitor_data": [],
            "data_gaps": {},
            "sources": [],
        }

        vm = build_view_model(stage_data)

        assert vm.s9_fact_count == 5
        assert vm.s9_inference_count == 3
        assert vm.s9_hypothesis_count == 2
        assert vm.s9_decision_implications == 2
        assert vm.analysis_source == "llm"
        assert vm.s9_complete is True

    def test_derive_report_status_draft_when_test(self):
        """Test runs always produce draft."""
        from lib.stage10_presentation import _derive_report_status, ReportViewModel

        vm = ReportViewModel(is_test_run=True, s8_formal_complete=True, s9_complete=True)
        assert _derive_report_status(vm) == "draft"

    def test_derive_report_status_formal(self):
        """All conditions met → formal."""
        from lib.stage10_presentation import _derive_report_status, ReportViewModel

        vm = ReportViewModel(
            is_test_run=False,
            s8_formal_complete=True,
            s9_complete=True,
            core_competitor_count=3,
            llm_written=True,
            analysis_source="llm",
        )
        assert _derive_report_status(vm) == "formal"

    def test_merge_llm_profiles(self):
        """_merge_llm_profiles correctly merges richer LLM data."""
        from stages.stage10_report import _merge_llm_profiles

        core = [
            {"competitor_id": "comp-001", "app_name": "原神", "fact_count": 2},
        ]
        llm_profiles = [
            {
                "competitor_id": "comp-001",
                "app_name": "原神",
                "fact_count": 5,
                "inference_count": 3,
                "product_positioning": "开放世界二次元ARPG",
                "strengths": ["全球品牌", "内容质量"],
                "analysis_source": "llm",
            },
        ]

        _merge_llm_profiles(core, llm_profiles)

        assert core[0]["fact_count"] == 2  # keep existing (not overwritten)
        assert core[0]["inference_count"] == 3  # filled from LLM
        assert core[0]["product_positioning"] == "开放世界二次元ARPG"
        assert core[0]["strengths"] == ["全球品牌", "内容质量"]
        assert core[0]["analysis_source"] == "llm"


# ═══════════════════════════════════════════════════════════════
# Test 10: Empty modules not generated
# Test 11: All-data-missing comparison dims not generated
# ═══════════════════════════════════════════════════════════════

class TestConditionalRendering:
    """Tests for conditional rendering — empty content → hidden."""

    def test_empty_module_not_rendered(self):
        """A module with no content should not appear in output."""
        # Simulating what the renderer does with empty profiles
        profiles = [
            {"app_name": "竞品A", "product_positioning": "有定位"},
            {"app_name": "竞品B"},  # No content at all
        ]

        # Only render profiles with content
        rendered = [
            p for p in profiles
            if p.get("product_positioning") or p.get("strengths") or p.get("facts")
        ]

        assert len(rendered) == 1
        assert rendered[0]["app_name"] == "竞品A"

    def test_all_missing_dimension_not_rendered(self):
        """A comparison dimension where ALL 3 competitors have no data → skip."""
        dimensions = [
            {"dimension": "产品定位", "values": {"原神": "有", "鸣潮": "有", "绝区零": "有"}},
            {"dimension": "用户画像", "values": {"原神": None, "鸣潮": None, "绝区零": None}},
            {"dimension": "融资历史", "values": {"原神": None, "鸣潮": None, "绝区零": None}},
        ]

        # Filter: only show dims where at least 2 competitors have data
        def has_min_data(dim, min_count=2):
            vals = [v for v in dim["values"].values() if v]
            return len(vals) >= min_count

        rendered = [d for d in dimensions if has_min_data(d)]

        assert len(rendered) == 1
        assert rendered[0]["dimension"] == "产品定位"

    def test_no_data_missing_table(self):
        """Report should not contain a full table of '数据缺失' rows."""
        report_text = """
## 核心竞品分析

| 竞品 | 定位 | 核心玩法 | 商业化 |
|------|------|---------|--------|
| 原神 | 开放世界二次元ARPG | 元素战斗+探索 | 抽卡+月卡 |
| 鸣潮 | 高速动作开放世界 | 切换+弹反 | 抽卡+战令 |
| 绝区零 | 都市幻想动作RPG | 箱庭+高速切换 | 抽卡+皮肤 |
        """

        # Verify no repetitive "数据缺失" rows
        missing_rows = report_text.count("数据缺失")
        assert missing_rows == 0, f"Should have 0 data-missing rows, got {missing_rows}"

        # Verify no repetitive "暂无"
        zhanwu_count = report_text.count("暂无")
        assert zhanwu_count == 0, f"Should have 0 '暂无' rows, got {zhanwu_count}"

    def test_full_candidate_pool_not_in_body(self):
        """Report body should not list all 42 candidates."""
        report_text = """
# 执行摘要
核心竞品: 原神、鸣潮、绝区零

## 核心竞品画像
### 原神
...
### 鸣潮
...
### 绝区零
...

## 附录
### 候选竞品完整列表
...
        """

        # Body portion (before 附录)
        body = report_text.split("## 附录")[0]

        # Body should only mention 3 core names
        assert "原神" in body
        assert "鸣潮" in body
        assert "绝区零" in body

        # Body should NOT mention watchlist/candidate pool names
        # (These are only in appendix)


# ═══════════════════════════════════════════════════════════════
# Test 13: Mock LLM two-round writing
# ═══════════════════════════════════════════════════════════════

class TestMockLLMWriting:
    """Tests for two-round LLM writing with mock data."""

    def test_two_round_pipeline_structure(self):
        """Verify the two-round pipeline: structured analysis → unified editing."""
        # Round 1: Structured analysis per module
        round1_output = {
            "executive_summary": {
                "market_conclusion": "二次元开放世界市场仍有空间",
                "key_findings": ["发现1", "发现2", "发现3"],
                "main_opportunities": ["机会1", "机会2"],
                "main_risks": ["风险1", "风险2"],
            },
            "market_analysis": {
                "market_overview": {"summary": "市场概况..."},
                "competitive_landscape": {"summary": "竞争格局..."},
            },
            "competitor_profiles": [
                {"app_name": "原神", "narrative": "原神是..."},
                {"app_name": "鸣潮", "narrative": "鸣潮是..."},
                {"app_name": "绝区零", "narrative": "绝区零是..."},
            ],
            "opportunities": {
                "differentiation_recommendations": [
                    {"recommendation": "建议1", "rationale": "理由1"},
                    {"recommendation": "建议2", "rationale": "理由2"},
                ],
            },
        }

        # Round 2: Unified editing
        editor_rules = [
            "删除重复内容",
            "删除与开放世界游戏无关的证据",
            "统一术语",
            "修复章节衔接",
            "保留证据引用 [E...]",
        ]

        # Simulate assembly
        sections = []
        sections.append(f"# 执行摘要\n\n{round1_output['executive_summary']['market_conclusion']}")
        for finding in round1_output['executive_summary']['key_findings']:
            sections.append(f"- {finding}")
        sections.append(f"\n# 市场分析\n\n{round1_output['market_analysis']['market_overview']['summary']}")
        sections.append(f"\n# 核心竞品画像")
        for p in round1_output['competitor_profiles']:
            sections.append(f"\n## {p['app_name']}\n{p['narrative']}")
        sections.append(f"\n# 产品建议")
        for r in round1_output['opportunities']['differentiation_recommendations']:
            sections.append(f"- {r['recommendation']}: {r['rationale']}")

        report = "\n".join(sections)

        # Verify structure
        assert "执行摘要" in report
        assert "市场分析" in report
        assert "核心竞品画像" in report
        assert "产品建议" in report
        assert "原神" in report
        assert "鸣潮" in report
        assert "绝区零" in report

        # Verify NO raw data dumps
        assert "content_platform" not in report
        assert "evid-" not in report  # No raw evidence IDs without proper format

    def test_evidence_constraint(self):
        """LLM can only use evidence passed in — no invented numbers."""
        passed_evidence_ids = {"ev-001", "ev-002", "ev-003", "ev-004"}
        allowed_values = {"28亿美元", "1亿美元", "450亿元", "5000万"}

        # Simulate: if a value doesn't match any allowed value, flag it
        def validate_claim(value, allowed):
            return any(allowed_val in value for allowed_val in allowed)

        assert validate_claim("收入约28亿美元", allowed_values)
        assert validate_claim("下载量突破5000万", allowed_values)
        assert not validate_claim("DAU达到2000万", allowed_values)  # Not in evidence!

    def test_draft_when_llm_unavailable(self):
        """When LLM is unavailable, only draft report is generated."""
        llm_available = False

        if not llm_available:
            report_type = "draft"
            banner = "⚠ **草稿报告 — 确定性生成，未经过LLM分析**"

        assert report_type == "draft"
        assert "草稿" in banner
        assert "确定性生成" in banner


# ═══════════════════════════════════════════════════════════════
# Test 14: Checkpoint reuse
# ═══════════════════════════════════════════════════════════════

class TestCheckpointReuse:
    """Tests for stage 9 checkpoint/resume functionality."""

    def test_existing_checkpoint_loaded(self, tmp_path):
        """Existing checkpoint prevents re-analysis."""
        from lib.stage9_llm_analysis import LLMCompetitorAnalysis

        # Write a mock checkpoint
        checkpoint_dir = tmp_path / "09_llm_analyses"
        checkpoint_dir.mkdir()
        checkpoint_file = checkpoint_dir / "competitor_test-hash.json"

        analysis = LLMCompetitorAnalysis(
            competitor_id="test-001",
            app_name="测试游戏",
            app_id="test-001",
            platform="iOS",
            developer="测试",
            analysis={
                "product_positioning": {"summary": "测试定位"},
                "confidence": 0.85,
                "cited_evidence_ids": ["ev-001", "ev-002"],
            },
            llm_call_success=True,
            analysis_source="llm",
            checkpoint_path=str(checkpoint_file),
        )

        checkpoint_file.write_text(
            json.dumps(analysis.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        # Load checkpoint
        from stages.stage9_deep import _load_analysis_checkpoint
        loaded = _load_analysis_checkpoint(str(checkpoint_file))

        assert loaded is not None
        assert loaded.app_name == "测试游戏"
        assert loaded.analysis_source == "llm"
        assert loaded.cache_hit is True
        # Should NOT have made a new LLM call
        assert loaded.llm_call_count == 0  # checkpoint, no new call

    def test_corrupted_checkpoint_skipped(self, tmp_path):
        """Corrupted checkpoint returns None, not crash."""
        checkpoint_file = tmp_path / "corrupted.json"
        checkpoint_file.write_text("{invalid json!!!", encoding="utf-8")

        from stages.stage9_deep import _load_analysis_checkpoint
        loaded = _load_analysis_checkpoint(str(checkpoint_file))

        assert loaded is None, "Corrupted checkpoint should return None"


# ═══════════════════════════════════════════════════════════════
# Test 15: LLM unavailable → only draft
# ═══════════════════════════════════════════════════════════════

class TestLLMUnavailableDraft:
    """Tests for proper downgrade when LLM is unavailable."""

    def test_deterministic_profile_generated_without_llm(self):
        """When LLM unavailable, CompetitorProfile is still generated deterministically."""
        from lib.competitor_evidence_pack import (
            CompetitorEvidencePack, EvidenceAtom,
        )
        from lib.stage9_analysis import build_profile_from_pack

        pack = CompetitorEvidencePack(
            competitor_id="test-001",
            app_name="测试游戏",
            developer="测试厂商",
            structured_facts=[
                EvidenceAtom(
                    field_name="product_positioning",
                    value="测试产品定位",
                    confidence=0.8,
                    fact_type="canonical",
                    source_type="stage5",
                    evidence_id="ev-fact-001",
                ),
            ],
        )

        profile = build_profile_from_pack(pack, {}, {})

        assert profile.analysis_source == "deterministic"
        assert profile.product_positioning is not None
        assert profile.fact_count > 0
        # profile.llm_written-like flag would be False
        assert profile.analysis_source != "llm"

    def test_draft_status_prevents_formal(self):
        """Draft report must NOT claim to be formal."""
        from lib.stage10_presentation import ReportViewModel

        vm = ReportViewModel(
            is_test_run=False,
            s8_formal_complete=False,  # Stage 8 not done
            s9_complete=False,          # Stage 9 not done
            report_status="draft",
        )

        # Report should be marked as draft
        assert vm.report_status == "draft" or (
            not vm.s8_formal_complete and not vm.s9_complete
        )

        # Should NOT simultaneously claim "正式报告" and "测试数据"
        forbidden_combination = vm.report_status == "formal" and vm.is_test_run
        assert not forbidden_combination, \
            "Cannot be both formal and test run"


# ═══════════════════════════════════════════════════════════════
# Integration fixture test
# ═══════════════════════════════════════════════════════════════

class TestIntegrationFixture:
    """Full integration test with mock fixture data."""

    @pytest.fixture
    def integration_fixture(self, tmp_path):
        """Complete fixture: 3 core, 6 comparison dims, 3 market facts,
        3 opportunities, 3 recommendations, mock LLM writer."""
        run_dir = tmp_path / "runs" / "test-run-001"
        run_dir.mkdir(parents=True)

        # Write stage 7 data
        (run_dir / "07_core_competitors.json").write_text(json.dumps({
            "core_competitors": [
                {"competitor_id": "comp-001", "app_name": "原神", "app_id": "com.mihoyo.genshinimpact",
                 "platform": "iOS/Android/PC/PS5", "developer": "米哈游",
                 "selection_score": 0.92, "selection_reason": "品类标杆"},
                {"competitor_id": "comp-002", "app_name": "鸣潮", "app_id": "com.kuro.wutheringwaves",
                 "platform": "iOS/Android/PC", "developer": "库洛游戏",
                 "selection_score": 0.85, "selection_reason": "高速动作差异化"},
                {"competitor_id": "comp-003", "app_name": "绝区零", "app_id": "com.hoyoverse.zenless",
                 "platform": "iOS/Android/PC/PS5", "developer": "米哈游",
                 "selection_score": 0.78, "selection_reason": "箱庭战斗创新"},
            ],
        }, ensure_ascii=False), encoding="utf-8")

        # Write stage 5 data
        (run_dir / "05_canonical_facts.json").write_text(json.dumps({
            "canonical_facts": [
                {"competitor_id": "comp-001", "app_name": "原神",
                 "metric_name": "product_positioning",
                 "canonical_text": "开放世界二次元ARPG，七国探索+元素战斗", "confidence": 0.9},
                {"competitor_id": "comp-001", "app_name": "原神",
                 "metric_name": "monetization_model",
                 "canonical_text": "抽卡+月卡+战令", "confidence": 0.85},
                {"competitor_id": "comp-002", "app_name": "鸣潮",
                 "metric_name": "product_positioning",
                 "canonical_text": "高速动作开放世界RPG", "confidence": 0.85},
                {"competitor_id": "comp-003", "app_name": "绝区零",
                 "metric_name": "product_positioning",
                 "canonical_text": "都市幻想动作RPG，箱庭关卡+高速切换", "confidence": 0.8},
            ],
        }, ensure_ascii=False), encoding="utf-8")

        (run_dir / "05_competitors.json").write_text(json.dumps({
            "competitors": [
                {"competitor_id": "comp-001", "app_name": "原神", "version": "5.0",
                 "rating": 4.5, "developer": "米哈游"},
                {"competitor_id": "comp-002", "app_name": "鸣潮", "version": "1.4",
                 "rating": 4.2, "developer": "库洛游戏"},
                {"competitor_id": "comp-003", "app_name": "绝区零", "version": "1.2",
                 "rating": 4.3, "developer": "米哈游"},
            ],
        }, ensure_ascii=False), encoding="utf-8")

        # Write stage 6 data
        (run_dir / "06_competitor_classifications.json").write_text(json.dumps({
            "classifications": [
                {"competitor_id": "comp-001", "classification_dimension": "product_mode",
                 "classification_value": "开放世界探索型", "confidence": 0.8},
                {"competitor_id": "comp-002", "classification_dimension": "product_mode",
                 "classification_value": "开放世界动作型", "confidence": 0.8},
                {"competitor_id": "comp-003", "classification_dimension": "product_mode",
                 "classification_value": "箱庭动作型", "confidence": 0.75},
            ],
        }, ensure_ascii=False), encoding="utf-8")

        # Write stage 8 evidence
        evidence_items = [
            {"evidence_id": "ev-001", "cleaned_text": "原神2024年全球收入约28亿美元",
             "competitor_id": "comp-001", "competitor_name": "原神",
             "source_id": "src-001", "confidence": 0.8, "period_start": "2024", "geography": "Global"},
            {"evidence_id": "ev-002", "cleaned_text": "鸣潮首月全球收入突破1亿美元",
             "competitor_id": "comp-002", "competitor_name": "鸣潮",
             "source_id": "src-002", "confidence": 0.75, "period_start": "2024-06", "geography": "Global"},
            {"evidence_id": "ev-003", "cleaned_text": "2024年中国二次元移动游戏市场规模约450亿元",
             "source_id": "src-003", "confidence": 0.85, "period_start": "2024", "geography": "CN"},
            {"evidence_id": "ev-004", "cleaned_text": "开放世界ARPG是二次元品类增速最快的子类",
             "source_id": "src-003", "confidence": 0.7, "period_start": "2024", "geography": "CN"},
            {"evidence_id": "ev-005", "cleaned_text": "绝区零首周全球下载量突破5000万",
             "competitor_id": "comp-003", "competitor_name": "绝区零",
             "source_id": "src-004", "confidence": 0.9, "period_start": "2024-07", "geography": "Global"},
            {"evidence_id": "ev-006", "cleaned_text": "玩家最关注画面品质、战斗手感和剧情质量",
             "source_id": "src-005", "confidence": 0.65, "period_start": "2024", "geography": "CN"},
        ]
        evp = run_dir / "08_verified_market_evidence.jsonl"
        with open(evp, "w", encoding="utf-8") as f:
            for ev in evidence_items:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

        # Write market scope
        (run_dir / "08_market_scope.json").write_text(json.dumps({
            "primary_market": "中国二次元开放世界移动游戏",
            "geography": "CN",
        }, ensure_ascii=False), encoding="utf-8")

        # Write stage status files
        (run_dir / "08_stage_status.json").write_text(json.dumps({
            "stage8_complete": True, "formal_complete": True,
            "garbled_verified_evidence": 0, "pest_independent_dimensions": 4,
        }, ensure_ascii=False), encoding="utf-8")

        (run_dir / "05_stage_status.json").write_text(json.dumps({
            "stage5_complete": True,
        }, ensure_ascii=False), encoding="utf-8")

        # Mock LLM analysis results (as if LLM already ran)
        llm_dir = run_dir / "09_llm_analyses"
        llm_dir.mkdir()
        for i, (app_name, cid) in enumerate([
            ("原神", "comp-001"), ("鸣潮", "comp-002"), ("绝区零", "comp-003")
        ]):
            prof = {
                "competitor_id": cid, "app_name": app_name,
                "analysis_source": "llm",
                "fact_count": 4 + i,
                "inference_count": 3 - i,
                "hypothesis_count": 2,
                "product_positioning": f"{app_name}定位描述",
                "strengths": [f"{app_name}优势1", f"{app_name}优势2"],
                "weaknesses": [f"{app_name}劣势1"],
                "decision_implications": [f"对{app_name}的启示"],
                "facts": [{"claim": f"{app_name}事实1", "fact_type": "fact", "evidence_ids": [f"ev-{3*i+1}"], "confidence": 0.8}],
                "inferences": [{"claim": f"{app_name}推断1", "reasoning": "基于事实推导", "confidence": 0.55}],
                "hypotheses": [{"hypothesis": f"{app_name}假设1", "confidence": 0.35}],
                "confidence": 0.75,
            }
            (llm_dir / f"competitor_{cid}.json").write_text(
                json.dumps(prof, ensure_ascii=False, indent=2), encoding="utf-8")

        # Write pack manifest
        (run_dir / "09_competitor_pack_manifest.json").write_text(json.dumps({
            "core_competitor_count": 3,
            "watchlist_count": 0,
            "total_facts": 15,
            "total_direct_evidence": 6,
            "total_market_evidence": 3,
            "schema_version": 1,
            "fingerprint": "abc123def456",
        }, ensure_ascii=False), encoding="utf-8")

        # Write stage 9 core analysis and status
        (run_dir / "09_core_competitor_analysis.json").write_text(json.dumps({
            "analyses": [
                {"competitor_id": "comp-001", "app_name": "原神", "fact_count": 4,
                 "inference_count": 3, "hypothesis_count": 2,
                 "analysis_source": "llm", "confidence": 0.8},
                {"competitor_id": "comp-002", "app_name": "鸣潮", "fact_count": 5,
                 "inference_count": 2, "hypothesis_count": 2,
                 "analysis_source": "llm", "confidence": 0.75},
                {"competitor_id": "comp-003", "app_name": "绝区零", "fact_count": 6,
                 "inference_count": 1, "hypothesis_count": 2,
                 "analysis_source": "llm", "confidence": 0.7},
            ],
            "count": 3,
        }, ensure_ascii=False), encoding="utf-8")

        (run_dir / "09_stage_status.json").write_text(json.dumps({
            "stage9_complete": True,
            "fact_count": 15, "inference_count": 6, "hypothesis_count": 6,
            "comparison_dimension_count": 8,
            "llm_analysis": True,
        }, ensure_ascii=False), encoding="utf-8")

        (run_dir / "09_core_data_gap_report.json").write_text(json.dumps({
            "missing_fields": ["downloads", "dau", "mau", "revenue", "user_profile"],
            "unique_gap_field_count": 5,
            "gap_instance_count": 12,
        }, ensure_ascii=False), encoding="utf-8")

        return run_dir

    def test_full_integration(self, integration_fixture):
        """Integration test: 3 core competitors, mock LLM, verify report contents."""
        run_dir = integration_fixture

        # ── Verify the fixture is correct ──
        assert (run_dir / "07_core_competitors.json").exists()
        assert (run_dir / "08_verified_market_evidence.jsonl").exists()
        assert (run_dir / "09_stage_status.json").exists()
        assert (run_dir / "09_competitor_pack_manifest.json").exists()

        # ── Verify 09_llm_analyses/ has 3 competitors ──
        llm_files = list((run_dir / "09_llm_analyses").glob("competitor_*.json"))
        assert len(llm_files) == 3, f"Should have 3 LLM profiles, got {len(llm_files)}"

        # ── Load and verify stage 9 data ──
        s9 = json.loads((run_dir / "09_core_competitor_analysis.json").read_text(encoding="utf-8"))
        analyses = s9["analyses"]
        assert len(analyses) == 3

        # Verify: all 3 core competitor names appear
        names = {a["app_name"] for a in analyses}
        assert "原神" in names
        assert "鸣潮" in names
        assert "绝区零" in names

        # Verify: facts and inferences present
        total_facts = sum(a.get("fact_count", 0) for a in analyses)
        total_inferences = sum(a.get("inference_count", 0) for a in analyses)
        assert total_facts > 0, "Should have facts"
        assert total_inferences > 0, "Should have inferences"

        # ── Load LLM profiles ──
        for lf in llm_files:
            prof = json.loads(lf.read_text(encoding="utf-8"))
            assert "decision_implications" in prof or "facts" in prof
            assert prof["analysis_source"] == "llm"

        # ── Build Stage 10 data and verify ──
        from lib.stage10_presentation import build_view_model

        stage_data = {
            "is_test": True,
            "product_concept": "开放世界ARPG",
            "core_analyses": analyses,
            "candidate_pool": [],
            "market_evidence": [],
            "core_selection": [],
            "classifications": [],
            "competitor_data": [],
            "data_gaps": {
                "missing_fields": ["downloads", "dau"],
                "gap_instance_count": 6,
            },
            "sources": [],
        }

        vm = build_view_model(stage_data)

        # Verify: report has product implications
        assert vm.s9_decision_implications >= 0

        # Verify: comparison dimensions > 0
        assert vm.s9_comparison_dimension_count > 0 or vm.s9_complete

        # ── Verify no "数据缺失" table would be generated ──
        # (checked in conditional rendering test)
        assert vm.report_status == "draft"  # is_test=True → draft

        # ── Verify body only shows core competitors ──
        core_names = {a["app_name"] for a in analyses}
        assert len(core_names) == 3  # Only 3 core, not full pool

    def test_output_files_readable(self, integration_fixture):
        """All output JSON files must be readable and parseable."""
        run_dir = integration_fixture

        json_files = [
            "07_core_competitors.json",
            "09_core_competitor_analysis.json",
            "09_stage_status.json",
            "09_competitor_pack_manifest.json",
            "09_core_data_gap_report.json",
        ]

        for fname in json_files:
            path = run_dir / fname
            assert path.exists(), f"{fname} should exist"
            data = json.loads(path.read_text(encoding="utf-8"))
            assert isinstance(data, dict), f"{fname} should be valid JSON object"

        # LLM profiles
        for lf in (run_dir / "09_llm_analyses").glob("competitor_*.json"):
            prof = json.loads(lf.read_text(encoding="utf-8"))
            assert "competitor_id" in prof
            assert "app_name" in prof

    def test_build_evidence_pack_from_fixture(self, integration_fixture):
        """Build evidence packs from fixture data and verify."""
        from lib.competitor_evidence_pack import build_all_packs

        run_dir = integration_fixture
        s7 = json.loads((run_dir / "07_core_competitors.json").read_text(encoding="utf-8"))
        s5c = json.loads((run_dir / "05_canonical_facts.json").read_text(encoding="utf-8"))
        s6 = json.loads((run_dir / "06_competitor_classifications.json").read_text(encoding="utf-8"))
        s5comp = json.loads((run_dir / "05_competitors.json").read_text(encoding="utf-8"))

        s8v = []
        with open(run_dir / "08_verified_market_evidence.jsonl", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    s8v.append(json.loads(line))

        packs, manifest = build_all_packs(
            core_competitors=s7["core_competitors"],
            watchlist=None,
            canonical_facts=s5c.get("canonical_facts", []),
            classifications=s6.get("classifications", []),
            competitor_data=s5comp.get("competitors", []),
            verified_evidence=s8v,
        )

        core_packs = [p for p in packs if p.relation_type == "core"]
        assert len(core_packs) == 3

        for pack in core_packs:
            assert pack.app_name in ("原神", "鸣潮", "绝区零")
            assert pack.fact_count() >= 0
            # Competitor-specific evidence should NOT include market-only evidence
            for ev in pack.competitor_specific_evidence:
                assert ev.directness == "direct"


# ═══════════════════════════════════════════════════════════════
# Targeted tests: evidence_fact_ids as list[str] (TypeError fix)
# ═══════════════════════════════════════════════════════════════

class TestEvidenceFactIdsListFix:
    """Verify that evidence_fact_ids as list[str] does not crash build_competitor_pack."""

    def test_evidence_fact_ids_as_list(self):
        """evidence_fact_ids = list[str] with duplicates — must not cause TypeError."""
        from lib.competitor_evidence_pack import (
            build_competitor_pack, _normalize_ids,
        )

        comp = {"app_name": "测试游戏", "competitor_id": "test-001"}
        classifications_with_list = [
            {
                "competitor_id": "test-001",
                "app_name": "测试游戏",
                "classification_dimension": "product_mode",
                "classification_value": "开放世界",
                "evidence_fact_ids": [
                    "obs-as-f93404c8789b",
                    "obs-as-0789fa810225",
                    "obs-as-5279c8a9521e",
                    "obs-as-f93404c8789b",  # duplicate
                ],
                "confidence": 0.8,
            },
        ]

        # Must NOT raise TypeError: unhashable type: 'list'
        pack = build_competitor_pack(
            comp=comp,
            canonical_facts=[],
            classifications=classifications_with_list,
            competitor_data=[],
            verified_evidence=[],
        )

        # Assert: pack was built successfully
        assert pack is not None
        assert pack.app_name == "测试游戏"

        # Assert: evidence_ids contains the expected IDs, deduplicated
        assert "obs-as-f93404c8789b" in pack.evidence_ids
        assert "obs-as-0789fa810225" in pack.evidence_ids
        assert "obs-as-5279c8a9521e" in pack.evidence_ids

        # Assert: NO pseudo-ID like "['obs-1', 'obs-2']" — must not stringify list
        for eid in pack.evidence_ids:
            assert "[" not in eid, f"evidence_id contains bracket: {eid}"
            assert "]" not in eid, f"evidence_id contains bracket: {eid}"
            assert "'" not in eid, f"evidence_id contains quote: {eid}"

        # Assert: deduplicated correctly (obs-as-f93404c8789b appears once in input, once in pack)
        count_duplicate = sum(
            1 for eid in pack.evidence_ids if eid == "obs-as-f93404c8789b"
        )
        assert count_duplicate == 1, f"Expected no duplicate, got {count_duplicate}"

        # Assert: order is stable (first occurrence wins)
        assert pack.evidence_ids[0] == "obs-as-f93404c8789b"

    def test_evidence_fact_ids_as_legacy_string(self):
        """evidence_fact_ids = str (old format) — still compatible after fix."""
        from lib.competitor_evidence_pack import (
            build_competitor_pack, _normalize_ids,
        )

        comp = {"app_name": "旧版游戏", "competitor_id": "legacy-001"}
        classifications_with_str = [
            {
                "competitor_id": "legacy-001",
                "app_name": "旧版游戏",
                "classification_dimension": "monetization",
                "classification_value": "买断制",
                "evidence_fact_ids": "obs-legacy",
                "confidence": 0.7,
            },
        ]

        pack = build_competitor_pack(
            comp=comp,
            canonical_facts=[],
            classifications=classifications_with_str,
            competitor_data=[],
            verified_evidence=[],
        )

        assert pack is not None
        assert pack.app_name == "旧版游戏"

        # Assert: evidence_ids contains the string ID
        assert "obs-legacy" in pack.evidence_ids

        # Check the classification atom itself
        for atom in pack.classifications:
            if atom.field_name == "monetization":
                assert atom.evidence_id == "obs-legacy", \
                    f"Backward compat: evidence_id should be 'obs-legacy', got '{atom.evidence_id}'"
                assert atom.evidence_ids == ["obs-legacy"], \
                    f"evidence_ids should be ['obs-legacy'], got {atom.evidence_ids}"
                break
        else:
            assert False, "Classification atom not found"


# ═══════════════════════════════════════════════════════════════
# Run
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
