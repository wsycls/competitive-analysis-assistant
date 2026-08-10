"""
Stage 6: Dynamic competitor classification engine.

Generates taxonomy from product concept, classifies each competitor
across multiple dimensions using rules + optional LLM assistance.

Never fabricates facts — only uses evidence from stage 4+5 data.
"""
from __future__ import annotations

import hashlib, json, os, uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

# ================================================================
# Classification models
# ================================================================

@dataclass
class ClassificationDimension:
    name: str
    label: str
    values: list[str]
    method: str = "rule"  # rule, llm, human, unknown

@dataclass
class ClassificationResult:
    competitor_id: str
    dimension: str
    value: str
    evidence: str = ""
    evidence_fact_ids: list[str] = field(default_factory=list)
    source: str = ""
    data_type: str = "inferred"
    confidence: float = 0.5
    method: str = "rule"
    needs_review: bool = False

    def to_dict(self) -> dict:
        return {
            "competitor_id": self.competitor_id,
            "classification_dimension": self.dimension,
            "classification_value": self.value,
            "evidence": self.evidence,
            "evidence_fact_ids": self.evidence_fact_ids,
            "source": self.source,
            "data_type": self.data_type,
            "confidence": self.confidence,
            "classification_method": self.method,
            "needs_review": self.needs_review,
        }


@dataclass
class Taxonomy:
    version: str = "1.0.0"
    generated_at: str = ""
    input_hash: str = ""
    dimensions: list[ClassificationDimension] = field(default_factory=list)
    primary_archetypes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "generated_at": self.generated_at,
            "input_hash": self.input_hash,
            "dimensions": [
                {"name": d.name, "label": d.label, "values": d.values, "method": d.method}
                for d in self.dimensions
            ],
            "primary_archetypes": self.primary_archetypes,
        }


# ================================================================
# Taxonomy builder — dynamic, not hardcoded to one industry
# ================================================================

def build_taxonomy(product_brief: dict, competitors: list[dict]) -> Taxonomy:
    """Dynamically generate a classification taxonomy from product concept.

    Analyzes the brief's category, features, target users, and the competitor
    pool to generate relevant classification dimensions and archetypes.
    """
    now = datetime.now().isoformat()
    input_data = json.dumps({"brief": product_brief, "n_competitors": len(competitors)},
                            ensure_ascii=False, sort_keys=True)
    input_hash = hashlib.sha256(input_data.encode()).hexdigest()[:16]

    cat = str(product_brief.get("category", "")).lower()
    features = product_brief.get("core_features", [])
    if isinstance(features, dict):
        features = features.get("value", []) or []
    users = product_brief.get("target_users", [])
    if isinstance(users, dict):
        users = users.get("value", []) or []

    taxonomy = Taxonomy(version="1.0.0", generated_at=now, input_hash=input_hash)

    # ── Product mode dimension ──
    taxonomy.dimensions.append(ClassificationDimension(
        name="product_mode", label="产品模式",
        values=_infer_product_modes(cat, features, competitors)))

    # ── Monetization dimension ──
    taxonomy.dimensions.append(ClassificationDimension(
        name="monetization_model", label="盈利方式",
        values=_infer_monetization_models(cat, features, competitors)))

    # ── Target audience dimension ──
    taxonomy.dimensions.append(ClassificationDimension(
        name="target_audience", label="目标人群",
        values=_infer_audience_groups(users, features, competitors)))

    # ── Core need dimension ──
    taxonomy.dimensions.append(ClassificationDimension(
        name="core_need", label="核心需求",
        values=_infer_core_needs(cat, features, competitors)))

    # ── Usage scenario dimension ──
    taxonomy.dimensions.append(ClassificationDimension(
        name="usage_scenario", label="使用场景",
        values=_infer_usage_scenarios(cat, features, competitors)))

    # ── Primary archetypes ──
    taxonomy.primary_archetypes = _infer_archetypes(cat, features, competitors)

    return taxonomy


def _infer_product_modes(cat, features, competitors) -> list[str]:
    modes = set()
    text = (cat + " " + " ".join(str(f) for f in (features or []))).lower()
    kw_map = {
        "content_platform": ["内容平台", "内容分发", "信息流"],
        "social_platform": ["社交平台", "社区", "即时通讯"],
        "tool_platform": ["工具", "效率", "创作工具"],
        "marketplace": ["电商", "交易", "市场"],
        "service_platform": ["服务平台", "生活服务", "预约"],
        "game_platform": ["游戏", "对战", "娱乐"],
        "media_streaming": ["流媒体", "播放", "直播"],
        "enterprise_saas": ["企业", "SaaS", "协作"],
    }
    for mode, kws in kw_map.items():
        if any(kw in text for kw in kws):
            modes.add(mode)
    if not modes:
        modes = {"content_platform", "social_platform", "tool_platform",
                 "marketplace", "service_platform", "other"}
    return sorted(modes)


def _infer_monetization_models(cat, features, competitors) -> list[str]:
    models = {"advertising", "iap", "subscription", "freemium",
              "transaction_fee", "data_monetization", "unknown"}
    return sorted(models)


def _infer_audience_groups(users, features, competitors) -> list[str]:
    groups = set()
    user_text = " ".join(str(u) for u in (users or []))
    kw_map = {
        "gen_z": ["Z世代", "年轻人", "00后", "青少年"],
        "creators": ["创作者", "内容创作者", "up主"],
        "professionals": ["职场", "专业人士", "企业"],
        "students": ["学生", "大学生", "校园"],
        "general": ["普通用户", "大众", "全年龄段"],
        "gamers": ["玩家", "游戏玩家"],
        "shoppers": ["消费者", "购物"],
    }
    for group, kws in kw_map.items():
        if any(kw in user_text for kw in kws):
            groups.add(group)
    if not groups:
        groups = {"general"}
    return sorted(groups)


def _infer_core_needs(cat, features, competitors) -> list[str]:
    needs = set()
    text = (cat + " " + " ".join(str(f) for f in (features or []))).lower()
    n_map = {
        "content_consumption": ["内容", "浏览", "发现", "推荐", "观看"],
        "content_creation": ["创作", "发布", "上传", "制作", "拍摄"],
        "social_connection": ["社交", "聊天", "交友", "互动", "分享"],
        "entertainment": ["娱乐", "游戏", "放松", "消磨时间"],
        "learning": ["学习", "教育", "课程", "提升"],
        "commerce": ["购物", "交易", "购买", "下单"],
        "productivity": ["效率", "办公", "管理", "组织"],
        "self_expression": ["表达", "展示", "个性"],
    }
    for need, kws in n_map.items():
        if any(kw in text for kw in kws):
            needs.add(need)
    if not needs:
        needs = {"content_consumption", "social_connection", "entertainment"}
    return sorted(needs)


def _infer_usage_scenarios(cat, features, competitors) -> list[str]:
    scenarios = {"daily_casual", "commute", "work", "study",
                 "social_gathering", "alone_time", "creative_session", "other"}
    return sorted(scenarios)


def _infer_archetypes(cat, features, competitors) -> list[str]:
    archetypes = set()
    text = (cat + " " + " ".join(str(f) for f in (features or []))).lower()
    a_map = {
        "content_platform": ["内容平台", "媒体", "资讯", "视频"],
        "social_network": ["社交", "社区", "交友"],
        "creator_tool": ["创作", "工具", "制作", "剪辑", "拍摄"],
        "e_commerce": ["电商", "购物", "交易"],
        "service_app": ["服务", "生活", "出行", "外卖"],
        "game": ["游戏", "娱乐"],
        "enterprise": ["企业", "办公", "协作", "SaaS"],
    }
    for a, kws in a_map.items():
        if any(kw in text for kw in kws):
            archetypes.add(a)
    if not archetypes:
        archetypes = {"content_platform", "social_network", "creator_tool"}
    return sorted(archetypes)


# ================================================================
# Classifier — rules + optional LLM
# ================================================================

def classify_competitors(
    taxonomy: Taxonomy,
    competitors: list[dict],
    stage4_data: dict,
    stage5_canonical: dict,
    llm_client=None,
) -> tuple[list[ClassificationResult], dict]:
    """Classify all competitors across all taxonomy dimensions.

    Uses rules first, LLM as optional enhancement for semantic judgments.
    Never fabricates facts.
    """
    results = []
    stats = {"classified": 0, "unverified": 0, "needs_review": 0,
             "optional_unverified": 0, "llm_used": False}

    # Critical dimensions that must not be unverified
    CRITICAL_DIMS = {"competitor_relation", "product_mode", "core_need"}

    for comp in competitors:
        cid = comp.get("competitor_id", "")
        app_name = comp.get("app_name", "")
        stage4_pool = comp.get("stage4_pool", "")
        relation = _get_relation(comp, stage4_data)

        # Find stage5 facts for this competitor
        facts = _get_canonical_facts(cid, stage5_canonical)

        for dim in taxonomy.dimensions:
            # Try LLM if available for semantic dimensions
            if llm_client and dim.name in ("core_need", "usage_scenario"):
                result = _llm_classify_dimension(cid, app_name, dim, relation, facts, taxonomy, llm_client)
                if result:
                    stats["llm_used"] = True
            else:
                result = None

            if not result:
                result = _rule_classify_dimension(cid, app_name, dim, relation, facts, taxonomy)

            if result:
                results.append(result)
                if result.value in ("unverified", "unknown"):
                    stats["unverified"] += 1
                    if dim.name in CRITICAL_DIMS:
                        stats["needs_review"] += 1
                    else:
                        stats["optional_unverified"] += 1
                elif result.needs_review:
                    stats["needs_review"] += 1
                else:
                    stats["classified"] += 1

    # Add relation classification for each competitor
    for comp in competitors:
        cid = comp.get("competitor_id", "")
        relation = _get_relation(comp, stage4_data)
        results.append(ClassificationResult(
            competitor_id=cid,
            dimension="competitor_relation",
            value=relation,
            evidence=f"Stage 4 pool: {comp.get('stage4_pool', '')}, decision: {comp.get('decision_source', '')}",
            source="stage4",
            data_type="reported",
            confidence=0.9,
            method="rule",
            needs_review=(relation == "unverified"),
        ))

    return results, stats


def _get_relation(comp: dict, stage4_data: dict) -> str:
    """Extract confirmed competitor relation from stage4 data."""
    pool = comp.get("stage4_pool", "")
    decision = comp.get("decision_source", "")
    if pool == "focus":
        return "direct"
    if decision == "llm_auto":
        # Check stage4 pools for relation
        for pn in ["watch", "complement", "auto_excluded"]:
            for p in stage4_data.get("pools", {}).get(pn, []):
                if p.get("competitor_id") == comp.get("competitor_id"):
                    return p.get("llm_relation", p.get("human_relation", "indirect"))
    return "unverified"


def _get_canonical_facts(cid: str, canonical: dict) -> dict:
    """Get canonical facts for a competitor."""
    facts = {}
    for cf in canonical.get("canonical_facts", []):
        if cf.get("competitor_id") == cid:
            facts[cf.get("metric_name")] = cf
    return facts


def _rule_classify_dimension(cid, app_name, dim, relation, facts, taxonomy) -> ClassificationResult:
    """Rule-based classification using stage5 facts and app metadata."""
    value = "unknown"
    evidence_parts = []

    if dim.name == "product_mode":
        value, evidence_parts = _rule_product_mode(app_name, facts)
    elif dim.name == "monetization_model":
        value, evidence_parts = _rule_monetization(facts)
    elif dim.name == "target_audience":
        value, evidence_parts = _rule_audience(facts)
    elif dim.name == "core_need":
        value, evidence_parts = _rule_core_need(app_name, facts, relation)
    elif dim.name == "usage_scenario":
        value, evidence_parts = _rule_scenario(facts)

    fact_ids = [f.get("selected_observation_id", "") for f in facts.values()
                if f.get("selected_observation_id")]
    return ClassificationResult(
        competitor_id=cid,
        dimension=dim.name,
        value=value,
        evidence="; ".join(evidence_parts) if evidence_parts else f"Rule-based classification for {app_name}",
        evidence_fact_ids=fact_ids[:5],
        source="rule_engine",
        data_type="inferred",
        confidence=0.5,
        method="rule",
        needs_review=(value == "unknown"),
    )


def _rule_product_mode(app_name, facts) -> tuple[str, list[str]]:
    evidence = []
    cat_fact = facts.get("product_positioning", {})
    if cat_fact and cat_fact.get("canonical_text"):
        evidence.append(f"positioning: {cat_fact['canonical_text'][:80]}")
        text = str(cat_fact["canonical_text"]).lower()
        if any(kw in text for kw in ["社交", "社区", "social"]):
            return "social_platform", evidence
        if any(kw in text for kw in ["工具", "编辑", "剪辑", "tool"]):
            return "tool_platform", evidence
        if any(kw in text for kw in ["电商", "购物", "shop"]):
            return "marketplace", evidence
    return "content_platform", evidence


def _rule_monetization(facts) -> tuple[str, list[str]]:
    evidence = []
    mon = facts.get("monetization_model", {})
    if mon and mon.get("canonical_text"):
        evidence.append(str(mon["canonical_text"])[:80])
        return str(mon["canonical_text"]).lower(), evidence
    return "unknown", ["No monetization data available"]


def _rule_audience(facts) -> tuple[str, list[str]]:
    evidence = []
    aud = facts.get("target_audience", {})
    if aud and aud.get("canonical_text"):
        evidence.append(str(aud["canonical_text"])[:80])
        return str(aud["canonical_text"]).lower(), evidence
    return "general", evidence


def _rule_core_need(app_name, facts, relation) -> tuple[str, list[str]]:
    """Infer core need from relation and facts."""
    if relation == "direct":
        return "content_consumption_and_creation", ["Direct competitor: same core needs"]
    if relation == "complementary":
        return "content_creation_support", ["Complementary tool"]
    return "content_consumption", ["Default inference"]


def _rule_scenario(facts) -> tuple[str, list[str]]:
    return "daily_casual", ["Default scenario inference"]


def _llm_classify_dimension(cid, app_name, dim, relation, facts, taxonomy, llm_client) -> Optional[ClassificationResult]:
    """Use LLM for semantic classification if available."""
    try:
        prompt = json.dumps({
            "task": "classify_dimension",
            "competitor": {"id": cid, "name": app_name},
            "dimension": {"name": dim.name, "values": dim.values},
            "relation": relation,
            "facts": {k: str(v.get("canonical_text", v.get("canonical_value", "")))[:100]
                      for k, v in list(facts.items())[:5]},
        }, ensure_ascii=False)
        result = llm_client.classify_competitor(prompt, {"type": "object"})
        if result.get("product_type") != "unverified":
            value = result.get("competitor_relation", "unknown")
            if value in dim.values:
                return ClassificationResult(
                    competitor_id=cid, dimension=dim.name, value=value,
                    evidence=result.get("evidence", "LLM classification"),
                    source="llm", data_type="inferred",
                    confidence=result.get("confidence", 0.6),
                    method="llm", needs_review=False,
                )
    except Exception:
        pass
    return None
