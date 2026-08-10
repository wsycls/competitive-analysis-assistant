"""
Step 6: Deep Analysis of 3 Core Competitors.

Only analyzes the 3 manually-selected core competitors.
Each competitor gets an independent analysis pass.
Data sources prioritized: App Store → Official website → Developer site →
  Release notes → Company filings → Manual Qimai data → Authoritative media →
  General web → User-uploaded supplementary materials.

Outputs:
  runs/{run_id}/06_core_competitor_analysis.json
  runs/{run_id}/06_cross_comparison.json
  runs/{run_id}/06_sources.json
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional


@dataclass
class CompetitorDeepAnalysis:
    """Deep analysis result for one core competitor."""
    app_id: str = ""
    app_name: str = ""
    # Positioning
    one_liner: str = ""
    slogan: str = ""
    target_audience: str = ""
    needs_solved: str = ""
    # History
    development_history: list[str] = field(default_factory=list)
    current_version: str = ""
    # Features
    core_features: list[str] = field(default_factory=list)
    # Business model
    product_mode: str = ""
    monetization_model: str = ""
    # Users
    user_profile: str = ""
    gender_distribution: str = ""
    age_distribution: str = ""
    region_distribution: str = ""
    estimated_downloads: str = ""
    activity_level: str = ""
    user_reviews_summary: str = ""
    # Assessment
    core_strengths: list[str] = field(default_factory=list)
    core_weaknesses: list[str] = field(default_factory=list)
    learnings: list[str] = field(default_factory=list)
    pitfalls_to_avoid: list[str] = field(default_factory=list)
    insights_for_target: str = ""
    # Metadata
    analysis_confidence: float = 0.0
    evidence_status: dict = field(default_factory=dict)  # field -> fact_type
    sources: list[dict] = field(default_factory=list)
    llm_model: str = ""
    llm_call_count: int = 0
    cache_hit: bool = False


@dataclass
class CrossComparison:
    """Cross-comparison of core competitors."""

    dimensions: dict = field(default_factory=dict)  # dimension -> {app_name: value}
    common_patterns: list[str] = field(default_factory=list)
    key_differences: list[str] = field(default_factory=list)
    market_gaps: list[str] = field(default_factory=list)
    competitive_landscape: str = ""


def _build_single_analysis_prompt(competitor: dict, qimai_data: dict | None,
                                   task_description: str) -> str:
    """Build analysis prompt for a single competitor. Keeps tokens minimal."""
    name = competitor.get("app_name", "Unknown")
    prompt = f"""你是竞品分析专家。请对以下产品进行深度分析。

## 目标产品需求
{task_description[:200]}

## 产品信息
- 名称: {name}
- 开发商: {competitor.get('developer', '')}
- 分类: {competitor.get('primary_genre', '')}
- 评分: {competitor.get('rating', 0)} ({competitor.get('rating_count', 0)}条评论)
- 版本: {competitor.get('version', '')}
- 发布日期: {competitor.get('current_version_release_date', '')}
- 首发日期: {competitor.get('original_release_date', '')}
- 描述: {(competitor.get('description', '') or '')[:500]}
"""

    if qimai_data:
        dl = qimai_data.get("estimated_weekly_downloads", qimai_data.get("estimated_downloads_yesterday", ""))
        if dl:
            prompt += f"- 七麦近一周下载量估算: {dl}\n"

    prompt += """
## 请输出JSON（只输出JSON，不要其他内容）：
```json
{
  "one_liner": "一句话定位",
  "slogan": "产品slogan或口号",
  "target_audience": "目标人群描述",
  "needs_solved": "解决的核心需求",
  "development_history": ["发展里程碑1", "发展里程碑2"],
  "core_features": ["核心功能1", "核心功能2", "核心功能3"],
  "product_mode": "产品模式",
  "monetization_model": "盈利方式",
  "user_profile": "用户画像简述",
  "gender_distribution": "性别分布（如可推断）",
  "age_distribution": "年龄分布（如可推断）",
  "region_distribution": "地域分布（如可推断）",
  "core_strengths": ["核心优势1", "核心优势2"],
  "core_weaknesses": ["核心弱点1", "核心弱点2"],
  "learnings": ["可借鉴之处1", "可借鉴之处2"],
  "pitfalls_to_avoid": ["应避免的问题1"],
  "insights_for_target": "对目标产品的启示",
  "analysis_confidence": 0.0-1.0
}
```
对于无法确定的信息，用空字符串或空数组，不要编造数据。
在没有直接证据时，可在相应字段标注为"分析推断"或"待验证假设"。
必须保留示例中的全部字段名，禁止把 core_features 改名为 features、key_features 或中文键名。
core_features、core_strengths、core_weaknesses 等复数字段必须是 JSON 数组；未知时也必须输出空数组 []。
"""
    return prompt


def _build_cross_comparison_prompt(analyses: list[dict], task_description: str) -> str:
    """Build cross-comparison prompt from individual analyses."""
    names = [a.get("app_name", f"Product {i+1}") for i, a in enumerate(analyses)]
    prompt = f"""你是竞品分析专家。请对以下{len(analyses)}个产品进行横向比较。

## 目标产品需求
{task_description[:200]}

## 已选核心竞品分析摘要
"""
    for i, a in enumerate(analyses):
        prompt += f"""
### {a.get('app_name', f'产品{i+1}')}
- 定位: {a.get('one_liner', '')}
- 目标人群: {a.get('target_audience', '')}
- 产品模式: {a.get('product_mode', '')}
- 盈利方式: {a.get('monetization_model', '')}
- 核心优势: {', '.join(a.get('core_strengths', []))}
- 核心弱点: {', '.join(a.get('core_weaknesses', []))}
"""

    prompt += """
## 请输出JSON（只输出JSON）：
```json
{
  "common_patterns": ["已选竞品的共同模式1", "共同模式2"],
  "key_differences": ["关键差异1", "关键差异2", "关键差异3"],
  "market_gaps": ["已选竞品都未很好满足的需求1", "市场空白2"],
  "competitive_landscape": "竞争格局一句话总结"
}
```
"""
    return prompt


_COMPETITOR_ANALYSIS_KEYS = (
    "one_liner", "target_audience", "needs_solved", "core_features",
    "product_mode", "monetization_model", "core_strengths", "core_weaknesses",
    "insights_for_target", "analysis_confidence",
)
_CROSS_COMPARISON_KEYS = (
    "common_patterns", "key_differences", "market_gaps", "competitive_landscape",
)

_COMPETITOR_FIELD_ALIASES = {
    "one_liner": ("positioning", "product_positioning", "一句话定位"),
    "target_audience": ("target_users", "target_user", "目标人群"),
    "needs_solved": ("user_needs", "pain_points", "解决需求"),
    "core_features": ("features", "key_features", "feature_list", "核心功能", "主要功能"),
    "product_mode": ("product_model", "产品模式"),
    "monetization_model": ("monetization", "revenue_model", "盈利方式", "盈利模式"),
    "core_strengths": ("strengths", "advantages", "核心优势"),
    "core_weaknesses": ("weaknesses", "disadvantages", "核心弱点"),
    "insights_for_target": ("insights", "recommendations", "启示"),
    "analysis_confidence": ("confidence", "置信度"),
}

_LIST_FIELDS = {
    "development_history", "core_features", "core_strengths", "core_weaknesses",
    "learnings", "pitfalls_to_avoid", "common_patterns", "key_differences",
    "market_gaps",
}

# ── JSON repair helpers (local, no API calls) ──────────────────────────


def _fix_unescaped_quotes(text: str) -> str:
    """Fix unescaped double quotes inside JSON string values.

    Uses a character-by-character state machine that tracks:
      - in_string / is_value : whether the current string is a value (after ``:``)
      - stack                 : ``{`` / ``[`` nesting to detect array elements
      - escape_next           : backslash-escaped characters pass through

    When a ``"`` appears inside a value string and is NOT followed by a
    structural character (``,`` ``}`` ``]`` ``:``), it is treated as an
    unescaped inner quote and repaired to ``\\"``.

    This is a *local* repair — no LLM / API calls.
    """
    result: list[str] = []
    in_string = False
    is_value = False  # only meaningful when in_string is True
    escape_next = False
    stack: list[str] = []  # '{' or '['

    for i, ch in enumerate(text):
        if escape_next:
            escape_next = False
            result.append(ch)
            continue

        if ch == '\\':
            escape_next = True
            result.append(ch)
            continue

        if ch == '"':
            if not in_string:
                # Entering a string — is it a key or a value?
                in_string = True
                prev_text = ''.join(result).rstrip()
                if prev_text.endswith(':'):
                    is_value = True
                elif stack and stack[-1] == '[':
                    # Array elements are values, not keys
                    is_value = True
                elif prev_text.endswith(',') and stack and stack[-1] == '[':
                    is_value = True
                else:
                    is_value = False  # object key
                result.append(ch)
            else:
                # Potentially exiting a string — inspect what follows.
                j = i + 1
                while j < len(text) and text[j] in ' \t\n\r':
                    j += 1
                next_ch = text[j] if j < len(text) else ''

                if next_ch in '}],:' or j >= len(text):
                    # Genuine terminator — followed by structural char or EOF.
                    in_string = False
                    is_value = False
                    result.append(ch)
                elif is_value:
                    # Inside a value string, this quote is NOT followed by a
                    # structural char → unescaped inner quote → escape it.
                    result.append('\\"')
                else:
                    # Inside a key string — should end before ``:``.
                    # Close it anyway (already broken JSON at this point).
                    in_string = False
                    result.append(ch)
        else:
            if not in_string:
                if ch == '{':
                    stack.append('{')
                elif ch == '[':
                    stack.append('[')
                elif ch == '}':
                    if stack and stack[-1] == '{':
                        stack.pop()
                elif ch == ']':
                    if stack and stack[-1] == '[':
                        stack.pop()
            result.append(ch)

    return ''.join(result)


def _repair_json(raw: str) -> str | None:
    """Attempt local JSON repair: code fences + unescaped quotes.

    Extraction priority:
      1. `` ```json … ``` `` block found **anywhere** in *raw* (``re.search``).
      2. If no fence, slice from the first ``{`` to the last ``}``.

    After extraction, unescaped inner double-quotes inside string values
    are repaired via ``_fix_unescaped_quotes()``.

    Returns a *repaired JSON string* or None.  Never calls an external API.
    """
    import re
    text = ""

    # ── 1. Extract ```json … ``` from anywhere in the response ─────
    fence_match = re.search(
        r'```(?:json)?\s*\n?(.*?)\n?\s*```', raw, re.DOTALL,
    )
    if fence_match:
        text = fence_match.group(1).strip()
    else:
        # ── 2. No fences → first { … last } ────────────────────────
        first_brace = raw.find('{')
        last_brace = raw.rfind('}')
        if first_brace == -1 or last_brace == -1 or first_brace >= last_brace:
            return None
        text = raw[first_brace:last_brace + 1].strip()

    if not text:
        return None

    # ── 3. Fix unescaped double quotes inside string values ────────
    return _fix_unescaped_quotes(text)


def _normalise_llm_fields(parsed: dict, aliases: dict[str, tuple[str, ...]]) -> dict:
    """Normalise common model key aliases and obvious container mismatches."""
    result = dict(parsed)

    # Some models wrap the requested object in a generic top-level key.
    for wrapper in ("analysis", "result", "data", "output"):
        nested = result.get(wrapper)
        if isinstance(nested, dict):
            result = {**result, **nested}
            break

    for canonical, alternatives in aliases.items():
        if canonical in result:
            continue
        for alternative in alternatives:
            if alternative in result:
                result[canonical] = result[alternative]
                break

    for key in _LIST_FIELDS:
        value = result.get(key)
        if isinstance(value, str):
            stripped = value.strip()
            result[key] = [stripped] if stripped else []
        elif value is None and key in result:
            result[key] = []

    return result


def _try_llm_analysis(prompt: str, cache_key: str, ctx, label: str = "",
                      required_keys: tuple[str, ...] = (),
                      field_aliases: dict[str, tuple[str, ...]] | None = None,
                      local_defaults: dict | None = None,
                      usage: dict | None = None) -> dict | None:
    """Try LLM analysis with caching. Returns parsed JSON or None."""
    field_aliases = field_aliases or {}
    local_defaults = local_defaults or {}
    usage = usage if usage is not None else {}

    def bump(key: str) -> None:
        usage[key] = int(usage.get(key, 0) or 0) + 1

    call_attempted = False
    call_resolved = False
    try:
        from lib.llm_client import create_llm_client_from_env
        from lib.llm_cache import get_cache, CacheEntry
        import hashlib
        import json
        import re

        client = create_llm_client_from_env()
        if not callable(getattr(client, "complete", None)):
            ctx.log(f"  [{label}] LLM client does not support complete(); cannot analyze")
            return None

        fingerprint = hashlib.sha256(prompt.encode()).hexdigest()[:16]
        cache = get_cache()
        cache_full_key = f"{cache_key}_{fingerprint}"
        def parse_object(raw: str) -> tuple[dict | None, str | None]:
            """Parse LLM JSON response.  Returns (dict, None) on success
            or (None, reason) on failure where *reason* is one of
            ``'syntax_error'`` / ``'not_dict'``.
            """
            # ── Attempt 1: standard json.loads() ──────────────────
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return parsed, None
                return None, "not_dict"
            except (json.JSONDecodeError, TypeError):
                pass

            # ── Attempt 2: local repair (code fence extraction + unescaped quotes) ──
            repaired = _repair_json(raw)
            if repaired is not None:
                try:
                    parsed = json.loads(repaired)
                    if isinstance(parsed, dict):
                        return parsed, None
                    return None, "not_dict"
                except (json.JSONDecodeError, TypeError):
                    pass

            return None, "syntax_error"

        cached_entry = cache.get(cache_full_key)
        if cached_entry is not None:
            ctx.log(f"  [{label}] LLM cache HIT")
            parsed, parse_error = parse_object(cached_entry.result_json)
            if parsed is not None:
                parsed = _normalise_llm_fields(parsed, field_aliases)
            if parsed is not None and all(key in parsed for key in required_keys):
                bump("cache_hits")
                parsed["_cache_hit"] = True
                return parsed
            if parse_error:
                ctx.log(f"  [{label}] Cached LLM result JSON parse error ({parse_error}); ignoring it")
            else:
                ctx.log(f"  [{label}] Cached LLM result is incomplete; ignoring it")

        ctx.log(f"  [{label}] Calling LLM...")
        bump("attempted")
        call_attempted = True
        response = client.complete(prompt)

        if response:
            parsed, parse_error = parse_object(response)
            if parsed is not None:
                parsed = _normalise_llm_fields(parsed, field_aliases)

            # ── JSON syntax error → bail out early with clear reason ──
            if parse_error:
                ctx.log(
                    f"  [{label}] JSON parse error in LLM response: "
                    f"{parse_error} — raw length={len(response)}, "
                    f"preview={str(response)[:120]}"
                )
                bump("failed")
                call_resolved = True
                return None

            # parsed is guaranteed to be a dict at this point
            missing = [key for key in required_keys if key not in parsed]
            locally_repaired = []
            if missing:
                for key in list(missing):
                    if key in local_defaults:
                        default = local_defaults[key]
                        parsed[key] = list(default) if isinstance(default, list) else default
                        locally_repaired.append(key)
                        missing.remove(key)
                if locally_repaired:
                    ctx.log(
                        f"  [{label}] LLM omitted {locally_repaired}; "
                        "filled locally without another LLM call"
                    )

            if missing:
                ctx.log(
                    f"  [{label}] LLM response parsed OK but "
                    f"missing required fields: {missing}"
                )
                bump("failed")
                call_resolved = True
                return None

            canonical_json = json.dumps(parsed, ensure_ascii=False, sort_keys=True)
            entry = CacheEntry(
                fingerprint=cache_full_key,
                competitor_id=label,
                task_type="deep_analysis",
                result_json=canonical_json,
            )
            cache.put(cache_full_key, entry)
            cache.save()
            bump("successful")
            call_resolved = True
            parsed["_cache_hit"] = False
            return parsed

        bump("failed")
        call_resolved = True
        ctx.log(f"  [{label}] LLM returned an empty response")

    except Exception as e:
        if call_attempted and not call_resolved:
            bump("failed")
        ctx.log(f"  [{label}] LLM call failed: {e}")

    return None


def _rule_based_analysis(competitor: dict, qimai_data: dict | None) -> dict:
    """Minimal rule-based analysis when LLM is unavailable."""
    name = competitor.get("app_name", "Unknown")
    genre = competitor.get("primary_genre", "")
    desc = (competitor.get("description", "") or "")[:500]
    rating = competitor.get("rating", 0)

    features = []
    feature_kw = ["聊天", "语音", "视频", "动态", "社区", "匹配", "直播", "游戏",
                  "房间", "群组", "广场", "消息", "通讯", "分享", "发现"]
    for kw in feature_kw:
        if kw in desc:
            features.append(kw)

    return {
        "app_id": competitor.get("app_id", ""),
        "app_name": name,
        "one_liner": f"{name} - {genre}类应用",
        "slogan": "",
        "target_audience": "泛大众" if "泛" not in desc else "社交用户",
        "needs_solved": "社交与通讯需求",
        "development_history": [],
        "current_version": competitor.get("version", ""),
        "core_features": features[:5] if features else ["社交功能"],
        "product_mode": "信息不足",
        "monetization_model": "未确认",
        "user_profile": "",
        "gender_distribution": "",
        "age_distribution": "",
        "region_distribution": "",
        "estimated_downloads": str(qimai_data.get("estimated_weekly_downloads", qimai_data.get("estimated_downloads_yesterday", ""))) if qimai_data else "",
        "activity_level": "活跃" if rating >= 4.0 else "一般",
        "user_reviews_summary": f"评分{rating}，共{competitor.get('rating_count', 0)}条评论",
        "core_strengths": ["功能完整"] if features else ["信息不足，无法评估"],
        "core_weaknesses": ["信息不足，无法评估"],
        "learnings": ["需进一步调研"],
        "pitfalls_to_avoid": [],
        "insights_for_target": "需进一步深度调研",
        "analysis_confidence": 0.3,
        "evidence_status": {"overall": "analysis_inference"},
        "sources": [{"type": "app_store", "url": competitor.get("app_store_url", "")}],
        "llm_model": "rule_based",
        "llm_call_count": 0,
        "cache_hit": False,
        "_rule_fallback": True,
    }


def run(ctx, selected_core_competitors: list[dict] | None = None,
        qimai_data: dict | None = None,
        competitors_data: list[dict] | None = None,
        task_description: str = "",
        previous_data: dict | None = None) -> dict:
    """
    Execute Step 6: Deep analysis of exactly 3 core competitors.

    Args:
        ctx: OrchCtx context object
        selected_core_competitors: List of 3 selected competitor dicts
        qimai_data: Dict of app_id -> QimaiDataEntry from manual input
        competitors_data: Full base data from Step 2
        task_description: Task description
        previous_data: Previous step output (for retry/checkpoint)

    Returns:
        dict with keys: analyses, cross_comparison, sources, stats
    """
    if selected_core_competitors is None:
        selected_core_competitors = []
    if qimai_data is None:
        qimai_data = {}
    if competitors_data is None:
        competitors_data = []
    if isinstance(competitors_data, dict):
        competitors_data = competitors_data.get("competitors", [])

    # Require at least 3
    if len(selected_core_competitors) < 3:
        ctx.log(f"  ⚠ Expected at least 3 core competitors, got {len(selected_core_competitors)}")
        if not selected_core_competitors:
            ctx.error("No core competitors selected. Cannot proceed.")
            return {
                "step": 6,
                "step_name": "深度分析",
                "error": "no_core_competitors",
                "analyses": [],
                "cross_comparison": {},
                "sources": [],
            }

    ctx.log(f"Step 6: Deep analysis of {len(selected_core_competitors)} core competitors")

    # Build competitor data lookup
    comp_map = {str(c.get("app_id", "")): c for c in competitors_data}

    analyses = []
    all_sources = []
    usage = {"attempted": 0, "successful": 0, "failed": 0, "cache_hits": 0}

    for i, core in enumerate(selected_core_competitors):
        app_id = str(core.get("app_id", ""))
        app_name = core.get("app_name", f"Competitor {i+1}")
        ctx.log(f"  [{i+1}/{len(selected_core_competitors)}] Analyzing: {app_name}")

        # Get full data
        full_data = comp_map.get(app_id, core)
        qd = qimai_data.get(app_id, {}) if isinstance(qimai_data, dict) else {}

        # Try LLM analysis (max 1 call per competitor)
        prompt = _build_single_analysis_prompt(full_data, qd, task_description)
        llm_result = _try_llm_analysis(
            prompt,
            f"step6_analysis_{app_id}",
            ctx,
            label=app_name,
            required_keys=_COMPETITOR_ANALYSIS_KEYS,
            field_aliases=_COMPETITOR_FIELD_ALIASES,
            local_defaults={"core_features": []},
            usage=usage,
        )

        if llm_result and llm_result.get("_raw_response") is None:
            cache_hit = llm_result.pop("_cache_hit", False)
            # Fill in metadata
            llm_result["app_id"] = app_id
            llm_result["app_name"] = app_name
            llm_result["estimated_downloads"] = str(qd.get("estimated_weekly_downloads", qd.get("estimated_downloads_yesterday", ""))) if qd else ""
            llm_result["current_version"] = full_data.get("version", "")
            llm_result["activity_level"] = _infer_activity(full_data)
            llm_result["user_reviews_summary"] = (
                f"评分{full_data.get('rating', 0)}，共{full_data.get('rating_count', 0)}条评论"
            )
            llm_result["evidence_status"] = _infer_evidence_status(llm_result)
            llm_result["sources"] = _build_source_list(full_data, qd)
            llm_result["llm_model"] = "llm"
            llm_result["llm_call_count"] = 0 if cache_hit else 1
            llm_result["cache_hit"] = cache_hit
            analyses.append(llm_result)
            all_sources.extend(llm_result.get("sources", []))
        else:
            # LLM unavailable or failed — do NOT silently use rule-based as success
            ctx.error(f"  LLM failed for {app_name} — step 6 cannot proceed with rule-based fallback")
            return {
                "step": 6,
                "step_name": "深度分析",
                "error": f"LLM analysis failed for {app_name}",
                "analyses": analyses,  # partial results
                "cross_comparison": {},
                "sources": [],
                "stats": {
                    "competitors_analyzed": len(analyses),
                    "total_llm_calls": usage["attempted"],
                    "successful_llm_calls": usage["successful"],
                    "failed_llm_calls": usage["failed"],
                    "cache_hits": usage["cache_hits"],
                    "estimated_tokens": usage["attempted"] * 4000,
                    "estimated_cost_usd": round(usage["attempted"] * 0.02, 4),
                },
            }

    # Cross-comparison (max 1 LLM call)
    ctx.log(f"  Cross-comparison of {len(analyses)} products...")
    cross_prompt = _build_cross_comparison_prompt(analyses, task_description)
    cross_result = _try_llm_analysis(
        cross_prompt,
        "step6_cross_comparison",
        ctx,
        label="cross-compare",
        required_keys=_CROSS_COMPARISON_KEYS,
        usage=usage,
    )

    if cross_result and cross_result.get("_raw_response") is None:
        cache_hit = cross_result.pop("_cache_hit", False)
        cross_comparison = cross_result
    else:
        ctx.error("  LLM cross-comparison failed — step 6 is incomplete")
        return {
            "step": 6,
            "step_name": "深度分析",
            "error": "LLM cross-comparison failed",
            "analyses": analyses,
            "cross_comparison": {},
            "sources": _dedupe_sources(all_sources),
            "stats": {
                "competitors_analyzed": len(analyses),
                "total_llm_calls": usage["attempted"],
                "successful_llm_calls": usage["successful"],
                "failed_llm_calls": usage["failed"],
                "cache_hits": usage["cache_hits"],
                "estimated_tokens": usage["attempted"] * 4000,
                "estimated_cost_usd": round(usage["attempted"] * 0.02, 4),
            },
        }

    ctx.log(f"Step 6 complete: {len(analyses)} analyses, "
            f"{usage['attempted']} LLM calls, {usage['cache_hits']} cache hits")

    return {
        "step": 6,
        "step_name": "深度分析",
        "generated_at": datetime.now().isoformat(),
        "analyses": analyses,
        "cross_comparison": cross_comparison,
        "sources": _dedupe_sources(all_sources),
        "stats": {
            "competitors_analyzed": len(analyses),
            "total_llm_calls": usage["attempted"],
            "successful_llm_calls": usage["successful"],
            "failed_llm_calls": usage["failed"],
            "cache_hits": usage["cache_hits"],
            "estimated_tokens": usage["attempted"] * 4000,  # rough estimate
            "estimated_cost_usd": round(usage["attempted"] * 0.02, 4),
        },
    }


def _infer_activity(full_data: dict) -> str:
    """Infer activity level from version date."""
    vdate = full_data.get("current_version_release_date", "")
    if vdate:
        try:
            dt = datetime.fromisoformat(vdate.replace("Z", "+00:00"))
            months = (datetime.now() - dt.replace(tzinfo=None)).days / 30
            if months < 1:
                return "高度活跃"
            elif months < 3:
                return "活跃"
            elif months < 6:
                return "较活跃"
            elif months < 12:
                return "一般"
            else:
                return "更新较慢"
        except (ValueError, TypeError):
            pass
    return "未知"


def _infer_evidence_status(analysis: dict) -> dict:
    """Infer evidence status for each field."""
    status = {}
    app_store_fields = {"current_version", "core_features", "user_reviews_summary"}
    inference_fields = {"one_liner", "slogan", "target_audience", "needs_solved",
                        "product_mode", "monetization_model", "core_strengths",
                        "core_weaknesses", "learnings", "pitfalls_to_avoid",
                        "insights_for_target", "competitive_landscape"}
    uncertain_fields = {"gender_distribution", "age_distribution", "region_distribution",
                        "estimated_downloads", "activity_level", "user_profile",
                        "development_history"}

    for k, v in analysis.items():
        if k.startswith("_"):
            continue
        if k in app_store_fields:
            status[k] = "public_fact" if v else "unavailable"
        elif k in inference_fields:
            status[k] = "analysis_inference" if v else "unavailable"
        elif k in uncertain_fields:
            status[k] = "hypothesis" if v else "unavailable"
    return status


def _build_source_list(full_data: dict, qimai_data: dict | None) -> list[dict]:
    """Build source list for analysis."""
    sources = [{
        "type": "app_store",
        "name": "App Store",
        "url": full_data.get("app_store_url", ""),
        "collected_at": full_data.get("last_collected_at", datetime.now().isoformat()),
    }]
    dl_val = qimai_data.get("estimated_weekly_downloads", qimai_data.get("estimated_downloads_yesterday"))
    if qimai_data and dl_val:
        sources.append({
            "type": "qimai_manual",
            "name": "七麦数据（人工输入）",
            "url": "",
            "collected_at": qimai_data.get("_global_observed_at", qimai_data.get("observed_at", "")),
        })
    return sources


def _dedupe_sources(sources: list[dict]) -> list[dict]:
    """Deduplicate sources by URL."""
    seen = set()
    unique = []
    for s in sources:
        url = s.get("url", "")
        if url and url in seen:
            continue
        seen.add(url)
        unique.append(s)
    return unique
