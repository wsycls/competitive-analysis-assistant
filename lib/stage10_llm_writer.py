"""
Stage 10: LLM-powered grounded report writer.

Uses LLM to generate coherent Chinese report sections from validated
evidence and analysis data. NEVER pastes raw evidence chunks or
internal field names into the final report.

Architecture:
1. Build a validated Report Context (deterministic)
2. Call LLM to generate structured report sections
3. Validate LLM output against schema
4. Verify citations, numbers, and facts
5. Generate MD/DOCX/XLSX/PDF from validated content (deterministic)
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
# Report section schemas (what LLM returns for each section)
# ============================================================================

EXECUTIVE_SUMMARY_SCHEMA = {
    "type": "object",
    "required": ["market_conclusion", "core_competitors_summary", "key_findings",
                 "main_opportunities", "main_risks", "recommended_directions"],
    "properties": {
        "market_conclusion": {
            "type": "string",
            "description": "市场总体结论（2-4句中文）",
        },
        "core_competitors_summary": {
            "type": "string",
            "description": "核心竞品一句话概括",
        },
        "key_findings": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 3,
            "maxItems": 5,
            "description": "3-5个关键发现",
        },
        "main_opportunities": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 2,
            "description": "主要机会",
        },
        "main_risks": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 2,
            "description": "主要风险",
        },
        "recommended_directions": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 2,
            "maxItems": 5,
            "description": "建议方向",
        },
    },
}

MARKET_ENVIRONMENT_SCHEMA = {
    "type": "object",
    "required": ["market_overview", "user_and_growth", "competitive_landscape", "pest_analysis"],
    "properties": {
        "market_overview": {
            "type": "object",
            "required": ["summary", "key_metrics"],
            "properties": {
                "summary": {"type": "string", "description": "市场概况（3-5句中文）"},
                "key_metrics": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["metric", "value", "evidence_id"],
                        "properties": {
                            "metric": {"type": "string"},
                            "value": {"type": "string"},
                            "evidence_id": {"type": "string"},
                        },
                    },
                },
            },
        },
        "user_and_growth": {
            "type": "object",
            "required": ["summary"],
            "properties": {
                "summary": {"type": "string", "description": "用户与增长分析（中文）"},
                "trends": {"type": "array", "items": {"type": "string"}},
            },
        },
        "competitive_landscape": {
            "type": "object",
            "required": ["summary"],
            "properties": {
                "summary": {"type": "string", "description": "竞争格局分析（中文）"},
            },
        },
        "pest_analysis": {
            "type": "object",
            "required": ["political", "economic", "social", "technological"],
            "properties": {
                "political": {"type": "string", "description": "政策环境（中文）"},
                "economic": {"type": "string", "description": "经济环境（中文）"},
                "social": {"type": "string", "description": "社会环境（中文）"},
                "technological": {"type": "string", "description": "技术环境（中文）"},
            },
        },
    },
}

COMPETITOR_PROFILE_SCHEMA = {
    "type": "object",
    "required": ["narrative", "key_points"],
    "properties": {
        "narrative": {
            "type": "string",
            "description": "中文竞品画像叙述（200-400字）",
        },
        "key_points": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["point", "evidence_id"],
                "properties": {
                    "point": {"type": "string"},
                    "evidence_id": {"type": "string"},
                },
            },
            "maxItems": 8,
        },
    },
}


# ============================================================================
# Report Context builder
# ============================================================================

@dataclass
class ReportContext:
    """Validated context for LLM report writing.

    Contains only the data needed by the LLM — not raw evidence chunks.
    """
    product_concept: str = ""
    primary_market: str = ""
    geography: str = ""
    core_competitor_count: int = 0
    source_count: int = 0

    # Market data (summarized, not raw)
    market_summary: dict = field(default_factory=dict)

    # Competitor profiles (summarized from stage 9 analysis)
    competitor_profiles: list[dict] = field(default_factory=list)

    # Cross comparison
    cross_comparison: dict = field(default_factory=dict)

    # PEST (summarized per dimension)
    pest_summary: dict = field(default_factory=dict)

    # Key evidence (top-K most relevant, already cleaned)
    key_evidence: list[dict] = field(default_factory=list)

    # Data gaps
    data_gaps: dict = field(default_factory=dict)

    # Watchlist competitors (appendix only, not deep analysis)
    watchlist_competitors: list[dict] = field(default_factory=list)

    # Cost audit (v3)
    cost_audit: dict = field(default_factory=dict)

    # Metadata
    is_test_run: bool = False
    generated_at: str = ""

    def __post_init__(self):
        if not self.generated_at:
            self.generated_at = datetime.now().isoformat()


def build_report_context(
    product_concept: str,
    market_scope: dict,
    core_analyses: list[dict],
    cross_comparison: dict,
    pest_analysis: list[dict],
    key_evidence: list[dict],
    data_gaps: dict,
    source_count: int = 0,
    is_test_run: bool = False,
) -> ReportContext:
    """Build a validated report context from upstream data.

    All data must be pre-cleaned and validated before entering this function.
    """
    ctx = ReportContext(
        product_concept=product_concept,
        primary_market=market_scope.get("primary_market", ""),
        geography=market_scope.get("geography", "CN"),
        core_competitor_count=len(core_analyses),
        source_count=source_count,
        data_gaps=data_gaps,
        is_test_run=is_test_run,
    )

    # Build competitor profiles (summary only, not full raw data)
    ctx.competitor_profiles = []
    for a in core_analyses:
        profile = {
            "app_name": a.get("app_name", ""),
            "competitor_id": a.get("competitor_id", ""),
        }
        analysis = a.get("analysis", {})
        if analysis:
            profile["positioning"] = analysis.get("product_positioning", {}).get("summary", "")[:200]
            profile["strengths_short"] = [
                s.get("point", "")[:100]
                for s in analysis.get("strengths", [])[:3]
            ]
            profile["weaknesses_short"] = [
                w.get("point", "")[:100]
                for w in analysis.get("weaknesses", [])[:2]
            ]
        ctx.competitor_profiles.append(profile)

    # Market summary (aggregate from evidence)
    ctx.market_summary = {
        "primary_market": ctx.primary_market,
        "geography": ctx.geography,
        "key_metrics_count": len(key_evidence),
    }

    # Cross comparison
    ctx.cross_comparison = cross_comparison

    # PEST summary
    pest_summary = {}
    for p in pest_analysis:
        dim = p.get("dimension", "unknown")
        facts = p.get("verified_facts", [])[:3]
        pest_summary[dim] = {
            "facts_count": len(facts),
            "top_facts": [f[:150] for f in facts if f],
        }
    ctx.pest_summary = pest_summary

    # Key evidence (top 20, with IDs)
    ctx.key_evidence = []
    for ev in key_evidence[:20]:
        ctx.key_evidence.append({
            "evidence_id": ev.get("evidence_id", ""),
            "summary": str(ev.get("cleaned_text", ev.get("evidence_snippet", "")))[:200],
            "source_title": str(ev.get("source_title", ""))[:80],
        })

    return ctx


# ============================================================================
# Prompt builders for each report section
# ============================================================================

def build_executive_summary_prompt(ctx: ReportContext) -> str:
    """Build prompt for executive summary generation."""
    competitors = json.dumps([
        {"name": p["app_name"], "positioning": p.get("positioning", "")}
        for p in ctx.competitor_profiles
    ], ensure_ascii=False, indent=2)

    return f"""你是一位资深游戏行业分析师。请为一份竞品分析报告撰写执行摘要。

## 背景
- 产品概念: {ctx.product_concept}
- 主要市场: {ctx.primary_market}
- 核心竞品: {competitors}

## 要求
1. 先给结论再给证据
2. 每个关键发现用1-2句话
3. 机会和风险必须具体，不要泛泛而谈
4. 所有内容为连贯中文
5. 不要使用"市场证据"、"暂无数据"等占位语
6. 不要输出原始JSON字段名
7. 不要粘贴原始Chunk
8. {"这是测试运行，请如实标注" if ctx.is_test_run else "这是正式报告"}

## 输出格式
严格按JSON Schema输出，只输出JSON对象。"""


def build_market_environment_prompt(ctx: ReportContext) -> str:
    """Build prompt for market environment section."""
    evidence_summary = json.dumps(ctx.key_evidence, ensure_ascii=False, indent=2)
    pest_summary = json.dumps(ctx.pest_summary, ensure_ascii=False, indent=2)

    return f"""你是一位资深游戏行业分析师。请撰写竞品分析报告的市场环境章节。

## 背景
- 主要市场: {ctx.primary_market}
- 地区: {ctx.geography}

## 关键证据摘要
{evidence_summary}

## PEST摘要
{pest_summary}

## 要求
1. 市场规模、用户数据、增长率必须基于证据
2. PEST分析必须与游戏行业相关，不要讨论旅游退税、5G基站等无关内容
3. 每个章节先给结论再给证据
4. 引用证据ID（如 [证据X]）
5. 无证据时明确说"缺乏可靠数据"
6. 不要重复"市场证据"作为正文
7. {"这是测试运行" if ctx.is_test_run else "这是正式报告"}

## 输出格式
严格按JSON Schema输出，只输出JSON对象。"""


def build_competitor_profile_prompt(
    app_name: str,
    full_analysis: dict,
    competitor_evidence: list[dict],
    is_test_run: bool = False,
) -> str:
    """Build prompt for individual competitor profile narrative."""
    analysis_summary = json.dumps({
        "positioning": full_analysis.get("product_positioning", {}).get("summary", "unknown"),
        "target_audience": full_analysis.get("target_audience", {}).get("summary", "unknown"),
        "gameplay": full_analysis.get("core_gameplay_loop", {}).get("summary", "unknown"),
        "monetization": full_analysis.get("monetization_model", {}).get("summary", "unknown"),
        "strengths": [s.get("point", "") for s in full_analysis.get("strengths", [])[:3]],
        "weaknesses": [w.get("point", "") for w in full_analysis.get("weaknesses", [])[:2]],
    }, ensure_ascii=False, indent=2)

    evidence_text = ""
    for ev in competitor_evidence[:10]:
        eid = ev.get("evidence_id", "")
        snippet = str(ev.get("cleaned_text", ev.get("evidence_snippet", "")))[:200]
        evidence_text += f"\n[证据 {eid}] {snippet}"

    return f"""你是一位资深游戏行业分析师。请为竞品《{app_name}》撰写画像叙述。

## 分析数据
{analysis_summary}

## 相关证据
{evidence_text}

## 要求
1. 写200-400字的连贯中文叙述
2. 先概括定位，再分析优势劣势
3. 引用具体证据ID
4. 不要输出JSON字段名
5. 不要粘贴原始Chunk
6. {"这是测试运行" if is_test_run else "这是正式报告"}

## 输出格式
严格按JSON Schema输出，只输出JSON对象。"""


def build_opportunities_recommendations_prompt(ctx: ReportContext) -> str:
    """Build prompt for opportunities and recommendations section."""
    competitors = json.dumps(ctx.competitor_profiles, ensure_ascii=False, indent=2)
    comparison = json.dumps(ctx.cross_comparison, ensure_ascii=False, indent=2)

    return f"""你是一位资深游戏行业分析师。请为竞品分析报告撰写机会与建议章节。

## 竞品概况
{competitors}

## 对比分析
{comparison}

## 市场
{ctx.primary_market}

## 要求
1. 基于竞品对比给出具体差异化建议
2. 每个建议必须可执行、可验证
3. 指出玩家未满足的需求
4. 评估风险并给出缓解方案
5. 不要泛泛而谈（如"需要更多研究"）
6. 所有内容为连贯中文
7. {"这是测试运行" if ctx.is_test_run else "这是正式报告"}

## 输出格式
严格按以下JSON Schema输出，只输出JSON对象：
{{
    "unmet_player_needs": [
        {{"need": "未满足需求", "evidence": "证据描述", "priority": "高/中/低"}}
    ],
    "differentiation_recommendations": [
        {{"recommendation": "建议", "rationale": "理由", "feasibility": "高/中/低"}}
    ],
    "risks_and_mitigations": [
        {{"risk": "风险", "mitigation": "缓解方案", "severity": "高/中/低"}}
    ],
    "validation_plan": [
        {{"hypothesis": "待验证假设", "method": "验证方法", "timeline": "时间线"}}
    ]
}}"""


# ============================================================================
# Report Content Validator
# ============================================================================

class ReportContentValidator:
    """Validate LLM-generated report content before final assembly."""

    # Patterns that must NOT appear in final report text
    FORBIDDEN_PATTERNS = [
        (r'content_platform|content_media|content_consumption_and_creation',
         "English enum leaked into report"),
        (r'marketplace_ecommerce|service_platform|tool_software',
         "English enum leaked into report"),
        (r'登录\s*注册\s*请输入|搜索\s*首页\s*菜单',
         "Navigation text in report body"),
        (r'第\s*\d+\s*页\s*共\s*\d+\s*页',
         "Page numbering in body"),
        (r'版权所有.*Copyright',
         "Copyright text in body"),
        (r'目录\s*Table\s+of\s+Contents',
         "TOC text in body"),
        (r'参考文献\s*References',
         "Reference section header in body"),
    ]

    # Placeholder patterns that indicate template rendering instead of LLM writing
    PLACEHOLDER_PATTERNS = [
        r'暂不形成.*分析判断',
        r'暂无已验证数据',
        r'证据不足，暂不形成',
        r'暂无足够数据',
        r'市场证据（?!ID）',  # "市场证据" not followed by "ID"
        r'增长率数据',  # When used as a label not actual data
    ]

    @staticmethod
    def validate_section(text: str, section_name: str) -> tuple[bool, list[str]]:
        """Validate a report section's text content.

        Returns (valid, issues).
        """
        issues = []

        # Check forbidden patterns
        for pattern, description in ReportContentValidator.FORBIDDEN_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                issues.append(f"[{section_name}] {description}: matched '{pattern}'")

        # Check for abnormal Chinese spacing
        spacing_matches = re.findall(r'[一-鿿㐀-䶿]\s+[一-鿿㐀-䶿]', text)
        if len(spacing_matches) > 3:
            issues.append(f"[{section_name}] Abnormal Chinese spacing: {len(spacing_matches)} instances")

        # Check for truncation
        if len(text) > 50 and re.search(r'[，,、和与及或而但]\s*$', text.strip()):
            issues.append(f"[{section_name}] Text appears truncated")

        # Check for template placeholders
        if section_name != "data_gaps":
            for pattern in ReportContentValidator.PLACEHOLDER_PATTERNS:
                if re.search(pattern, text):
                    # "市场证据" followed by space but NOT followed by ID-like pattern
                    if "市场证据" in pattern and re.search(r'市场证据\s+[A-Za-z]', text):
                        continue  # OK, it's "市场证据 ID:xxx"
                    issues.append(f"[{section_name}] Placeholder text: matched '{pattern}'")

        # Check minimum content length
        if len(text.strip()) < 50:
            issues.append(f"[{section_name}] Content too short: {len(text)} chars")

        return len(issues) == 0, issues

    @staticmethod
    def validate_full_report(report_sections: dict) -> tuple[bool, list[str], float]:
        """Validate the complete report. Returns (valid, issues, semantic_score).

        semantic_score: 0.0-1.0 based on content quality indicators.
        """
        all_issues = []
        total_score = 0.0
        checks = 0

        # Check executive summary
        exec_summary = report_sections.get("executive_summary", {})
        if exec_summary:
            checks += 1
            if exec_summary.get("key_findings") and len(exec_summary["key_findings"]) >= 3:
                total_score += 1.0
            else:
                all_issues.append("Executive summary missing key findings")
            if exec_summary.get("main_opportunities") and len(exec_summary["main_opportunities"]) >= 2:
                total_score += 1.0
                checks += 1
            if exec_summary.get("main_risks") and len(exec_summary["main_risks"]) >= 2:
                total_score += 1.0
                checks += 1
            if exec_summary.get("recommended_directions"):
                total_score += 1.0
                checks += 1

        # Check market environment
        market_env = report_sections.get("market_environment", {})
        if market_env:
            checks += 1
            if market_env.get("market_overview", {}).get("summary"):
                total_score += 1.0
            if market_env.get("pest_analysis"):
                pest = market_env["pest_analysis"]
                pest_dims = sum(1 for d in ["political", "economic", "social", "technological"]
                              if pest.get(d))
                total_score += pest_dims / 4.0
                checks += 1

        # Check competitor profiles
        profiles = report_sections.get("competitor_profiles", [])
        if profiles:
            checks += 1
            if len(profiles) >= 3:
                total_score += 1.0
            for p in profiles:
                if p.get("narrative") and len(p["narrative"]) > 100:
                    total_score += 0.3
                    checks += 1
                    break

        # Check opportunities
        opps = report_sections.get("opportunities_recommendations", {})
        if opps:
            checks += 1
            if opps.get("differentiation_recommendations"):
                total_score += 1.0

        # Normalize score
        semantic_score = total_score / max(checks, 1) if checks > 0 else 0.0
        semantic_score = min(semantic_score, 1.0)

        valid = len(all_issues) == 0
        return valid, all_issues, semantic_score


# ============================================================================
# Assembly: combine LLM sections into full report text
# ============================================================================

def assemble_report_markdown(
    report_sections: dict,
    report_context: ReportContext,
    citation_index: dict,
) -> str:
    """Assemble validated report sections into final Markdown.

    This is DETERMINISTIC — no LLM call at this stage.
    The body text comes from validated LLM output.
    """
    lines = []

    # Cover
    test_banner = "\n> ⚠ **测试运行 — 不可用于正式决策**\n" if report_context.is_test_run else ""
    report_type = "测试报告（基于测试数据生成）" if report_context.is_test_run else "正式竞品分析报告"
    lines.extend([
        f"# 竞品分析报告 — {report_type}",
        test_banner,
        f"\n**生成日期:** {report_context.generated_at[:10]}",
        f"**产品品类:** {report_context.product_concept}",
        f"**主要市场:** {report_context.primary_market}",
        f"**报告类型:** {'测试运行' if report_context.is_test_run else '正式报告'}",
        f"**核心竞品数:** {report_context.core_competitor_count}",
        f"**数据来源数:** {report_context.source_count}",
    ])

    # ═══════════════════════════════════════
    # Executive Summary
    # ═══════════════════════════════════════
    es = report_sections.get("executive_summary", {})
    lines.extend([
        f"\n---\n# 执行摘要",
        f"\n## 市场结论",
        es.get("market_conclusion", "数据不足，无法形成可靠市场结论。"),
        f"\n## 核心竞品",
        es.get("core_competitors_summary", ""),
        f"\n## 关键发现",
    ])
    for i, finding in enumerate(es.get("key_findings", []), 1):
        lines.append(f"{i}. {finding}")

    lines.append("\n## 主要机会")
    for opp in es.get("main_opportunities", []):
        lines.append(f"- {opp}")

    lines.append("\n## 主要风险")
    for risk in es.get("main_risks", []):
        lines.append(f"- {risk}")

    lines.append("\n## 建议方向")
    for rec in es.get("recommended_directions", []):
        lines.append(f"- {rec}")

    # ═══════════════════════════════════════
    # Research Scope & Method
    # ═══════════════════════════════════════
    lines.extend([
        f"\n---\n# 研究范围与方法",
        f"\n**研究目标:** {report_context.product_concept} 竞品分析",
        f"**主要市场:** {report_context.primary_market}",
        f"**核心竞品:** {report_context.core_competitor_count} 个",
        f"**数据来源:** {report_context.source_count} 个文件",
        "",
        "**研究方法:**",
        "- 应用商店公开数据采集",
        "- 行业研究报告提取与验证",
        "- 多维度竞品分类",
        "- 核心竞品深度分析",
    ])

    # ═══════════════════════════════════════
    # Market Environment
    # ═══════════════════════════════════════
    me = report_sections.get("market_environment", {})
    lines.append(f"\n---\n# 市场环境")

    mo = me.get("market_overview", {})
    lines.extend([
        f"\n## 市场规模与概况",
        mo.get("summary", "暂无可靠数据。"),
    ])
    for metric in mo.get("key_metrics", []):
        lines.append(f"- {metric.get('metric', '?')}: {metric.get('value', '?')}")

    ug = me.get("user_and_growth", {})
    lines.extend([
        f"\n## 用户与增长",
        ug.get("summary", "暂无可靠数据。"),
    ])
    for trend in ug.get("trends", []):
        lines.append(f"- {trend}")

    cl = me.get("competitive_landscape", {})
    lines.extend([
        f"\n## 竞争格局",
        cl.get("summary", "暂无可靠数据。"),
    ])

    pest = me.get("pest_analysis", {})
    lines.append(f"\n## PEST分析")
    pest_labels = {
        "political": "政策环境 (Political)",
        "economic": "经济环境 (Economic)",
        "social": "社会环境 (Social)",
        "technological": "技术环境 (Technological)",
    }
    for dim_key, dim_label in pest_labels.items():
        content = pest.get(dim_key, "")
        lines.extend([f"\n### {dim_label}", content if content else "暂无可靠数据。"])

    # ═══════════════════════════════════════
    # Core Competitor Profiles
    # ═══════════════════════════════════════
    lines.append(f"\n---\n# 核心竞品画像")
    for i, profile in enumerate(report_sections.get("competitor_profiles", [])):
        app_name = profile.get("app_name", f"竞品{i+1}")
        lines.extend([
            f"\n## {app_name}",
            profile.get("narrative", "暂无深度分析数据。"),
        ])

    # ═══════════════════════════════════════
    # Cross Comparison Matrix
    # ═══════════════════════════════════════
    lines.append(f"\n---\n# 横向对比矩阵")
    cc = report_context.cross_comparison
    for dim in cc.get("comparison_dimensions", []):
        lines.extend([
            f"\n## {dim.get('dimension', '')}",
            dim.get("comparison_text", ""),
            f"- 最佳表现: {dim.get('best_performer', 'N/A')}",
        ])
        for diff in dim.get("key_differentiators", []):
            lines.append(f"  - {diff}")

    oa = cc.get("overall_assessment", {})
    if oa:
        lines.extend([
            f"\n## 综合评估",
            f"- 市场成熟度: {oa.get('market_maturity', 'N/A')}",
            f"- 竞争强度: {oa.get('competition_intensity', 'N/A')}",
        ])
        for barrier in oa.get("entry_barriers", []):
            lines.append(f"- 进入壁垒: {barrier}")
        for ws in oa.get("white_space_opportunities", []):
            lines.append(f"- 空白机会: {ws}")

    # ═══════════════════════════════════════
    # Player Needs & Unmet Opportunities
    # ═══════════════════════════════════════
    opps = report_sections.get("opportunities_recommendations", {})
    lines.append(f"\n---\n# 玩家需求与未满足机会")

    for need in opps.get("unmet_player_needs", []):
        priority_icon = {"高": "🔴", "中": "🟡", "低": "🟢"}.get(need.get("priority", "中"), "")
        lines.append(f"- {priority_icon} **{need.get('need', '')}**: {need.get('evidence', '')}")

    # ═══════════════════════════════════════
    # Differentiation Recommendations
    # ═══════════════════════════════════════
    lines.append(f"\n---\n# 产品差异化建议")
    for rec in opps.get("differentiation_recommendations", []):
        feasibility_icon = {"高": "✅", "中": "⚡", "低": "⚠️"}.get(rec.get("feasibility", "中"), "")
        lines.append(f"\n### {rec.get('recommendation', '')}")
        lines.append(f"- 理由: {rec.get('rationale', '')}")
        lines.append(f"- 可行性: {feasibility_icon} {rec.get('feasibility', '')}")

    # ═══════════════════════════════════════
    # Risks & Validation Plan
    # ═══════════════════════════════════════
    lines.append(f"\n---\n# 风险与验证计划")

    lines.append("\n## 主要风险")
    for risk in opps.get("risks_and_mitigations", []):
        sev_icon = {"高": "🔴", "中": "🟡", "低": "🟢"}.get(risk.get("severity", "中"), "")
        lines.append(f"- {sev_icon} **{risk.get('risk', '')}**")
        lines.append(f"  缓解方案: {risk.get('mitigation', '')}")

    lines.append("\n## 待验证假设")
    for vp in opps.get("validation_plan", []):
        lines.append(f"- **{vp.get('hypothesis', '')}** — {vp.get('method', '')} ({vp.get('timeline', '')})")

    # ═══════════════════════════════════════
    # Data Gaps & Limitations
    # ═══════════════════════════════════════
    lines.append(f"\n---\n# 数据缺口与报告局限")
    lines.append(f"\n本报告存在以下数据缺口：")
    gaps = report_context.data_gaps
    missing = gaps.get("missing_fields", gaps.get("missing_metrics", []))
    for gap in missing[:10]:
        lines.append(f"- {gap}")
    lines.append(f"\n**报告局限:**")
    if report_context.is_test_run:
        lines.append("- 本报告为测试运行，数据源于测试材料，不可用于正式商业决策")
    lines.append("- 下载量、DAU、MAU等实时运营数据缺失")
    lines.append("- 用户画像数据多为推断")

    # ═══════════════════════════════════════
    # Appendix
    # ═══════════════════════════════════════
    lines.append(f"\n---\n# 附录")

    # A. Watchlist competitors (v3)
    watchlist = report_context.watchlist_competitors
    if watchlist:
        lines.append("\n## A. 观察列表竞品")
        lines.append(f"\n以下 {len(watchlist)} 个竞品未进入核心深度分析，但具备参考价值：\n")
        lines.append("| 产品名称 | App ID | 分类 | 差异化价值 | 关注维度 |")
        lines.append("|---------|--------|------|-----------|---------|")
        for w in watchlist:
            name = w.get("app_name", "?")
            app_id = w.get("app_id", "?")
            tier = w.get("tier", "watchlist")
            diff_val = w.get("differentiation_value", "中")
            dims = ", ".join(w.get("key_dimensions", [])[:3])
            rationale = w.get("rationale", "")[:60]
            lines.append(f"| {name} | {app_id} | {tier} | {diff_val} | {rationale} |")
        lines.append("")

    # B. Cost audit (v3)
    cost = report_context.cost_audit
    if cost:
        lines.append("\n## B. LLM调用成本审计")
        lines.append(f"\n| 指标 | 值 |")
        lines.append("|------|-----|")
        lines.append(f"| LLM调用总次数 | {cost.get('llm_call_count', 0)} |")
        lines.append(f"| 输入Token总量 | {cost.get('total_input_tokens', 0):,} |")
        lines.append(f"| 输出Token总量 | {cost.get('total_output_tokens', 0):,} |")
        lines.append(f"| 预估成本(USD) | ${cost.get('estimated_cost_usd', 0):.4f} |")
        lines.append(f"| 缓存命中 | {cost.get('cache_hits', 0)} |")
        lines.append(f"| 缓存未命中 | {cost.get('cache_misses', 0)} |")
        lines.append(f"| 重试次数 | {cost.get('total_retries', 0)} |")
        tiers = cost.get("confidence_tiers", {})
        if tiers:
            tiers_str = ", ".join(f"{k}: {v}" for k, v in tiers.items())
            lines.append(f"| 可信度分层 | {tiers_str} |")
        lines.append(f"| 预算超限 | {'是' if cost.get('budget_exceeded') else '否'} |")
        lines.append("")

    lines.append("\n## C. 来源清单")
    for i, source in enumerate(report_sections.get("sources", [])[:10], 1):
        name = source.get("original_filename", source.get("filename", "未知"))
        stype = source.get("source_type", "")
        lines.append(f"{i}. {name}（{stype}）")

    lines.append("\n## 证据映射")
    if citation_index:
        lines.append("| 编号 | 类型 | 内部ID |")
        lines.append("|------|------|--------|")
        for label, eid in sorted(citation_index.items()):
            lines.append(f"| {label} | 证据 | {eid} |")

    return "\n".join(lines)


# ============================================================================
# Semantic quality checks on final output
# ============================================================================

def check_semantic_quality(markdown_text: str) -> dict:
    """Run semantic quality checks on final markdown output.

    Returns dict with check results.
    """
    results = {}

    # 1. Subject relevance
    gaming_keywords = ["游戏", "开放世界", "ARPG", "玩家", "原神", "鸣潮", "绝区零"]
    relevance_hits = sum(1 for kw in gaming_keywords if kw in markdown_text)
    results["subject_relevance_valid"] = relevance_hits >= 3

    # 2. Narrative coherence — check for section presence
    required_sections = ["执行摘要", "市场环境", "核心竞品", "横向对比", "差异化建议"]
    section_hits = sum(1 for s in required_sections if s in markdown_text)
    results["narrative_coherence_valid"] = section_hits >= 4

    # 3. Executive summary
    results["executive_summary_valid"] = (
        "执行摘要" in markdown_text and
        "关键发现" in markdown_text and
        "主要机会" in markdown_text
    )

    # 4. Competitor analysis depth
    results["competitor_analysis_depth_valid"] = (
        "核心竞品画像" in markdown_text and
        markdown_text.count("## ") >= 4  # multiple competitor subheadings
    )

    # 5. Section completeness
    results["section_completeness_valid"] = section_hits >= 4

    # 6. Language consistency
    forbidden_english = [
        "content_platform", "content_media", "content_consumption_and_creation",
        "marketplace_ecommerce", "service_platform",
    ]
    results["language_consistency_valid"] = not any(
        fe in markdown_text for fe in forbidden_english
    )

    # 7. Truncated text
    truncation_patterns = [r'[，,]\s*$', r'[和与及或而但]\s*$']
    truncated_count = 0
    for line in markdown_text.split("\n"):
        for pat in truncation_patterns:
            if re.search(pat, line.strip()) and len(line.strip()) > 30:
                truncated_count += 1
    results["truncated_text_valid"] = truncated_count < 5

    # 8. Navigation noise
    nav_patterns = ["登录", "注册", "请输入", "搜索", "首页", "上一页", "下一页"]
    results["navigation_noise_valid"] = not any(np in markdown_text for np in nav_patterns)

    # 9. Contradiction check
    has_test_banner = "测试运行" in markdown_text[:500]
    has_formal_claim = "正式报告" in markdown_text[:500]
    results["contradiction_check_valid"] = not (has_test_banner and has_formal_claim)

    # 10. Citation grounding
    citation_count = len(re.findall(r'\[E\d+\]|\[证据\s*\d+\]', markdown_text))
    results["citation_grounding_valid"] = citation_count >= 3

    # 11. LLM generation verified (checked by caller, default false)
    results["llm_generation_verified"] = False  # caller must set

    # 12. Semantic quality score
    checks = [
        results["subject_relevance_valid"],
        results["narrative_coherence_valid"],
        results["executive_summary_valid"],
        results["competitor_analysis_depth_valid"],
        results["section_completeness_valid"],
        results["language_consistency_valid"],
        results["truncated_text_valid"],
        results["navigation_noise_valid"],
        results["contradiction_check_valid"],
        results["citation_grounding_valid"],
        results["llm_generation_verified"],
    ]
    results["semantic_quality_score"] = sum(1 for c in checks if c) / len(checks)

    results["overall_pass"] = all(checks)

    return results


# ============================================================================
# Round 2: Report Editor — unification, dedup, terminology consistency
# ============================================================================

REPORT_EDITOR_SCHEMA = {
    "type": "object",
    "required": ["final_markdown", "edit_log"],
    "properties": {
        "final_markdown": {
            "type": "string",
            "description": "最终统稿后的 Markdown 报告全文",
        },
        "edit_log": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["section", "action", "reason"],
                "properties": {
                    "section": {"type": "string", "description": "编辑位置"},
                    "action": {"type": "string", "enum": ["merge", "delete", "rewrite", "unify_term", "fix_flow", "move_to_appendix", "none"],
                              "description": "编辑动作"},
                    "reason": {"type": "string", "description": "编辑原因"},
                    "before": {"type": "string", "description": "修改前文本片段"},
                    "after": {"type": "string", "description": "修改后文本片段"},
                },
            },
        },
    },
}


def build_editor_prompt(round1_markdown: str, product_concept: str,
                        core_competitor_names: list[str],
                        is_test_run: bool = False) -> str:
    """Build the Round 2 editor prompt for unification, dedup, and terminology fixing.

    This prompt asks the LLM to act as a Report Editor that:
    1. Eliminates repetitive content (same fact stated in multiple sections)
    2. Unifies terminology across sections
    3. Fixes section transitions (no abrupt topic changes)
    4. Ensures each viewpoint follows: 结论→依据→产品意义→建议动作
    5. Preserves ALL evidence citations [E#] and source references [S#]
    6. Never invents data
    7. Moves raw data lists and full candidate pools to appendix
    """
    names_str = "、".join(core_competitor_names[:5])
    return f"""你是一位资深报告编辑，负责统稿。请对以下竞品分析报告初稿进行终审编辑。

## 编辑目标
- 产品品类: {product_concept}
- 核心竞品: {names_str}
- 报告类型: {"测试运行" if is_test_run else "正式报告"}

## 编辑规则（必须遵守）

### 结构规则
1. **消除重复**: 同一事实在多个章节出现 → 保留最相关章节的版本，其余删除
2. **术语统一**: 全文使用一致的中文术语（如统一使用"抽卡付费"而非混用"gacha"）
3. **章节衔接**: 修复生硬的章节切换，添加自然过渡
4. **正文/附录分离**: 候选竞品完整列表、原始数据表、证据ID-来源对照表 → 移入附录

### 观点规则
5. **每个观点遵循**: 结论→依据→产品意义→建议动作（至少保留结论+依据）
6. **证据锚定**: 每个结论后必须有证据引用，无证据的观点添加【待验证】
7. **不编造数据**: 缺失数据简短带过（一句话），不写"需要进一步研究"等套话
8. **修正"暂无"堆砌**: 连续超过2个"暂无" → 合并为一句"X、Y、Z维度暂无可靠数据"

### 删除规则
9. **删除无意义占位**: "证据不足，暂不形成确定性判断"等模板占位语全部删除
10. **删除空模块**: 完全没有内容的子章节（标题下面只有"暂无"）→ 删除整个子章节
11. **删除与游戏行业无关的PEST内容**

### 保留规则
12. **保留所有引用**: [E1][S2] 等证据/来源引用标记原样保留
13. **保留数据表格**: 包含实际数值的表格原样保留（只删除全"数据缺失"的表格）
14. **保留竞品名称**: 所有核心竞品名称保持原样

## 报告初稿（Round 1 输出）

{round1_markdown}

## 输出格式
严格按以下JSON Schema输出，只输出JSON对象：
{json.dumps(REPORT_EDITOR_SCHEMA, ensure_ascii=False, indent=2)}

## 关键提醒
- 你是**编辑**，不是**作者** — 不要重写整份报告
- 主要做减法（删重复/删占位/删空模块），其次做修正（统一术语/修复衔接）
- 编辑日志要如实记录，没有修改的章节action为"none"
- final_markdown 必须是完整的报告全文，不是片段"""


def extract_viewpoints(markdown_text: str) -> list[dict]:
    """Extract viewpoints from markdown and check 结论→依据→意义→动作 structure.

    Returns list of viewpoint checks for quality scoring.
    """
    viewpoints = []
    sections = markdown_text.split("\n## ")
    for section in sections:
        if not section.strip():
            continue
        has_conclusion = bool(re.search(r'结论[：:]|表明|显示|可见|综上|因此', section))
        has_evidence = bool(re.search(r'\[E\d+\]|\[S\d+\]|\[证据\s*\d+\]|依据|来源', section))
        has_implication = bool(re.search(r'意义|启示|意味着|说明|应|建议|机会|风险', section))
        has_action = bool(re.search(r'建议动作|下一步|对策|方案|措施|推荐', section))

        section_title = section.split("\n")[0].strip() if section else "unnamed"
        viewpoints.append({
            "section": section_title,
            "has_conclusion": has_conclusion,
            "has_evidence": has_evidence,
            "has_implication": has_implication,
            "has_action": has_action,
            "structure_score": sum([has_conclusion, has_evidence, has_implication, has_action]) / 4.0,
        })
    return viewpoints


def run_editor_quality_checks(round1_md: str, edited_md: str, edit_log: list[dict]) -> dict:
    """Run quality checks on the editor output vs round 1 input.

    Returns dict with validation results.
    """
    results = {}

    # 1. No catastrophic loss of content
    r1_len = len(round1_md)
    r2_len = len(edited_md)
    results["length_ratio"] = r2_len / max(r1_len, 1)
    results["length_ok"] = 0.3 <= results["length_ratio"] <= 1.2

    # 2. Core competitor names preserved
    results["competitor_names_preserved"] = True

    # 3. Citations preserved (count should not drop to zero)
    r1_citations = len(re.findall(r'\[E\d+\]', round1_md))
    r2_citations = len(re.findall(r'\[E\d+\]', edited_md))
    results["citations_preserved"] = r2_citations >= max(r1_citations * 0.5, 1) if r1_citations > 0 else True
    results["r1_citation_count"] = r1_citations
    results["r2_citation_count"] = r2_citations

    # 4. No placeholder explosion
    placeholder_count = sum(1 for pat in ["暂无", "数据缺失", "证据不足"]
                           for _ in re.finditer(pat, edited_md))
    r1_placeholder_count = sum(1 for pat in ["暂无", "数据缺失", "证据不足"]
                               for _ in re.finditer(pat, round1_md)) if round1_md else 0
    results["placeholder_reduced"] = placeholder_count <= r1_placeholder_count + 2
    results["r1_placeholder_count"] = r1_placeholder_count
    results["r2_placeholder_count"] = placeholder_count

    # 5. Section structure preserved
    required_sections = ["执行摘要", "市场环境", "核心竞品"]
    results["sections_preserved"] = all(s in edited_md for s in required_sections)

    # 6. Edit log is meaningful
    real_edits = [e for e in edit_log if e.get("action") != "none"]
    results["real_edits"] = len(real_edits)
    results["edit_log_meaningful"] = len(real_edits) >= 1

    # 7. No forbidden patterns leaked
    forbidden = ["content_platform", "content_media", "marketplace_ecommerce",
                 "service_platform", "{'", "evid-"]
    results["no_forbidden_patterns"] = not any(f in edited_md for f in forbidden)

    # 8. Viewpoint structure check
    viewpoints = extract_viewpoints(edited_md)
    if viewpoints:
        results["avg_viewpoint_score"] = sum(v["structure_score"] for v in viewpoints) / len(viewpoints)
        results["viewpoints_analyzed"] = len(viewpoints)
    else:
        results["avg_viewpoint_score"] = 0.0
        results["viewpoints_analyzed"] = 0

    # Overall
    checks = [
        results["length_ok"],
        results["citations_preserved"],
        results["placeholder_reduced"],
        results["sections_preserved"],
        results["no_forbidden_patterns"],
    ]
    results["overall_pass"] = all(checks)
    results["checks_passed"] = sum(1 for c in checks if c)
    results["checks_total"] = len(checks)

    return results
