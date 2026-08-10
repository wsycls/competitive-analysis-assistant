"""
动态关键词生成引擎 — KeywordEngine。

每个关键词代表不同的App Store搜索意图。禁止机械拼接、禁止搜索问句、
禁止过宽单独查询。

关键词类型：
    category_query           — 品类查询
    feature_query            — 功能查询
    scenario_query           — 场景查询
    reference_product_query  — 参考产品查询（规范产品名）
    indirect_solution_query  — 间接方案查询
"""

from __future__ import annotations

import re
from datetime import datetime

from models.brief import ProductBrief, AttributedValue


def _sanitize(kw: str) -> tuple[str, str | None]:
    kw = kw.strip().strip("，,。.、！!？?\"'\"''\"''\"''\"'()（）[]【】{}「」『』 \t")
    if not kw: return "", "empty"
    if len(kw) < 2: return "", "too_short"
    if len(kw) > 40: return "", "too_long"
    if re.search(r"^(除了|还有|哪个|怎么|如何|什么|为什么|能不能|可以).{0,30}$", kw):
        return "", "question_pattern"
    return kw, None


def _norm(kw: str) -> str:
    return re.sub(r"[^\w一-鿿]", "", kw.lower())


# 过宽单独查询词（上下文不足，不适合独立搜索）
BROAD_SOLO_WORDS = {
    "年轻人", "学生", "职场", "女性", "男性", "儿童", "老人", "个人", "团队",
    "企业", "家庭", "新手", "专业",
}


class KeywordEngine:

    def __init__(self):
        self._now = datetime.now()

    def generate(self, brief: ProductBrief) -> list:
        from models.keyword import CategoryKeyword

        category = self._str(brief.category)
        sub = self._str(brief.sub_category) if brief.sub_category else ""
        feats = self._list(brief.core_features)[:5]
        users = self._list(brief.target_users)[:3]
        refs = brief.reference_products[:5]

        keywords: list[CategoryKeyword] = []
        seen_raw: set[str] = set()
        seen_norm: set[str] = set()
        rejected: list[dict] = []

        def add(kw: str, kw_type: str, src: str, rationale: str, conf: str = "high") -> bool:
            cleaned, reject = _sanitize(kw)
            if reject:
                rejected.append({"keyword": kw, "reason": reject})
                return False
            # 过宽单独查询拒绝
            if cleaned in BROAD_SOLO_WORDS:
                rejected.append({"keyword": cleaned, "reason": "too_broad_standalone"})
                return False
            if cleaned in seen_raw:
                return False
            seen_raw.add(cleaned)
            n = _norm(cleaned)
            if n in seen_norm:
                return False
            seen_norm.add(n)

            keywords.append(CategoryKeyword(
                keyword=cleaned, keyword_type=kw_type,
                category_path=[category] if category else [],
                platform="app_store", language="zh-CN",
                rationale=rationale, generated_from=src,
                confidence=conf, generated_at=self._now,
            ))
            return True

        # ── category_query (2-3) ──
        if category:
            add(category, "category_query", "category", f"品类：{category}")
        if sub and sub != category:
            add(sub, "category_query", "sub_category", f"子品类：{sub}")
        if category and len(category) >= 2:
            add(f"{category} App", "category_query", "category", "App Store 品类搜索")

        # ── feature_query (3-5) ──
        # 直接使用功能词，但过短的（≤2字）加品类前缀
        for feat in feats:
            if feat in BROAD_SOLO_WORDS:
                continue
            if len(feat) <= 2 and category:
                add(f"{category}{feat}", "feature_query", "core_features",
                    f"品类+功能：{category}{feat}")
            else:
                add(feat, "feature_query", "core_features", f"功能：{feat}")

        # ── scenario_query (2-3) ──
        # 不生成"好用的X"、"X推荐"等低质泛查询
        # 改为基于功能和用户需求的场景化查询
        scenario_phrases = []
        if category:
            # 使用核心功能生成场景查询
            for feat in feats[:2]:
                if len(feat) >= 3:
                    scenario_phrases.append(f"{feat}{category}" if len(feat) <= 3 else feat)
            # 如果没有功能词，用品类+场景后缀
            if not scenario_phrases and category:
                scenario_phrases.append(f"{category}社区")
        for phrase in scenario_phrases[:3]:
            add(phrase, "scenario_query", "category+features",
                f"场景化查询：{phrase}", "medium")

        # ── reference_product_query (每参考产品1个) ──
        # 只使用规范产品名，不生成"类似X"
        for ref in refs:
            if len(ref) >= 2 and ref not in BROAD_SOLO_WORDS:
                add(ref, "reference_product_query", "reference_products",
                    f"用户提到的参照产品：{ref}")

        # ── indirect_solution_query (2 个) ──
        # 不生成"X替代品""X竞品"等低质查询，改用更具体的间接搜索
        if category:
            if feats:
                add(f"{feats[0]} 社区", "indirect_solution_query", "features",
                    f"间接方案：基于核心功能", "low")
            if len(feats) >= 2:
                add(f"{feats[1]} 平台", "indirect_solution_query", "features",
                    f"间接方案：基于第二功能", "low")

        # 后处理：不再做子串合并（这会删除"QQ音乐"保留"类似QQ音乐"）
        # 改为仅去归一化完全相同的词（已在 add 中处理）

        self._last_rejected = rejected
        return keywords

    def get_grouped_summary(self, brief: ProductBrief) -> dict:
        keywords = self.generate(brief)
        groups: dict[str, list[str]] = {}
        for kw in keywords:
            t = kw.keyword_type
            if t not in groups: groups[t] = []
            groups[t].append(kw.keyword)
        return {"total": len(keywords), "groups": groups}

    def _str(self, av: AttributedValue | None) -> str:
        if av is None or av.value is None: return ""
        return str(av.value)

    def _list(self, av: AttributedValue | None) -> list:
        if av is None or av.value is None: return []
        v = av.value
        return v if isinstance(v, list) else [v] if v else []
