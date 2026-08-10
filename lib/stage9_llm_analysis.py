"""
Stage 9: LLM-powered deep competitor analysis.

Replaces deterministic rule-based analysis with LLM-driven analysis
that produces structured JSON per competitor, with:
- All facts cited to evidence IDs
- Unknown fields explicitly marked
- Inferences flagged
- No raw enum leakage (e.g., "content_platform")

Each competitor receives:
- Structured input (App Store data, classifications, top-K evidence)
- Strict JSON Schema for output
- Validation of returned data
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


# ============================================================================
# Output JSON Schema for competitor analysis
# ============================================================================

COMPETITOR_ANALYSIS_SCHEMA = {
    "type": "object",
    "required": [
        "product_positioning", "target_audience", "core_gameplay_loop",
        "open_world_design", "combat_system", "character_and_progression",
        "content_update_strategy", "monetization_model", "art_and_narrative",
        "social_and_ugc", "platform_strategy", "user_performance",
        "strengths", "weaknesses", "player_pain_points",
        "differentiation_opportunities", "risks", "data_gaps",
        "cited_evidence_ids", "confidence", "assumptions",
    ],
    "properties": {
        "product_positioning": {
            "type": "object",
            "required": ["summary", "genre", "platform", "evidence_ids"],
            "properties": {
                "summary": {"type": "string", "description": "中文产品定位概述（1-3句）"},
                "genre": {"type": "string", "description": "游戏品类，如'开放世界ARPG'"},
                "platform": {"type": "string", "description": "平台，如'iOS/Android/PC/PS5'"},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "target_audience": {
            "type": "object",
            "required": ["summary", "age_range", "interests", "evidence_ids"],
            "properties": {
                "summary": {"type": "string", "description": "中文目标用户描述"},
                "age_range": {"type": "string", "description": "年龄范围，如'18-35岁'"},
                "interests": {"type": "array", "items": {"type": "string"}, "description": "用户兴趣标签"},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "core_gameplay_loop": {
            "type": "object",
            "required": ["summary", "evidence_ids"],
            "properties": {
                "summary": {"type": "string", "description": "核心玩法循环描述"},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "open_world_design": {
            "type": "object",
            "required": ["summary", "map_scale", "exploration_mechanics", "evidence_ids"],
            "properties": {
                "summary": {"type": "string"},
                "map_scale": {"type": "string", "description": "如'七国地图/无缝大地图'"},
                "exploration_mechanics": {"type": "array", "items": {"type": "string"}},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "combat_system": {
            "type": "object",
            "required": ["summary", "combat_type", "unique_mechanics", "evidence_ids"],
            "properties": {
                "summary": {"type": "string"},
                "combat_type": {"type": "string", "description": "如'元素反应/高速动作/QTE'"},
                "unique_mechanics": {"type": "array", "items": {"type": "string"}},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "character_and_progression": {
            "type": "object",
            "required": ["summary", "character_system", "progression_system", "evidence_ids"],
            "properties": {
                "summary": {"type": "string"},
                "character_system": {"type": "string", "description": "如'角色抽卡/免费角色+付费武器'"},
                "progression_system": {"type": "string", "description": "如'冒险等级+世界等级+圣遗物'"},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "content_update_strategy": {
            "type": "object",
            "required": ["summary", "update_cadence", "event_types", "evidence_ids"],
            "properties": {
                "summary": {"type": "string"},
                "update_cadence": {"type": "string", "description": "如'6周一个版本'"},
                "event_types": {"type": "array", "items": {"type": "string"}},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "monetization_model": {
            "type": "object",
            "required": ["summary", "primary_model", "secondary_models", "evidence_ids"],
            "properties": {
                "summary": {"type": "string"},
                "primary_model": {"type": "string", "description": "如'角色/武器双限定池+大小保底'"},
                "secondary_models": {"type": "array", "items": {"type": "string"},
                                    "description": "如['月卡','战令','皮肤']"},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "art_and_narrative": {
            "type": "object",
            "required": ["summary", "art_style", "narrative_approach", "evidence_ids"],
            "properties": {
                "summary": {"type": "string"},
                "art_style": {"type": "string", "description": "如'日式动画渲染/写实科幻'"},
                "narrative_approach": {"type": "string", "description": "如'主线+角色传说任务+世界任务'"},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "social_and_ugc": {
            "type": "object",
            "required": ["summary", "features", "evidence_ids"],
            "properties": {
                "summary": {"type": "string"},
                "features": {"type": "array", "items": {"type": "string"}},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "platform_strategy": {
            "type": "object",
            "required": ["summary", "platforms", "cross_play", "evidence_ids"],
            "properties": {
                "summary": {"type": "string"},
                "platforms": {"type": "array", "items": {"type": "string"}},
                "cross_play": {"type": "string", "description": "如'支持/不支持跨平台'"},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "user_performance": {
            "type": "object",
            "required": ["summary", "downloads", "revenue_estimate", "rating", "evidence_ids"],
            "properties": {
                "summary": {"type": "string"},
                "downloads": {"type": "string", "description": "unknown if no data"},
                "revenue_estimate": {"type": "string", "description": "unknown if no data"},
                "rating": {"type": "string"},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
        },
        "strengths": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["point", "type", "evidence_ids"],
                "properties": {
                    "point": {"type": "string", "description": "中文优势描述"},
                    "type": {"type": "string", "enum": ["fact", "inference"]},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                },
            },
            "minItems": 3,
        },
        "weaknesses": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["point", "type", "evidence_ids"],
                "properties": {
                    "point": {"type": "string", "description": "中文劣势描述"},
                    "type": {"type": "string", "enum": ["fact", "inference"]},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                },
            },
            "minItems": 2,
        },
        "player_pain_points": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["point", "severity", "evidence_ids"],
                "properties": {
                    "point": {"type": "string", "description": "中文玩家痛点"},
                    "severity": {"type": "string", "enum": ["高", "中", "低"]},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "differentiation_opportunities": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["opportunity", "rationale", "target_gap"],
                "properties": {
                    "opportunity": {"type": "string", "description": "中文差异化机会"},
                    "rationale": {"type": "string", "description": "为什么是机会"},
                    "target_gap": {"type": "string", "description": "当前竞品未满足的需求缺口"},
                },
            },
        },
        "risks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["risk", "likelihood", "impact"],
                "properties": {
                    "risk": {"type": "string", "description": "中文风险描述"},
                    "likelihood": {"type": "string", "enum": ["高", "中", "低"]},
                    "impact": {"type": "string", "enum": ["高", "中", "低"]},
                },
            },
        },
        "data_gaps": {
            "type": "array",
            "items": {"type": "string"},
            "description": "数据缺口清单",
        },
        "cited_evidence_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "所有引用的证据ID列表",
        },
        "confidence": {
            "type": "number",
            "minimum": 0.0,
            "maximum": 1.0,
            "description": "整体分析可信度(0-1)",
        },
        "assumptions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "分析过程中做出的假设",
        },
    },
}


# ============================================================================
# Prompt builders
# ============================================================================

def build_competitor_analysis_prompt(
    app_name: str,
    app_id: str,
    platform: str,
    developer: str,
    structured_data: dict,
    classifications: dict,
    top_evidence: list[dict],
    market_scope: dict,
    data_gaps: list[str],
) -> str:
    """Build a prompt for LLM competitor analysis.

    Limits evidence to top-K items to control token usage."""
    evidence_text = ""
    for i, ev in enumerate(top_evidence[:15]):
        snippet = str(ev.get("cleaned_text", ev.get("evidence_snippet", ev.get("value_text", ""))))[:200]
        eid = ev.get("evidence_id", str(i))
        source = str(ev.get("source_title", ev.get("source_id", "")))[:50]
        page = str(ev.get("page_number", ""))
        loc = f" [来源:{source}, 页码:{page}]" if page else f" [来源:{source}]"
        evidence_text += f"\n[证据{i+1} ID:{eid}]{loc}\n{snippet}\n"

    # Structured data from App Store / Qimai
    struct_text = json.dumps(structured_data, ensure_ascii=False, indent=2)

    # Classifications
    class_text = json.dumps(classifications, ensure_ascii=False, indent=2)

    prompt = f"""你是一位资深的游戏行业分析师。请对以下游戏产品进行深度分析。

## 产品信息
- 名称: {app_name}
- App ID: {app_id}
- 平台: {platform}
- 开发商: {developer}

## 结构化数据（App Store / 七麦）
```json
{struct_text}
```

## 分类信息
```json
{class_text}
```

## 市场范围
{json.dumps(market_scope, ensure_ascii=False)}

## 已知数据缺口
{json.dumps(data_gaps, ensure_ascii=False)}

## 相关证据（最多30条）
{evidence_text}

## 分析要求
1. 所有事实性陈述必须引用证据ID（如 [证据1]）
2. 无证据支持的字段填写 "unknown"
3. 推断必须明确标注 type: "inference"
4. 产品分类必须是游戏品类（如"开放世界ARPG"），不能分类为 content_platform / content_media 等非游戏类别
5. 所有输出必须是中文
6. 不要编造数据 — 不知道就是不知道

## 输出格式
严格按照JSON Schema输出，只输出JSON对象，不要加任何额外文字。"""

    return prompt


def build_cross_comparison_prompt(
    analyses: list[dict],
    market_scope: dict,
) -> str:
    """Build a prompt for cross-competitor comparison."""
    # Build comparison table data
    comp_data = []
    for a in analyses:
        comp_data.append({
            "name": a.get("app_name", ""),
            "positioning": a.get("product_positioning", {}).get("summary", "unknown"),
            "audience": a.get("target_audience", {}).get("summary", "unknown"),
            "monetization": a.get("monetization_model", {}).get("primary_model", "unknown"),
            "strengths": [s.get("point", "") for s in a.get("strengths", [])[:3]],
            "weaknesses": [w.get("point", "") for w in a.get("weaknesses", [])[:2]],
        })

    prompt = f"""你是一位资深游戏行业分析师。请基于以下三个竞品的深度分析，给出横向对比结论。

## 竞品分析摘要
{json.dumps(comp_data, ensure_ascii=False, indent=2)}

## 输出要求
严格按以下JSON Schema输出对比分析，只输出JSON对象：

{{
    "comparison_dimensions": [
        {{
            "dimension": "维度中文名",
            "comparison_text": "中文对比分析（2-4句）",
            "best_performer": "表现最好的产品名",
            "key_differentiators": ["差异点1", "差异点2"]
        }}
    ],
    "overall_assessment": {{
        "market_maturity": "市场成熟度评估",
        "competition_intensity": "竞争激烈程度（高/中/低）",
        "entry_barriers": ["进入壁垒1", "进入壁垒2"],
        "white_space_opportunities": ["空白机会1", "空白机会2"]
    }},
    "confidence": 0.0
}}

对比维度至少包括：产品定位、目标用户、开放世界设计、战斗系统、付费模式、内容更新策略。"""

    return prompt


# ============================================================================
# Watchlist screening (batch LLM call for <=15 candidates)
# ============================================================================

WATCHLIST_SCREENING_SCHEMA = {
    "type": "object",
    "required": ["screened_candidates", "total_input", "total_selected"],
    "properties": {
        "total_input": {"type": "integer", "description": "输入候选数"},
        "total_selected": {"type": "integer", "description": "选入watchlist的候选数"},
        "screened_candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["app_name", "app_id", "tier", "rationale"],
                "properties": {
                    "app_name": {"type": "string"},
                    "app_id": {"type": "string"},
                    "tier": {
                        "type": "string",
                        "enum": ["core", "watchlist", "reject"],
                        "description": "core=建议深度分析, watchlist=放入附录观察, reject=不纳入报告",
                    },
                    "rationale": {"type": "string", "description": "中文分类理由（1-2句）"},
                    "relevance_score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "differentiation_value": {"type": "string", "enum": ["高", "中", "低"],
                                              "description": "与客户产品的差异化参考价值"},
                    "key_dimensions": {"type": "array", "items": {"type": "string"},
                                      "description": "该竞品最值得关注的维度"},
                },
            },
        },
        "classification_summary": {
            "type": "object",
            "properties": {
                "by_product_type": {"type": "object", "description": "按产品类型分组"},
                "by_monetization": {"type": "object", "description": "按付费模式分组"},
                "by_target_audience": {"type": "object", "description": "按目标用户分组"},
            },
        },
        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
    },
}


def build_watchlist_screening_prompt(
    candidates: list[dict],
    product_brief: dict,
    market_scope: dict,
    max_core: int = 5,
    max_watchlist: int = 10,
) -> str:
    """Build a prompt for batch watchlist screening via LLM.

    Screens up to 15 discovery candidates, classifying each as:
    - core: worthy of full deep analysis (top 3-5)
    - watchlist: relevant, include in appendix (up to 10)
    - reject: not relevant to this analysis

    The client product's brief provides the relevance anchor.
    """
    # Build compact candidate list (name, ID, store metadata only)
    candidate_list = []
    for c in candidates:
        candidate_list.append({
            "app_name": c.get("app_name", c.get("name", "")),
            "app_id": c.get("app_id", ""),
            "platform": c.get("platform", "iOS/Android"),
            "developer": c.get("developer", ""),
            "genres": c.get("genres", []),
            "rating": c.get("rating", c.get("score", "")),
            "description_snippet": str(c.get("description", c.get("slogan", "")))[:120],
        })

    brief_summary = {
        "product_name": product_brief.get("product_name", ""),
        "genre": product_brief.get("genre", ""),
        "platform": product_brief.get("platform", ""),
        "monetization": product_brief.get("monetization_model", ""),
        "target_audience": product_brief.get("target_audience", ""),
        "key_features": product_brief.get("key_features", [])[:5],
        "competition_focus": product_brief.get("competition_focus", ""),
    }

    prompt = f"""你是一位游戏行业竞品分析专家。请对以下候选竞品进行筛选分类。

## 客户产品简介
```json
{json.dumps(brief_summary, ensure_ascii=False, indent=2)}
```

## 市场范围
{json.dumps(market_scope, ensure_ascii=False)}

## 候选竞品列表（共{len(candidates)}个）
```json
{json.dumps(candidate_list, ensure_ascii=False, indent=2)}
```

## 筛选要求

### 分层标准
- **core（核心竞品，最多{max_core}个）**: 与客户产品直接竞争，产品形态/付费模式/目标用户高度重合，值得做完整深度分析
- **watchlist（观察列表，最多{max_watchlist}个）**: 相关但不完全重合（如不同平台、不同付费模式、不同地区），放入报告附录供参考
- **reject（不纳入）**: 品类不同、市场无关、或信息不足以做出判断

### 分类维度
按以下维度对入选竞品分组：
1. 产品类型（如开放世界/卡牌/MMORPG/射击）
2. 付费模式（如F2P+gacha/买断制/订阅制）
3. 目标用户（如二次元/泛用户/硬核/休闲）

### 核心原则
- 每类产品模式选1个最具代表性的作为core
- 优先选择有充足公开数据的竞品
- 优先选择中国市场相关的竞品
- 差异化价值高的竞品优先（能给客户产品提供不同视角的参考）
- 不要编造信息 — 不知道的字段留空

## 输出格式
严格按照JSON Schema输出，只输出JSON对象，不要加任何额外文字。"""

    return prompt


# ============================================================================
# Validator
# ============================================================================

class AnalysisValidator:
    """Validate LLM-returned analysis against schema."""

    # Forbidden classifications
    FORBIDDEN_CLASSIFICATIONS = [
        "content_platform", "content_media", "content_consumption_and_creation",
        "service_platform", "tool_software", "marketplace_ecommerce",
    ]

    # English field names that must NOT appear in Chinese output
    FORBIDDEN_ENGLISH_FIELDS = [
        "product_type", "competitor_relation", "mismatch_reasons",
        "content_consumption_and_creation", "marketplace_ecommerce",
    ]

    def validate(self, analysis: dict, competitor_name: str) -> tuple[bool, list[str]]:
        """Validate an analysis dict. Returns (valid, errors)."""
        errors = []

        # Check required top-level fields
        required = [
            "product_positioning", "target_audience", "core_gameplay_loop",
            "strengths", "weaknesses", "differentiation_opportunities", "risks",
            "cited_evidence_ids", "confidence",
        ]
        for field in required:
            if field not in analysis:
                errors.append(f"Missing required field: {field}")

        # Check forbidden classifications leak
        for field_name in ["product_positioning"]:
            field_data = analysis.get(field_name, {})
            if isinstance(field_data, dict):
                for key in ["genre", "summary"]:
                    text = str(field_data.get(key, "")).lower()
                    for forbidden in self.FORBIDDEN_CLASSIFICATIONS:
                        if forbidden in text:
                            errors.append(
                                f"Forbidden classification '{forbidden}' leaked into "
                                f"{field_name}.{key} for {competitor_name}"
                            )

        # Check English enums in output
        analysis_str = json.dumps(analysis, ensure_ascii=False)
        for forbidden in self.FORBIDDEN_ENGLISH_FIELDS:
            if forbidden in analysis_str:
                errors.append(
                    f"English enum '{forbidden}' leaked into analysis for {competitor_name}"
                )

        # Check evidence citations
        cited = set(analysis.get("cited_evidence_ids", []))
        if len(cited) < 3:
            errors.append(f"Too few evidence citations ({len(cited)}) — analysis may be unsubstantiated")

        # Check strengths count
        strengths = analysis.get("strengths", [])
        if len(strengths) < 3:
            errors.append(f"At least 3 strengths required, got {len(strengths)}")

        # Check weaknesses count
        weaknesses = analysis.get("weaknesses", [])
        if len(weaknesses) < 2:
            errors.append(f"At least 2 weaknesses required, got {len(weaknesses)}")

        # Check confidence range
        confidence = analysis.get("confidence")
        if not isinstance(confidence, (int, float)) or not (0.0 <= float(confidence) <= 1.0):
            errors.append(f"confidence must be in [0,1], got {confidence}")

        return len(errors) == 0, errors


# ============================================================================
# Data classes for structured results
# ============================================================================

@dataclass
class LLMCompetitorAnalysis:
    """Structured result of LLM-powered competitor analysis."""
    competitor_id: str
    app_name: str
    app_id: str
    platform: str
    developer: str
    analysis: dict = field(default_factory=dict)
    validation_errors: list[str] = field(default_factory=list)
    llm_call_success: bool = False
    llm_provider: str = ""
    llm_model: str = ""
    llm_duration_ms: int = 0
    llm_prompt_hash: str = ""
    llm_response_hash: str = ""
    analysis_source: str = "rule_fallback"  # "llm" | "rule_fallback"
    generated_at: str = ""
    # v2 audit fields
    llm_call_count: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    cache_hit: bool = False
    retry_count: int = 0
    confidence_tier: str = ""  # "pass" | "retry" | "low_confidence"
    checkpoint_path: str = ""
    evidence_count: int = 0
    evidence_sources: int = 0

    def __post_init__(self):
        if not self.generated_at:
            self.generated_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "competitor_id": self.competitor_id,
            "app_name": self.app_name,
            "app_id": self.app_id,
            "platform": self.platform,
            "developer": self.developer,
            "analysis": self.analysis,
            "validation_errors": self.validation_errors,
            "llm_call_success": self.llm_call_success,
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model,
            "llm_duration_ms": self.llm_duration_ms,
            "analysis_source": self.analysis_source,
            "generated_at": self.generated_at,
            "llm_call_count": self.llm_call_count,
            "llm_input_tokens": self.llm_input_tokens,
            "llm_output_tokens": self.llm_output_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "cache_hit": self.cache_hit,
            "retry_count": self.retry_count,
            "confidence_tier": self.confidence_tier,
            "checkpoint_path": self.checkpoint_path,
            "evidence_count": self.evidence_count,
            "evidence_sources": self.evidence_sources,
        }


@dataclass
class WatchlistScreeningResult:
    """Result of batch watchlist screening via LLM."""
    screened_candidates: list[dict] = field(default_factory=list)
    total_input: int = 0
    total_selected: int = 0
    classification_summary: dict = field(default_factory=dict)
    confidence: float = 0.0
    llm_call_success: bool = False
    llm_duration_ms: int = 0
    cache_hit: bool = False
    analysis_source: str = "rule_fallback"

    def get_core_candidates(self) -> list[dict]:
        return [c for c in self.screened_candidates if c.get("tier") == "core"]

    def get_watchlist_candidates(self) -> list[dict]:
        return [c for c in self.screened_candidates if c.get("tier") == "watchlist"]

    def to_dict(self) -> dict:
        return {
            "screened_candidates": self.screened_candidates,
            "total_input": self.total_input,
            "total_selected": self.total_selected,
            "classification_summary": self.classification_summary,
            "confidence": self.confidence,
            "llm_call_success": self.llm_call_success,
            "llm_duration_ms": self.llm_duration_ms,
            "cache_hit": self.cache_hit,
            "analysis_source": self.analysis_source,
        }


@dataclass
class CrossComparison:
    """Cross-competitor comparison result."""
    comparison_dimensions: list[dict] = field(default_factory=list)
    overall_assessment: dict = field(default_factory=dict)
    confidence: float = 0.0
    llm_call_success: bool = False
    analysis_source: str = "rule_fallback"

    def to_dict(self) -> dict:
        return {
            "comparison_dimensions": self.comparison_dimensions,
            "overall_assessment": self.overall_assessment,
            "confidence": self.confidence,
            "llm_call_success": self.llm_call_success,
            "analysis_source": self.analysis_source,
        }
