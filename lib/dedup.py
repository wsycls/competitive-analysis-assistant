"""
竞品去重、产品家族识别与筛选引擎 — 阶段4。

完整漏斗：
    原始记录 → app_id去重 → 名称模糊合并 →
    预选排序(多样性选前N) → LLM语义分类(或manual模式) → 规则校验 →
    产品家族识别 → 评分 → 按relation分池

关键规则：
- LLM_MAX_CANDIDATES 只限制真实模型调用，不删除候选
- 未调用候选全部进入 unverified_pending
- unique_apps = llm_classified + unverified_pending + hard_rejected
- Review Excel 包含所有有效候选
"""

from __future__ import annotations

import re
import json
from datetime import datetime
from typing import Optional


# ============================================================================
# 噪声黑名单（规则层硬约束）
# ============================================================================

NOISE_KEYWORDS: list[str] = [
    "输入法", "壁纸", "手电筒", "清理大师", "手机管家", "文件管理",
    "计算器", "日历", "闹钟", "天气", "翻译", "词典", "浏览器", "安全卫士",
    "招聘", "找工作", "求职", "培训", "考试", "广告", "推广", "刷量", "刷榜",
]

# ============================================================================
# 规则层硬约束：产品形态 → 竞品关系
# ============================================================================

HARD_RULES: dict[str, str] = {
    "creation_tool": "complementary",
    "camera_tool": "complementary",
    "analytics_tool": "complementary",
    "material_tool": "complementary",
    "operation_tool": "complementary",
    "video_player": "alternative",
    "news_video": "indirect",
    "unrelated": "unrelated",
}

CAN_BE_DIRECT = {"content_platform", "social_platform", "video_community"}

# ============================================================================
# 功能同义映射
# ============================================================================

FEATURE_SYNONYMS: dict[str, list[str]] = {
    "发布视频": ["发布", "上传", "创作", "记录", "拍", "拍摄", "录制", "制作"],
    "观看视频": ["播放", "观看", "浏览", "推荐", "发现", "刷", "看"],
    "用户互动": ["评论", "点赞", "关注", "分享", "转发", "互动", "弹幕", "聊天"],
    "短视频": ["短视频", "短片", "小视频", "视频", "视频内容"],
    "直播": ["直播", "开播", "连麦", "PK"],
    "社交": ["社交", "社区", "交友", "动态", "朋友"],
    "音乐播放": ["听歌", "音乐", "播放", "Audio", "Music"],
    "记账": ["记账", "账单", "收支", "预算", "理财"],
    "健身": ["运动", "训练", "锻炼", "跑步", "瑜伽", "打卡"],
    "教育": ["课程", "学习", "练习", "教学", "培训", "考试"],
}


def _normalize(s: str) -> str:
    return re.sub(r"[^\w]", "", s.lower().strip())


def _levenshtein(s1: str, s2: str) -> int:
    if len(s1) < len(s2): return _levenshtein(s2, s1)
    if len(s2) == 0: return len(s1)
    prev = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        curr = [i + 1]
        for j, c2 in enumerate(s2):
            curr.append(min(prev[j + 1] + 1, curr[j] + 1, prev[j] + (c1 != c2)))
        prev = curr
    return prev[-1]


def _similarity(s1: str, s2: str) -> float:
    n1, n2 = _normalize(s1), _normalize(s2)
    if n1 == n2: return 1.0
    d = _levenshtein(n1, n2)
    mx = max(len(n1), len(n2))
    return 1.0 - (d / mx) if mx > 0 else 1.0


# ============================================================================
# Valid enums (must match llm_client.py)
# ============================================================================

VALID_COMPETITOR_RELATIONS = {"direct", "indirect", "complementary", "unrelated"}

VALID_PRODUCT_TYPES = {
    "content_media", "social_community", "game", "tool_software",
    "marketplace_ecommerce", "service_platform", "enterprise_software",
    "hardware_ecosystem", "other",
}

# ============================================================================
# LLM 分类 JSON Schema
# ============================================================================

COMPETITOR_CLASSIFY_SCHEMA = {
    "type": "object",
    "required": ["product_type", "competitor_relation", "evidence", "confidence", "needs_human_review"],
    "properties": {
        "product_type": {"type": "string", "enum": sorted(VALID_PRODUCT_TYPES)},
        "competitor_relation": {"type": "string", "enum": sorted(VALID_COMPETITOR_RELATIONS)},
        "relevance_score": {"type": "number", "minimum": 0, "maximum": 1},
        "matched_needs": {"type": "array", "items": {"type": "string"}},
        "matched_features": {"type": "array", "items": {"type": "string"}},
        "mismatch_reasons": {"type": "array", "items": {"type": "string"}},
        "evidence": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "needs_human_review": {"type": "boolean"},
    },
}


# ============================================================================
# Classification system prompt
# ============================================================================

def _build_system_prompt() -> str:
    """Build the system prompt that tells Claude exactly what to do."""
    return """你是一个竞品分析专家。你需要对给定的候选产品进行分类。

## 分类标准

### competitor_relation（竞品关系）—— 只能使用以下枚举值：

- **direct**: 目标用户高度重叠，核心需求相同，解决方案相似。用户可以直接用该产品替代参考产品。
- **indirect**: 满足相似需求但使用不同的产品形态或解决方案。例如：视频社区 vs 直播平台。
- **complementary**: 不构成替代关系，但是上游/下游/配套工具。例如：视频平台 vs 视频剪辑工具。
- **unrelated**: 与目标产品无有效竞争关系。例如：短视频平台 vs 记账软件。

### product_type（产品类型）—— 只能使用以下枚举值：

- **content_media**: 内容/媒体平台（视频、音频、图文、新闻等）
- **social_community**: 社交/社区产品
- **game**: 游戏产品
- **tool_software**: 工具/效率软件（剪辑、美颜、办公等）
- **marketplace_ecommerce**: 交易/电商/市场平台
- **service_platform**: 提供特定用户服务的平台（生活服务、出行、教育等）
- **enterprise_software**: 企业软件/SaaS
- **hardware_ecosystem**: 硬件或软硬一体生态
- **other**: 其他产品类型

## 输出要求

你必须输出一个纯 JSON 对象，包含以下字段：

```json
{
  "product_type": "<枚举值>",
  "competitor_relation": "<枚举值>",
  "relevance_score": <0到1的浮点数>,
  "matched_needs": ["<匹配的需求>", ...],
  "matched_features": ["<匹配的功能>", ...],
  "mismatch_reasons": ["<不匹配的原因>", ...],
  "evidence": "<分类依据，必须引用候选产品的描述或关键词>",
  "confidence": <0到1的浮点数，表示你对这个分类的确信程度>,
  "needs_human_review": <true或false，表示是否需要人工复核>
}
```

## 重要规则

1. 只能输出 JSON，不得输出任何解释性文字或前言
2. evidence 不能为空，必须包含具体依据
3. confidence 和 relevance_score 必须在 0 到 1 之间
4. 如果候选产品与参考产品完全无关，请设为 competitor_relation=unrelated
5. 工具类产品（剪辑、美颜等）通常是 complementary 而非 direct
6. product_type 和 competitor_relation 只能使用上述枚举值"""


# ============================================================================
# DedupEngine
# ============================================================================

class DedupEngine:

    def __init__(self, llm_client=None, name_threshold: float = 0.85):
        self.llm = llm_client
        self.name_threshold = name_threshold

    @property
    def semantic_mode(self):
        if self.llm is None:
            from lib.llm_client import NoOpLLMClient
            self.llm = NoOpLLMClient()
        return self.llm.semantic_mode

    def process(self, discoveries: list, category_name: str = "",
                features: list[str] = None, target_users: list[str] = None,
                reference_products: list[str] = None,
                concept_brief: dict = None,
                manual_overrides: dict[str, str] | None = None) -> "FilterResult":
        from models.competitor import RawDiscovery, FilteredCompetitor

        manual = manual_overrides or {}
        features = features or []
        target_users = target_users or []
        reference_products = reference_products or []
        brief = concept_brief or {}
        now = datetime.now()

        # ── Step 1: app_id 去重 ──
        buckets: dict[str, list[RawDiscovery]] = {}
        dup_count = 0
        for d in discoveries:
            key = f"{d.platform}:{d.app_id}"
            if key in buckets: dup_count += 1
            else: buckets[key] = []
            buckets[key].append(d)

        # ── Step 2: 名称模糊合并 ──
        merged = self._fuzzy_merge(buckets)
        fuzzy_merged = len(buckets) - len(merged)

        # ── Step 3: 噪声排除 → 构建候选列表 ──
        noise_rejected: list[dict] = []
        all_candidates: list[dict] = []

        for key, disc_list in merged.items():
            rep = disc_list[0]
            if key in manual and manual[key] == "exclude":
                noise_rejected.append({
                    "app_name": rep.app_name, "app_id": rep.app_id,
                    "platform": rep.platform, "reject_reason": "manual:exclude",
                    "source_count": len(disc_list),
                })
                continue
            noise = self._check_noise(rep)
            if noise:
                noise_rejected.append({
                    "app_name": rep.app_name, "app_id": rep.app_id,
                    "platform": rep.platform, "reject_reason": f"noise:{noise}",
                    "source_count": len(disc_list),
                })
                continue

            all_candidates.append({
                "app_name": rep.app_name, "app_id": rep.app_id,
                "platform": rep.platform, "category": rep.category,
                "developer": rep.developer, "snippet": rep.snippet,
                "source_discoveries": disc_list,
                "source_keywords": list(set(d.source_keyword.keyword for d in disc_list)),
                "search_ranks": [d.search_rank for d in disc_list if d.search_rank > 0],
                "app_obj": rep,
            })

        valid_candidates = len(all_candidates)
        hard_rejected_count = len(noise_rejected)
        unique_apps = valid_candidates + hard_rejected_count

        # ── Step 3.5: LLM config ──
        max_llm = getattr(self.llm, 'config', None)
        max_llm = getattr(max_llm, 'max_candidates', 0) if max_llm else 0
        llm_enabled = self.semantic_mode.mode != "manual" if hasattr(self.llm, '_check_available') else False

        # ── Step 3.6: 预选 — 多样性选择要调用LLM的候选 ──
        llm_targets: list[dict] = []
        unverified_pending_raw: list[dict] = []

        if llm_enabled and max_llm > 0 and len(all_candidates) > max_llm:
            # 多样性预选
            llm_targets, unverified_pending_raw = self._diverse_preselect(
                all_candidates, reference_products, category_name, max_llm)
            print(f"\n  [Pre-select] {len(all_candidates)} candidates → "
                  f"LLM will classify {len(llm_targets)}, "
                  f"{len(unverified_pending_raw)} → unverified_pending")
        else:
            llm_targets = list(all_candidates)
            unverified_pending_raw = []

        # ── Step 4: LLM 语义分类 ──
        total_llm_targets = len(llm_targets)
        typed: list[dict] = []
        successful_calls = 0
        failed_calls = 0

        for idx, cand in enumerate(llm_targets):
            rep = cand["app_obj"]
            disc_list = cand["source_discoveries"]

            # Progress display
            if llm_enabled:
                app_label = rep.app_name[:20]
                print(f"  [LLM {idx+1}/{total_llm_targets}] {app_label}...", end=" ", flush=True)

            llm_result = self._llm_classify(rep, disc_list, brief, reference_products)
            llm_called = not llm_result.get("fallback_used", False) or \
                "LLM_MAX_CANDIDATES" not in str(llm_result.get("validation_error", ""))

            typed.append({
                "app_name": rep.app_name, "app_id": rep.app_id,
                "platform": rep.platform, "category": rep.category,
                "developer": rep.developer, "snippet": rep.snippet,
                "source_discoveries": disc_list,
                "llm_product_type": llm_result.get("product_type", "unverified"),
                "llm_relation": llm_result.get("competitor_relation", "unverified"),
                "llm_evidence": llm_result.get("evidence", ""),
                "llm_confidence": llm_result.get("confidence", 0.0),
                "needs_human_review": llm_result.get("needs_human_review", True),
                "matched_needs": llm_result.get("matched_needs", []),
                "matched_features": llm_result.get("matched_features", []),
                "mismatch_reasons": llm_result.get("mismatch_reasons", []),
                "validation_error": llm_result.get("validation_error", ""),
                "fallback_used": llm_result.get("fallback_used", False),
                "source_count": len(disc_list),
                "source_keywords": cand["source_keywords"],
                "llm_called": True,
            })

            if llm_result.get("fallback_used"):
                failed_calls += 1
            else:
                successful_calls += 1

            # Progress result
            if llm_enabled:
                status = "fail" if llm_result.get("fallback_used") else "success"
                relation = llm_result.get("competitor_relation", "unverified")
                conf = llm_result.get("confidence", 0.0)
                if llm_result.get("fallback_used"):
                    err = llm_result.get("validation_error", "unknown")[:30]
                    print(f"{status} ({err})")
                else:
                    print(f"{status}, {relation}, confidence={conf:.2f}")

        # ── Build unverified_pending from skipped + failed ──
        # First: skipped (never called due to limit)
        for cand in unverified_pending_raw:
            rep = cand["app_obj"]
            disc_list = cand["source_discoveries"]
            unverified_pending_raw_dict = {
                "app_name": rep.app_name, "app_id": rep.app_id,
                "platform": rep.platform, "category": rep.category,
                "developer": rep.developer, "snippet": rep.snippet,
                "source_discoveries": disc_list,
                "llm_product_type": "unverified",
                "llm_relation": "unverified",
                "llm_evidence": "",
                "llm_confidence": 0.0,
                "needs_human_review": True,
                "matched_needs": [],
                "matched_features": [],
                "mismatch_reasons": ["skipped: LLM_MAX_CANDIDATES limit"],
                "validation_error": "",
                "fallback_used": True,
                "source_count": len(disc_list),
                "source_keywords": cand["source_keywords"],
                "llm_called": False,
                "llm_status": "skipped_due_limit",
                "pending_reason": "LLM_MAX_CANDIDATES limit",
            }
            # These get added to unverified_pending_result later
            # Keep them as dicts for now
            unverified_pending_raw_dict["product_type"] = "unverified"
            unverified_pending_raw_dict["competitor_relation"] = "unverified"
            unverified_pending_raw_dict["score_detail"] = {}
            unverified_pending_raw_dict["total_score"] = 0.0
            unverified_pending_raw_dict["provisional_bucket"] = "unverified_pending"
            # Add to a separate list that will be merged
            if not hasattr(self, '_skipped_dicts'):
                pass  # will be handled below

        # Merge: typed contains LLM-classified; unverified_pending_raw contains skipped
        # After _assign_pools, we combine unv items with skipped items
        # We'll store the skipped dicts for merging later
        skipped_dicts = []
        for cand in unverified_pending_raw:
            rep = cand["app_obj"]
            disc_list = cand["source_discoveries"]
            skipped_dicts.append({
                "app_name": rep.app_name, "app_id": rep.app_id,
                "platform": rep.platform, "category": rep.category,
                "developer": rep.developer, "snippet": rep.snippet,
                "source_discoveries": disc_list,
                "llm_product_type": "unverified",
                "llm_relation": "unverified",
                "llm_evidence": "",
                "llm_confidence": 0.0,
                "needs_human_review": True,
                "matched_needs": [],
                "matched_features": [],
                "mismatch_reasons": ["skipped: LLM_MAX_CANDIDATES limit"],
                "validation_error": "",
                "fallback_used": True,
                "source_count": len(disc_list),
                "source_keywords": cand["source_keywords"],
                "llm_called": False,
                "llm_status": "skipped_due_limit",
                "pending_reason": "LLM_MAX_CANDIDATES limit",
                "product_type": "unverified",
                "competitor_relation": "unverified",
                "score_detail": {},
                "total_score": 0.0,
                "provisional_bucket": "unverified_pending",
            })

        # ── Step 5: 产品家族 (only on LLM-classified items) ──
        families = self._detect_families(typed, reference_products)

        # ── Step 6: 规则校验 + 评分 (only LLM-classified items) ──
        for item in typed:
            scores = self._score_with_llm(item, category_name, features, target_users,
                                          reference_products, families)
            item["score_detail"] = scores
            item["total_score"] = scores["total"]
            llm_pt = item.get("llm_product_type", "unverified")
            llm_rel = item.get("llm_relation", "unverified")
            is_unverified = llm_rel == "unverified" or item.get("fallback_used", False)
            if self.semantic_mode.mode == "manual" or is_unverified:
                item["product_type"] = llm_pt
                item["competitor_relation"] = "unverified"
            else:
                item["product_type"] = llm_pt
                item["competitor_relation"] = self._apply_hard_rules(llm_pt, llm_rel, scores)

        # ── Step 7: 分池 (LLM-classified items only) ──
        high, medium, low, unv_from_typed = self._assign_pools(typed)

        # ── Combine unverified: items from typed + skipped items ──
        all_unverified = list(unv_from_typed) + list(skipped_dicts)

        # ── Split pools by LLM relation ──
        llm_direct = [i for i in typed if i.get("competitor_relation") == "direct"]
        llm_indirect = [i for i in typed if i.get("competitor_relation") == "indirect"]
        llm_complementary = [i for i in typed if i.get("competitor_relation") == "complementary"]
        llm_unrelated = [i for i in typed if i.get("competitor_relation") == "unrelated"]

        # ── Counts ──
        selected_for_llm = len(llm_targets)
        skipped_due_limit = len(unverified_pending_raw)
        cache_hits = getattr(getattr(self.llm, 'cache', None), 'hits', 0)

        llm_classified_count = successful_calls  # Only successful, not failed
        unverified_pending_count = len(all_unverified)  # includes skipped + failed + invalid

        # Coverage = successful_calls / valid_candidates (not just selected)
        llm_coverage = (successful_calls / valid_candidates * 100) if valid_candidates > 0 else 0.0

        # ── Data integrity assertion ──
        if self.semantic_mode.mode != "manual":
            # LLM mode: unique = LLM pools + unverified + hard_rejected
            pool_total = (len(llm_direct) + len(llm_indirect) + len(llm_complementary) +
                          len(llm_unrelated) + unverified_pending_count + hard_rejected_count)
            assert unique_apps == pool_total, \
                (f"DATA INTEGRITY FAILURE: unique_apps({unique_apps}) != "
                 f"direct({len(llm_direct)}) + indirect({len(llm_indirect)}) + "
                 f"complementary({len(llm_complementary)}) + unrelated({len(llm_unrelated)}) + "
                 f"unverified_pending({unverified_pending_count}) + hard_rejected({hard_rejected_count}) = "
                 f"{pool_total}")
        else:
            # Manual mode: unique = provisional pools + hard_rejected
            pool_total = len(high) + len(medium) + len(low) + hard_rejected_count
            assert unique_apps == pool_total, \
                (f"DATA INTEGRITY FAILURE (manual): unique_apps({unique_apps}) != "
                 f"provisional_high({len(high)}) + provisional_medium({len(medium)}) + "
                 f"provisional_low({len(low)}) + hard_rejected({hard_rejected_count}) = "
                 f"{pool_total}")

        # raw check
        assert len(discoveries) == dup_count + unique_apps + fuzzy_merged, \
            f"raw({len(discoveries)}) != dup({dup_count}) + unique({unique_apps}) + fuzzy({fuzzy_merged})"

        def to_fc(item: dict, pool: str, competitor_type: str = None) -> FilteredCompetitor:
            ct = competitor_type or item.get("competitor_relation", "unverified")
            return FilteredCompetitor(
                app_name=item["app_name"], app_id=item["app_id"],
                platform=item["platform"], category=item.get("category", ""),
                relevance_score=round(item.get("total_score", 0), 3),
                filter_passed=["dedup", "noise", "llm_classify", "rules"],
                filter_rejected_by=None,
                competitor_type=ct,
                filter_status="included",
                filter_reason=f"pool:{pool}",
                source_discoveries=item.get("source_discoveries", []),
                filtered_at=now,
            )

        # Build FilterResult with proper pool names
        result = FilterResult(
            raw_total=len(discoveries),
            duplicate_records=dup_count,
            fuzzy_merged=fuzzy_merged,
            unique_apps=unique_apps,
            valid_candidates=valid_candidates,

            # LLM-classified pools by relation
            llm_direct_candidates=[to_fc(i, "llm_direct", "direct") for i in llm_direct],
            llm_indirect_candidates=[to_fc(i, "llm_indirect", "indirect") for i in llm_indirect],
            llm_complementary_candidates=[to_fc(i, "llm_complementary", "complementary") for i in llm_complementary],
            llm_unrelated_candidates=[to_fc(i, "llm_unrelated", "unrelated") for i in llm_unrelated],

            # Unverified: skipped + LLM-failed
            unverified_pending=[to_fc(i, "unverified_pending", "unverified") for i in all_unverified],

            # Backward compat: provisional pools
            provisional_high=[to_fc(i, "provisional_high") for i in high],
            provisional_medium=[to_fc(i, "provisional_medium") for i in medium],
            provisional_low=[to_fc(i, "provisional_low") for i in low],
            hard_rejected=[i for i in noise_rejected],

            # All scored items (LLM-classified only) + skipped items for Excel
            scored_items=typed,
            skipped_items=skipped_dicts,

            families=families,
            semantic_mode_str=self.llm.semantic_mode.mode if self.llm else "manual",
            reference_products=reference_products,
            confidence_threshold=getattr(
                getattr(self.llm, 'config', None), 'confidence_threshold', 0.6),

            # Stats
            selected_for_llm=selected_for_llm,
            successful_calls=successful_calls,
            failed_calls=failed_calls,
            skipped_due_limit=skipped_due_limit,
            cache_hits=cache_hits,
            llm_classified_count=llm_classified_count,
            unverified_pending_count=unverified_pending_count,
            hard_rejected_count=hard_rejected_count,
            llm_coverage=round(llm_coverage, 1),
        )

        return result

    # ================================================================
    # 多样性预选：确保 direct / indirect / complementary / unrelated 都有样本
    # ================================================================

    def _diverse_preselect(self, candidates: list[dict], reference_products: list[str],
                           category_name: str, max_n: int) -> tuple[list[dict], list[dict]]:
        """Select max_n candidates with diversity across competitor types.

        Strategy:
        1. Guarantee ALL reference products are included (name or developer match)
        2. Fill remaining slots with diverse candidates:
           - likely direct/indirect competitors
           - tool/complementary products
           - at least one unrelated for boundary validation
        """
        refs_lower = [r.lower() for r in reference_products]
        refs_norm = [_normalize(r) for r in refs_lower]

        # ── Step 1: Guarantee reference products ──
        guaranteed = []
        remaining = []
        guaranteed_names = set()
        for c in candidates:
            name = c["app_name"]
            name_lower = name.lower()
            name_norm = _normalize(name_lower)
            dev = (c.get("developer") or "").lower()
            snippet = (c.get("snippet") or "").lower()
            is_ref = False
            for i, ref in enumerate(refs_lower):
                ref_n = refs_norm[i]
                # Exact or partial name match
                if ref in name_lower or (len(ref_n) >= 2 and ref_n in name_norm):
                    is_ref = True
                    break
                # Developer match
                if ref in dev:
                    is_ref = True
                    break
                # Reference mentioned in snippet
                if ref[:2] in snippet:
                    is_ref = True
                    break
            if is_ref and name not in guaranteed_names and len(guaranteed) < max_n:
                guaranteed.append(c)
                guaranteed_names.add(name)
            else:
                remaining.append(c)

        # ── Step 2: Score remaining candidates for diversity ──
        def priority(c):
            name = c["app_name"].lower()
            name_norm = _normalize(name)
            snippet = c.get("snippet", "").lower()
            score = 0.0

            # Reference-like (already handled above, but for remaining: lower priority on ref names)
            for ref_n in refs_norm:
                if len(ref_n) >= 2 and ref_n[:2] in name_norm[:4]:
                    score += 0.30
                    break

            # Keyword count (0-0.15)
            kw_count = len(c.get("source_keywords", []))
            score += min(kw_count * 0.03, 0.15)

            # Search rank (0-0.15)
            ranks = c.get("search_ranks", [])
            if ranks:
                best_rank = min(ranks)
                if best_rank <= 1: score += 0.15
                elif best_rank <= 3: score += 0.10
                elif best_rank <= 10: score += 0.05

            # Category fit (0-0.10)
            if category_name and category_name.lower() in name:
                score += 0.10

            # Tool hints → ensure complementary samples (0.30)
            tool_hints = ["剪辑", "编辑", "制作", "美颜", "滤镜", "相机", "拍摄",
                         "提词", "字幕", "特效", "模板", "录音", "变声"]
            if any(h in name or h in snippet for h in tool_hints):
                score += 0.30

            # Unrelated hints → ensure boundary sample (0.10)
            unrelated_hints = ["记账", "理财", "天气", "翻译", "词典", "计算器",
                              "健身", "运动", "课程", "学习"]
            if any(h in name for h in unrelated_hints):
                score += 0.10

            # Alternative solution form (different product type) → indirect
            indirect_hints = ["视频", "播放", "直播", "TV", "漫画", "小说", "音乐",
                             "FM", "电台", "K歌", "唱"]
            if any(h in name or h in snippet for h in indirect_hints):
                score += 0.20

            return score

        remaining.sort(key=priority, reverse=True)

        # ── Step 3: Fill remaining slots ──
        slots_left = max_n - len(guaranteed)
        selected = list(guaranteed)
        skipped = list(remaining)
        if slots_left > 0:
            selected += remaining[:slots_left]
            skipped = remaining[slots_left:]

        return selected, skipped

    # ================================================================
    # LLM 语义分类
    # ================================================================

    def _llm_classify(self, discovery, disc_list, brief, refs) -> dict:
        if self.llm is None:
            from lib.llm_client import NoOpLLMClient
            self.llm = NoOpLLMClient()
        prompt = self._build_classify_prompt(discovery, disc_list, brief, refs)
        return self.llm.classify_competitor(prompt, COMPETITOR_CLASSIFY_SCHEMA)

    def _build_classify_prompt(self, discovery, disc_list, brief, refs) -> str:
        """Build prompt with system instructions + product data."""
        kw_list = [d.source_keyword.keyword for d in disc_list]
        system = _build_system_prompt()
        product_data = json.dumps({
            "task": "classify_competitor",
            "product_brief": {
                "category": brief.get("category", ""),
                "sub_category": brief.get("sub_category", ""),
                "core_features": brief.get("core_features", brief.get("features", [])),
                "target_users": brief.get("target_users", []),
                "reference_products": refs,
            },
            "candidate": {
                "app_name": discovery.app_name,
                "developer": discovery.developer,
                "app_store_category": discovery.category,
                "description": discovery.snippet[:300],
                "matched_keywords": kw_list,
                "search_rank": discovery.search_rank,
            },
        }, ensure_ascii=False)
        return system + "\n\n---\n\n## 待分类的候选产品\n\n" + product_data + "\n\n请输出 JSON："

    # ================================================================
    # 规则层硬约束
    # ================================================================

    def _apply_hard_rules(self, llm_product_type: str, llm_relation: str,
                          scores: dict) -> str:
        if llm_product_type in HARD_RULES and HARD_RULES[llm_product_type] != "indirect":
            if llm_relation in ("direct", "reference"):
                return HARD_RULES[llm_product_type]
        if llm_product_type == "news_video" and llm_relation == "direct":
            if scores.get("reference_exact_match", 0) < 0.20:
                return "indirect"
        return llm_relation

    # ================================================================
    # 产品家族
    # ================================================================

    def _detect_families(self, items: list[dict], refs: list[str]) -> dict[str, dict]:
        families: dict[str, dict] = {}
        for ref in refs:
            ref_norm = _normalize(ref)
            ref_dev = None
            for item in items:
                name_norm = _normalize(item["app_name"])
                if ref_norm in name_norm and len(name_norm) <= len(ref_norm) + 4:
                    ref_dev = item.get("developer", "")
                    break
            for item in items:
                name = item["app_name"]
                name_norm = _normalize(name)
                dev = item.get("developer", "")
                snippet = item.get("snippet", "").lower()
                is_member = False
                evidence = []
                if ref_norm in name_norm:
                    is_member = True
                    evidence.append("name_contains_ref")
                if ref_dev and dev == ref_dev:
                    if ref_norm[:2] in name_norm or ref_norm in snippet:
                        is_member = True
                        evidence.append("same_developer")
                ref_in_desc = ref in snippet or ref_norm in snippet
                version_hints = ["极速版", "火山版", "lite", "国际版", "海外版", "pro"]
                has_version = any(h in name or h in snippet for h in version_hints)
                if ref_in_desc and has_version:
                    is_member = True
                    evidence.append("version_variant")
                if is_member:
                    fid = f"family:{ref}"
                    if fid not in families:
                        families[fid] = {"reference": ref, "members": [], "developer": ref_dev}
                    item["product_family"] = fid
                    item["family_evidence"] = evidence
                    families[fid]["members"].append(name)
        return families

    # ================================================================
    # 评分（与LLM分类结果集成）
    # ================================================================

    def _score_with_llm(self, item: dict, category_name: str,
                        features, target_users,
                        refs: list[str], families: dict) -> dict:
        if isinstance(features, dict):
            features = features.get("value", []) or []
        if not isinstance(features, list):
            features = []
        if isinstance(target_users, dict):
            target_users = target_users.get("value", []) or []
        if not isinstance(target_users, list):
            target_users = []
        text = (item["app_name"] + " " + item.get("snippet", "") + " " + item.get("category", "")).lower()
        name = item["app_name"].lower()
        llm_pt = item.get("llm_product_type", "unverified")
        is_manual = item.get("needs_human_review", False)

        cf = 0.0
        if category_name and category_name.lower() in text: cf = 0.10
        elif category_name:
            for w in category_name.lower().split():
                if len(w) >= 2 and w in text: cf += 0.03
        cf = min(cf, 0.10)

        ptf = 0.15 if llm_pt in CAN_BE_DIRECT else 0.0

        ff = 0.0; fev = []
        for feat in features[:5]:
            if feat.lower() in text: ff += 0.03; fev.append(f"direct:{feat}"); continue
            for syn in FEATURE_SYNONYMS.get(feat, []):
                if syn.lower() in text: ff += 0.03; fev.append(f"{feat}->{syn}"); break
        ff = min(ff, 0.15)

        af = sum(0.03 for u in target_users[:2] if u.lower() in text)
        af = min(af, 0.05)

        ref_exact = 0.0
        for ref in refs:
            if _normalize(ref) in _normalize(name): ref_exact = 0.25; break
            if _normalize(ref)[:2] in _normalize(name): ref_exact = 0.15

        ref_fam = 0.10 if item.get("product_family") else 0.0

        kw_types = set()
        for d in item.get("source_discoveries", []):
            kw_types.add(getattr(d.source_keyword, 'keyword_type', 'unknown'))
        mq = min(len(kw_types) * 0.01, 0.05)

        disc_list = item.get("source_discoveries", [])
        ranks = [d.search_rank for d in disc_list if d.search_rank > 0]
        rk = 0.0
        if ranks:
            mr = min(ranks)
            if mr <= 3: rk = 0.05
            elif mr <= 10: rk = 0.03

        sg = self._store_genre(item.get("category", "").lower(), category_name)
        np_val = -0.05 if llm_pt in HARD_RULES else (-0.10 if llm_pt == "unrelated" else 0.0)

        # confidence component (scaled down from LLM confidence)
        llm_conf = item.get("llm_confidence", 0.0)
        ca = llm_conf * 0.05

        total = cf + ptf + ff + af + ref_exact + ref_fam + mq + rk + sg + np_val + ca

        relation = item.get("competitor_relation", "unverified")
        if is_manual: relation = "unverified"
        elif ref_exact >= 0.15: relation = "direct"

        return {
            "category_fit": round(cf, 4), "product_type_fit": round(ptf, 4),
            "feature_fit": round(ff, 4), "audience_fit": round(af, 4),
            "reference_exact_match": round(ref_exact, 4),
            "reference_family_match": round(ref_fam, 4),
            "multi_query_match": round(mq, 4), "search_rank_score": round(rk, 4),
            "store_genre_score": round(sg, 4), "noise_penalty": round(np_val, 4),
            "llm_confidence": round(llm_conf, 4),
            "confidence_component": round(ca, 4),
            "competitor_relation": relation,
            "product_type": item.get("product_type", llm_pt),
            "llm_product_type": llm_pt,
            "needs_human_review": is_manual,
            "feature_evidence": fev,
            "total": round(total, 4),
        }

    def _store_genre(self, store_cat: str, target_cat: str) -> float:
        mapping = {
            "entertainment": ["视频", "短视频", "娱乐", "直播"],
            "music": ["音乐"], "social networking": ["社交", "社区"],
            "photo & video": ["视频", "短视频", "剪辑"],
            "games": ["游戏"], "health & fitness": ["健身"],
            "education": ["教育"], "finance": ["记账"],
        }
        for sk, tks in mapping.items():
            if sk in store_cat:
                for tk in tks:
                    if tk in target_cat: return 0.05
        if target_cat.lower() in store_cat: return 0.05
        return 0.0

    # ================================================================
    # 分池 — 仅对LLM分类结果
    # ================================================================

    def _assign_pools(self, typed: list[dict]):
        """Assign LLM-classified items to provisional score pools.

        Does NOT handle unverified_pending — that is merged separately.
        """
        def sort_key(item):
            sd = item.get("score_detail", {})
            return (-sd.get("reference_exact_match", 0), -sd.get("product_type_fit", 0),
                    -sd.get("feature_fit", 0), -sd.get("multi_query_match", 0))
        typed.sort(key=sort_key)

        manual_mode = self.semantic_mode.mode == "manual"
        high, medium, low, unv = [], [], [], []

        for item in typed:
            rel = item.get("competitor_relation", "unverified")
            ts = item.get("total_score", 0)
            pt = item.get("product_type", "unverified")
            is_fallback = item.get("fallback_used", False)

            if manual_mode:
                if pt in HARD_RULES and HARD_RULES[pt] in ("complementary", "alternative"):
                    item["provisional_bucket"] = "provisional_low"
                    low.append(item)
                elif ts >= 0.20:
                    item["provisional_bucket"] = "provisional_high"
                    high.append(item)
                elif ts >= 0.10:
                    item["provisional_bucket"] = "provisional_medium"
                    medium.append(item)
                else:
                    item["provisional_bucket"] = "provisional_low"
                    low.append(item)
            else:
                if rel == "unverified" or is_fallback:
                    item["provisional_bucket"] = "unverified_pending"
                    unv.append(item)
                    continue
                if pt in HARD_RULES and HARD_RULES[pt] in ("complementary", "alternative"):
                    item["provisional_bucket"] = "provisional_low"
                    low.append(item)
                elif rel in ("direct", "reference") and ts >= 0.15:
                    item["provisional_bucket"] = "provisional_high"
                    high.append(item)
                elif ts >= 0.30:
                    item["provisional_bucket"] = "provisional_high"
                    high.append(item)
                elif ts >= 0.15:
                    item["provisional_bucket"] = "provisional_medium"
                    medium.append(item)
                else:
                    item["provisional_bucket"] = "provisional_low"
                    low.append(item)

        return high, medium, low, unv

    # ================================================================
    # Helpers
    # ================================================================

    def _fuzzy_merge(self, buckets: dict) -> dict:
        if len(buckets) <= 1: return buckets
        keys = list(buckets.keys()); merged, used = {}, set()
        for i, ki in enumerate(keys):
            if ki in used: continue
            merged[ki] = list(buckets[ki]); used.add(ki)
            for j, kj in enumerate(keys):
                if j <= i or kj in used: continue
                ns = _similarity(buckets[ki][0].app_name, buckets[kj][0].app_name)
                ds = _similarity(buckets[ki][0].developer, buckets[kj][0].developer)
                if ns >= self.name_threshold or (ns >= 0.7 and ds >= 0.85):
                    merged[ki].extend(buckets[kj]); used.add(kj)
        return merged

    def _check_noise(self, d) -> str | None:
        name = d.app_name.lower()
        for nk in NOISE_KEYWORDS:
            if nk.lower() in name: return nk
        return None


# ============================================================================
# FilterResult — full data integrity
# ============================================================================

class FilterResult:

    def __init__(self, raw_total: int, duplicate_records: int, fuzzy_merged: int,
                 unique_apps: int, valid_candidates: int = 0,
                 llm_direct_candidates: list = None,
                 llm_indirect_candidates: list = None,
                 llm_complementary_candidates: list = None,
                 llm_unrelated_candidates: list = None,
                 unverified_pending: list = None,
                 provisional_high: list = None,
                 provisional_medium: list = None,
                 provisional_low: list = None,
                 hard_rejected: list = None,
                 scored_items: list = None,
                 skipped_items: list = None,
                 families: dict = None,
                 semantic_mode_str: str = "manual",
                 selected_for_llm: int = 0,
                 successful_calls: int = 0,
                 failed_calls: int = 0,
                 skipped_due_limit: int = 0,
                 cache_hits: int = 0,
                 llm_classified_count: int = 0,
                 unverified_pending_count: int = 0,
                 hard_rejected_count: int = 0,
                 llm_coverage: float = 0.0,
                 reference_products: list = None,
                 confidence_threshold: float = 0.6):
        self.raw_total = raw_total
        self.duplicate_records = duplicate_records
        self.fuzzy_merged = fuzzy_merged
        self.unique_apps = unique_apps
        self.valid_candidates = valid_candidates

        # Primary pools by LLM relation
        self.llm_direct_candidates = llm_direct_candidates or []
        self.llm_indirect_candidates = llm_indirect_candidates or []
        self.llm_complementary_candidates = llm_complementary_candidates or []
        self.llm_unrelated_candidates = llm_unrelated_candidates or []
        self.unverified_pending = unverified_pending or []

        # Backward compat provisional pools
        self.provisional_high = provisional_high or []
        self.provisional_medium = provisional_medium or []
        self.provisional_low = provisional_low or []
        self.hard_rejected = hard_rejected or []

        # Raw items
        self.scored_items = scored_items or []
        self.skipped_items = skipped_items or []

        self.families = families or {}
        self.semantic_mode_str = semantic_mode_str
        self.is_manual = semantic_mode_str == "manual"
        self.reference_products = reference_products or []
        self.confidence_threshold = confidence_threshold

        # Stats
        self.selected_for_llm = selected_for_llm
        self.successful_calls = successful_calls
        self.failed_calls = failed_calls
        self.skipped_due_limit = skipped_due_limit
        self.cache_hits = cache_hits
        self.llm_classified_count = llm_classified_count
        self.unverified_pending_count = unverified_pending_count
        self.hard_rejected_count = hard_rejected_count
        self.llm_coverage = llm_coverage

    # Backward compat aliases
    @property
    def focus_pool(self): return self.llm_direct_candidates
    @property
    def watch_pool(self): return self.llm_indirect_candidates
    @property
    def complement_pool(self): return self.llm_complementary_candidates
    @property
    def excluded_pool(self): return self.hard_rejected

    @property
    def needs_human_review(self):
        all_items = self.scored_items + self.skipped_items
        return self.is_manual or any(i.get("needs_human_review") for i in all_items)

    def funnel_summary(self) -> str:
        dup_rate = (self.duplicate_records / self.raw_total * 100) if self.raw_total > 0 else 0
        merged = self.fuzzy_merged
        return chr(10).join([
            f"{self.raw_total} raw records",
            f"-> dedup (-{self.duplicate_records}) + fuzzy merge (-{merged})",
            f"-> {self.unique_apps} unique apps (dup rate {dup_rate:.1f}%)",
            f"-> llm_direct: {len(self.llm_direct_candidates)} | "
            f"llm_indirect: {len(self.llm_indirect_candidates)}",
            f"-> llm_complementary: {len(self.llm_complementary_candidates)} | "
            f"llm_unrelated: {len(self.llm_unrelated_candidates)}",
            f"-> unverified_pending: {self.unverified_pending_count} | "
            f"hard_rejected: {self.hard_rejected_count}",
        ])

    def relation_counts(self) -> dict:
        counts = {
            "direct": len(self.llm_direct_candidates),
            "indirect": len(self.llm_indirect_candidates),
            "complementary": len(self.llm_complementary_candidates),
            "unrelated": len(self.llm_unrelated_candidates),
            "unverified": self.unverified_pending_count,
        }
        return counts

    def _compute_review_status(self, item: dict) -> tuple[str, int, str]:
        """Determine review status and batch for a candidate.

        Returns: (review_status, batch_number, reason)
            review_status: "llm_auto_classified" | "pending_human_review" | "unverified"
            batch_number: 1-3
        """
        relation = item.get("competitor_relation", "unverified")
        llm_rel = item.get("llm_relation", "unverified")
        is_fallback = item.get("fallback_used", False)
        is_skipped = item.get("llm_called") == "no" or item.get("llm_status") == "skipped_due_limit"
        conf = item.get("llm_confidence", 0.0)
        evidence = item.get("llm_evidence", "")
        app_name = item.get("app_name", "")
        is_unverified = relation == "unverified" or llm_rel == "unverified" or is_fallback or is_skipped

        # ── Pending: unverified, skipped, failed ──
        if is_unverified:
            if is_skipped:
                return "pending_human_review", 3, "skipped_due_limit"
            return "pending_human_review", 2, "unverified_or_fallback"

        # ── Pending: reference product match ──
        refs_lower = [r.lower() for r in self.reference_products]
        name_lower = app_name.lower()
        if any(ref in name_lower or name_lower in ref for ref in refs_lower):
            return "pending_human_review", 1, "reference_product"

        # ── Pending: direct relation (always need human confirm) ──
        if relation == "direct":
            return "pending_human_review", 1, "direct_requires_human_review"

        # ── Pending: low confidence ──
        if conf < self.confidence_threshold:
            return "pending_human_review", 2, f"low_confidence_{conf:.2f}_lt_{self.confidence_threshold}"

        # ── Pending: empty evidence ──
        if not evidence or len(str(evidence).strip()) < 5:
            return "pending_human_review", 2, "incomplete_evidence"

        # ── Auto: indirect, complementary, unrelated with high confidence ──
        if relation in ("indirect", "complementary", "unrelated"):
            return "llm_auto_classified", 2, f"high_confidence_{relation}"

        return "pending_human_review", 2, "unclassified"

    def generate_review_rows(self) -> list:
        """Generate review Excel rows for ALL valid candidates.

        Priority batches:
        - batch 1: reference + LLM direct (must human review)
        - batch 2: LLM auto-classified + low confidence pending
        - batch 3: unverified_pending (skipped)

        Auto-classification rules:
        - llm_auto_classified: high-confidence indirect/complementary/unrelated
        - pending_human_review: direct, reference, low confidence, unverified, skipped, failed
        """
        rows = []

        # ── LLM-classified items ──
        for item in self.scored_items:
            review_status, batch, reason = self._compute_review_status(item)
            relation = item.get("competitor_relation", "unverified")
            conf = item.get("llm_confidence", 0.0)

            rows.append({
                "review_batch": batch,
                "app_id": item.get("app_id", ""),
                "platform": item.get("platform", ""),
                "app_name": item["app_name"],
                "developer": item.get("developer", ""),
                "app_store_category": item.get("category", ""),
                "description_summary": (item.get("snippet", "") or "")[:120],
                "source_keywords": ", ".join(item.get("source_keywords", [])[:5]),
                "provisional_score": item.get("total_score", 0),
                "provisional_bucket": item.get("provisional_bucket", "unverified_pending"),
                "review_status": review_status,
                "review_reason": reason,
                "suggested_product_type": item.get("llm_product_type", "unverified"),
                "suggested_relation": relation,
                "evidence": item.get("llm_evidence", ""),
                "confidence": conf,
                "llm_called": "yes",
                "llm_status": "failed" if item.get("fallback_used") else "success",
                "llm_product_type": item.get("llm_product_type", ""),
                "llm_relation": item.get("llm_relation", ""),
                "llm_confidence": conf,
                "llm_evidence": item.get("llm_evidence", ""),
                "pending_reason": item.get("validation_error", ""),
                # decision metadata for auto-classified
                "decision_source": "llm_auto" if review_status == "llm_auto_classified" else "pending",
                "decision_model": "llm",
                "decision_confidence": conf,
                "decision_timestamp": datetime.now().isoformat() if review_status == "llm_auto_classified" else "",
                "override_available": "true",
                # human review fields
                "human_product_type": "",
                "human_relation": "",
                "human_include": "",
                "human_note": "",
            })

        # ── Skipped items ──
        for item in self.skipped_items:
            rows.append({
                "review_batch": 3,
                "app_id": item.get("app_id", ""),
                "platform": item.get("platform", ""),
                "app_name": item["app_name"],
                "developer": item.get("developer", ""),
                "app_store_category": item.get("category", ""),
                "description_summary": (item.get("snippet", "") or "")[:120],
                "source_keywords": ", ".join(item.get("source_keywords", [])[:5]),
                "provisional_score": 0,
                "provisional_bucket": "unverified_pending",
                "review_status": "pending_human_review",
                "review_reason": "skipped_due_limit",
                "suggested_product_type": "unverified",
                "suggested_relation": "unverified",
                "evidence": "",
                "confidence": 0,
                "llm_called": "no",
                "llm_status": "skipped_due_limit",
                "llm_product_type": "",
                "llm_relation": "",
                "llm_confidence": 0,
                "llm_evidence": "",
                "pending_reason": "LLM_MAX_CANDIDATES limit",
                "decision_source": "pending",
                "decision_model": "",
                "decision_confidence": 0,
                "decision_timestamp": "",
                "override_available": "true",
                "human_product_type": "",
                "human_relation": "",
                "human_include": "",
                "human_note": "",
            })

        # Verify: row count should equal valid_candidates
        assert len(rows) == self.valid_candidates, \
            f"Review Excel row count ({len(rows)}) != valid_candidates ({self.valid_candidates})"

        return rows

    def to_dict(self) -> dict:
        def fd(fc):
            return {
                "app_name": fc.app_name, "app_id": fc.app_id,
                "platform": fc.platform, "relevance_score": fc.relevance_score,
                "competitor_type": getattr(fc, "competitor_type", "unknown"),
            }
        return {
            "raw_total": self.raw_total,
            "duplicate_records": self.duplicate_records,
            "fuzzy_merged": self.fuzzy_merged,
            "unique_apps": self.unique_apps,
            "valid_candidates": self.valid_candidates,
            "llm_direct_candidates": [fd(f) for f in self.llm_direct_candidates],
            "llm_indirect_candidates": [fd(f) for f in self.llm_indirect_candidates],
            "llm_complementary_candidates": [fd(f) for f in self.llm_complementary_candidates],
            "llm_unrelated_candidates": [fd(f) for f in self.llm_unrelated_candidates],
            "unverified_pending": [fd(f) for f in self.unverified_pending],
            "hard_rejected": self.hard_rejected[:100],
            "families": {k: {"reference": v["reference"], "members": v["members"]}
                         for k, v in self.families.items()},
            "semantic_mode": self.semantic_mode_str,
            "needs_human_review": self.needs_human_review,
            "stats": {
                "raw_total": self.raw_total,
                "unique_apps": self.unique_apps,
                "valid_candidates": self.valid_candidates,
                "selected_for_llm": self.selected_for_llm,
                "successful_calls": self.successful_calls,
                "failed_calls": self.failed_calls,
                "skipped_due_limit": self.skipped_due_limit,
                "cache_hits": self.cache_hits,
                "llm_classified_count": self.llm_classified_count,
                "unverified_pending_count": self.unverified_pending_count,
                "hard_rejected_count": self.hard_rejected_count,
                "llm_coverage": self.llm_coverage,
            },
            "relation_counts": self.relation_counts(),
            "data_integrity": {
                "check": "unique_apps == direct + indirect + complementary + unrelated + unverified_pending + hard_rejected",
                "unique_apps": self.unique_apps,
                "sum": (len(self.llm_direct_candidates) + len(self.llm_indirect_candidates) +
                        len(self.llm_complementary_candidates) + len(self.llm_unrelated_candidates) +
                        self.unverified_pending_count + self.hard_rejected_count),
            },
        }
