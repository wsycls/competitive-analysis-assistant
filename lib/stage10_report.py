"""
Stage 10: Report generation — unified MD/DOCX/XLSX from ReportViewModel.
"""
from __future__ import annotations
import hashlib, json, os, uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from lib.stage10_presentation import (
    ReportViewModel, build_view_model, _fmt_val, _fmt_metric, strip_markdown,
    STATUS_LABELS, DTYPE_LABELS, _is_empty_value, enforce_status_invariant,
    sanitize_body_text, _summarize_evidence, _is_raw_english_text,
    _is_structured_evidence, FIELD_CN, CitationIndex,
    deduplicate_market_facts, consolidate_core_analysis,
)


@dataclass
class ReportClaim:
    claim_id: str = ""
    section_id: str = ""
    section: str = ""
    claim_text: str = ""
    fact_or_inference: str = "unknown"
    data_type: str = "unknown"
    confidence: float = 0.0
    source_ids: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    observation_ids: list[str] = field(default_factory=list)
    competitor_ids: list[str] = field(default_factory=list)
    basis: str = ""
    geography: str = ""
    platform: str = ""
    period: str = ""
    metric_definition: str = ""
    citation_text: str = ""
    page_number: str = ""
    report_date: str = ""
    data_gap: str = ""
    source_url: str = ""
    collected_at: str = ""

    def __post_init__(self):
        if not self.claim_id:
            self.claim_id = f"C-{uuid.uuid4().hex[:8].upper()}"

    def to_dict(self):
        return {
            "claim_id": self.claim_id,
            "section_id": self.section_id,
            "section": self.section,
            "claim_text": self.claim_text,
            "fact_or_inference": self.fact_or_inference,
            "data_type": self.data_type,
            "confidence": self.confidence,
            "source_ids": self.source_ids,
            "evidence_ids": self.evidence_ids,
            "observation_ids": self.observation_ids,
            "competitor_ids": self.competitor_ids,
            "basis": self.basis,
            "geography": self.geography,
            "platform": self.platform,
            "period": self.period,
            "metric_definition": self.metric_definition,
            "citation_text": self.citation_text,
            "page_number": self.page_number,
            "report_date": self.report_date,
            "data_gap": self.data_gap,
            "source_url": self.source_url,
            "collected_at": self.collected_at,
        }


class ClaimRegistry:
    def __init__(self):
        self.claims: dict[str, ReportClaim] = {}

    def add(self, c: ReportClaim) -> bool:
        if not c.claim_text.strip():
            return False
        if c.fact_or_inference == "inferred" and not c.claim_text.strip():
            return False
        cid = c.claim_id or f"C-{len(self.claims) + 1:04d}"
        self.claims[cid] = c
        return True

    def validate(self) -> list[str]:
        errs = []
        for cid, c in self.claims.items():
            if not c.claim_text.strip():
                errs.append(f"Claim {cid}: empty text")
        return errs

    def to_list(self):
        return [c.to_dict() for c in self.claims.values()]


def _clean_for_non_md(text: str, preserve_placeholder: bool = True) -> str:
    """Strip markdown markers and test fixtures for DOCX/XLSX/PDF output.
    Also handles None values and the literal string 'None'.
    When preserve_placeholder is True, "暂无可靠数据" is preserved as-is.
    """
    if text is None:
        return "" if not preserve_placeholder else "暂无可靠数据"
    s = str(text).strip()
    if s in ("", "None", "null"):
        return "" if not preserve_placeholder else "暂无可靠数据"
    # Preserve the placeholder text
    if s == "暂无可靠数据":
        return s
    # Strip markdown first, then sanitize test artifacts
    result = strip_markdown(s)
    result = sanitize_body_text(result)
    if not result or result in ("", "None", "null"):
        return "" if not preserve_placeholder else "暂无可靠数据"
    return result


def build_report_md(vm: ReportViewModel, registry: ClaimRegistry) -> str:
    """Generate formal Markdown report with Chinese body text, short citations, deduped facts.

    Rules:
    - Body text in Simplified Chinese; English only for product/company/report names
    - Use [E1][S1] citations, never evid-xxx or src-xxx in body
    - FIELD_CN map for all field names
    - Deduplicate market facts
    - Group unknown fields into gap summaries
    - PEST with enriched structure (facts/analysis/opportunities/risks/unknowns)
    """
    citation = CitationIndex()

    # ── Draft warning banner ──
    draft_banner = ""
    if not vm.s8_formal_complete or vm.s8_not_for_final:
        draft_banner = (
            "\n> ⚠ **草稿 — 不可用于最终报告**\n"
            "> 本报告基于未完成验证的市场证据生成。Stage 8 尚未达到 formal_complete 状态。\n"
            "> 请完成以下步骤后重新生成：\n"
            "> 1. 检查并修复 Stage 8 提取质量\n"
            "> 2. 完成人工证据审核\n"
            "> 3. 确认 PEST 各维度独立性\n"
        )
        if vm.s8_garbled_verified > 0:
            draft_banner += f"> ⚠ 警告：{vm.s8_garbled_verified} 条已验证证据包含乱码字符\n"
        if vm.s8_pest_independent < 2:
            draft_banner += f"> ⚠ 警告：PEST 仅 {vm.s8_pest_independent}/4 维度独立\n"

    test_banner = "\n> ⚠ **ACCEPTANCE TEST FIXTURE ONLY — 测试运行，不可用于正式决策**\n" if vm.is_test_run else ""
    report_type_label = "草稿报告" if (draft_banner or not vm.s8_formal_complete) else "正式报告"

    lines = [
        f"# 竞品分析报告 — {report_type_label} {test_banner}",
    ]
    if draft_banner:
        lines.append(draft_banner)
    lines.append(f"\n**生成日期:** {vm.generated_at[:10]}  \n**报告类型:** {'测试运行' if vm.is_test_run else report_type_label}  \n**产品品类:** {vm.product_concept}")

    # ═══════════════════════════════════════════════
    # Part 1: Market Environment
    # ═══════════════════════════════════════════════
    lines.append(f"\n---\n# 第一部分：市场竞争环境")
    lines.append(f"\n## 市场定义")
    primary = _fmt_val(vm.market_scope.get('primary_market', ''), '短视频社交市场')
    geo_raw = vm.market_scope.get('geography', 'CN')
    geo_labels = {"CN": "中国", "中国大陆": "中国", "global": "全球"}
    lines.append(f"主要市场: {primary}，地区: {geo_labels.get(str(geo_raw), str(geo_raw))}")

    # Deduplicate market evidence
    deduped_evidence = deduplicate_market_facts(vm.market_evidence)

    # Market evidence by type
    by_type = {}
    for ev in deduped_evidence:
        ct = ev.get("claim_type", "market_status")
        by_type.setdefault(ct, []).append(ev)

    import re as _re_mkt
    _has_any_market_content = False
    for section_label, key in [
        ("市场现状", "market_status"),
        ("市场规模", "market_size"),
        ("用户规模", "user_scale"),
        ("增长情况", "growth"),
    ]:
        items = by_type.get(key, [])
        # Filter to items with actual content (not all-data-missing)
        valid_items = []
        for ev in (items or []):
            summary = _fmt_metric(ev)
            if _is_raw_english_text(str(ev.get("value_text", ""))):
                summary = _summarize_evidence(ev)
            elif _is_structured_evidence(ev):
                summary = _summarize_evidence(ev, max_len=120)
            summary_clean = _re_mkt.sub(r'（证据\s*\S+）', '', summary).strip()
            if summary_clean and len(summary_clean) >= 5 and "暂无" not in summary_clean:
                valid_items.append(ev)
        # CONDITIONAL: only render section if there are valid items
        if not valid_items:
            continue
        _has_any_market_content = True
        lines.append(f"\n## {section_label}")
        for ev in valid_items[:3]:
            if _is_raw_english_text(str(ev.get("value_text", ""))):
                summary = _summarize_evidence(ev)
            elif _is_structured_evidence(ev):
                summary = _summarize_evidence(ev, max_len=120)
            else:
                summary = _fmt_metric(ev)
            summary_clean = _re_mkt.sub(r'（证据\s*\S+）', '', summary).strip()
            if not summary_clean or len(summary_clean) < 5:
                summary_clean = summary
            eids = ev.get("merged_evidence_ids", [ev.get("evidence_id", ev.get("evidence_ids", []))])
            sids = ev.get("merged_source_ids", [ev.get("source_id", ev.get("source_ids", []))])
            if isinstance(eids, str):
                eids = [eids]
            if isinstance(sids, str):
                sids = [sids]
            cit = citation.format_citation(evidence_ids=eids, source_ids=sids)
            conf_val = ev.get("merged_confidence", ev.get("confidence", 0.5))
            try:
                conf_val = float(conf_val)
            except (ValueError, TypeError):
                conf_val = 0.5
            if conf_val >= 0.8:
                conf_label = "高"
            elif conf_val >= 0.5:
                conf_label = "中等"
            else:
                conf_label = "低"
            merge_note = f"（多来源交叉支持，可信度：{conf_label}）" if ev.get("merge_count", 1) > 1 else f"（可信度：{conf_label}）"
            lines.append(f"- {summary_clean} {merge_note}{cit}")
    if not _has_any_market_content:
        lines.append("\n## 市场数据")
        lines.append("- 当前暂无足够的市场已验证数据，建议补充行业报告后重新生成。")

    # Trends — CONDITIONAL: only show if there's actual growth data with content
    growth_items = by_type.get("growth", [])
    _valid_growth = [
        ev for ev in (growth_items or [])
        if _summarize_evidence(ev) and "市场证据" not in _summarize_evidence(ev)
        and "暂无" not in _summarize_evidence(ev)
    ]
    if _valid_growth:
        lines.append("\n## 发展趋势")
        for ev in _valid_growth[:3]:
            summary = _summarize_evidence(ev)
            lines.append(f"- {summary}（分析推断）")

    # Competitive landscape
    lines.append("\n## 行业竞争格局")
    lines.append(f"核心竞品: {vm.core_competitor_count}个")
    rel = vm.competitive_landscape.get("relation_distribution", {})
    if rel:
        lines.append(
            f"关系分布: 直接竞品={rel.get('direct', 0)}, "
            f"间接竞品={rel.get('indirect', 0)}, "
            f"互补产品={rel.get('complementary', 0)}"
        )
    else:
        lines.append("竞争格局信息基于候选竞品池分析得出。")

    # PEST — four independent dimensions with Chinese labels and enriched structure
    lines.append("\n## PEST分析")
    DIM_CN = {
        "political": "政策环境 (Political)",
        "economic": "经济环境 (Economic)",
        "social": "社会环境 (Social)",
        "technological": "技术环境 (Technological)",
    }
    for p in vm.pest_analysis:
        d = p if isinstance(p, dict) else (p.to_dict() if hasattr(p, 'to_dict') else {})
        dim_name = d.get("dimension", "unknown")
        cn_label = DIM_CN.get(dim_name, dim_name.capitalize())
        lines.append(f"\n### {cn_label}")

        # 1. Verified facts
        facts = d.get("verified_facts", [])
        if facts:
            lines.append("\n**已验证事实:**")
            for f in facts[:5]:
                clean_f = sanitize_body_text(str(f))
                if _is_raw_english_text(clean_f):
                    clean_f = _summarize_evidence({"value_text": clean_f, "evidence_id": ""})
                if clean_f and len(clean_f.strip()) > 3:
                    lines.append(f"- {clean_f}")
        # CONDITIONAL: skip "暂无已验证事实" — empty = no content needed

        # 2. Analysis judgment (marked as inference)
        analysis = d.get("analysis_judgment", d.get("analysis", ""))
        if analysis and analysis.strip():
            lines.append(f"\n**分析判断:** 【分析推断】{analysis[:300]}")
        # CONDITIONAL: skip placeholder judgment when empty

        # 3. Opportunity signals
        opps = d.get("opportunity_signals", [])
        if opps and opps != ["暂无已验证信号"]:
            lines.append("\n**机会信号:**")
            for o in opps[:3]:
                lines.append(f"- {sanitize_body_text(str(o))[:200]}")
        # CONDITIONAL: skip "暂无已验证信号" placeholder

        # 4. Risk signals
        risks = d.get("risk_signals", [])
        if risks and risks != ["暂无已验证信号"]:
            lines.append("\n**风险信号:**")
            for r in risks[:3]:
                lines.append(f"- {sanitize_body_text(str(r))[:200]}")
        # CONDITIONAL: skip "暂无已验证信号" placeholder

        # 5. Unknowns
        unknowns = d.get("unknowns", [])
        if unknowns:
            lines.append("\n**待验证项:**")
            for u in unknowns[:5]:
                unk_str = str(u)
                # Translate "No verified evidence for X dimension" to Chinese
                if "No verified evidence" in unk_str:
                    unk_str = unk_str.replace("No verified evidence for", "").replace("dimension", "").strip()
                    unk_str = f"{unk_str}维度暂无已验证证据"
                lines.append(f"- {sanitize_body_text(unk_str)[:150]}")

        # 6. Confidence
        conf = d.get("confidence", 0)
        try:
            conf = float(conf)
        except (ValueError, TypeError):
            conf = 0
        lines.append(f"\n**可信度:** {conf:.0%}")

        # 7. Citations
        eids = d.get("evidence_ids", [])
        sids = d.get("source_ids", [])
        if eids or sids:
            cit = citation.format_citation(evidence_ids=eids, source_ids=sids)
            if cit:
                lines.append(f"**引用:** {cit}")

    # Market data gaps — CONDITIONAL: only show if there are gaps
    missing_fields = vm.data_gaps.get("missing_fields", vm.data_gaps.get("missing_metrics", []))
    if missing_fields:
        lines.append("\n## 市场数据缺口")
        for g in missing_fields[:10]:
            g_str = str(g)
            cn_name = FIELD_CN.get(g_str, g_str)
            if cn_name == g_str and "_" in g_str:
                cn_name = g_str
            lines.append(f"- {cn_name}")

    # ═══════════════════════════════════════════════
    # Part 2: Basic Data Analysis
    # ═══════════════════════════════════════════════
    lines.append(f"\n---\n# 第二部分：基础数据分析")
    lines.append(f"\n## 竞品发现")
    lines.append(f"候选总数: {vm.candidate_count}，人工确认: {vm.reviewed_competitor_count}，待审核: {vm.pending_competitor_count}")

    # Candidate pool with continuation marker support
    pool_size = len(vm.candidate_pool)
    lines.append(f"\n## 候选竞品池（共{pool_size}个）")
    max_per_batch = 8
    for batch_start in range(0, min(pool_size, 20), max_per_batch):
        batch = vm.candidate_pool[batch_start:batch_start + max_per_batch]
        if batch_start > 0:
            lines.append(f"\n*（候选竞品池 续）*")
        for c in batch:
            name = _fmt_val(c.get('app_name', '?'))
            plat = _fmt_val(c.get('platform', ''))
            src = _fmt_val(c.get('decision_source', c.get('selection_source', '')), '')
            pool_name = _fmt_val(c.get('stage4_pool', ''), '')
            extra = f" [{pool_name}]" if pool_name else ""
            lines.append(f"- {name} ({plat}){extra}")

    # Data sources
    lines.append("\n## 数据来源")
    lines.append(f"来源文件: {vm.source_count}个")
    for i, s in enumerate(vm.sources[:10]):
        sid = str(s.get('source_id', ''))
        s_label = citation.register_source(sid)
        fname = _fmt_val(s.get('original_filename', '未知文件'))
        stype = _fmt_val(s.get('source_type', ''))
        stype_cn = "测试材料" if "test_fixture" in str(stype).lower() or "acceptance" in str(stype).lower() else stype
        lines.append(f"- [{s_label}] {fname}（{stype_cn}）")

    # Data coverage summary
    lines.append("\n## 数据覆盖情况")
    lines.append(f"已验证事实: {vm.verified_fact_count}项，分析推断: {vm.inference_count}项，数据缺口: {vm.data_gap_count}处")

    # ═══════════════════════════════════════════════
    # Part 3: Classification & Core Competitor Analysis
    # ═══════════════════════════════════════════════
    lines.append(f"\n---\n# 第三部分：分类与核心竞品分析")

    # Classification summary
    lines.append(f"\n## 分类结果")
    class_by_dim: dict[str, list] = {}
    for c in vm.classifications:
        dim = str(c.get("classification_dimension", c.get("dimension", "")))
        if dim:
            class_by_dim.setdefault(dim, []).append(c)
    for dim, items in sorted(class_by_dim.items())[:6]:
        dim_cn = FIELD_CN.get(dim, dim)
        vals = set(str(it.get("classification_value", it.get("value", ""))) for it in items[:5])
        lines.append(f"- {dim_cn}: {'、'.join(v for v in vals if v)}")

    # Core selection
    lines.append(f"\n## 核心竞品选择（{vm.core_competitor_count}个）")
    for i, c in enumerate(vm.core_selection):
        name = _fmt_val(c.get('app_name', '?'))
        rank = c.get("human_rank", c.get("recommended_rank", i + 1))
        reason = _fmt_val(c.get("human_reason", c.get("selection_reason", "")), "")
        lines.append(f"\n### {rank}. {name}")
        if reason:
            lines.append(f"选择理由: {reason}")

    # Core competitor analysis — consolidated
    lines.append("\n## 核心竞品逐项分析")
    for a in vm.core_analyses[:5]:
        app_name = _fmt_val(a.get('app_name', '?'))
        lines.append(f"\n### {app_name}")
        consolidated = consolidate_core_analysis(app_name, a.get("fields", {}))

        # Verified items
        if consolidated["verified_items"]:
            lines.append("\n**已验证信息:**")
            for cn_label, val, status_label, conf, dtype in consolidated["verified_items"]:
                lines.append(f"- {cn_label}: {val}（{status_label}，可信度={conf:.0%}，类型={dtype}）")
        else:
            lines.append("\n**已验证信息:** 暂无已验证信息")

        # Inferred items
        if consolidated["inferred_items"]:
            lines.append("\n**分析推断:**")
            for cn_label, val, status_label, conf, basis in consolidated["inferred_items"]:
                basis_info = f"，依据：{basis[:60]}" if basis and basis != "No data available" else ""
                lines.append(f"- {cn_label}: {val}（【分析推断】，可信度={conf:.0%}{basis_info}）")

        # Data gap summary (consolidated, not individual)
        if consolidated["gap_summary"]:
            lines.append(f"\n**{consolidated['gap_summary']}**")

    # Comparison table — CONDITIONAL: skip dimensions where ALL competitors have "数据缺失"
    names = [_fmt_val(c.get("app_name", "?"))[:15] for c in vm.core_selection]
    comp_dims = [
        "product_positioning", "target_audience", "core_features",
        "monetization_model", "product_mode", "competitive_advantage",
    ]

    # Pre-compute values for each dimension
    _dim_values = {}
    for dim in comp_dims:
        vals = []
        for sel in vm.core_selection:
            found = None  # None = truly missing, not yet checked
            for a in vm.core_analyses:
                if a.get("competitor_id") == sel.get("competitor_id"):
                    f = (a.get("fields", {}) or {}).get(dim, {})
                    if isinstance(f, dict):
                        f = enforce_status_invariant(f)
                        raw = f.get("value", None)
                        if not _is_empty_value(raw):
                            found = _fmt_val(raw, "数据缺失")[:30]
                    break
            vals.append(found)
        _dim_values[dim] = vals

    # Filter: only show dims where at least 1 competitor has data
    _active_dims = {
        dim: vals for dim, vals in _dim_values.items()
        if any(v is not None for v in vals)
    }

    if names and _active_dims:
        lines.append("\n## 核心竞品横向对比")
        lines.append("| 对比维度 | " + " | ".join(names) + " |")
        lines.append("|------|" + "|".join("------" for _ in names) + "|")
        for dim, vals in _active_dims.items():
            display_vals = [v if v is not None else "—" for v in vals]
            lines.append(f"| {FIELD_CN.get(dim, dim)} | " + " | ".join(display_vals) + " |")

    # Non-selected important products
    lines.append("\n## 未入选重要产品及原因")
    lines.append("- 候选竞品池中其余产品因人工审核或评分较低未选为核心竞品")

    # ═══════════════════════════════════════════════
    # Part 4: Summary & Reflection
    # ═══════════════════════════════════════════════
    lines.append(f"\n---\n# 第四部分：总结与思考")

    # Verified patterns — CONDITIONAL: only show if there are actual patterns
    vf_all = [c for c in vm.claims if c.get("fact_or_inference") == "verified_fact"]
    _shown_patterns = 0
    _pattern_lines = []
    for c in vf_all:
        text = str(c.get('claim_text', '')).strip()
        if not text or len(text) < 10:
            continue
        skip_words = ["acceptance_test_fixture_only", "ACCEPTANCE TEST FIXTURE",
                      "Page ", "Source:", "Methodology:", "数据缺失"]
        if any(w.lower() in text.lower() for w in skip_words):
            continue
        display = sanitize_body_text(text[:200])
        if display and len(display) >= 5:
            _pattern_lines.append(f"- {display}")
            _shown_patterns += 1
    if _shown_patterns > 0:
        lines.append("\n## 已验证规律")
        lines.extend(_pattern_lines)

    # Opportunity signals — CONDITIONAL: only show if there are actual signals
    _opp_lines = []
    for p in vm.pest_analysis:
        d = p if isinstance(p, dict) else (p.to_dict() if hasattr(p, 'to_dict') else {})
        for opp in d.get("opportunity_signals", [])[:2]:
            if opp and opp != "暂无已验证信号":
                _opp_lines.append(f"- {sanitize_body_text(str(opp))[:200]}（分析推断）")
    if _opp_lines:
        lines.append("\n## 机会信号")
        lines.extend(_opp_lines)

    # Key risks
    lines.append("\n## 主要风险")
    lines.append("- 当前数据覆盖有限，可能遗漏重要市场信号")
    for l in vm.limitations[:2]:
        lines.append(f"- {l}")
    # Risk from PEST
    risk_count = 0
    for p in vm.pest_analysis:
        d = p if isinstance(p, dict) else (p.to_dict() if hasattr(p, 'to_dict') else {})
        for risk in d.get("risk_signals", [])[:2]:
            if risk and risk != "暂无已验证信号":
                lines.append(f"- {sanitize_body_text(str(risk))[:200]}")
                risk_count += 1
    if risk_count == 0:
        lines.append("- 证据不足，暂不形成额外风险判断")

    # Unverified hypotheses
    lines.append("\n## 待验证假设")
    lines.append("- 用户画像数据需通过调研补充")
    lines.append("- 盈利模式分析需进一步完善数据来源")

    # Report limitations
    lines.append("\n## 当前报告局限性")
    for l in vm.limitations:
        lines.append(f"- {l}")

    # Next steps
    lines.append("\n## 下一步建议")
    lines.append("- 补充用户画像和盈利模式数据来源")
    lines.append("- 对核心竞品进行更深入的SWOT分析")
    lines.append("- 完成全部市场数据采集后重新生成正式报告")

    # ═══════════════════════════════════════════════
    # Appendix: Source List & Evidence Mapping
    # ═══════════════════════════════════════════════
    lines.append(f"\n---\n# 附录")

    # Source list with full info (no empty parentheses)
    lines.append("\n## 来源清单")
    for i, s in enumerate(vm.sources[:20]):
        sid = str(s.get('source_id', ''))
        s_label = citation.register_source(sid)
        fname = _fmt_val(s.get('original_filename', '未提供'))
        stype = _fmt_val(s.get('source_type', '未提供'))
        # Human-readable source type
        stype_cn_map = {
            "acceptance_test_fixture": "测试材料",
            "industry_report": "行业报告",
            "user_uploaded": "用户上传",
            "csv_data": "CSV数据",
            "xlsx_data": "Excel数据",
            "pdf_report": "PDF报告",
        }
        stype_cn = stype_cn_map.get(str(stype).lower(), str(stype))
        rpt_date = _fmt_val(s.get('publication_date', s.get('report_date', '')), '日期未提供')
        coll_date = _fmt_val(s.get('imported_at', s.get('collected_at', '')), '日期未提供')
        if coll_date != '日期未提供' and len(coll_date) > 10:
            coll_date = coll_date[:10]
        publisher = _fmt_val(s.get('publisher', ''), '未提供')
        rpt_name = _fmt_val(s.get('report_name', ''), '未提供')
        page_info = _fmt_val(s.get('page_count', ''), '未提供')
        url = _fmt_val(s.get('source_url', ''), '未提供')
        is_test = "是" if "test_fixture" in str(s.get('source_type', '')).lower() else "否"

        parts = [
            f"[{s_label}] **{fname}**",
            f"类型: {stype_cn}",
        ]
        if rpt_name != '未提供':
            parts.append(f"报告名称: {rpt_name}")
        if publisher != '未提供':
            parts.append(f"发布者: {publisher}")
        parts.append(f"报告日期: {rpt_date}")
        parts.append(f"采集日期: {coll_date}")
        if str(page_info) != '未提供' and str(page_info) != '0':
            parts.append(f"页数: {page_info}")
        parts.append(f"来源链接: {url}")
        parts.append(f"测试材料: {is_test}")

        lines.append(f"\n{i + 1}. {'，'.join(parts)}")

    # Evidence to source mapping appendix
    lines.append("\n## 证据与来源映射")
    appendix = citation.build_appendix_table()
    if appendix:
        lines.append("| 显示编号 | 类型 | 内部ID |")
        lines.append("|------|------|------|")
        for row in appendix:
            lines.append(f"| {row['label']} | {row['type']} | {row['internal_id']} |")
    else:
        lines.append("暂无证据映射记录")

    # Data quality notes
    lines.append("\n## 数据质量说明")
    lines.append(f"- 声明总数: {len(registry.claims)}项")
    lines.append(f"- 已验证事实: {vm.verified_fact_count}项")
    lines.append(f"- 分析推断: {vm.inference_count}项")
    lines.append(f"- 数据缺口: {vm.data_gap_count}处")
    if vm.is_test_run:
        lines.append("- 本报告为测试运行，数据来源于测试fixture，不可用于正式商业决策")

    # Footer test identifier — brief text only, never the full banner
    if vm.is_test_run:
        lines.append(f"\n---\n*测试运行*")

    return "\n".join(lines)


def build_report_docx(vm: ReportViewModel, registry: ClaimRegistry, path: str) -> bool:
    """Generate formal Word report with proper layout, Chinese text, short citations.

    Layout rules:
    - Headings use keep_with_next to prevent orphan headings
    - Table rows use keep_together to prevent row splitting across pages
    - Test warning appears on cover page only, not repeated
    - Chinese field names used throughout (not internal field IDs)
    - Footer with report name, page number, test run identifier
    - No hard page break before source list
    - Source list flows naturally after market indicators
    - Candidate pool "(续)" marker for long lists
    """
    try:
        from docx import Document
        from docx.shared import Pt, Inches, Cm, RGBColor, Emu
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
        from docx.enum.section import WD_ORIENT
        from docx.oxml.ns import qn, nsdecls
        from docx.oxml import parse_xml, OxmlElement

        doc = Document()
        citation = CitationIndex()

        # ── Page setup: A4, reasonable margins ──
        for section in doc.sections:
            section.page_width = Cm(21.0)
            section.page_height = Cm(29.7)
            section.top_margin = Cm(2.0)
            section.bottom_margin = Cm(2.0)
            section.left_margin = Cm(2.5)
            section.right_margin = Cm(2.5)

        style = doc.styles['Normal']
        font = style.font
        font.name = '微软雅黑'
        font.size = Pt(11)
        style.element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')

        # Widow/orphan control
        pPr_normal = style.element.get_or_add_pPr()
        widow_control = parse_xml(f'<w:widowControl {nsdecls("w")} />')
        pPr_normal.append(widow_control)

        # ── Shorthand helpers ──
        def _add_heading(text, level=1):
            clean = _clean_for_non_md(str(text))
            h = doc.add_heading(clean, level=level)
            pPr = h._element.get_or_add_pPr()
            keep = parse_xml(f'<w:keepNext {nsdecls("w")} />')
            pPr.append(keep)
            keep_lines = parse_xml(f'<w:keepLines {nsdecls("w")} />')
            pPr.append(keep_lines)
            return h

        def _add_para(text, bold=False, style_name=None):
            p = doc.add_paragraph()
            if style_name:
                p.style = doc.styles[style_name]
            clean = _clean_for_non_md(str(text))
            run = p.add_run(clean)
            if bold:
                run.bold = True
            return p

        def _add_bullet(text):
            clean = _clean_for_non_md(str(text))
            p = doc.add_paragraph(clean, style='List Bullet')
            return p

        def _add_bold_bullet(label, text):
            """Add a bullet paragraph with bold label prefix."""
            clean_text = _clean_for_non_md(str(text))
            p = doc.add_paragraph(style='List Bullet')
            run_label = p.add_run(f"{label}: ")
            run_label.bold = True
            p.add_run(clean_text)
            return p

        # ── Footer helper ──
        def _add_footer(section, run_id_str="", is_test=False):
            footer = section.footer
            footer.is_linked_to_previous = False
            p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.clear()

            # Report name
            run1 = p.add_run("竞品分析报告")
            run1.font.size = Pt(8)
            run1.font.color.rgb = RGBColor(128, 128, 128)

            # Separator
            run_sep = p.add_run(" | ")
            run_sep.font.size = Pt(8)
            run_sep.font.color.rgb = RGBColor(128, 128, 128)

            # Page number field
            fldChar_begin = OxmlElement('w:fldChar')
            fldChar_begin.set(qn('w:fldCharType'), 'begin')
            run_pg1 = p.add_run()
            run_pg1._r.append(fldChar_begin)
            instrText = OxmlElement('w:instrText')
            instrText.set(qn('xml:space'), 'preserve')
            instrText.text = ' PAGE '
            run_pg2 = p.add_run()
            run_pg2._r.append(instrText)
            fldChar_end = OxmlElement('w:fldChar')
            fldChar_end.set(qn('w:fldCharType'), 'end')
            run_pg3 = p.add_run()
            run_pg3._r.append(fldChar_end)

            run_sep2 = p.add_run(" | ")
            run_sep2.font.size = Pt(8)
            run_sep2.font.color.rgb = RGBColor(128, 128, 128)

            # Test run identifier — reflects actual report status
            if is_test:
                tag = "测试运行"
            elif not vm.s8_formal_complete or vm.s8_not_for_final:
                tag = "草稿报告"
            else:
                tag = "正式报告"
            run3 = p.add_run(f"{tag}: {run_id_str[:24]}")
            run3.font.size = Pt(8)
            run3.font.color.rgb = RGBColor(128, 128, 128)

        # ── Title page ──
        report_title = '竞品分析报告 — 草稿' if (not vm.s8_formal_complete or vm.s8_not_for_final) else '竞品分析报告'
        title = doc.add_heading(report_title, level=0)

        # Draft warning (before test warning)
        if not vm.s8_formal_complete or vm.s8_not_for_final:
            p = doc.add_paragraph()
            run = p.add_run('⚠ 草稿 — 不可用于最终报告（Stage 8 证据未完成正式验证）')
            run.font.color.rgb = RGBColor(255, 128, 0)
            run.bold = True
            run.font.size = Pt(10)
            if vm.s8_garbled_verified > 0:
                p2 = doc.add_paragraph()
                r2 = p2.add_run(f'⚠ 警告：{vm.s8_garbled_verified} 条证据存在乱码问题')
                r2.font.color.rgb = RGBColor(255, 0, 0)
                r2.font.size = Pt(9)

        if vm.is_test_run:
            p = doc.add_paragraph()
            run = p.add_run('⚠ ACCEPTANCE TEST FIXTURE ONLY — 测试运行，不可用于正式决策')
            run.font.color.rgb = RGBColor(255, 0, 0)
            run.bold = True
            run.font.size = Pt(9)

        report_type_label = '草稿报告' if (not vm.s8_formal_complete or vm.s8_not_for_final) else '正式报告'
        doc.add_paragraph(f"生成日期: {vm.generated_at[:10]}")
        doc.add_paragraph(f"产品品类: {vm.product_concept}")
        doc.add_paragraph(f"报告类型: {'测试运行' if vm.is_test_run else report_type_label}")

        # Add footer to first section
        run_id_short = vm.generated_at[:19] if hasattr(vm, 'generated_at') else ""
        _add_footer(doc.sections[0], run_id_short, vm.is_test_run)

        # ═══════════════════════════════════════════════
        # Part 1: Market Environment
        # ═══════════════════════════════════════════════
        _add_heading('第一部分：市场竞争环境', level=1)
        _add_heading('市场定义', level=2)
        geo_raw = vm.market_scope.get('geography', 'CN')
        geo_cn = {"CN": "中国", "中国大陆": "中国", "global": "全球"}.get(str(geo_raw), str(geo_raw))
        primary = _fmt_val(vm.market_scope.get('primary_market', ''), '短视频社交市场')
        doc.add_paragraph(f"主要市场: {primary}，地区: {geo_cn}")

        # Market evidence — deduped
        deduped_evidence = deduplicate_market_facts(vm.market_evidence)
        by_type = {}
        for ev in deduped_evidence:
            ct = ev.get("claim_type", "market_status")
            by_type.setdefault(ct, []).append(ev)

        for label, key in [
            ("市场现状", "market_status"),
            ("市场规模", "market_size"),
            ("用户规模", "user_scale"),
            ("增长情况", "growth"),
        ]:
            _add_heading(label, level=2)
            items = by_type.get(key, [])
            if items:
                shown = 0
                for ev in items[:3]:
                    if _is_raw_english_text(str(ev.get("value_text", ""))):
                        summary = _summarize_evidence(ev, max_len=100)
                    elif _is_structured_evidence(ev):
                        summary = _summarize_evidence(ev, max_len=100)
                    else:
                        summary = _fmt_metric(ev)
                    # Clean up evidence ID from summary, use citation instead
                    import re as _re
                    summary_clean = _re.sub(r'（证据\s*\S+）', '', summary).strip()
                    if not summary_clean or len(summary_clean) < 5:
                        summary_clean = summary
                    eids = ev.get("merged_evidence_ids", [ev.get("evidence_id", [])])
                    sids = ev.get("merged_source_ids", [ev.get("source_id", [])])
                    if isinstance(eids, str):
                        eids = [eids]
                    if isinstance(sids, str):
                        sids = [sids]
                    cit = citation.format_citation(evidence_ids=eids, source_ids=sids)
                    conf_val = ev.get("merged_confidence", ev.get("confidence", 0.5))
                    try: conf_val = float(conf_val)
                    except: conf_val = 0.5
                    if conf_val >= 0.8: cl = "高"
                    elif conf_val >= 0.5: cl = "中等"
                    else: cl = "低"
                    merge_note = f"（多来源交叉支持，可信度：{cl}）" if ev.get("merge_count", 1) > 1 else f"（可信度：{cl}）"
                    _add_bullet(f"{summary_clean} {merge_note}{cit}")
                    shown += 1
                if shown == 0:
                    _add_bullet("暂无已验证数据")
            else:
                _add_bullet("暂无已验证数据")

        # Trends
        _add_heading('发展趋势', level=2)
        growth_items_docx = by_type.get("growth", [])
        if growth_items_docx:
            shown = 0
            for ev in growth_items_docx[:3]:
                summary = _summarize_evidence(ev)
                if summary and "市场证据" not in summary:
                    _add_bullet(f"{summary}（分析推断）")
                    shown += 1
            if shown == 0:
                _add_bullet("暂无足够数据形成可靠趋势判断")
        else:
            _add_bullet("当前材料不足以形成该市场的可靠趋势判断，需补充行业报告数据")

        # Competitive landscape
        _add_heading('行业竞争格局', level=2)
        doc.add_paragraph(f"核心竞品: {vm.core_competitor_count}个")
        rel = vm.competitive_landscape.get("relation_distribution", {})
        if rel:
            doc.add_paragraph(
                f"关系分布: 直接竞品={rel.get('direct', 0)}, "
                f"间接竞品={rel.get('indirect', 0)}, "
                f"互补产品={rel.get('complementary', 0)}"
            )
        else:
            doc.add_paragraph("竞争格局信息基于候选竞品池分析得出。")

        # PEST — with enriched Chinese structure
        _add_heading('PEST分析', level=2)
        DIM_CN = {
            "political": "政策环境 (Political)",
            "economic": "经济环境 (Economic)",
            "social": "社会环境 (Social)",
            "technological": "技术环境 (Technological)",
        }
        for p in vm.pest_analysis:
            d = p if isinstance(p, dict) else (p.to_dict() if hasattr(p, 'to_dict') else {})
            dim_name = d.get("dimension", "unknown")
            cn_label = DIM_CN.get(dim_name, dim_name.capitalize())
            _add_heading(cn_label, level=3)

            # 1. Verified facts
            facts = d.get("verified_facts", [])
            if facts:
                p_para = doc.add_paragraph()
                run = p_para.add_run("已验证事实:")
                run.bold = True
                for f in facts[:5]:
                    clean_f = sanitize_body_text(str(f))
                    if _is_raw_english_text(clean_f):
                        clean_f = _summarize_evidence({"value_text": clean_f, "evidence_id": ""})
                    if clean_f and len(clean_f.strip()) > 3:
                        _add_bullet(clean_f)
            else:
                _add_bold_bullet("已验证事实", "暂无已验证事实")

            # 2. Analysis judgment (marked as inference)
            analysis = d.get("analysis_judgment", d.get("analysis", ""))
            if analysis and analysis.strip():
                p_para = doc.add_paragraph()
                run = p_para.add_run("分析判断: ")
                run.bold = True
                p_para.add_run(f"【分析推断】{_clean_for_non_md(analysis[:300])}")
            else:
                _add_bold_bullet("分析判断", "【分析推断】证据不足，暂不形成确定性判断")

            # 3. Opportunity signals
            opps = d.get("opportunity_signals", [])
            if opps and opps != ["暂无已验证信号"]:
                p_para = doc.add_paragraph()
                run = p_para.add_run("机会信号:")
                run.bold = True
                for o in opps[:3]:
                    _add_bullet(sanitize_body_text(str(o))[:200])
            else:
                _add_bold_bullet("机会信号", "暂无已验证信号")

            # 4. Risk signals
            risks = d.get("risk_signals", [])
            if risks and risks != ["暂无已验证信号"]:
                p_para = doc.add_paragraph()
                run = p_para.add_run("风险信号:")
                run.bold = True
                for r in risks[:3]:
                    _add_bullet(sanitize_body_text(str(r))[:200])
            else:
                _add_bold_bullet("风险信号", "暂无已验证信号")

            # 5. Unknowns
            unknowns = d.get("unknowns", [])
            if unknowns:
                p_para = doc.add_paragraph()
                run = p_para.add_run("待验证项:")
                run.bold = True
                for u in unknowns[:5]:
                    unk_str = str(u)
                    if "No verified evidence" in unk_str:
                        unk_str = unk_str.replace("No verified evidence for", "").replace("dimension", "").strip()
                        unk_str = f"{unk_str}维度暂无已验证证据"
                    _add_bullet(sanitize_body_text(unk_str)[:150])

            # 6. Confidence
            conf = d.get("confidence", 0)
            try: conf = float(conf)
            except: conf = 0
            _add_bold_bullet("可信度", f"{conf:.0%}")

            # 7. Citations (short format)
            eids = d.get("evidence_ids", [])
            sids = d.get("source_ids", [])
            if eids or sids:
                cit = citation.format_citation(evidence_ids=eids, source_ids=sids)
                if cit:
                    _add_bold_bullet("引用", cit)

        # Market data gaps — Chinese field names
        _add_heading('市场数据缺口', level=2)
        missing_fields = vm.data_gaps.get("missing_fields", vm.data_gaps.get("missing_metrics", []))
        if missing_fields:
            for g in missing_fields[:10]:
                cn_name = FIELD_CN.get(str(g), str(g))
                _add_bullet(cn_name)
        else:
            _add_bullet("暂无数据缺口记录")

        # ═══════════════════════════════════════════════
        # Part 2: Basic Data Analysis
        # ═══════════════════════════════════════════════
        _add_heading('第二部分：基础数据分析', level=1)
        doc.add_paragraph(
            f"候选总数: {vm.candidate_count} | 人工确认: {vm.reviewed_competitor_count} | "
            f"待审核: {vm.pending_competitor_count}"
        )

        # Candidate pool
        pool_size = len(vm.candidate_pool)
        _add_heading(f'候选竞品池（共{pool_size}个）', level=2)
        max_per_batch = 8
        for batch_start in range(0, min(pool_size, 20), max_per_batch):
            if batch_start > 0:
                p_cont = doc.add_paragraph()
                run_cont = p_cont.add_run("（候选竞品池 续）")
                run_cont.italic = True
                run_cont.font.size = Pt(9)
                run_cont.font.color.rgb = RGBColor(100, 100, 100)
            batch = vm.candidate_pool[batch_start:batch_start + max_per_batch]
            for c in batch:
                name = _fmt_val(c.get('app_name', '?'))
                plat = _fmt_val(c.get('platform', ''))
                pool_name = _fmt_val(c.get('stage4_pool', ''), '')
                extra = f" [{pool_name}]" if pool_name else ""
                _add_bullet(f"{name} ({plat}){extra}")

        # Data sources
        _add_heading('数据来源', level=2)
        doc.add_paragraph(f"来源文件: {vm.source_count}个")
        for i, s in enumerate(vm.sources[:10]):
            sid = str(s.get('source_id', ''))
            s_label = citation.register_source(sid)
            fname = _fmt_val(s.get('original_filename', '未知文件'))
            stype = _fmt_val(s.get('source_type', ''))
            stype_cn = "测试材料" if "test_fixture" in str(stype).lower() or "acceptance" in str(stype).lower() else stype
            _add_bullet(f"[{s_label}] {fname}（{stype_cn}）")

        # Data coverage
        _add_heading('数据覆盖情况', level=2)
        doc.add_paragraph(
            f"已验证事实: {vm.verified_fact_count}项 | "
            f"分析推断: {vm.inference_count}项 | "
            f"数据缺口: {vm.data_gap_count}处"
        )

        # ═══════════════════════════════════════════════
        # Part 3: Classification & Core Competitor Analysis
        # ═══════════════════════════════════════════════
        _add_heading('第三部分：分类与核心竞品分析', level=1)

        # Classification summary
        _add_heading('分类结果', level=2)
        class_by_dim = {}
        for c in vm.classifications:
            dim = str(c.get("classification_dimension", c.get("dimension", "")))
            if dim:
                class_by_dim.setdefault(dim, []).append(c)
        for dim, items in sorted(class_by_dim.items())[:6]:
            dim_cn = FIELD_CN.get(dim, dim)
            vals = set(str(it.get("classification_value", it.get("value", ""))) for it in items[:5])
            _add_bullet(f"{dim_cn}: {'、'.join(v for v in vals if v)}")

        # Core selection
        _add_heading(f'核心竞品选择（{vm.core_competitor_count}个）', level=2)
        for i, c in enumerate(vm.core_selection):
            name = _fmt_val(c.get('app_name', '?'))
            rank = c.get("human_rank", c.get("recommended_rank", i + 1))
            reason = _fmt_val(c.get("human_reason", c.get("selection_reason", "")), "")
            _add_heading(f'{rank}. {name}', level=3)
            if reason:
                doc.add_paragraph(f"选择理由: {reason}")

        # Core competitor analysis — consolidated
        _add_heading('核心竞品逐项分析', level=2)
        for a in vm.core_analyses[:5]:
            app_name = _fmt_val(a.get('app_name', '?'))
            _add_heading(app_name, level=3)
            consolidated = consolidate_core_analysis(app_name, a.get("fields", {}))

            # Verified items
            if consolidated["verified_items"]:
                p_para = doc.add_paragraph()
                run = p_para.add_run("已验证信息:")
                run.bold = True
                for cn_label, val, status_label, conf, dtype in consolidated["verified_items"]:
                    _add_bullet(f"{cn_label}: {val}（{status_label}，可信度={conf:.0%}，类型={dtype}）")
            else:
                doc.add_paragraph("已验证信息: 暂无已验证信息")

            # Inferred items
            if consolidated["inferred_items"]:
                p_para = doc.add_paragraph()
                run = p_para.add_run("分析推断:")
                run.bold = True
                for cn_label, val, status_label, conf, basis in consolidated["inferred_items"]:
                    basis_info = f"，依据：{basis[:60]}" if basis and basis != "No data available" else ""
                    _add_bullet(f"{cn_label}: {val}（【分析推断】，可信度={conf:.0%}{basis_info}）")

            # Data gap summary (consolidated)
            if consolidated["gap_summary"]:
                p_para = doc.add_paragraph()
                run = p_para.add_run(consolidated["gap_summary"])
                run.bold = True

        # Comparison table
        _add_heading('核心竞品横向对比', level=2)
        names = [_fmt_val(c.get("app_name", "?"))[:20] for c in vm.core_selection]
        comp_dims = [
            "product_positioning", "target_audience", "core_features",
            "monetization_model", "product_mode", "competitive_advantage",
        ]

        table = doc.add_table(rows=1 + len(comp_dims), cols=1 + len(names))
        table.style = 'Light Grid Accent 1'
        table.autofit = True

        # Header row repeat on page breaks
        tr_hdr = table.rows[0]._tr
        trPr_hdr = tr_hdr.get_or_add_trPr()
        tblHeader = parse_xml(f'<w:tblHeader {nsdecls("w")} />')
        trPr_hdr.append(tblHeader)

        # Prevent row splitting
        for row in table.rows:
            tr = row._tr
            trPr = tr.get_or_add_trPr()
            cant_split = parse_xml(f'<w:cantSplit {nsdecls("w")} w:val="true"/>')
            trPr.append(cant_split)

        # Header
        hdr = table.rows[0].cells
        hdr[0].text = '对比维度'
        for p in hdr[0].paragraphs:
            for run in p.runs:
                run.bold = True
                run.font.size = Pt(9)
        for i, n in enumerate(names):
            hdr[i + 1].text = _clean_for_non_md(n)
            for p in hdr[i + 1].paragraphs:
                for run in p.runs:
                    run.bold = True
                    run.font.size = Pt(9)

        # Data rows — use "数据缺失" consistently
        for ri, dim in enumerate(comp_dims):
            cells = table.rows[ri + 1].cells
            cells[0].text = FIELD_CN.get(dim, dim)
            for p in cells[0].paragraphs:
                for run in p.runs:
                    run.font.size = Pt(9)
            for ci, sel in enumerate(vm.core_selection):
                val = "数据缺失"
                for a in vm.core_analyses:
                    if a.get("competitor_id") == sel.get("competitor_id"):
                        f = (a.get("fields", {}) or {}).get(dim, {})
                        if isinstance(f, dict):
                            f = enforce_status_invariant(f)
                            raw_val = f.get("value", None)
                            if not _is_empty_value(raw_val):
                                val = _fmt_val(raw_val, "数据缺失")[:50]
                        break
                cells[ci + 1].text = _clean_for_non_md(val) if val and val != "数据缺失" else "数据缺失"
                for p in cells[ci + 1].paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(9)

        # Non-selected
        _add_heading('未入选重要产品及原因', level=2)
        _add_bullet("候选竞品池中其余产品因人工审核或评分较低未选为核心竞品")

        # ═══════════════════════════════════════════════
        # Part 4: Summary & Reflection
        # ═══════════════════════════════════════════════
        _add_heading('第四部分：总结与思考', level=1)

        # Verified patterns
        _add_heading('已验证规律', level=2)
        vf_claims = [c for c in registry.claims.values() if c.fact_or_inference == "verified_fact"]
        if vf_claims:
            shown = 0
            for c in vf_claims:
                if shown >= 8:
                    break
                if c.section_id not in ("part1", "part2"):
                    continue
                text = str(c.claim_text).strip()
                if not text or len(text) < 10:
                    continue
                skip_words = ["acceptance_test_fixture_only", "ACCEPTANCE TEST FIXTURE",
                              "Page ", "Source:", "Methodology:", "数据缺失"]
                if any(w.lower() in text.lower() for w in skip_words):
                    continue
                display = sanitize_body_text(text[:200])
                if display and len(display) >= 5:
                    _add_bullet(display)
                    shown += 1
            if shown == 0:
                _add_bullet("暂无已验证规律（测试运行，数据有限）")

        _add_heading('机会信号', level=2)
        opp_count_docx = 0
        for p in vm.pest_analysis:
            d = p if isinstance(p, dict) else (p.to_dict() if hasattr(p, 'to_dict') else {})
            for opp in d.get("opportunity_signals", [])[:2]:
                if opp and opp != "暂无已验证信号":
                    _add_bullet(f"{sanitize_body_text(str(opp))[:200]}（分析推断）")
                    opp_count_docx += 1
        if opp_count_docx == 0:
            _add_bullet("当前材料不足以识别可靠机会信号，需补充行业趋势数据")

        _add_heading('主要风险', level=2)
        _add_bullet("当前数据覆盖有限，可能遗漏重要市场信号")
        for l in vm.limitations[:2]:
            _add_bullet(l)
        risk_count_docx = 0
        for p in vm.pest_analysis:
            d = p if isinstance(p, dict) else (p.to_dict() if hasattr(p, 'to_dict') else {})
            for risk in d.get("risk_signals", [])[:2]:
                if risk and risk != "暂无已验证信号":
                    _add_bullet(sanitize_body_text(str(risk))[:200])
                    risk_count_docx += 1
        if risk_count_docx == 0:
            _add_bullet("证据不足，暂不形成额外风险判断")

        _add_heading('待验证假设', level=2)
        _add_bullet("用户画像数据需通过调研补充")
        _add_bullet("盈利模式分析需进一步完善数据来源")

        _add_heading('当前报告局限性', level=2)
        for l in vm.limitations:
            _add_bullet(l)

        _add_heading('下一步建议', level=2)
        _add_bullet("补充用户画像和盈利模式数据来源")
        _add_bullet("对核心竞品进行更深入的SWOT分析")
        _add_bullet("完成全部市场数据采集后重新生成正式报告")

        # ── Important Market Indicators table (landscape, after Part 4) ──
        mkt_items = deduped_evidence[:10]

        CLAIM_TYPE_CN = {
            "market_status": "市场现状", "market_size": "市场规模",
            "user_scale": "用户规模", "growth": "增长率",
            "competitive_landscape": "竞争格局", "political": "政策环境",
            "economic": "经济环境", "social": "社会环境",
            "technological": "技术环境", "methodology": "方法论说明",
        }

        if mkt_items:
            # Landscape section for wide market indicators table
            mkt_section = doc.add_section()
            mkt_section.orientation = WD_ORIENT.LANDSCAPE
            mkt_section.page_width = Cm(29.7)
            mkt_section.page_height = Cm(21.0)
            mkt_section.top_margin = Cm(1.5)
            mkt_section.bottom_margin = Cm(1.5)
            mkt_section.left_margin = Cm(2.0)
            mkt_section.right_margin = Cm(2.0)
            _add_footer(mkt_section, run_id_short, vm.is_test_run)

            _add_heading('重要市场指标及来源', level=2)

            headers_cn = ["指标", "中文摘要", "时间", "地区", "类型", "可信度", "引用"]
            tbl2 = doc.add_table(rows=1 + len(mkt_items), cols=len(headers_cn))
            tbl2.style = 'Light Grid Accent 1'

            tr_hdr2 = tbl2.rows[0]._tr
            trPr_hdr2 = tr_hdr2.get_or_add_trPr()
            tblHeader2 = parse_xml(f'<w:tblHeader {nsdecls("w")} />')
            trPr_hdr2.append(tblHeader2)

            for row in tbl2.rows:
                tr = row._tr
                trPr = tr.get_or_add_trPr()
                cant_split = parse_xml(f'<w:cantSplit {nsdecls("w")} w:val="true"/>')
                trPr.append(cant_split)

            hdr2 = tbl2.rows[0].cells
            for ci, h in enumerate(headers_cn):
                hdr2[ci].text = h
                for p in hdr2[ci].paragraphs:
                    for run in p.runs:
                        run.bold = True
                        run.font.size = Pt(8)

            col_widths_cm = [2.5, 7.5, 2.0, 1.8, 2.0, 1.5, 3.5]

            for ri, ev in enumerate(mkt_items):
                cells = tbl2.rows[ri + 1].cells

                ct = str(ev.get("claim_type") or ev.get("metric_name", ""))
                cells[0].text = CLAIM_TYPE_CN.get(ct, ct)[:10]
                for p in cells[0].paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(7)

                # Chinese summary
                if _is_structured_evidence(ev):
                    summary = _summarize_evidence(ev, max_len=120)
                elif _is_raw_english_text(str(ev.get("value_text", ""))):
                    summary = _summarize_evidence(ev, max_len=120)
                else:
                    raw_val = str(ev.get("value") or ev.get("value_text", ""))
                    summary = _clean_for_non_md(raw_val) if raw_val else "暂无可靠数据"
                # Remove evidence ID from summary
                import re as _re2
                summary = _re2.sub(r'（证据\s*\S+）', '', summary).strip()
                cells[1].text = summary
                for p in cells[1].paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(7)

                period = str(ev.get("period_start") or ev.get("point_in_time", ""))
                cells[2].text = period[:10] if period and period != "None" else "—"
                for p in cells[2].paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(7)

                geo_map = {"CN": "中国", "中国大陆": "中国", "global": "全球"}
                geo = str(ev.get("geography", ""))
                cells[3].text = geo_map.get(geo, geo)[:8] if geo and geo != "None" else "—"
                for p in cells[3].paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(7)

                cells[4].text = DTYPE_LABELS.get(ev.get("data_type", ""), str(ev.get("data_type", "")))[:8]
                for p in cells[4].paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(7)

                conf_val = ev.get("merged_confidence", ev.get("confidence", ""))
                try:
                    cells[5].text = f"{float(conf_val):.0%}" if conf_val not in ("", None, "None") else "—"
                except (ValueError, TypeError):
                    cells[5].text = "—"
                for p in cells[5].paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(7)

                # Citation (short format, table cells use tighter limit)
                eids_ev = ev.get("merged_evidence_ids", [ev.get("evidence_id", [])])
                sids_ev = ev.get("merged_source_ids", [ev.get("source_id", [])])
                if isinstance(eids_ev, str): eids_ev = [eids_ev]
                if isinstance(sids_ev, str): sids_ev = [sids_ev]
                cit = citation.format_citation(evidence_ids=eids_ev, source_ids=sids_ev,
                                               max_visible=3)
                cells[6].text = cit if cit else "—"
                for p in cells[6].paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(7)

            # Apply column widths
            for ci in range(len(headers_cn)):
                if ci < len(col_widths_cm):
                    for row in tbl2.rows:
                        row.cells[ci].width = Cm(col_widths_cm[ci])

            # Switch back to portrait for appendix
            post_mkt_section = doc.add_section()
            post_mkt_section.orientation = WD_ORIENT.PORTRAIT
            post_mkt_section.page_width = Cm(21.0)
            post_mkt_section.page_height = Cm(29.7)
            post_mkt_section.top_margin = Cm(2.0)
            post_mkt_section.bottom_margin = Cm(2.0)
            post_mkt_section.left_margin = Cm(2.5)
            post_mkt_section.right_margin = Cm(2.5)
            _add_footer(post_mkt_section, run_id_short, vm.is_test_run)
        else:
            # No market evidence: portrait section for appendix
            post_mkt_section = doc.add_section()
            post_mkt_section.orientation = WD_ORIENT.PORTRAIT
            post_mkt_section.page_width = Cm(21.0)
            post_mkt_section.page_height = Cm(29.7)
            _add_footer(post_mkt_section, run_id_short, vm.is_test_run)
            _add_heading('重要市场指标及来源', level=2)
            _add_bullet("暂无已验证市场指标")

        # ═══════════════════════════════════════════════
        # Appendix: Sources + Evidence Mapping + Data Quality
        # ═══════════════════════════════════════════════
        _add_heading('附录', level=1)

        # Source list — full info, no empty parentheses
        _add_heading('来源清单', level=2)
        for i, s in enumerate(vm.sources[:20]):
            sid = str(s.get('source_id', ''))
            s_label = citation.register_source(sid)
            fname = _fmt_val(s.get('original_filename', '未提供'))
            stype_raw = _fmt_val(s.get('source_type', '未提供'))
            stype_cn_map = {
                "acceptance_test_fixture": "测试材料",
                "industry_report": "行业报告",
                "user_uploaded": "用户上传",
            }
            stype_cn = stype_cn_map.get(str(stype_raw).lower(), str(stype_raw))
            rpt_date = _fmt_val(s.get('publication_date', s.get('report_date', '')), '日期未提供')
            coll_date = _fmt_val(s.get('imported_at', s.get('collected_at', '')), '日期未提供')
            if coll_date != '日期未提供' and len(coll_date) > 10:
                coll_date = coll_date[:10]
            publisher = _fmt_val(s.get('publisher', ''), '未提供')
            rpt_name = _fmt_val(s.get('report_name', ''), '未提供')
            page_info = _fmt_val(s.get('page_count', ''), '未提供')
            url = _fmt_val(s.get('source_url', ''), '未提供')
            is_test = "是" if "test_fixture" in str(s.get('source_type', '')).lower() else "否"

            # Build source entry as single detailed paragraph
            lines_parts = [f"[{s_label}] {fname}"]
            lines_parts.append(f"文件类型: {stype_cn}")
            if rpt_name != '未提供':
                lines_parts.append(f"报告名称: {rpt_name}")
            if publisher != '未提供':
                lines_parts.append(f"发布者: {publisher}")
            lines_parts.append(f"报告日期: {rpt_date}")
            lines_parts.append(f"采集日期: {coll_date}")
            if str(page_info) not in ('未提供', '0'):
                lines_parts.append(f"页数: {page_info}")
            lines_parts.append(f"来源链接: {url}")
            lines_parts.append(f"测试材料: {is_test}")
            _add_bullet("，".join(lines_parts))

        # Evidence to source mapping
        _add_heading('证据与来源映射', level=2)
        appendix = citation.build_appendix_table()
        if appendix:
            # Small table for evidence mapping
            ev_table = doc.add_table(rows=1 + len(appendix), cols=3)
            ev_table.style = 'Light Grid Accent 1'
            # Prevent row splitting
            for row in ev_table.rows:
                tr = row._tr
                trPr = tr.get_or_add_trPr()
                cant_split_ev = parse_xml(f'<w:cantSplit {nsdecls("w")} w:val="true"/>')
                trPr.append(cant_split_ev)
            ev_hdr = ev_table.rows[0].cells
            for ci, h in enumerate(["显示编号", "类型", "内部ID"]):
                ev_hdr[ci].text = h
                for p in ev_hdr[ci].paragraphs:
                    for run in p.runs:
                        run.bold = True
                        run.font.size = Pt(9)
            for ri, row_data in enumerate(appendix):
                cells = ev_table.rows[ri + 1].cells
                cells[0].text = row_data['label']
                cells[1].text = row_data['type']
                cells[2].text = row_data['internal_id']
                for c in cells:
                    for p in c.paragraphs:
                        for run in p.runs:
                            run.font.size = Pt(8)
        else:
            doc.add_paragraph("暂无证据映射记录")

        # Data quality notes
        _add_heading('数据质量说明', level=2)
        doc.add_paragraph(f"声明总数: {len(registry.claims)}项")
        doc.add_paragraph(f"已验证事实: {vm.verified_fact_count}项 | 分析推断: {vm.inference_count}项 | 数据缺口: {vm.data_gap_count}处")
        if vm.is_test_run:
            p_dq = doc.add_paragraph()
            run_dq = p_dq.add_run("本报告为测试运行，数据来源于测试fixture，不可用于正式商业决策")
            run_dq.font.size = Pt(8)
            run_dq.font.color.rgb = RGBColor(255, 0, 0)

        # Footer test identifier — brief text only, never the full banner
        if vm.is_test_run:
            p = doc.add_paragraph()
            run = p.add_run('测试运行')
            run.font.color.rgb = RGBColor(128, 128, 128)
            run.bold = False
            run.font.size = Pt(8)

        # Remove empty leading paragraph if present
        if doc.paragraphs and doc.paragraphs[0].text.strip() == "":
            p_element = doc.paragraphs[0]._element
            p_element.getparent().remove(p_element)

        doc.save(path)
        return True
    except Exception as e:
        print(f"DOCX error: {e}")
        return False


def build_report_xlsx(vm: ReportViewModel, registry: ClaimRegistry, path: str) -> bool:
    """Generate fully populated report XLSX with strip-markdown and full traceability."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        del wb["Sheet"]
        hf = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        wrap = Alignment(wrap_text=True, vertical='top')
        test_banner = "ACCEPTANCE TEST FIXTURE ONLY" if vm.is_test_run else ""

        def _clean(v, default=""):
            """Clean a value for XLSX: strip markdown, never return None."""
            if v is None:
                return default
            s = str(v).strip()
            if s in ("None", "null", ""):
                return default
            return _clean_for_non_md(s)

        def _make_sheet(name, headers, data, col_widths=None):
            ws = wb.create_sheet(name)
            # Banner row
            if test_banner:
                ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
                ws.cell(row=1, column=1, value=test_banner).font = Font(
                    bold=True, color="FF0000"
                )
            # Headers row 2
            for c, h in enumerate(headers, 1):
                cl = ws.cell(row=2, column=c, value=h)
                cl.font = Font(bold=True, color="FFFFFF")
                cl.fill = hf
                cl.alignment = wrap
            # Data from row 3
            for r, row_data in enumerate(data, 3):
                for c, v in enumerate(row_data, 1):
                    ws.cell(row=r, column=c, value=v).alignment = wrap
            ws.freeze_panes = "A3"
            last_row = len(data) + 2
            if last_row >= 3:
                ws.auto_filter.ref = (
                    f"A2:{get_column_letter(len(headers))}{last_row}"
                )
            # Column widths
            for c in range(1, len(headers) + 1):
                w = (col_widths or {}).get(c, 18)
                ws.column_dimensions[get_column_letter(c)].width = w
            return ws

        # 1. Executive Summary — dynamically computed from Claims registry
        _make_sheet(
            "Executive Summary",
            ["指标", "值"],
            [
                ["产品概念", _clean(vm.product_concept)],
                ["候选竞品数量", vm.candidate_count],
                ["确认竞品数量", vm.reviewed_competitor_count],
                ["核心竞品数量", vm.core_competitor_count],
                ["声明总数", len(registry.claims)],
                ["已验证事实", vm.verified_fact_count],
                ["推断数量", vm.inference_count],
                ["假设数量", vm.hypothesis_count],
                ["未知声明", vm.unknown_claim_count],
                ["来源数量", vm.source_count],
                ["数据缺口数量", vm.data_gap_count],
                ["状态", "测试运行" if vm.is_test_run else "正式报告"],
            ],
            {1: 22, 2: 20},
        )

        # 2. Candidate Pool
        _make_sheet(
            "Candidate Pool",
            ["competitor_id", "app_name", "platform", "developer", "selection_source"],
            [
                [
                    _clean(c.get(k, ""))
                    for k in [
                        "competitor_id", "app_name", "platform",
                        "developer", "selection_source",
                    ]
                ]
                for c in vm.candidate_pool[:50]
            ],
            {1: 18, 2: 30, 3: 14, 4: 25, 5: 20},
        )

        # 3. Competitor Data — expanded with all required fields
        # Merge from Stage 5 observations, canonical facts, and Stage 9 claims
        comp_headers = [
            "competitor_id", "app_name", "app_id", "platform", "developer",
            "metric_name", "value", "value_numeric", "raw_value", "raw_unit",
            "display_value", "display_unit", "period", "geography",
            "status", "data_type", "confidence", "source_ids", "evidence_ids",
            "observation_ids", "source_url", "collected_at", "data_caliber", "data_gap",
        ]
        comp_rows = []
        # Track seen (competitor_id, metric_name) to avoid duplicates
        seen_metrics = set()
        for d in vm.competitor_data[:200]:
            metric = str(d.get("metric_name", d.get("field", "")))
            cid = str(d.get("competitor_id", ""))
            key = (cid, metric)
            if key in seen_metrics:
                continue
            seen_metrics.add(key)

            row = []
            for k in comp_headers:
                v = d.get(k, "")
                if isinstance(v, list):
                    v = ", ".join(str(x) for x in v[:5])
                row.append(_clean(v, "暂无可靠数据" if k == "value" else ""))
            comp_rows.append(row)

        # Also add data from core analyses as supplemental rows
        for a in vm.core_analyses:
            aid = a.get("competitor_id", "")
            aname = a.get("app_name", "")
            for fn, f in (a.get("fields", {}) or {}).items():
                if not isinstance(f, dict):
                    continue
                f = enforce_status_invariant(f)
                key = (aid, fn)
                if key in seen_metrics:
                    continue
                seen_metrics.add(key)
                row = [
                    _clean(aid), _clean(aname), _clean(a.get("app_id", "")),
                    _clean(a.get("platform", "")), _clean(a.get("developer", "")),
                    _clean(fn),  # metric_name
                    _clean(f.get("value", ""), "暂无可靠数据"),
                    _clean(f.get("value_numeric", "")),
                    _clean(f.get("raw_value", "")),
                    _clean(f.get("raw_unit", "")),
                    _clean(f.get("display_value", ""), "暂无可靠数据"),
                    _clean(f.get("display_unit", "")),
                    _clean(f.get("period", "")),
                    _clean(f.get("geography", "")),
                    STATUS_LABELS.get(f.get("status", ""), _clean(f.get("status", "unknown"))),
                    DTYPE_LABELS.get(f.get("data_type", ""), _clean(f.get("data_type", ""))),
                    f.get("confidence", 0),
                    _clean(str(f.get("source_ids", ""))),
                    _clean(str(f.get("evidence_ids", ""))),
                    _clean(str(f.get("observation_ids", ""))),
                    _clean(f.get("source_url", "")),
                    _clean(f.get("collected_at", "")),
                    _clean(f.get("data_caliber", f.get("caliber", ""))),
                    "Y" if f.get("data_gap") else "N",
                ]
                comp_rows.append(row)

        _make_sheet(
            "Competitor Data",
            comp_headers,
            comp_rows,
            {i + 1: w for i, w in enumerate([
                18, 20, 16, 12, 20, 22, 18, 12, 12, 12, 16, 14, 14, 12,
                12, 14, 10, 18, 18, 18, 16, 14, 12, 8,
            ])},
        )

        # 4. Classification
        _make_sheet(
            "Classification",
            ["competitor_id", "dimension", "value", "confidence", "classified_by", "date"],
            [
                [
                    _clean(c.get("competitor_id", "")),
                    _clean(c.get("classification_dimension", "")),
                    _clean(c.get("classification_value", "")),
                    c.get("confidence", 0),
                    _clean(c.get("classified_by", "")),
                    _clean(c.get("classified_at", "")),
                ]
                for c in vm.classifications[:100]
            ],
            {1: 18, 2: 22, 3: 22, 4: 12, 5: 16, 6: 16},
        )

        # 5. Core Selection
        _make_sheet(
            "Core Selection",
            ["competitor_id", "app_name", "rank", "score", "selection_reason", "human_reason"],
            [
                [
                    _clean(c.get("competitor_id", "")),
                    _clean(c.get("app_name", "")),
                    i + 1,
                    c.get("total_score", c.get("score", 0)),
                    _clean(c.get("selection_reason", ""))[:100],
                    _clean(c.get("human_reason", ""))[:100],
                ]
                for i, c in enumerate(vm.core_selection)
            ],
            {1: 18, 2: 30, 3: 10, 4: 12, 5: 40, 6: 40},
        )

        # 6. Core Analysis — expanded with status invariants enforced, Chinese field names
        ana_rows = []
        for a in vm.core_analyses:
            for fn, f in (a.get("fields", {}) or {}).items():
                if isinstance(f, dict):
                    f = enforce_status_invariant(f)
                if isinstance(f, dict):
                    cn_label = FIELD_CN.get(fn, fn)
                    ana_rows.append([
                        _clean(a.get("competitor_id", "")),
                        _clean(a.get("app_name", "")),
                        _clean(fn),
                        cn_label,  # Chinese field name
                        _clean(f.get("value", ""), "数据缺失"),
                        _clean(f.get("value_numeric", "")),
                        STATUS_LABELS.get(f.get("status", ""), "未知"),
                        _clean(f.get("data_type", "")),
                        f.get("confidence", 0),
                        _clean(str(f.get("source_ids", ""))),
                        _clean(str(f.get("evidence_ids", ""))),
                        _clean(f.get("basis", ""))[:100],
                        "Y" if f.get("data_gap") else "N",
                    ])
        _make_sheet(
            "Core Analysis",
            [
                "competitor_id", "app_name", "field", "中文字段名", "value", "value_numeric",
                "status", "data_type", "confidence", "source_ids", "evidence_ids",
                "basis", "data_gap",
            ],
            ana_rows[:300],
            {i + 1: w for i, w in enumerate([18, 22, 22, 18, 22, 14, 12, 14, 10, 18, 18, 30, 8])},
        )

        # 7. Market & PEST — four independent dimensions
        pest_rows = []
        for p in vm.pest_analysis:
            d = p if isinstance(p, dict) else (p.to_dict() if hasattr(p, 'to_dict') else {})
            dim = _clean(d.get("dimension", ""))
            # Verified facts
            for f in d.get("verified_facts", [])[:5]:
                pest_rows.append([dim, "verified_fact", _clean(f)[:200], "", "", ""])
            # Analysis
            analysis = d.get("analysis", "")
            if analysis:
                pest_rows.append([dim, "analysis", _clean(analysis)[:300], "", "", ""])
            # Assumptions
            for a in d.get("assumptions", [])[:3]:
                pest_rows.append([dim, "assumption", _clean(a)[:200], "", "", ""])
            # Opportunities
            opp = d.get("opportunity_signal", "")
            if opp:
                pest_rows.append([dim, "opportunity", _clean(opp)[:200], "", "", ""])
            # Risks
            risk = d.get("risk_signal", "")
            if risk:
                pest_rows.append([dim, "risk", _clean(risk)[:200], "", "", ""])
            # Unknowns
            for u in d.get("unknowns", [])[:5]:
                pest_rows.append([dim, "unknown", _clean(u)[:200], "", "", ""])
            # Evidence traceability
            for eid in d.get("evidence_ids", [])[:5]:
                pest_rows.append([dim, "evidence_id", str(eid), "", "", ""])

        # Also include market evidence
        for ev in vm.market_evidence[:20]:
            snippet = ev.get("evidence_snippet", "")
            if not snippet or snippet.startswith("{") or "'metric_name'" in str(snippet):
                snippet = _fmt_metric(ev)
            pest_rows.append([
                _clean(ev.get("claim_type", "")),
                "market_evidence",
                _clean(snippet)[:200],
                _clean(ev.get("source_id", ""))[:20],
                _clean(ev.get("evidence_id", ""))[:20],
                str(ev.get("confidence", ""))[:10],
            ])

        _make_sheet(
            "Market & PEST",
            ["dimension/type", "category", "detail", "source_id", "evidence_id", "confidence"],
            pest_rows[:200],
            {1: 20, 2: 18, 3: 50, 4: 20, 5: 20, 6: 12},
        )

        # 8. Claims — full traceability with all required fields
        claim_headers = [
            "claim_id", "section_id", "section", "claim_text", "fact_or_inference", "data_type",
            "confidence", "source_ids", "evidence_ids", "observation_ids",
            "source_url", "collected_at", "page_number", "report_date",
            "basis", "data_gap", "geography", "platform", "period",
        ]
        claim_rows = []
        for c in vm.claims[:200]:
            row = []
            for k in claim_headers:
                v = c.get(k, "")
                if isinstance(v, list):
                    v = ", ".join(str(x) for x in v[:5])
                row.append(_clean(v))
            claim_rows.append(row)
        _make_sheet(
            "Claims",
            claim_headers,
            claim_rows,
            {i + 1: w for i, w in enumerate([14, 12, 16, 50, 16, 14, 10, 20, 20, 20, 20, 14, 12, 14, 30, 8, 12, 12, 12])},
        )

        # 9. Sources — with Chinese labels for missing fields
        _make_sheet(
            "Sources",
            ["source_id", "filename", "type", "报告名称", "发布者", "报告日期",
             "采集日期", "页数", "来源链接", "sha256", "测试材料"],
            [
                [
                    _clean(s.get("source_id", "未提供")),
                    _clean(s.get("original_filename", "未提供")),
                    "测试材料" if "test_fixture" in str(s.get("source_type", "")).lower()
                    else _clean(s.get("source_type", "未提供")),
                    _clean(s.get("report_name", ""), "未提供"),
                    _clean(s.get("publisher", ""), "未提供"),
                    _clean(s.get("publication_date", s.get("report_date", "")), "日期未提供"),
                    _clean(s.get("imported_at", s.get("collected_at", "")), "日期未提供")[:10],
                    _clean(str(s.get("page_count", "")), "未提供") if s.get("page_count") else "未提供",
                    _clean(s.get("source_url", ""), "未提供"),
                    (s.get("sha256", "") or "")[:20] if s.get("sha256") else "未提供",
                    "是" if "test_fixture" in str(s.get("source_type", "")).lower() else "否",
                ]
                for s in vm.sources[:50]
            ],
            {1: 16, 2: 35, 3: 14, 4: 18, 5: 14, 6: 14, 7: 14, 8: 8, 9: 25, 10: 24, 11: 10},
        )

        # 10. Data Gaps — with Chinese field names
        gap_rows = [
            [FIELD_CN.get(str(k), str(k)), str(v)]
            for k, v in vm.data_gaps.items()
            if not isinstance(v, (list, dict))
        ]
        per_comp = vm.data_gaps.get(
            "per_competitor", vm.data_gaps.get("gap_count_by_competitor", {})
        )
        for name, gaps in (per_comp.items() if isinstance(per_comp, dict) else []):
            for g in (gaps if isinstance(gaps, list) else []):
                gap_rows.append([_clean(name), FIELD_CN.get(str(g), str(g))])

        # Also add gaps from core analyses with Chinese names
        for a in vm.core_analyses:
            app_name = _clean(a.get("app_name", "?"))
            for g in a.get("data_gaps", [])[:5]:
                gap_rows.append([app_name, FIELD_CN.get(str(g), str(g))])

        _make_sheet("Data Gaps", ["字段/竞品", "中文字段名/详情"], gap_rows[:200], {1: 30, 2: 60})

        # 11. Instructions
        _make_sheet(
            "Instructions",
            ["说明"],
            [
                ["Stage 10 竞品分析数据工作簿"],
                ["Claims 使用统一注册表，支持从声明追溯至来源"],
                ["PEST分析四维度独立：Political, Economic, Social, Technological"],
                ["空值标记为unknown/confidence=0，不标记为inferred/verified"],
                ["单位换算：1 billion = 10亿, 1 million = 0.01亿"],
                ["中文字段名见 Core Analysis 和 Data Gaps 工作表"],
                ["正文使用短引用 [E1][S1]，完整内部ID见 Claims 工作表"],
                ["测试材料标记见 Sources 工作表"],
                [test_banner] if test_banner else ["正式报告"],
            ],
            {1: 80},
        )

        wb.save(path)
        return True
    except Exception as e:
        print(f"XLSX error: {e}")
        return False
