"""
Stateless keyword suggestion service for the "新建竞品分析任务" two-stage flow.

Generates App Store search keywords from a product description using
a single lightweight LLM call. Does NOT create Runs, write to disk,
or start any workflow.

Cache key: fingerprint(normalized_description, app_store_region, prompt_version)
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# Prompt version — bump to invalidate stale/low-quality cached suggestions.
PROMPT_VERSION = "1.1.0"

# Cache directory
_CACHE_DIR = Path(".cache") / "keyword_suggestions"


@dataclass
class KeywordSuggestion:
    """Result of keyword suggestion generation."""
    interpreted_product_type: str = ""
    core_needs: list[str] = field(default_factory=list)
    target_users: list[str] = field(default_factory=list)
    usage_scenarios: list[str] = field(default_factory=list)
    search_keywords: list[str] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    short_explanation: str = ""
    suggestion_source: str = "llm"  # "llm" | "deterministic" | "cache"
    description_fingerprint: str = ""
    generated_at: str = ""

    def to_dict(self) -> dict:
        return {
            "interpreted_product_type": self.interpreted_product_type,
            "core_needs": self.core_needs,
            "target_users": self.target_users,
            "usage_scenarios": self.usage_scenarios,
            "search_keywords": self.search_keywords,
            "exclude_keywords": self.exclude_keywords,
            "short_explanation": self.short_explanation,
            "suggestion_source": self.suggestion_source,
            "description_fingerprint": self.description_fingerprint,
            "generated_at": self.generated_at,
        }


# ── Prompt template ──

_KEYWORD_SUGGESTION_PROMPT = """你是一个App Store竞品分析专家。请分析以下产品需求描述，生成用于App Store搜索的关键词。

## 产品需求描述
{description}

## App Store地区
{region_label}

## 任务

从需求描述中识别以下信息，然后生成搜索关键词：

### 需要识别的信息
1. **产品品类** — 这是什么类型的产品？
2. **核心功能** — 产品主要提供什么功能？
3. **使用场景** — 用户在什么场景下使用？
4. **目标用户** — 目标用户群体是谁？
5. **用户需求** — 满足用户的什么核心需求？
6. **竞品名称** — 用户明确提到的竞品名称
7. **相邻产品类型** — 相关的但不完全相同的产品类型
8. **应排除的无关类型** — 明确不相关的类型

### 关键词生成规则
- **品类词**：能描述产品所属类型的词
- **功能词**：与核心功能相关的搜索词
- **场景词**：与使用场景相关的搜索词
- **用户需求词**：用户会用来搜索解决问题的词
- **相邻品类词**：相关的但不完全一样的品类词
- **竞品名称**：用户明确提到的竞品名称

### 排除规则
- 不要生成过于宽泛无法发现有效竞品的词，例如：游戏、软件、应用、娱乐、产品
- 排除关键词用于过滤搜索结果中的不相关App
- 排除词同样不能过于宽泛

### 数量
- 搜索关键词：8～15个
- 排除关键词：0～8个

## 输出格式
严格返回以下JSON格式，不要输出任何解释性文字、代码块标记或前言：

{{
  "interpreted_product_type": "你理解的产品类型",
  "core_needs": ["用户核心需求1", "用户核心需求2"],
  "target_users": ["目标用户1", "目标用户2"],
  "usage_scenarios": ["使用场景1", "使用场景2"],
  "search_keywords": ["关键词1", "关键词2", "关键词3"],
  "exclude_keywords": ["排除词1", "排除词2"],
  "short_explanation": "简短说明关键词覆盖了哪些方向"
}}

只输出JSON对象，不要其他内容。"""

_REGION_LABELS = {
    "cn": "中国区 (中国大陆)",
    "us": "美国区 (United States)",
    "jp": "日本区 (日本)",
}


def _region_label(region: str) -> str:
    return _REGION_LABELS.get(region, f"{region}区")


def _make_fingerprint(description: str, region: str) -> str:
    """Create a stable fingerprint for caching."""
    # Normalize description: strip, lowercase, collapse whitespace
    normalized = " ".join(description.strip().lower().split())
    raw = f"{normalized}|{region}|v{PROMPT_VERSION}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _cache_path(fingerprint: str) -> Path:
    """Get the cache file path for a fingerprint."""
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return _CACHE_DIR / f"{fingerprint}.json"


def _load_cache(fingerprint: str) -> dict | None:
    """Load a cached suggestion."""
    path = _cache_path(fingerprint)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Deterministic fallbacks are intentionally not reusable: an LLM outage
        # must not permanently poison later requests for the same description.
        if isinstance(data, dict) and _is_cacheable_suggestion(data):
            return data
        path.unlink(missing_ok=True)
    except Exception:
        pass
    return None


def _save_cache(fingerprint: str, data: dict) -> None:
    """Save a suggestion to cache."""
    try:
        path = _cache_path(fingerprint)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass  # Non-fatal


def _extract_json(text: str) -> dict | None:
    """Extract JSON from LLM output."""
    # Try direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Try ```json ... ``` block
    m = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    # Try first { ... } block (outermost)
    m = re.search(r'\{.*\}', text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    return None


def _normalize_keywords(keywords: list) -> list[str]:
    """Normalize keywords: strip whitespace, remove empty, deduplicate."""
    seen = set()
    result = []
    for kw in keywords:
        if not isinstance(kw, str):
            continue
        cleaned = kw.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


_BROAD_SOLO_KEYWORDS = {"游戏", "软件", "应用", "娱乐", "产品", "平台"}
_SENTENCE_PREFIXES = (
    "我想", "我希望", "我需要", "想要", "做一个", "要做", "可以", "能够",
    "然后", "还能", "并且", "进行", "通过", "用于", "希望",
)


def _is_search_keyword(value: str) -> bool:
    """Return True only for short App Store search terms, not prose clauses."""
    keyword = value.strip().strip("，,。；;：:！!？?、\"'（）()[]【】")
    if not 2 <= len(keyword) <= 18:
        return False
    if keyword in _BROAD_SOLO_KEYWORDS:
        return False
    if any(keyword.startswith(prefix) for prefix in _SENTENCE_PREFIXES):
        return False
    if re.search(r"[，,。；;！!？?]", keyword):
        return False
    # Long connective phrases are descriptions, not search intentions.
    if len(keyword) > 8 and any(token in keyword for token in (
        "然后", "还能", "进行", "更多内容", "来解锁", "可以和", "从而", "以及",
    )):
        return False
    return True


def _clean_search_keywords(keywords: list) -> list[str]:
    """Normalize and remove prose-like or overly broad search keywords."""
    return [kw for kw in _normalize_keywords(keywords) if _is_search_keyword(kw)]


def _is_cacheable_suggestion(data: dict) -> bool:
    """Only cache validated LLM suggestions containing at least 3 good terms."""
    if data.get("suggestion_source") == "deterministic":
        return False
    return len(_clean_search_keywords(data.get("search_keywords") or [])) >= 3


# Ordered from specific to generic.  These rules are the offline safety net;
# they do not replace the LLM, but must still produce useful App Store queries.
_CATEGORY_RULES = (
    (
        ("乙女", "女性向恋爱", "男主角谈恋爱", "恋爱互动"),
        "乙女恋爱游戏",
        ("乙女游戏", "女性向游戏", "恋爱养成", "剧情恋爱", "角色互动", "男友养成", "互动剧情"),
        ("恋爱陪伴", "剧情互动", "角色养成"),
        ("女性向游戏用户",),
        ("沉浸式恋爱剧情", "角色互动与养成"),
    ),
    (
        ("开放世界", "大世界", "高自由度", "自由探索"),
        "开放世界角色扮演游戏",
        ("开放世界", "开放世界RPG", "动作RPG", "角色扮演", "探索冒险", "高自由度游戏"),
        ("自由探索", "角色养成", "战斗冒险"),
        ("角色扮演游戏用户",),
        ("开放世界探索", "角色成长与战斗"),
    ),
    (
        ("社交", "聊天", "交友", "通讯", "陌生人"),
        "社交沟通应用",
        ("社交聊天", "即时通讯", "兴趣社交", "陌生人交友", "语音聊天", "同城交友"),
        ("沟通交流", "关系建立", "兴趣匹配"),
        ("社交应用用户",),
        ("在线聊天", "兴趣交友"),
    ),
    (
        ("短视频", "视频社区", "视频创作", "直播"),
        "视频内容应用",
        ("短视频", "视频社区", "视频创作", "直播平台", "内容创作", "视频剪辑"),
        ("内容消费", "视频创作", "社区互动"),
        ("视频内容用户",),
        ("观看与创作视频",),
    ),
    (
        ("记账", "账本", "收支", "财务管理"),
        "个人记账工具",
        ("记账软件", "个人记账", "手机账本", "收支记录", "预算管理", "财务管理"),
        ("记录收支", "预算控制"),
        ("个人财务管理用户",),
        ("日常记账", "预算规划"),
    ),
    (
        ("健身", "运动训练", "减脂", "跑步"),
        "运动健身应用",
        ("健身训练", "运动记录", "减脂计划", "跑步记录", "居家健身", "健身课程"),
        ("运动记录", "训练指导"),
        ("运动健身用户",),
        ("日常训练", "运动数据记录"),
    ),
    (
        ("学习", "课程", "教育", "背单词", "题库"),
        "学习教育应用",
        ("在线学习", "学习工具", "课程学习", "题库练习", "背单词", "学习计划"),
        ("知识学习", "练习巩固"),
        ("学习用户",),
        ("自主学习", "课程与练习"),
    ),
    (
        ("笔记", "待办", "效率", "日程", "项目管理"),
        "效率工具",
        ("笔记软件", "待办清单", "日程管理", "效率工具", "知识管理", "项目管理"),
        ("信息整理", "任务管理"),
        ("个人效率工具用户",),
        ("记录与任务规划",),
    ),
    (
        ("AI助手", "人工智能", "AI聊天", "智能助手"),
        "AI助手应用",
        ("AI助手", "AI聊天", "智能问答", "AI写作", "人工智能应用", "效率助手"),
        ("智能问答", "内容生成"),
        ("AI工具用户",),
        ("智能问答与创作",),
    ),
    (
        ("电商", "网购", "购物商城", "商品交易"),
        "电商购物应用",
        ("购物商城", "网上购物", "电商平台", "商品比价", "优惠购物", "品牌商城"),
        ("商品购买", "价格比较"),
        ("网络购物用户",),
        ("在线选购商品",),
    ),
    (
        ("旅行", "旅游", "机票", "酒店预订", "出行攻略"),
        "旅行出行应用",
        ("旅游攻略", "旅行规划", "酒店预订", "机票预订", "自由行", "行程助手"),
        ("行程规划", "交通住宿预订"),
        ("旅行用户",),
        ("旅行前规划与预订",),
    ),
    (
        ("求职", "招聘", "找工作", "职位"),
        "招聘求职应用",
        ("招聘软件", "求职找工作", "职位招聘", "校园招聘", "兼职招聘", "人才招聘"),
        ("职位发现", "人才匹配"),
        ("求职者与招聘方",),
        ("求职与招聘",),
    ),
    (
        ("医疗", "健康管理", "问诊", "用药"),
        "医疗健康应用",
        ("健康管理", "在线问诊", "用药提醒", "医疗服务", "健康记录", "医生咨询"),
        ("健康记录", "医疗咨询"),
        ("健康服务用户",),
        ("日常健康管理",),
    ),
    (
        ("企业协作", "团队协作", "办公协同", "客户管理"),
        "企业协作工具",
        ("团队协作", "企业办公", "项目协作", "客户管理", "任务管理", "办公自动化"),
        ("协同办公", "业务管理"),
        ("企业与团队用户",),
        ("团队协作与业务管理",),
    ),
    (
        ("游戏", "闯关", "角色养成", "战斗"),
        "手机游戏",
        ("角色扮演游戏", "剧情游戏", "角色养成", "冒险游戏", "互动游戏"),
        ("娱乐体验", "角色成长"),
        ("手机游戏用户",),
        ("剧情体验与角色成长",),
    ),
)

_FEATURE_RULES = (
    (("谈恋爱", "恋爱", "约会"), ("恋爱养成", "角色互动")),
    (("升级", "养成", "成长"), ("角色养成", "成长系统")),
    (("闯关", "关卡"), ("剧情闯关", "关卡挑战")),
    (("换装", "服装"), ("换装养成",)),
    (("抽卡", "卡池"), ("抽卡养成",)),
    (("语音", "通话"), ("语音聊天",)),
    (("匹配", "推荐"), ("智能匹配",)),
    (("社区", "动态"), ("兴趣社区",)),
)


def _extract_reference_products(description: str) -> list[str]:
    """Extract explicitly mentioned reference products without trailing prose."""
    results: list[str] = []
    pattern = r"(?:类似(?:的产品)?(?:有|包括)?|例如|比如|竞品(?:有|包括)?)[：:\s]*([^。；;]+)"
    for match in re.finditer(pattern, description):
        segment = re.split(r"(?:等等|等产品|等应用)", match.group(1), maxsplit=1)[0]
        for item in re.split(r"[、，,和及与/]", segment):
            name = re.sub(r"^(?:像|如)", "", item.strip())
            if 2 <= len(name) <= 16 and _is_search_keyword(name):
                results.append(name)
    return _normalize_keywords(results)


def _deterministic_keywords(description: str) -> KeywordSuggestion:
    """Deterministic fallback: extract keywords from description when LLM fails.

    Uses an offline category/feature lexicon plus explicit reference-product
    extraction.  It deliberately never treats a whole requirement clause as
    a keyword.
    """
    keywords: list[str] = []
    product_type = ""
    core_needs: list[str] = []
    target_users: list[str] = []
    usage_scenarios: list[str] = []

    # Extract quoted or bracketed product names.
    quoted = re.findall(r'[「『“]([^」』”]+)[」』”]', description)
    quoted += re.findall(r'"([^"]+)"', description)
    quoted += re.findall(r"'([^']+)'", description)
    for q in quoted:
        q = q.strip()
        if _is_search_keyword(q):
            keywords.append(q)

    # Explicitly named reference products are high-value App Store queries.
    keywords.extend(_extract_reference_products(description))

    # Use the first matching category (rules are ordered specific → generic).
    for triggers, category, category_keywords, needs, users, scenarios in _CATEGORY_RULES:
        if any(trigger in description for trigger in triggers):
            product_type = category
            keywords.extend(category_keywords)
            core_needs.extend(needs)
            target_users.extend(users)
            usage_scenarios.extend(scenarios)
            break

    # Add feature-specific search intentions across categories.
    for triggers, feature_keywords in _FEATURE_RULES:
        if any(trigger in description for trigger in triggers):
            keywords.extend(feature_keywords)

    keywords = _clean_search_keywords(keywords)[:15]

    return KeywordSuggestion(
        interpreted_product_type=product_type,
        core_needs=_normalize_keywords(core_needs),
        target_users=_normalize_keywords(target_users),
        usage_scenarios=_normalize_keywords(usage_scenarios),
        search_keywords=keywords,
        exclude_keywords=[],
        short_explanation="当前未检测到可用LLM，已按品类、功能、场景和参考产品生成可搜索短词，请确认后创建任务。",
        suggestion_source="deterministic",
        generated_at=datetime.now().isoformat(),
    )


def _validate_and_clean_suggestion(data: dict) -> KeywordSuggestion:
    """Validate and clean LLM output, ensuring required fields."""
    def _clean_str_list(items) -> list[str]:
        """Clean a list of strings, filtering None and empty."""
        result = []
        for item in (items or []):
            if item is None:
                continue
            s = str(item).strip()
            if s and s != "None":
                result.append(s)
        return result

    return KeywordSuggestion(
        interpreted_product_type=str(data.get("interpreted_product_type", "")).strip(),
        core_needs=_clean_str_list(data.get("core_needs") or []),
        target_users=_clean_str_list(data.get("target_users") or []),
        usage_scenarios=_clean_str_list(data.get("usage_scenarios") or []),
        search_keywords=_clean_search_keywords(data.get("search_keywords") or []),
        exclude_keywords=_normalize_keywords(data.get("exclude_keywords") or []),
        short_explanation=str(data.get("short_explanation", "")).strip(),
        suggestion_source="llm",
        generated_at=datetime.now().isoformat(),
    )


# ── Main service function ──

def generate_keyword_suggestions(
    description: str,
    app_store_region: str = "cn",
    force_refresh: bool = False,
) -> KeywordSuggestion:
    """Generate keyword suggestions from a product description.

    Flow:
    1. Check cache (unless force_refresh)
    2. Try LLM call
    3. If LLM fails, fall back to deterministic extraction
    4. Cache only validated LLM results; never cache deterministic fallbacks

    This function is STATELESS — no Run is created, no directory is written.
    """
    if not description or not description.strip():
        return KeywordSuggestion(
            suggestion_source="deterministic",
            short_explanation="需求描述为空",
            generated_at=datetime.now().isoformat(),
        )

    description = description.strip()
    fingerprint = _make_fingerprint(description, app_store_region)

    # ── Check cache ──
    if not force_refresh:
        cached = _load_cache(fingerprint)
        if cached:
            sug = _validate_and_clean_suggestion(cached)
            sug.suggestion_source = "cache"
            sug.description_fingerprint = fingerprint
            sug.generated_at = cached.get("generated_at", sug.generated_at)
            return sug

    # ── Try LLM ──
    try:
        from lib.llm_client import create_llm_client_from_env, NoOpLLMClient

        client = create_llm_client_from_env()

        if isinstance(client, NoOpLLMClient):
            # LLM not available — use deterministic fallback
            sug = _deterministic_keywords(description)
            sug.description_fingerprint = fingerprint
            return sug

        # Build prompt
        prompt = _KEYWORD_SUGGESTION_PROMPT.format(
            description=description,
            region_label=_region_label(app_store_region),
        )

        complete = getattr(client, "complete", None)
        if not callable(complete):
            sug = _deterministic_keywords(description)
            sug.description_fingerprint = fingerprint
            return sug

        # Exactly one LLM request. Invalid output falls back locally to control cost.
        raw_output = complete(prompt)
        result = _extract_json(raw_output)
        if result is None:
            sug = _deterministic_keywords(description)
            sug.description_fingerprint = fingerprint
            sug.short_explanation = "LLM返回格式无效，已改用规则生成可搜索短词。"
            return sug

        sug = _validate_and_clean_suggestion(result)
        if len(sug.search_keywords) < 3:
            fallback = _deterministic_keywords(description)
            sug.search_keywords = _clean_search_keywords(
                sug.search_keywords + fallback.search_keywords
            )[:15]
            if not sug.interpreted_product_type:
                sug.interpreted_product_type = fallback.interpreted_product_type
            # The LLM did not produce a usable search strategy.  Mark the
            # result as deterministic and do not cache it; otherwise this
            # degraded output would look like a successful LLM result and
            # could poison future requests for the same description.
            sug.suggestion_source = "deterministic"
            sug.short_explanation = "LLM关键词不足，已使用规则补充并过滤为可搜索短词。"

        sug.description_fingerprint = fingerprint
        if _is_cacheable_suggestion(sug.to_dict()):
            _save_cache(fingerprint, sug.to_dict())
        return sug

    except Exception as exc:
        # Any exception → deterministic fallback
        sug = _deterministic_keywords(description)
        sug.description_fingerprint = fingerprint
        sug.short_explanation = (
            f"LLM调用失败（{type(exc).__name__}），已使用规则生成可搜索短词；"
            "该降级结果不会写入缓存。"
        )
        return sug


def clear_cache() -> int:
    """Clear all keyword suggestion cache. Returns count of removed files."""
    count = 0
    if _CACHE_DIR.exists():
        for f in _CACHE_DIR.glob("*.json"):
            try:
                f.unlink()
                count += 1
            except OSError:
                pass
    return count
