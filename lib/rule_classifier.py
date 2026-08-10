"""
Rule-based competitor classifier — fallback when LLM is unavailable.

Classifies competitors into direct/indirect/complementary/unrelated using:
- App name normalization (strips version/event/cloud prefixes)
- Reference product matching with alias/series support
- Game feature detection (open world, ARPG, gacha, anime, etc.)
- Category matching
- Developer analysis
- Dedup by app_id before classification

Ensures: unique_products (deduped) == sum of all classifications.
No candidate left unclassified.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from lib.normalize import (
    normalize_app_name,
    normalize_app_identity,
    match_reference_product,
    detect_game_features,
    get_open_world_arpg_score,
    normalize_developer,
)


# ── Product type inference ──

PRODUCT_TYPE_KEYWORDS = {
    "game": ["游戏", "game", "手游", "网游", "电竞", "对战", "角色扮演", "RPG",
             "射击", "卡牌", "策略", "模拟", "竞技", "冒险", "动作"],
    "social_community": ["社区", "社交", "community", "social", "论坛", "讨论",
                         "圈子", "广场", "话题", "分享", "动态"],
    "content_media": ["视频", "短视频", "直播", "媒体", "内容", "资讯", "新闻",
                      "阅读", "漫画", "音频", "音乐", "video", "stream"],
    "marketplace_ecommerce": ["电商", "购物", "商城", "二手", "团购", "外卖",
                              "shop", "store", "mall", "marketplace"],
    "tool_software": ["工具", "浏览器", "输入法", "清理", "安全", "日历",
                      "笔记", "翻译", "扫描", "天气", "计算器"],
    "service_platform": ["平台", "服务", "出行", "打车", "外卖", "酒店", "旅游",
                         "教育", "医疗", "金融", "支付", "招聘"],
    "enterprise_software": ["企业", "办公", "协作", "OA", "CRM", "ERP", "管理",
                            "文档", "会议", "邮箱"],
    "hardware_ecosystem": ["硬件", "手机", "手表", "耳机", "智能", "硬件",
                           "IoT", "设备", "穿戴"],
}


# ── Known open-world ARPG competitors (beyond user refs) ──
# These are well-known games that should NOT be classified as unrelated
KNOWN_OPEN_WORLD_ARPG = {
    "燕云十六声": 0.75,
    "七日世界": 0.70,
    "幻塔": 0.80,
    "异环": 0.65,
    "二重螺旋": 0.65,
    "明日方舟：终末地": 0.70,
    "终末地": 0.70,
    "无限暖暖": 0.60,
    "斗罗大陆：猎魂世界": 0.55,
    "遗忘之海": 0.50,
    "我的起源": 0.55,
    "飘流幻境新世界": 0.40,
}


def _dedup_candidates(candidates: list[dict]) -> list[dict]:
    """Deduplicate candidates by app_id. Keep first occurrence.

    For candidates with same app_id, merge source info.
    For cloud variants, note in product_family.
    """
    seen_ids: dict[str, dict] = {}
    seen_products: dict[str, dict] = {}  # by normalized_name + developer

    for cand in candidates:
        if not isinstance(cand, dict):
            continue

        app_id = str(cand.get("app_id", cand.get("id", ""))).strip()
        platform = str(cand.get("platform", "unknown")).strip()
        app_key = f"{platform}:{app_id}" if app_id else ""

        # Dedup by app_id first
        if app_id and app_key in seen_ids:
            # Merge keywords but DON'T set _is_duplicate on original
            existing = seen_ids[app_key]
            existing.setdefault("_dup_app_ids", []).append(app_key)
            continue  # Skip duplicate, keep original

        # Build identity
        name = str(cand.get("app_name", cand.get("name", ""))).strip()
        developer = str(cand.get("developer", "")).strip()
        identity = normalize_app_identity(name, developer, app_id, platform)

        # Check product family dedup (normalized_name + normalized_developer)
        prod_key = identity["product_family_key"]
        if prod_key in seen_products:
            # Same product family — merge as cloud variant or keep first
            existing = seen_products[prod_key]
            if identity["is_cloud_variant"]:
                # Cloud variant — note it but don't double count
                existing.setdefault("_cloud_variants", []).append(cand)
                existing["_has_cloud_variant"] = True
                continue
            elif existing.get("_is_cloud"):
                # Current is the main version, replace the cloud
                seen_products[prod_key] = {
                    "_app_id": app_id,
                    "_platform": platform,
                    "_original": cand,
                    "_normalized_name": identity["normalized_name"],
                    "_is_cloud": identity["is_cloud_variant"],
                    "_product_family_key": prod_key,
                }
                continue
            # Both non-cloud — check which has more info
            if len(name) < len(existing.get("_original", {}).get("app_name", "")):
                continue  # Keep the longer name

        entry = {
            "_app_id": app_id,
            "_platform": platform,
            "_original": cand,
            "_normalized_name": identity["normalized_name"],
            "_is_cloud": identity["is_cloud_variant"],
            "_product_family_key": prod_key,
        }

        if app_id and app_key:
            seen_ids[app_key] = entry
        seen_products[prod_key] = entry

    # Return deduped list, preferring non-cloud versions
    result = []
    for entry in seen_products.values():
        if entry.get("_is_duplicate"):
            continue
        result.append(entry)

    return result


def classify_competitors_rule_based(
    candidates: list[dict],
    concept_category: str = "",
    concept_features: list[str] | None = None,
    reference_products: list[str] | None = None,
    concept_description: str = "",
) -> dict:
    """Classify all candidates using rule-based heuristics with proper normalization.

    Steps:
    1. Dedup by app_id + normalized identity
    2. Normalize app names
    3. Match reference products (with series/alias support)
    4. Detect game features for gameplay-based classification
    5. Assign competitor relation with detailed evidence
    6. Data integrity check

    Args:
        candidates: List of candidate dicts with keys:
            app_name, app_id, platform, category, developer, snippet/description
        concept_category: The product category from the brief
        concept_features: Core features from the brief
        reference_products: User-provided reference competitor names
        concept_description: Full product description

    Returns:
        {
            "direct": [...], "indirect": [...], "complementary": [...],
            "unrelated": [...], "unverified": [...],
            "stats": { ... },
            "data_integrity": { ... },
            "fallback_used": True,
            "decision_source": "rule_fallback",
        }
    """
    concept_features = concept_features or []
    reference_products = reference_products or []
    if isinstance(reference_products, dict):
        reference_products = reference_products.get("value", []) or []
    if isinstance(concept_features, dict):
        concept_features = concept_features.get("value", []) or []

    total_raw = len(candidates)

    # ── Step 1: Dedup ──
    deduped = _dedup_candidates(candidates)
    total_deduped = len(deduped)

    # ── Step 2: Classify each candidate ──
    results = {
        "direct": [],
        "indirect": [],
        "complementary": [],
        "unrelated": [],
        "unverified": [],
    }

    for entry in deduped:
        cand = entry["_original"]
        normalized_name = entry["_normalized_name"]
        is_cloud = entry["_is_cloud"]
        app_id = entry["_app_id"]
        platform = entry["_platform"]

        name = str(cand.get("app_name", cand.get("name", ""))).strip()
        category = str(cand.get("category", cand.get("app_store_category", ""))).strip()
        developer = str(cand.get("developer", "")).strip()
        description = str(cand.get("snippet", cand.get("description", ""))).strip()

        # Combine text for analysis
        text = f"{name} {normalized_name} {category} {description}".lower()

        # ── Reference product matching ──
        is_ref_match, matched_ref, ref_conf = match_reference_product(
            normalized_name, developer, reference_products
        )

        # ── Game feature detection ──
        game_features = detect_game_features(name, description, category)
        open_world_score = get_open_world_arpg_score(game_features)

        # ── Known open-world ARPG check ──
        known_score = KNOWN_OPEN_WORLD_ARPG.get(normalized_name, 0)
        known_score = max(known_score, KNOWN_OPEN_WORLD_ARPG.get(name.strip(), 0))

        # ── Product type inference ──
        cand_type = _infer_product_type(text)

        # ── Noise detection ──
        is_noise = _is_noise(name, category, cand_type)

        # ── Decision logic ──
        relation = "unrelated"
        confidence = 0.25
        matched_features = []
        mismatch_reasons = []
        evidence_parts = []

        if is_noise:
            relation = "unrelated"
            confidence = 0.15
            mismatch_reasons = ["噪声产品（工具/平台/非游戏类）"]
            evidence_parts = ["噪声检测: 非目标类别产品"]

        elif is_ref_match:
            # User explicitly mentioned this product as a reference
            relation = "direct"
            confidence = min(0.90, max(0.80, ref_conf))
            matched_features = [f"用户明确参照产品: {matched_ref}"]
            if normalized_name != name.strip():
                evidence_parts = [
                    f"规范化名称: {name.strip()} → {normalized_name}",
                    f"匹配用户参照产品: {matched_ref} (置信度 {ref_conf:.0%})"
                ]
            else:
                evidence_parts = [
                    f"匹配用户参照产品: {matched_ref} (置信度 {ref_conf:.0%})"
                ]
            if is_cloud:
                evidence_parts.append("云游戏版本，归入同一产品家族")

        elif cand_type == "game" and game_features.get("is_game"):
            # Game product — classify by similarity to open-world ARPG

            if open_world_score >= 0.55:
                # High similarity to open-world ARPG
                relation = "direct"
                confidence = 0.70
                matched_features = _build_game_matched_features(game_features)
                evidence_parts = [f"开放世界ARPG特征匹配 (得分 {open_world_score:.2f})"]
                evidence_parts.extend([f"特征: {f}" for f in matched_features[:3]])

            elif open_world_score >= 0.40:
                # Medium similarity
                relation = "indirect"
                confidence = 0.55
                matched_features = _build_game_matched_features(game_features)
                evidence_parts = [f"部分开放世界ARPG特征 (得分 {open_world_score:.2f})"]
                mismatch_reasons = ["玩法或品类与参照产品存在差异"]

            elif known_score >= 0.60:
                # Known open-world ARPG but feature detection missed it
                relation = "indirect"
                confidence = known_score
                matched_features = ["已知开放世界/ARPG产品"]
                evidence_parts = [f"已知竞品: {normalized_name} (置信度 {known_score:.0%})"]

            elif game_features.get("is_racing") or game_features.get("is_crime_mafia"):
                # Racing or crime games — unrelated to open-world ARPG
                relation = "unrelated"
                confidence = 0.20
                mismatch_reasons = _build_game_mismatch(game_features)
                evidence_parts = ["游戏品类与开放世界ARPG无重叠"]

            elif known_score >= 0.40:
                # Borderline known product
                relation = "indirect"
                confidence = 0.45
                matched_features = ["可能的同类产品"]
                evidence_parts = [f"待确认竞品: {normalized_name}"]

            else:
                # Unknown game — unverified rather than unrelated
                relation = "unverified"
                confidence = 0.30
                mismatch_reasons = ["游戏产品但信息不足以判断竞品关系"]
                evidence_parts = ["需更多信息确认是否为同类开放世界ARPG"]

        elif cand_type == "social_community":
            # Social platforms — complementary or indirect
            if "游戏" in text or "game" in text or "攻略" in text or "助手" in text:
                relation = "complementary"
                confidence = 0.55
                matched_features = ["游戏社区/攻略平台"]
                evidence_parts = ["游戏相关社区或辅助工具"]
            else:
                relation = "unrelated"
                confidence = 0.20
                mismatch_reasons = ["非游戏社交平台"]
                evidence_parts = ["非目标用户群体"]

        elif cand_type == "tool_software":
            relation = "complementary" if ("游戏" in text or "game" in text) else "unrelated"
            confidence = 0.35 if relation == "complementary" else 0.15
            if relation == "complementary":
                matched_features = ["游戏辅助工具"]
                evidence_parts = ["游戏相关工具"]
            else:
                mismatch_reasons = ["非游戏工具软件"]
                evidence_parts = ["无关联工具软件"]

        elif cand_type in ("service_platform", "enterprise_software"):
            relation = "unrelated"
            confidence = 0.15
            mismatch_reasons = [f"非游戏品类 ({cand_type})"]
            evidence_parts = ["产品类型与目标不匹配"]

        else:
            relation = "unverified"
            confidence = 0.20
            mismatch_reasons = ["无法确定产品类型和竞品关系"]
            evidence_parts = ["产品信息不完整"]

        # ── Build entry ──
        entry_result = {
            "app_name": name,
            "app_id": app_id,
            "platform": platform,
            "developer": developer,
            "category": category,
            "normalized_name": normalized_name,
            "original_name": name,
            "is_cloud_variant": is_cloud,
            "competitor_relation": relation,
            "product_type": cand_type,
            "relevance_score": max(0.10, confidence),
            "confidence": confidence,
            "decision_source": "rule_fallback",
            "matched_features": matched_features,
            "mismatch_reasons": mismatch_reasons,
            "evidence": f"规则分类: {'; '.join(evidence_parts)}" if evidence_parts else "规则分类: 综合特征判断",
            "needs_human_review": relation in ("unverified",) or confidence < 0.40,
            "product_family": entry["_product_family_key"],
            "has_cloud_variant": entry.get("_has_cloud_variant", False),
            "open_world_arpg_score": round(open_world_score, 3),
            "game_features_detected": {k: v for k, v in game_features.items() if v},
        }

        results[relation].append(entry_result)

    # ── Data integrity check ──
    total_classified = sum(len(results[k]) for k in results)

    # For stats, report both raw and deduped counts
    duplicate_count = total_raw - total_deduped

    stats = {
        "total_raw": total_raw,
        "total_deduped": total_deduped,
        "duplicates_removed": duplicate_count,
        "classified": total_classified,
        "direct": len(results["direct"]),
        "indirect": len(results["indirect"]),
        "complementary": len(results["complementary"]),
        "unrelated": len(results["unrelated"]),
        "unverified": len(results["unverified"]),
        "fallback_used": True,
        "decision_source": "rule_fallback",
    }

    return {
        **results,
        "stats": stats,
        "data_integrity": {
            "check": "unique_products == direct + indirect + complementary + unrelated + unverified",
            "unique_products": total_deduped,
            "sum": total_classified,
            "passed": total_deduped == total_classified,
            "raw_total": total_raw,
            "duplicates_removed": duplicate_count,
        },
        "fallback_used": True,
        "decision_source": "rule_fallback",
    }


def _infer_product_type(text: str) -> str:
    """Infer product type from text using keyword matching."""
    scores = {}
    for ptype, keywords in PRODUCT_TYPE_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw.lower() in text)
        if score > 0:
            scores[ptype] = score
    if not scores:
        return "other"
    return max(scores, key=scores.get)


def _is_noise(name: str, category: str, cand_type: str) -> bool:
    """Detect noise products that are clearly unrelated."""
    name_lower = name.lower()
    cat_lower = category.lower()

    # Non-game categories that are clearly noise
    noise_categories = {
        "utilities", "developer tools", "travel", "lifestyle",
        "business", "finance", "health & fitness", "medical",
        "navigation", "weather", "productivity",
    }

    if cat_lower in noise_categories and cand_type not in ("game", "social_community"):
        return True

    # Explicit noise keywords
    noise_keywords = [
        "商标注册", "二维码生成", "软著", "著作权",
        "保险", "展业", "获客",
        "旅遊", "酒店", "机票",
        "输入法", "壁纸", "手电筒", "清理大师",
    ]

    for nk in noise_keywords:
        if nk in name_lower:
            return True

    return False


def _build_game_matched_features(features: dict) -> list[str]:
    """Build human-readable matched feature list from detected features."""
    matched = []
    if features.get("is_open_world"):
        matched.append("开放世界")
    if features.get("is_arpg"):
        matched.append("动作角色扮演(ARPG)")
    if features.get("has_gacha"):
        matched.append("抽卡/内购系统")
    if features.get("is_anime_style"):
        matched.append("二次元/动漫风格")
    if features.get("has_character_switch"):
        matched.append("多角色切换")
    if features.get("has_multiplayer"):
        matched.append("多人联机")
    return matched


def _build_game_mismatch(features: dict) -> list[str]:
    """Build mismatch reasons from game features."""
    mismatch = []
    if features.get("is_racing"):
        mismatch.append("赛车品类，与开放世界ARPG用户群体不同")
    if features.get("is_crime_mafia"):
        mismatch.append("黑帮犯罪题材，与二次元ARPG品类差异大")
    return mismatch


def rule_classify_from_provisional(prov_data: dict, brief_data: dict | None = None) -> dict:
    """Convert provisional stage 4 data using rule-based classification.

    Extracts candidates from provisional data and brief data,
    then runs rule-based classification.
    """
    from pathlib import Path

    candidates = []
    concept_category = ""
    concept_features = []
    reference_products = []
    concept_description = ""

    if brief_data:
        cat = brief_data.get("category", {})
        if isinstance(cat, dict):
            concept_category = str(cat.get("value", ""))
        elif isinstance(cat, str):
            concept_category = cat
        feats = brief_data.get("core_features", {})
        if isinstance(feats, dict):
            concept_features = feats.get("value", []) or []
        elif isinstance(feats, list):
            concept_features = feats
        refs = brief_data.get("reference_products", [])
        if isinstance(refs, dict):
            reference_products = refs.get("value", []) or []
        elif isinstance(refs, list):
            reference_products = refs
        desc = brief_data.get("one_liner", {})
        if isinstance(desc, dict):
            concept_description = str(desc.get("value", ""))
        raw = brief_data.get("raw_input", "")
        if raw:
            concept_description = str(raw)

    # Try direct candidates in prov_data
    for key in ("llm_direct_candidates", "llm_indirect_candidates",
                "llm_complementary_candidates", "llm_unrelated_candidates",
                "unverified_pending"):
        items = prov_data.get(key, [])
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    candidates.append(item)

    # Also try buckets format
    buckets = prov_data.get("buckets", {})
    if isinstance(buckets, dict):
        for bucket_name, bucket_items in buckets.items():
            if isinstance(bucket_items, list):
                for item in bucket_items:
                    if isinstance(item, dict):
                        candidates.append(item)

    if not candidates:
        return {
            "direct": [], "indirect": [], "complementary": [],
            "unrelated": [], "unverified": [],
            "stats": {"total_raw": 0, "total_deduped": 0, "fallback_used": True},
            "data_integrity": {"unique_products": 0, "sum": 0, "passed": True},
            "fallback_used": True,
            "decision_source": "rule_fallback",
            "error": "No candidates found in provisional data",
        }

    return classify_competitors_rule_based(
        candidates=candidates,
        concept_category=concept_category,
        concept_features=concept_features,
        reference_products=reference_products,
        concept_description=concept_description,
    )
