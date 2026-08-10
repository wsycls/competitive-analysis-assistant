"""
Step 7: Summary & Export.

Generates:
  1. Summary analysis answering 10 key questions
  2. Word document (DOCX): 07_core_competitor_analysis.docx
  3. Unified Excel: competitor_research.xlsx (all sheets)
  4. JSON source data

Word structure:
  1. Task description & analysis scope
  2. Discovery & screening methodology
  3. ~9 product classification overview
  4. 3 core competitor selection results
  5. Core competitor 1 deep analysis
  6. Core competitor 2 deep analysis
  7. Core competitor 3 deep analysis
  8. Cross-comparison
  9. Summary & insights
  10. Sources & key assumptions

No PEST, no macro market analysis, no 42-candidate tables,
no empty data tables, no internal evidence IDs in body.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional


def _get_product_mode_labels(item: dict) -> list[str]:
    """Get product mode labels from new fields (product_archetype + product_mechanisms)
    with fallback to old field (product_modes) for backward compatibility."""
    labels = []

    archetype = item.get("product_archetype", "")
    if archetype:
        labels.append(archetype)

    mechanisms = item.get("product_mechanisms", [])
    if isinstance(mechanisms, list):
        labels.extend(mechanisms)

    # 兼容旧Run
    if not labels:
        old_modes = item.get("product_modes", [])
        if isinstance(old_modes, list):
            labels.extend(old_modes)

    return [x for x in labels if x]


def _format_product_mode_4p(item: dict) -> str:
    """Format product_mode_4p as 4-row display string for Word/Excel cells.

    Returns a newline-separated 4-line string:
      定位：……
      定价：……
      渠道：……
      促销：……

    Falls back to legacy format if product_mode_4p is not present.
    """
    p4p = item.get("product_mode_4p", {})
    if isinstance(p4p, dict) and p4p:
        product = p4p.get("product", {})
        if isinstance(product, dict):
            positioning = product.get("positioning", "")
            # Summarize: positioning can include market_segment, target_market,
            # use_scenario, pain_point, differentiation
            extra = []
            if product.get("market_segment"):
                extra.append(product["market_segment"])
            if product.get("target_market"):
                extra.append(product["target_market"])
            if product.get("differentiation"):
                extra.append(product["differentiation"])
            pos_summary = positioning
            if extra and positioning:
                pos_summary = f"{positioning}（{'；'.join(extra)}）"
            elif extra:
                pos_summary = "；".join(extra)
        else:
            pos_summary = ""

        lines = [
            f"定位：{pos_summary or '未确认'}",
            f"定价：{p4p.get('price', '') or '未确认'}",
            f"渠道：{p4p.get('place', '') or '未确认'}",
            f"促销：{p4p.get('promotion', '') or '未确认'}",
        ]
        return "\n".join(lines)

    # Fallback to legacy format
    legacy = _get_product_mode_labels(item)
    return '、'.join(legacy) if legacy else '未确认'


def _get_monetization_display(item: dict) -> str:
    """Get monetization display string with source info if available."""
    models = item.get("monetization_models", [])
    if not models:
        return "未确认"
    display = "、".join(models)
    sources = item.get("monetization_sources", [])
    if sources and isinstance(sources, list) and len(sources) > 0:
        first_src = sources[0]
        if isinstance(first_src, dict) and first_src.get("url"):
            display += f"\n来源: {first_src['url']}"
    return display


def _get_customer_type_display(item: dict) -> str:
    """Get customer_type display string. Falls back to legacy target_audiences."""
    ct = item.get("customer_type", "")
    if ct:
        return ct
    # Fallback: first audience tag
    audiences = item.get("target_audiences", [])
    if isinstance(audiences, list) and audiences:
        return audiences[0]
    return "未确认"


SUMMARY_QUESTIONS = [
    "three_positions",
    "common_patterns",
    "highly_competitive_needs",
    "unmet_needs",
    "features_worth_borrowing",
    "models_not_worth_copying",
    "recommended_differentiation",
    "biggest_risks_and_uncertainties",
    "next_validation_steps",
]

_SUMMARY_LIST_KEYS = (
    "three_core_conclusions",
    "three_differentiation_opportunities",
    "three_main_risks",
    "three_next_actions",
)


def _is_complete_summary(data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    if any(not str(data.get(key, "")).strip() for key in SUMMARY_QUESTIONS):
        return False
    return all(
        isinstance(data.get(key), list) and len(data[key]) >= 3
        for key in _SUMMARY_LIST_KEYS
    )


def _build_summary_prompt(analyses: list[dict], cross_comparison: dict,
                           task_description: str) -> str:
    """Build the final summary prompt."""
    names = [a.get("app_name", f"Product {i+1}") for i, a in enumerate(analyses)]

    prompt = f"""你是竞品分析专家。请基于对{len(analyses)}个核心竞品的深度分析，回答以下问题。

## 目标产品需求
{task_description[:300]}

## 已选核心竞品
"""
    for i, a in enumerate(analyses):
        prompt += f"""
### {a.get('app_name', f'产品{i+1}')}
- 定位: {a.get('one_liner', '')}
- 目标人群: {a.get('target_audience', a.get('customer_type', ''))}
- 产品模式: {a.get('product_mode', '')}
- 盈利方式: {a.get('monetization_model', '')}
- 核心优势: {', '.join(a.get('core_strengths', []))[:200]}
- 核心弱点: {', '.join(a.get('core_weaknesses', []))[:200]}
- 可借鉴: {', '.join(a.get('learnings', []))[:200]}
- 启示: {a.get('insights_for_target', '')[:200]}
"""

    prompt += f"""
## 横向比较摘要
- 共同模式: {', '.join(cross_comparison.get('common_patterns', []))}
- 关键差异: {', '.join(cross_comparison.get('key_differences', []))}
- 市场空白: {', '.join(cross_comparison.get('market_gaps', []))}

## 请回答以下问题，输出JSON（只输出JSON）：

```json
{{
  "three_positions": "已选核心竞品分别占据什么市场位置？",
  "common_patterns": "已选核心竞品有哪些共同的成功模式？",
  "highly_competitive_needs": "哪些需求已经高度竞争？",
  "unmet_needs": "哪些需求仍未得到满足？",
  "features_worth_borrowing": "哪些功能值得借鉴？",
  "models_not_worth_copying": "哪些模式不值得复制？",
  "recommended_differentiation": "最推荐的差异化方向是什么？",
  "biggest_risks_and_uncertainties": "最大风险和不确定性是什么？",
  "next_validation_steps": "下一步应该验证什么？",
  "three_core_conclusions": ["核心结论1", "核心结论2", "核心结论3"],
  "three_differentiation_opportunities": ["差异化机会1", "差异化机会2", "差异化机会3"],
  "three_main_risks": ["主要风险1", "主要风险2", "主要风险3"],
  "three_next_actions": ["下一步行动1", "下一步行动2", "下一步行动3"]
}}
```

保持每个回答具体、可操作。不要使用模糊的空话如"建议进一步SWOT分析"。不要编造数据。
"""
    return prompt


def run(ctx, analyses: list[dict] | None = None,
        cross_comparison: dict | None = None,
        selected_core: list[dict] | None = None,
        classifications: list[dict] | None = None,
        shortlisted_products: list[dict] | None = None,
        candidates: list[dict] | None = None,
        task_description: str = "",
        run_id: str = "",
        previous_data: dict | None = None) -> dict:
    """
    Execute Step 7: Generate summary and export documents.

    Args:
        ctx: OrchCtx context object
        analyses: Deep analysis results for core competitors
        cross_comparison: Cross-comparison results
        selected_core: Selected core competitor info
        classifications: Classification results
        shortlisted_products: Shortlisted products from Step 3
        candidates: All candidates from Step 1
        task_description: Task description
        run_id: Run ID for file paths

    Returns:
        dict with keys: summary, exports, stats
    """
    if analyses is None:
        analyses = []
    if cross_comparison is None:
        cross_comparison = {}
    if selected_core is None:
        selected_core = []

    if len(selected_core) < 3:
        raise ValueError(
            f"Step 7 requires at least 3 selected core competitors; got {len(selected_core)}"
        )
    if len(analyses) < len(selected_core):
        raise ValueError(
            f"Step 7 requires one deep analysis per selected competitor; "
            f"got {len(analyses)} analyses for {len(selected_core)} selections"
        )
    selected_ids = {str(item.get("app_id", "")) for item in selected_core}
    analyzed_ids = {str(item.get("app_id", "")) for item in analyses}
    missing_ids = selected_ids - analyzed_ids
    if missing_ids:
        raise ValueError(f"Step 7 missing deep analyses for app_ids: {sorted(missing_ids)}")
    if not cross_comparison or cross_comparison.get("_rule_fallback"):
        raise ValueError("Step 7 requires a completed LLM cross-comparison")

    ctx.log(f"Step 7: Generating summary and exports")

    # ── Generate Summary ──
    summary = _generate_summary(ctx, analyses, cross_comparison, task_description)

    # ── Export Word ──
    word_path = _export_word(ctx, run_id, task_description, analyses, cross_comparison,
                              selected_core, shortlisted_products, classifications, summary)

    # ── Export unified Excel ──
    excel_path = _export_excel(ctx, run_id, candidates, shortlisted_products,
                                classifications, selected_core, analyses,
                                cross_comparison, task_description)

    for label, output_path in (("Word", word_path), ("Excel", excel_path)):
        if not output_path or not Path(output_path).exists() or Path(output_path).stat().st_size <= 0:
            raise RuntimeError(f"Step 7 {label} export was not created successfully")

    exports = {
        "word": {"path": str(word_path) if word_path else "", "filename": "07_core_competitor_analysis.docx"},
        "excel": {"path": str(excel_path) if excel_path else "", "filename": "competitor_research.xlsx"},
    }

    ctx.log(f"Step 7 complete: exports generated")
    if word_path:
        ctx.log(f"  Word: {word_path}")
    if excel_path:
        ctx.log(f"  Excel: {excel_path}")

    return {
        "step": 7,
        "step_name": "总结与导出",
        "generated_at": datetime.now().isoformat(),
        "summary": summary,
        "exports": exports,
        "stats": {
            "core_competitors_analyzed": len(analyses),
            "summary_questions_answered": len(SUMMARY_QUESTIONS),
            "exports_generated": sum(1 for v in exports.values() if v.get("path")),
        },
    }


def _generate_summary(ctx, analyses: list[dict], cross_comparison: dict,
                       task_description: str) -> dict:
    """Generate summary via LLM (max 1 call). Raises RuntimeError on failure."""
    prompt = _build_summary_prompt(analyses, cross_comparison, task_description)
    import hashlib
    fingerprint = hashlib.sha256(prompt.encode()).hexdigest()[:16]

    try:
        from lib.llm_client import create_llm_client_from_env
        from lib.llm_cache import get_cache, CacheEntry
        import json
        import re

        client = create_llm_client_from_env()
        if not callable(getattr(client, "complete", None)):
            raise RuntimeError("LLM client does not support complete()")

        cache = get_cache()
        cache_key = f"step7_summary_{fingerprint}"
        def parse_object(raw: str) -> dict | None:
            try:
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, dict) else None
            except (json.JSONDecodeError, TypeError):
                match = re.search(r'\{.*\}', raw or "", re.DOTALL)
                if not match:
                    return None
                try:
                    parsed = json.loads(match.group())
                    return parsed if isinstance(parsed, dict) else None
                except json.JSONDecodeError:
                    return None

        cached_entry = cache.get(cache_key)
        if cached_entry is not None:
            ctx.log(f"  Summary: LLM cache HIT")
            parsed = parse_object(cached_entry.result_json)
            if parsed is not None and _is_complete_summary(parsed):
                return parsed
            ctx.log("  Cached summary is incomplete; ignoring stale cache entry")

        ctx.log(f"  Summary: Calling LLM...")
        response = client.complete(prompt)

        if response:
            parsed = parse_object(response)
            if parsed is None or not _is_complete_summary(parsed):
                raise RuntimeError("LLM summary response is invalid or missing required sections")

            entry = CacheEntry(
                fingerprint=cache_key,
                competitor_id="summary",
                task_type="summary",
                result_json=json.dumps(parsed, ensure_ascii=False, sort_keys=True),
            )
            cache.put(cache_key, entry)
            cache.save()
            return parsed
        else:
            raise RuntimeError("LLM returned empty response")

    except RuntimeError:
        raise
    except Exception as e:
        ctx.log(f"  Summary LLM failed: {e}")
        raise RuntimeError(f"Step 7 summary LLM failed: {e}") from e


def _rule_based_summary(analyses: list[dict], cross_comparison: dict,
                         task_description: str) -> dict:
    """Generate rule-based summary when LLM unavailable."""
    names = [a.get("app_name", "") for a in analyses]
    return {
        "three_positions": f"已选核心竞品在各细分领域占据不同位置。",
        "common_patterns": "已选核心竞品均具备基本的行业功能。",
        "highly_competitive_needs": "即时通讯和内容社区需求已被头部产品高度覆盖。",
        "unmet_needs": "深度兴趣社交和垂直场景仍有机会空间。",
        "features_worth_borrowing": "群组互动、语音社交、社区运营机制值得关注。",
        "models_not_worth_copying": "纯广告变现模式在用户增长期可能影响体验。",
        "recommended_differentiation": "聚焦特定人群或场景的差异化定位是最佳方向。",
        "biggest_risks_and_uncertainties": "市场竞争激烈，用户获取成本高，网络效应难建立。",
        "next_validation_steps": "与目标用户进行深度访谈，验证核心需求和差异化假设。",
        "three_core_conclusions": [
            f"已选核心竞品覆盖该领域不同细分市场",
            "目标市场的头部产品已建立较强网络效应",
            "差异化机会存在于垂直场景和特定人群的深度服务",
        ],
        "three_differentiation_opportunities": [
            "聚焦被忽视的垂直兴趣社区",
            "结合新型交互方式（AI/AR等）",
            "从工具属性切入逐步建立社交关系",
        ],
        "three_main_risks": [
            "用户获取成本高，冷启动困难",
            "头部竞品快速复制差异化功能",
            "商业化压力与用户体验的矛盾",
        ],
        "three_next_actions": [
            "进行10-20个目标用户深度访谈",
            "分析头部竞品的用户评价获取真实痛点",
            "MVP验证核心差异功能的市场接受度",
        ],
        "_rule_fallback": True,
    }


# ── Word export helpers ──────────────────────────────────────────────

_BULLET_LEADERS = ('•', '·', '●', '▪', '-', '–', '—')


def _clean_bullet(text: str) -> str:
    """Remove a single leading bullet symbol so that ``List Bullet`` style
    provides the bullet instead of doubling it."""
    t = text.strip()
    for sym in _BULLET_LEADERS:
        if t.startswith(sym):
            t = t[len(sym):].strip()
            break
    return t


def _apply_cjk_font_to_run(run) -> None:
    """Set *run* fonts: 宋体 (CJK) / Times New Roman (Latin)."""
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None:
        rFonts = OxmlElement('w:rFonts')
        rPr.insert(0, rFonts)
    rFonts.set(qn('w:eastAsia'), '宋体')
    rFonts.set(qn('w:ascii'), 'Times New Roman')
    rFonts.set(qn('w:hAnsi'), 'Times New Roman')
    rFonts.set(qn('w:cs'), 'Times New Roman')
    run.font.name = 'Times New Roman'


def _apply_fonts_to_style(style) -> None:
    """Set CJK + Latin defaults on a document *style*."""
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None:
        rFonts = OxmlElement('w:rFonts')
        rPr.insert(0, rFonts)
    rFonts.set(qn('w:eastAsia'), '宋体')
    rFonts.set(qn('w:ascii'), 'Times New Roman')
    rFonts.set(qn('w:hAnsi'), 'Times New Roman')
    rFonts.set(qn('w:cs'), 'Times New Roman')
    style.font.name = 'Times New Roman'


def _apply_fonts_to_document(doc) -> None:
    """Walk the entire document (styles, body, tables, headers, footers)
    and ensure every run uses 宋体 for CJK / Times New Roman for Latin."""
    # ── Style defaults ──────────────────────────────────────────
    for name in ('Normal', 'Title', 'Heading 1', 'Heading 2', 'Heading 3',
                 'List Bullet'):
        try:
            _apply_fonts_to_style(doc.styles[name])
        except KeyError:
            pass

    # ── Body paragraphs ─────────────────────────────────────────
    for para in doc.paragraphs:
        for run in para.runs:
            _apply_cjk_font_to_run(run)

    # ── Tables ──────────────────────────────────────────────────
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    for run in para.runs:
                        _apply_cjk_font_to_run(run)

    # ── Headers & footers ───────────────────────────────────────
    for section in doc.sections:
        for header in (section.header, section.first_page_header,
                       section.even_page_header):
            if header is None:
                continue
            for para in header.paragraphs:
                for run in para.runs:
                    _apply_cjk_font_to_run(run)
            for table in header.tables:
                for row in table.rows:
                    for cell in row.cells:
                        for para in cell.paragraphs:
                            for run in para.runs:
                                _apply_cjk_font_to_run(run)
        for footer in (section.footer, section.first_page_footer,
                       section.even_page_footer):
            if footer is None:
                continue
            for para in footer.paragraphs:
                for run in para.runs:
                    _apply_cjk_font_to_run(run)
            for table in footer.tables:
                for row in table.rows:
                    for cell in row.cells:
                        for para in cell.paragraphs:
                            for run in para.runs:
                                _apply_cjk_font_to_run(run)


def _add_bullet(doc, text: str) -> None:
    """Add a ``List Bullet`` paragraph with cleaned text (no manual bullet)."""
    clean = _clean_bullet(text)
    if clean:
        doc.add_paragraph(clean, style='List Bullet')


def _add_if_nonempty(doc, label: str, value, *,
                     style: str = 'Normal') -> None:
    """Add ``label value`` paragraph only when *value* is truthy and non-empty."""
    if value is None:
        return
    s = str(value).strip()
    if not s or s in ('0', '0.0', '未知', '暂无', '暂无数据', '待分析',
                       '未确认', '信息不足', '信息不足，无法评估',
                       '未确认\n来源: '):
        return
    p = doc.add_paragraph(f"{label}：{s}", style=style)
    return p


# ── Evidence tagging ───────────────────────────────────────────────

_EVIDENCE_TAG_MAP = {
    "public_fact": "【公开事实】",
    "analysis_inference": "【分析推断】",
    "hypothesis": "【待验证】",
    "unavailable": "【待验证】",
}


def _get_evidence_tag(fact_type: str) -> str:
    """Return the evidence tag string for a fact_type, defaulting to 【待验证】."""
    return _EVIDENCE_TAG_MAP.get(fact_type, "【待验证】")


def _tag_value(value: str, fact_type: str) -> str:
    """Prepend an evidence tag to *value* if *fact_type* is known."""
    v = (value or "").strip()
    if not v:
        return ""
    tag = _get_evidence_tag(fact_type)
    return f"{tag} {v}"


def _tag_field(analysis: dict, field: str, value: str) -> str:
    """Return *value* prepended with its evidence tag from analysis['evidence_status']."""
    evidence = analysis.get("evidence_status", {})
    if isinstance(evidence, dict):
        fact_type = evidence.get(field, "")
        if fact_type:
            return _tag_value(value, fact_type)
    # Fallback: tag based on field category
    if field in ("core_strengths", "core_weaknesses", "insights_for_target",
                 "one_liner", "target_audience", "needs_solved",
                 "product_mode", "monetization_model"):
        return _tag_value(value, "analysis_inference")
    if field in ("current_version", "user_reviews_summary", "core_features"):
        return _tag_value(value, "public_fact")
    return _tag_value(value, "unavailable")


# ── Selection reason builder (no LLM) ──────────────────────────────

def _build_selection_reason(sc: dict, analysis: dict | None) -> str:
    """Compose a one-sentence selection reason from existing classification,
    analysis, and rating data.  No LLM calls; no fabricated data."""
    # 1. Explicit reason already present
    explicit = (sc.get("selection_reason", "") or "").strip()
    if explicit:
        return explicit

    # 2. Build from available structured data
    parts = []
    if analysis:
        mode = (analysis.get("product_mode", "") or "").strip()
        audience = (analysis.get("target_audience", "") or "").strip()
        if mode and audience:
            parts.append(f"{mode}，面向{audience}")
        elif mode:
            parts.append(f"产品模式为{mode}")
        elif audience:
            parts.append(f"面向{audience}")

    rating = sc.get("rating")
    if rating is not None and str(rating).strip():
        try:
            rv = float(rating)
            if rv >= 4.5:
                parts.append(f"评分{rv}（高满意度）")
            elif rv >= 4.0:
                parts.append(f"评分{rv}")
        except (ValueError, TypeError):
            pass

    # 3. Use classification data if available
    classification_score = sc.get("selection_score")
    if classification_score is not None and str(classification_score).strip():
        try:
            score = float(classification_score)
            if score >= 0.8:
                parts.append("综合评分领先")
        except (ValueError, TypeError):
            pass

    if not parts:
        return ""
    return "，".join(parts)


# ────────────────────────────────────────────────────────────────────

def _export_word(ctx, run_id: str, task_description: str,
                  analyses: list[dict], cross_comparison: dict,
                  selected_core: list[dict], shortlisted: list[dict] | None,
                  classifications: list[dict] | None, summary: dict) -> Path | None:
    """Export slimmed-down Word document (no methodology, no 9-product table,
    no Q&A, no learnings/pitfalls, no empty fields)."""
    if not run_id:
        return None

    try:
        from docx import Document
        from docx.shared import Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH
    except ImportError:
        ctx.log("  ⚠ python-docx not installed, skipping Word export")
        return None

    try:
        doc = Document()

        # ── Font defaults (styles) ─────────────────────────────
        _apply_fonts_to_style(doc.styles['Normal'])
        doc.styles['Normal'].font.size = Pt(11)

        # Title
        title = doc.add_heading('核心竞品深度分析报告', 0)
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER

        doc.add_paragraph(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
        doc.add_paragraph("")

        # ═══════════════════════════════════════════════════════════
        # 1. Task Description
        # ═══════════════════════════════════════════════════════════
        doc.add_heading('1. 任务描述与分析范围', 1)
        doc.add_paragraph(task_description[:1000])

        # ═══════════════════════════════════════════════════════════
        # 2. Core Selection  (auto-generated reason when explicit is empty)
        # ═══════════════════════════════════════════════════════════
        doc.add_heading('2. 核心竞品选择', 1)
        if selected_core:
            doc.add_paragraph(
                f"从候选产品中选择了 {len(selected_core)} 个核心竞品进行深度分析："
            )
            # ── Build analysis lookup ──
            analysis_map = {}
            for a in (analyses or []):
                aid = str(a.get("app_id", ""))
                if aid:
                    analysis_map[aid] = a

            for i, sc in enumerate(selected_core):
                name = sc.get('app_name', '') or f'竞品{i+1}'
                aid = str(sc.get('app_id', ''))
                matched = analysis_map.get(aid)
                reason = _build_selection_reason(sc, matched)
                if reason:
                    doc.add_paragraph(
                        f"{i+1}. {name} — 选择理由：{reason}"
                    )
                else:
                    doc.add_paragraph(f"{i+1}. {name}")
        else:
            doc.add_paragraph("（未选择核心竞品）")

        # ═══════════════════════════════════════════════════════════
        # 3+. Individual Analyses (slimmed)
        # ═══════════════════════════════════════════════════════════
        # Build lookup for base data from selected_core
        core_map = {}
        for sc in (selected_core or []):
            aid = str(sc.get('app_id', ''))
            if aid:
                core_map[aid] = sc

        for i, analysis in enumerate(analyses):
            sec_num = 3 + i
            app_name = analysis.get("app_name", "") or f"竞品{i+1}"
            doc.add_heading(f'{sec_num}. 核心竞品{i+1}: {app_name}', 1)

            # ── 定位与目标 ──
            doc.add_heading('定位与目标', 2)
            _add_if_nonempty(doc, '一句话定位',
                             _tag_field(analysis, 'one_liner',
                                        analysis.get('one_liner', '')))
            _add_if_nonempty(doc, '目标人群',
                             _tag_field(analysis, 'target_audience',
                                        analysis.get('target_audience', '')))
            _add_if_nonempty(doc, '解决需求',
                             _tag_field(analysis, 'needs_solved',
                                        analysis.get('needs_solved', '')))

            # ── 产品与功能 ──
            doc.add_heading('产品与功能', 2)
            _add_if_nonempty(doc, '产品模式',
                             _tag_field(analysis, 'product_mode',
                                        analysis.get('product_mode', '')))
            _add_if_nonempty(doc, '盈利方式',
                             _tag_field(analysis, 'monetization_model',
                                        analysis.get('monetization_model', '')))

            features = analysis.get('core_features', [])
            if isinstance(features, list) and features:
                doc.add_paragraph('核心功能：')
                for f in features[:6]:
                    tagged = _tag_field(analysis, 'core_features', f)
                    _add_bullet(doc, tagged)

            # ── 用户与市场表现 (only non-empty values) ──
            app_id = str(analysis.get('app_id', ''))
            base = core_map.get(app_id, {})
            rating = base.get('rating') or base.get('average_user_rating')
            rating_count = base.get('rating_count') or base.get('user_rating_count')
            version = (analysis.get('current_version', '') or
                       base.get('version', ''))
            release_date = (base.get('current_version_release_date', '') or
                            base.get('original_release_date', ''))
            downloads = (analysis.get('estimated_downloads', '') or
                         base.get('estimated_weekly_downloads', '') or
                         base.get('estimated_downloads_yesterday', ''))

            has_market_data = any(
                str(x).strip() for x in (rating, rating_count, version,
                                         release_date, downloads)
            )
            today_str = datetime.now().strftime('%Y-%m-%d')
            if has_market_data:
                doc.add_heading('用户与市场表现', 2)
                if rating is not None and str(rating).strip():
                    doc.add_paragraph(
                        _tag_value(f"评分：{rating}", "public_fact"))
                if rating_count is not None and str(rating_count).strip():
                    doc.add_paragraph(
                        _tag_value(f"评论数：{rating_count}", "public_fact"))
                if version and str(version).strip():
                    doc.add_paragraph(
                        _tag_value(f"当前版本：{version}", "public_fact"))
                # Replace "活跃度：xxx" with update date + observation date
                if release_date and str(release_date).strip():
                    doc.add_paragraph(
                        _tag_value(
                            f"最近更新：{release_date}（观察日期：{today_str}）",
                            "public_fact"))
                if downloads and str(downloads).strip():
                    doc.add_paragraph(
                        _tag_value(f"七麦下载量预估：{downloads}", "hypothesis"))
                _add_if_nonempty(doc, '用户评价摘要',
                                 _tag_field(analysis, 'user_reviews_summary',
                                            analysis.get('user_reviews_summary', '')))

            # ── 竞争力评估 (max 3 each) ──
            doc.add_heading('竞争力评估', 2)
            strengths = analysis.get('core_strengths', [])
            if isinstance(strengths, list) and strengths:
                doc.add_paragraph('核心优势：')
                for s in strengths[:3]:
                    _add_bullet(doc, _tag_field(analysis, 'core_strengths', s))

            weaknesses = analysis.get('core_weaknesses', [])
            if isinstance(weaknesses, list) and weaknesses:
                doc.add_paragraph('核心弱点：')
                for w in weaknesses[:3]:
                    _add_bullet(doc, _tag_field(analysis, 'core_weaknesses', w))

            # ── 直接启示 ──
            insights = analysis.get('insights_for_target', '')
            if insights and str(insights).strip():
                doc.add_heading('对目标产品的启示', 2)
                doc.add_paragraph(
                    _tag_field(analysis, 'insights_for_target',
                               str(insights).strip()))

        # ═══════════════════════════════════════════════════════════
        # Cross Comparison — compact table (one row per competitor)
        # ═══════════════════════════════════════════════════════════
        cross_sec = 3 + len(analyses)
        doc.add_heading(f'{cross_sec}. 横向比较', 1)

        if analyses:
            headers = ['产品', '定位与目标', '核心模式', '盈利方式',
                       '主要优势', '主要弱点及启示']
            table = doc.add_table(rows=1, cols=len(headers),
                                  style='Light Grid Accent 1')
            # Header row
            hdr_cells = table.rows[0].cells
            for ci, h in enumerate(headers):
                hdr_cells[ci].text = h
                for p in hdr_cells[ci].paragraphs:
                    for r in p.runs:
                        r.bold = True

            # Data rows — one per competitor
            for a in analyses:
                row_cells = table.add_row().cells

                # 产品
                row_cells[0].text = str(a.get('app_name', ''))

                # 定位与目标
                pos_parts = []
                ol = (a.get('one_liner', '') or '').strip()
                ta = (a.get('target_audience', '') or '').strip()
                if ol:
                    pos_parts.append(ol)
                if ta:
                    pos_parts.append(f"目标：{ta}")
                row_cells[1].text = '\n'.join(pos_parts)

                # 核心模式
                row_cells[2].text = str(a.get('product_mode', '') or '')

                # 盈利方式
                row_cells[3].text = str(a.get('monetization_model', '') or '')

                # 主要优势 (top 3)
                strengths = a.get('core_strengths', [])
                if isinstance(strengths, list) and strengths:
                    row_cells[4].text = '\n'.join(
                        f"• {s}" for s in strengths[:3])
                else:
                    row_cells[4].text = ''

                # 主要弱点及启示 (top 3 weaknesses + insight)
                weak_parts = []
                wlist = a.get('core_weaknesses', [])
                if isinstance(wlist, list) and wlist:
                    weak_parts.append('弱点：')
                    for w in wlist[:3]:
                        weak_parts.append(f"• {w}")
                insight = (a.get('insights_for_target', '') or '').strip()
                if insight:
                    weak_parts.append(f"启示：{insight}")
                row_cells[5].text = '\n'.join(weak_parts)

        # Cross-comparison textual summary (patterns, differences, gaps)
        for label, key in [('共同模式', 'common_patterns'),
                           ('关键差异', 'key_differences'),
                           ('市场空白', 'market_gaps')]:
            items = cross_comparison.get(key, [])
            if isinstance(items, list) and items:
                doc.add_paragraph(f'{label}：')
                for item in items:
                    _add_bullet(doc, item)

        landscape = cross_comparison.get('competitive_landscape', '')
        if landscape and str(landscape).strip():
            doc.add_paragraph(f"竞争格局：{landscape}")

        # ═══════════════════════════════════════════════════════════
        # Summary  (differentiation / risks / actions only)
        # ═══════════════════════════════════════════════════════════
        summary_sec = cross_sec + 1
        doc.add_heading(f'{summary_sec}. 总结与思考', 1)

        for label, key in [('差异化机会', 'three_differentiation_opportunities'),
                           ('主要风险', 'three_main_risks'),
                           ('下一步行动', 'three_next_actions')]:
            items = summary.get(key, [])
            if isinstance(items, list) and items:
                doc.add_heading(label, 2)
                for item in items:
                    _add_bullet(doc, item)

        # ═══════════════════════════════════════════════════════════
        # Sources
        # ═══════════════════════════════════════════════════════════
        source_sec = summary_sec + 1
        doc.add_heading(f'{source_sec}. 来源与关键假设', 1)

        source_items = [
            "App Store 公开信息（产品描述、评分、版本信息等）",
            "七麦数据人工输入（下载量预估等第三方估算数据）",
            "分析推断（基于公开信息的模式识别和趋势判断）",
        ]
        doc.add_paragraph("本报告数据来源包括：")
        for si in source_items:
            _add_bullet(doc, si)

        doc.add_paragraph("")
        doc.add_paragraph("关键假设：")
        assumption_items = [
            "未直接标注为'公开事实'的结论均为基于数据的分析推断",
            "下载量、DAU、MAU等为用户通过七麦数据等第三方工具的人工输入",
            "用户画像相关推断基于产品定位和描述的反推，置信度有限",
        ]
        for ai in assumption_items:
            _add_bullet(doc, ai)

        doc.add_paragraph("")
        doc.add_paragraph(
            "注：详细来源清单及完整产品分类请参见 Excel 文件。"
        )

        # ── Apply fonts to every run AFTER all content is written ──
        _apply_fonts_to_document(doc)

        # Save
        output_dir = Path("runs") / run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        word_path = output_dir / "07_core_competitor_analysis.docx"
        doc.save(str(word_path))
        ctx.log(f"  Word saved: {word_path}")
        return word_path

    except Exception as e:
        ctx.error(f"  Word export failed: {e}")
        return None


def _export_excel(ctx, run_id: str, candidates: list[dict] | None,
                   shortlisted: list[dict] | None, classifications: list[dict] | None,
                   selected_core: list[dict] | None, analyses: list[dict] | None,
                   cross_comparison: dict, task_description: str) -> Path | None:
    """Export unified Excel workbook."""
    if not run_id:
        return None

    try:
        import openpyxl
        from openpyxl.utils import get_column_letter
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        ctx.log("  ⚠ openpyxl not installed, skipping Excel export")
        return None

    try:
        wb = openpyxl.Workbook()

        # ── Sheet styles ──
        header_font = Font(bold=True, size=11)
        header_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
        header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

        def _write_sheet(ws, headers: list[str], rows: list[list]):
            """Write headers + rows, set auto-filter and freeze."""
            for c, h in enumerate(headers, 1):
                cell = ws.cell(row=1, column=c, value=h)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = header_align
            for r, row in enumerate(rows, 2):
                for c, val in enumerate(row, 1):
                    ws.cell(row=r, column=c, value=val if val is not None else "")
            ws.freeze_panes = "A2"
            if rows:
                ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows)+1}"
            # Adjust column widths
            for c in range(1, len(headers) + 1):
                max_width = len(str(headers[c-1])) + 4
                for r in range(2, min(len(rows) + 2, 50)):
                    cell_val = str(ws.cell(row=r, column=c).value or "")
                    max_width = max(max_width, min(len(cell_val), 40))
                ws.column_dimensions[get_column_letter(c)].width = min(max_width + 2, 45)

        # Sheet 1: Search Queries
        ws = wb.active
        ws.title = "Search Queries"
        search_data = []
        if candidates and isinstance(candidates, dict):
            sm = candidates.get("search_metadata", {})
            for kw in sm.get("keywords", []):
                search_data.append([kw, sm.get("country", "cn"),
                                   sm.get("limit_per_keyword", 20),
                                   sm.get("search_time", "")])
        _write_sheet(ws, ["Keyword", "Country", "Limit", "Search Time"], search_data)

        # Sheet 2: Candidate Pool
        ws2 = wb.create_sheet("Candidate Pool")
        cand_rows = []
        if candidates and isinstance(candidates, dict):
            for c in candidates.get("candidates", []):
                cand_rows.append([
                    c.get("app_id", ""), c.get("app_name", ""),
                    c.get("developer", ""), c.get("primary_genre", ""),
                    ", ".join(c.get("matched_keywords", [])),
                    c.get("preliminary_relevance_score", ""),
                    c.get("app_store_url", ""),
                ])
        _write_sheet(ws2, ["App ID", "Name", "Developer", "Category",
                           "Matched Keywords", "Relevance Score", "URL"], cand_rows)

        # Sheet 3: Base Data
        ws3 = wb.create_sheet("Base Data")
        base_rows = []
        if shortlisted:
            for p in shortlisted:
                base_rows.append([
                    p.get("app_id", ""), p.get("app_name", ""),
                    p.get("developer", ""), p.get("version", ""),
                    p.get("rating", ""), p.get("rating_count", ""),
                    p.get("primary_genre", ""), p.get("price", ""),
                ])
        _write_sheet(ws3, ["App ID", "Name", "Developer", "Version",
                           "Rating", "Reviews", "Category", "Price"], base_rows)

        # Sheet 4: Basic Analysis
        ws4 = wb.create_sheet("Basic Analysis")
        analysis_rows = []
        if shortlisted:
            for p in shortlisted:
                analysis_rows.append([
                    p.get("app_id", ""), p.get("app_name", ""),
                    p.get("rating", ""), p.get("rating_count", ""),
                    p.get("current_version_release_date", ""),
                ])
        _write_sheet(ws4, ["App ID", "Name", "Rating", "Reviews", "Last Updated"], analysis_rows)

        # Sheet 5: Nine Product Classification
        ws5 = wb.create_sheet("Nine Product Classification")
        class_rows = []
        if classifications:
            for c in classifications:
                class_rows.append([
                    c.get("app_id", ""), c.get("app_name", ""),
                    _format_product_mode_4p(c),
                    _get_monetization_display(c),
                    _get_customer_type_display(c),
                    c.get("confidence", ""),
                    c.get("classification_basis", ""),
                ])
        _write_sheet(ws5, ["App ID", "Name", "Product Mode (4P)", "Monetization",
                           "Customer Type", "Confidence", "Basis"], class_rows)

        # Sheet 6: Qimai Manual Input
        ws6 = wb.create_sheet("Qimai Manual Input")
        qimai_rows = []
        if selected_core:
            for sc in selected_core:
                qimai_rows.append([
                    sc.get("app_id", ""), sc.get("app_name", ""),
                    sc.get("estimated_weekly_downloads", sc.get("estimated_downloads_yesterday", "")),
                    sc.get("qimai_note", ""),
                ])
        _write_sheet(ws6, ["App ID", "Name", "Est. Weekly Downloads (Qimai)",
                           "Note"], qimai_rows)

        # Sheet 7: Core Selection
        ws7 = wb.create_sheet("Core Selection")
        core_rows = []
        if selected_core:
            for i, sc in enumerate(selected_core):
                core_rows.append([
                    i+1, sc.get("app_id", ""), sc.get("app_name", ""),
                    sc.get("selection_reason", ""),
                    sc.get("selected_at", ""),
                ])
        _write_sheet(ws7, ["Rank", "App ID", "Name", "Reason", "Selected At"], core_rows)

        # Sheet 8: Source Notes
        ws8 = wb.create_sheet("Source Notes")
        src_rows = [
            ["App Store", "公开数据", "产品元数据、描述、评分、版本信息等", "https://apps.apple.com/"],
            ["七麦数据(人工)", "第三方估算", "下载量预估等第三方数据", "https://www.qimai.cn/"],
            ["分析推断", "分析推断", "基于公开信息的模式识别", "N/A"],
            ["LLM分析", "分析推断", "通过大语言模型进行的产品分析和总结", "N/A"],
        ]
        _write_sheet(ws8, ["Source", "Type", "Description", "URL/Note"], src_rows)

        # Save
        output_dir = Path("runs") / run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        excel_path = output_dir / "competitor_research.xlsx"
        wb.save(str(excel_path))
        ctx.log(f"  Excel saved: {excel_path}")
        return excel_path

    except Exception as e:
        ctx.error(f"  Excel export failed: {e}")
        return None
