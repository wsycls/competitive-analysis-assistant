"""
Step 3: Basic Analysis & Filter to ~9 Products.

Scores and filters the candidate pool to ~9 products for classification.
Uses deterministic scoring — avoids LLM for per-candidate analysis.
Outputs: runs/{run_id}/03_basic_analysis.json, runs/{run_id}/03_shortlisted_products.json
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from collections import Counter
from typing import Optional


# Scoring weights
WEIGHT_RELEVANCE = 0.25
WEIGHT_KEYWORD_COVERAGE = 0.20
WEIGHT_CATEGORY_RELEVANCE = 0.15
WEIGHT_DATA_COMPLETENESS = 0.10
WEIGHT_RATING_AND_REVIEWS = 0.10
WEIGHT_RECENCY = 0.10
WEIGHT_DIVERSITY = 0.10

# Keywords to identify platform/community/irrelevant apps
_EXCLUDE_PATTERNS_PLATFORM = [
    "开发平台", "开发者", "SDK", "API", "开放平台",
    "企业版", "管理后台", "商家版", "工作台",
    "platform", "sdk", "api", "developer",
]

_EXCLUDE_PATTERNS_COMMUNITY = [
    "论坛", "社区", "贴吧", "问答", "wiki",
    "forum", "community",
]


def _is_platform_or_community(app_name: str, description: str, genres: list[str]) -> bool:
    """Check if app is a platform tool or community forum (not a competitor)."""
    combined = f"{app_name} {description} {' '.join(genres)}".lower()

    for pattern in _EXCLUDE_PATTERNS_PLATFORM:
        if pattern.lower() in combined:
            return True

    for pattern in _EXCLUDE_PATTERNS_COMMUNITY:
        if pattern.lower() in combined:
            return True

    return False


def _is_duplicate_name(app_name: str, seen_names: set) -> bool:
    """Check for duplicate normalized names."""
    normalized = app_name.lower().strip().replace(" ", "").replace("-", "").replace("·", "")
    if normalized in seen_names:
        return True
    seen_names.add(normalized)
    return False


def _score_candidate(
    candidate: dict, task_description: str, all_keywords: list[str],
    all_candidates: list[dict], idx: int
) -> dict:
    """Score a single candidate across multiple dimensions."""
    scores = {}
    app_name = candidate.get("app_name", "")
    description = candidate.get("description", "")
    genres = candidate.get("genres", [])
    matched_keywords = candidate.get("matched_keywords", [])
    rating = candidate.get("rating", 0.0) or 0.0
    rating_count = candidate.get("rating_count", 0) or 0
    version_date = candidate.get("current_version_release_date", "")

    # 1. Relevance to task description
    task_lower = task_description.lower()
    name_lower = app_name.lower()
    desc_lower = (description or "").lower()
    task_tokens = set(task_lower.split())
    name_match = bool(task_tokens & set(name_lower.split()))
    desc_match = bool(task_tokens & set(desc_lower.split()))
    scores["relevance"] = 0.5 if name_match else 0.0
    if desc_match:
        scores["relevance"] = max(scores["relevance"], 0.6)
    if name_match and desc_match:
        scores["relevance"] = 0.9

    # 2. Keyword coverage
    kw_count = len(matched_keywords) if matched_keywords else 0
    scores["keyword_coverage"] = min(kw_count / max(len(all_keywords), 1), 1.0) if all_keywords else 0.0

    # 3. Category relevance
    relevant_categories = {"Social Networking", "社交", "Entertainment", "娱乐",
                           "Lifestyle", "生活", "Music", "音乐", "Photo & Video", "摄影与录像"}
    prime_genre = candidate.get("primary_genre", "")
    genre_match = any(rc.lower() in prime_genre.lower() for rc in relevant_categories)
    scores["category_relevance"] = 0.8 if genre_match else 0.3

    # 4. Data completeness
    filled = sum(1 for k in ["app_name", "developer", "version", "description", "rating"]
                 if candidate.get(k))
    scores["data_completeness"] = filled / 5.0

    # 5. Rating and reviews
    rating_score = min(rating / 5.0, 1.0)
    review_score = min(rating_count / 1000.0, 1.0) if rating_count else 0.0
    scores["rating_reviews"] = (rating_score * 0.6 + review_score * 0.4)

    # 6. Recency (updated within last 2 years = good)
    if version_date:
        try:
            dt = datetime.fromisoformat(version_date.replace("Z", "+00:00"))
            months_ago = (datetime.now() - dt.replace(tzinfo=None)).days / 30
            scores["recency"] = max(0.0, 1.0 - months_ago / 24) if months_ago < 24 else 0.0
        except (ValueError, TypeError):
            scores["recency"] = 0.0
    else:
        scores["recency"] = 0.0

    # 7. Diversity (reduce score if many similar apps already high-scored)
    # Simple: check normalized name similarity with higher-ranked peers
    norm_name = app_name.lower().strip()
    similar_count = 0
    for j, other in enumerate(all_candidates):
        if j == idx:
            continue
        other_name = other.get("app_name", "").lower().strip()
        # Simple word overlap check
        name_words = set(norm_name.split())
        other_words = set(other_name.split())
        if len(name_words & other_words) >= 2:
            similar_count += 1
    scores["diversity"] = max(0.3, 1.0 - similar_count * 0.1)

    # Weighted total
    total = (
        scores.get("relevance", 0) * WEIGHT_RELEVANCE +
        scores.get("keyword_coverage", 0) * WEIGHT_KEYWORD_COVERAGE +
        scores.get("category_relevance", 0) * WEIGHT_CATEGORY_RELEVANCE +
        scores.get("data_completeness", 0) * WEIGHT_DATA_COMPLETENESS +
        scores.get("rating_reviews", 0) * WEIGHT_RATING_AND_REVIEWS +
        scores.get("recency", 0) * WEIGHT_RECENCY +
        scores.get("diversity", 0) * WEIGHT_DIVERSITY
    )

    return {
        "total_score": round(total, 3),
        "dimension_scores": {k: round(v, 3) for k, v in scores.items()},
    }


def _analyze_candidate_pool(candidates: list[dict]) -> dict:
    """Analyze the candidate pool for patterns and distributions."""
    if not candidates:
        return {}

    genres_list = []
    descriptions = []
    developers = []
    ratings = []
    rating_counts = []
    version_dates = []

    for c in candidates:
        genres_list.append(c.get("primary_genre", ""))
        descriptions.append(c.get("description", "")[:500])
        developers.append(c.get("developer", ""))
        ratings.append(c.get("rating", 0) or 0)
        rating_counts.append(c.get("rating_count", 0) or 0)
        version_dates.append(c.get("current_version_release_date", ""))

    # Genre distribution
    genre_counter = Counter(genres_list)

    # Common keywords in descriptions
    all_words = []
    for desc in descriptions:
        words = [w.lower() for w in desc.split() if len(w) >= 2]
        all_words.extend(words)
    word_counter = Counter(all_words)
    common_keywords = [w for w, c in word_counter.most_common(30) if c >= 2]

    # Rating distribution
    rating_dist = {"0-2": 0, "2-3": 0, "3-4": 0, "4-4.5": 0, "4.5-5": 0}
    for r in ratings:
        if r < 2:
            rating_dist["0-2"] += 1
        elif r < 3:
            rating_dist["2-3"] += 1
        elif r < 4:
            rating_dist["3-4"] += 1
        elif r < 4.5:
            rating_dist["4-4.5"] += 1
        else:
            rating_dist["4.5-5"] += 1

    # Review count distribution
    review_dist = {"<100": 0, "100-1K": 0, "1K-10K": 0, "10K+": 0}
    for rc in rating_counts:
        if rc < 100:
            review_dist["<100"] += 1
        elif rc < 1000:
            review_dist["100-1K"] += 1
        elif rc < 10000:
            review_dist["1K-10K"] += 1
        else:
            review_dist["10K+"] += 1

    # Update activity
    active_count = 0
    inactive_count = 0
    for vd in version_dates:
        if vd:
            try:
                dt = datetime.fromisoformat(vd.replace("Z", "+00:00"))
                months_ago = (datetime.now() - dt.replace(tzinfo=None)).days / 30
                if months_ago < 12:
                    active_count += 1
                else:
                    inactive_count += 1
            except (ValueError, TypeError):
                inactive_count += 1
        else:
            inactive_count += 1

    return {
        "total_candidates": len(candidates),
        "genre_distribution": dict(genre_counter.most_common(10)),
        "high_freq_keywords": common_keywords[:20],
        "common_product_modes": _detect_common_modes(descriptions, genre_counter),
        "common_business_models": _detect_business_models(descriptions),
        "common_target_audiences": _detect_target_audiences(descriptions),
        "rating_distribution": rating_dist,
        "review_count_distribution": review_dist,
        "update_activity": {"active_12mo": active_count, "inactive_12mo+": inactive_count},
    }


def _detect_common_modes(descriptions: list[str], genres: Counter) -> list[str]:
    """Detect common product modes from descriptions."""
    mode_keywords = {
        "即时通讯": ["聊天", "通讯", "消息", "im", "chat", "messaging"],
        "内容社区": ["社区", "内容", "分享", "动态", "feed", "content"],
        "陌生人社交": ["陌生人", "附近", "匹配", "邂逅", "陌生人交友"],
        "兴趣社交": ["兴趣", "爱好", "圈子", "同好", "社群"],
        "婚恋交友": ["婚恋", "相亲", "约会", "交友", "恋爱", "date"],
        "语音社交": ["语音", "语聊", "连麦", "电台", "voice"],
        "游戏化社交": ["游戏", "冒险", "对战", "竞技", "game"],
        "直播社交": ["直播", "live", "主播", "直播间"],
        "工具型通讯": ["办公", "协作", "会议", "工作", "文档"],
    }
    all_text = " ".join(descriptions).lower()
    modes = []
    for mode, kws in mode_keywords.items():
        if any(kw in all_text for kw in kws):
            modes.append(mode)
    return modes if modes else ["其他社交"]


def _detect_business_models(descriptions: list[str]) -> list[str]:
    """Detect common business models from descriptions."""
    model_keywords = {
        "广告": ["广告", "ad"],
        "会员订阅": ["会员", "vip", "订阅", "subscribe", "premium"],
        "增值服务": ["特权", "增值", "premium", "高级"],
        "虚拟礼物": ["礼物", "打赏", "送礼", "gift"],
        "道具购买": ["道具", "皮肤", "装扮", "item"],
        "付费曝光": ["推广", "曝光", "推广", "boost"],
    }
    all_text = " ".join(descriptions).lower()
    models = []
    for model, kws in model_keywords.items():
        if any(kw in all_text for kw in kws):
            models.append(model)
    return models if models else ["暂无明确商业化"]


def _detect_target_audiences(descriptions: list[str]) -> list[str]:
    """Detect common target audiences from descriptions."""
    audience_keywords = {
        "年轻用户": ["年轻人", "青年", "z世代", "gen z"],
        "学生": ["学生", "校园", "campus", "student"],
        "职场人": ["职场", "办公", "白领", "工作", "professional"],
        "婚恋用户": ["婚恋", "单身", "相亲", "约会"],
        "游戏用户": ["游戏", "玩家", "gamer"],
        "同城用户": ["同城", "本地", "附近", "local"],
        "兴趣圈层": ["兴趣", "二次元", "动漫", "音乐", "运动"],
        "海外用户": ["海外", "国际", "global", "international"],
    }
    all_text = " ".join(descriptions).lower()
    audiences = []
    for aud, kws in audience_keywords.items():
        if any(kw in all_text for kw in kws):
            audiences.append(aud)
    return audiences if audiences else ["泛大众"]


def run(ctx, competitors: list[dict] | None = None, candidates: list[dict] | None = None,
        task_description: str = "", max_shortlist: int = 9,
        min_shortlist: int = 6, max_shortlist_cap: int = 12,
        previous_data: dict | None = None) -> dict:
    """
    Execute Step 3: Basic analysis and filter to ~9 products.

    Args:
        ctx: OrchCtx context object
        competitors: Base data from Step 2
        candidates: Original candidates from Step 1 (for keyword data)
        task_description: Description of target product
        max_shortlist: Default target shortlist size (default 9)
        min_shortlist: Minimum shortlist size
        max_shortlist_cap: Maximum shortlist size cap

    Returns:
        dict with keys: analysis, shortlisted_products, scoring_details
    """
    if competitors is None:
        competitors = []

    if isinstance(competitors, dict):
        competitors = competitors.get("competitors", [])

    if candidates is None:
        candidates = []
    if isinstance(candidates, dict):
        candidates = candidates.get("candidates", [])

    ctx.log(f"Step 3: Analyzing {len(competitors)} products, targeting ~{max_shortlist}")

    # Merge candidate keyword data into competitor data
    candidate_map = {str(c.get("app_id", "")): c for c in candidates}

    all_keywords = set()
    for c in candidates:
        for kw in c.get("matched_keywords", []):
            all_keywords.add(kw)
    all_keywords = list(all_keywords)

    enriched = []
    for comp in competitors:
        app_id = str(comp.get("app_id", ""))
        cand = candidate_map.get(app_id, {})
        comp["matched_keywords"] = cand.get("matched_keywords", [])
        comp["search_positions"] = cand.get("search_positions", {})
        comp["preliminary_relevance_score"] = cand.get("preliminary_relevance_score", 0.0)
        comp["icon_url"] = cand.get("icon_url", "")
        enriched.append(comp)

    # Filter out platform/community apps
    filtered = []
    seen_names = set()
    for comp in enriched:
        name = comp.get("app_name", "")
        desc = comp.get("description", "")
        genres = comp.get("genres", [])

        if _is_platform_or_community(name, desc, genres):
            continue
        if _is_duplicate_name(name, seen_names):
            continue
        filtered.append(comp)

    ctx.log(f"  After filtering: {len(filtered)} (removed {len(enriched) - len(filtered)})")

    # Score each candidate
    scored = []
    for i, comp in enumerate(filtered):
        scores = _score_candidate(comp, task_description, all_keywords, filtered, i)
        comp["_scores"] = scores
        scored.append((scores["total_score"], comp))

    # Sort by score
    scored.sort(key=lambda x: x[0], reverse=True)

    # Clamp shortlist size
    shortlist_size = max(min_shortlist, min(max_shortlist, max_shortlist_cap))
    # Ensure we don't exceed available candidates
    shortlist_size = min(shortlist_size, len(scored))

    shortlisted = []
    selection_reasons = []
    for i, (score, comp) in enumerate(scored[:shortlist_size]):
        comp.pop("_scores", None)
        shortlisted.append(comp)
        reasons = []
        dim_scores = scored[i][1].get("_scores", {}).get("dimension_scores", {})
        if dim_scores.get("relevance", 0) > 0.5:
            reasons.append("与任务描述高度相关")
        if dim_scores.get("keyword_coverage", 0) > 0.3:
            reasons.append("关键词覆盖多")
        if dim_scores.get("category_relevance", 0) > 0.5:
            reasons.append("产品类别匹配")
        if dim_scores.get("rating_reviews", 0) > 0.5:
            reasons.append("高评分/多评论")
        if dim_scores.get("recency", 0) > 0.5:
            reasons.append("近期活跃更新")
        selection_reasons.append({
            "app_id": comp.get("app_id", ""),
            "app_name": comp.get("app_name", ""),
            "score": round(score, 3),
            "reasons": reasons if reasons else ["综合评分入选"],
        })

    # Pool analysis
    analysis = _analyze_candidate_pool(filtered)
    analysis["shortlisted_count"] = len(shortlisted)
    analysis["shortlist_target"] = shortlist_size

    ctx.log(f"Step 3 complete: {len(shortlisted)} products shortlisted from {len(filtered)}")

    return {
        "step": 3,
        "step_name": "基础分析与筛选",
        "generated_at": datetime.now().isoformat(),
        "analysis": analysis,
        "shortlisted_products": shortlisted,
        "selection_reasons": selection_reasons,
        "scoring_weights": {
            "relevance": WEIGHT_RELEVANCE,
            "keyword_coverage": WEIGHT_KEYWORD_COVERAGE,
            "category_relevance": WEIGHT_CATEGORY_RELEVANCE,
            "data_completeness": WEIGHT_DATA_COMPLETENESS,
            "rating_reviews": WEIGHT_RATING_AND_REVIEWS,
            "recency": WEIGHT_RECENCY,
            "diversity": WEIGHT_DIVERSITY,
        },
    }
