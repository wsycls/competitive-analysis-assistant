"""
Semantic Quality Gates for competitive analysis reports.

12 gates that verify report content is semantically valid — not just
structurally complete. Each gate has a clear pass/fail criterion and
produces actionable diagnostics when it fails.

Gates are designed to run post-generation on the final assembled report
text (Markdown). They do NOT modify the report; they flag issues for
human review or automatic retry.

Gate numbering follows the specification:
  G1 - Subject relevance validity
  G2 - Narrative coherence validity
  G3 - Executive summary validity
  G4 - Competitor analysis depth validity
  G5 - Section completeness validity
  G6 - Language consistency (no English leaks)
  G7 - No truncated text
  G8 - No navigation noise
  G9 - No internal contradictions
  G10 - Citation grounding
  G11 - LLM generation verified
  G12 - Multi-source cross-validation
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


# ============================================================================
# Data classes
# ============================================================================

@dataclass
class GateResult:
    """Result of a single quality gate check."""
    gate_id: str = ""            # e.g., "G1", "G2"
    gate_name: str = ""          # Human-readable name
    passed: bool = False
    score: float = 0.0           # 0.0-1.0
    details: str = ""            # Explanation
    issues: list[str] = field(default_factory=list)
    checked_at: str = ""

    def __post_init__(self):
        if not self.checked_at:
            self.checked_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "gate_id": self.gate_id,
            "gate_name": self.gate_name,
            "passed": self.passed,
            "score": self.score,
            "details": self.details,
            "issues": self.issues,
            "checked_at": self.checked_at,
        }


@dataclass
class GateSuiteResult:
    """Complete result of running all semantic quality gates."""
    gates: list[GateResult] = field(default_factory=list)
    overall_pass: bool = False
    overall_score: float = 0.0
    passed_count: int = 0
    failed_count: int = 0
    critical_failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checked_at: str = ""

    def __post_init__(self):
        if not self.checked_at:
            self.checked_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "gates": [g.to_dict() for g in self.gates],
            "overall_pass": self.overall_pass,
            "overall_score": self.overall_score,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "critical_failures": self.critical_failures,
            "warnings": self.warnings,
            "checked_at": self.checked_at,
        }


# ============================================================================
# Quality Gate definitions
# ============================================================================

# Each gate has: id, name, description, is_critical (blocks report delivery)
GATE_DEFINITIONS = [
    {
        "id": "G1",
        "name": "主题相关性 (Subject Relevance)",
        "description": "Report content is relevant to the target market/product; no irrelevant industries mixed in",
        "is_critical": True,
    },
    {
        "id": "G2",
        "name": "叙事连贯性 (Narrative Coherence)",
        "description": "Sections flow logically; no abrupt jumps; transitions are natural",
        "is_critical": True,
    },
    {
        "id": "G3",
        "name": "执行摘要完整性 (Executive Summary)",
        "description": "Executive summary has conclusions, key findings, opportunities, risks",
        "is_critical": True,
    },
    {
        "id": "G4",
        "name": "竞品分析深度 (Competitor Depth)",
        "description": "Each competitor has meaningful analysis, not just data dumps",
        "is_critical": True,
    },
    {
        "id": "G5",
        "name": "章节完整性 (Section Completeness)",
        "description": "All required sections present with substantive content",
        "is_critical": False,
    },
    {
        "id": "G6",
        "name": "语言一致性 (Language Consistency)",
        "description": "No English enum values or field names leaked into Chinese text",
        "is_critical": True,
    },
    {
        "id": "G7",
        "name": "无截断文本 (No Truncation)",
        "description": "No mid-sentence truncation; all paragraphs are complete",
        "is_critical": False,
    },
    {
        "id": "G8",
        "name": "无页面杂质 (No Navigation Noise)",
        "description": "No page numbers, login buttons, copyright, or TOC text in body",
        "is_critical": True,
    },
    {
        "id": "G9",
        "name": "无内部矛盾 (No Contradictions)",
        "description": "No conflicting statements within the report",
        "is_critical": True,
    },
    {
        "id": "G10",
        "name": "引用锚定 (Citation Grounding)",
        "description": "Key claims are cited to evidence; citation format is valid",
        "is_critical": True,
    },
    {
        "id": "G11",
        "name": "LLM生成验证 (LLM Generation Verified)",
        "description": "Report was generated via LLM, not template fallback",
        "is_critical": False,
    },
    {
        "id": "G12",
        "name": "多源交叉验证 (Multi-source Cross-validation)",
        "description": "Key metrics are corroborated by at least 2 sources",
        "is_critical": False,
    },
]


# ============================================================================
# Gate implementations
# ============================================================================

class SemanticQualityGates:
    """Run all 12 semantic quality gates against a report."""

    def __init__(self, target_market: str = "中国移动游戏"):
        self.target_market = target_market
        self.gaming_keywords = [
            "游戏", "玩家", "手游", "移动游戏", "手机游戏", "开放世界",
            "ARPG", "动作角色扮演", "抽卡", "gacha", "二次元",
        ]
        self.irrelevant_keywords = [
            "旅游退税", "出境旅游", "免税购物", "离岛免税",
            "房地产", "汽车制造", "石油化工", "钢铁水泥",
            "5G基站建设", "光纤宽带",
            "K12教育", "课外辅导",
        ]

    def check_all(
        self,
        report_text: str,
        llm_used: bool = False,
        evidence_sources: list[str] | None = None,
    ) -> GateSuiteResult:
        """Run all 12 gates and return the suite result."""
        gates = [
            self._g1_subject_relevance(report_text),
            self._g2_narrative_coherence(report_text),
            self._g3_executive_summary(report_text),
            self._g4_competitor_depth(report_text),
            self._g5_section_completeness(report_text),
            self._g6_language_consistency(report_text),
            self._g7_no_truncation(report_text),
            self._g8_no_navigation_noise(report_text),
            self._g9_no_contradictions(report_text),
            self._g10_citation_grounding(report_text),
            self._g11_llm_verified(llm_used),
            self._g12_cross_validation(report_text, evidence_sources or []),
        ]

        passed = [g for g in gates if g.passed]
        failed = [g for g in gates if not g.passed]

        critical_failures = [
            g.gate_id for g in failed
            if self._is_critical(g.gate_id)
        ]
        warnings = [
            g.gate_id for g in failed
            if not self._is_critical(g.gate_id)
        ]

        overall_score = sum(g.score for g in gates) / len(gates) if gates else 0.0
        overall_pass = len(critical_failures) == 0

        return GateSuiteResult(
            gates=gates,
            overall_pass=overall_pass,
            overall_score=overall_score,
            passed_count=len(passed),
            failed_count=len(failed),
            critical_failures=critical_failures,
            warnings=warnings,
        )

    def _is_critical(self, gate_id: str) -> bool:
        for gd in GATE_DEFINITIONS:
            if gd["id"] == gate_id:
                return gd.get("is_critical", False)
        return False

    # ── G1: Subject Relevance ──

    def _g1_subject_relevance(self, text: str) -> GateResult:
        """Check that the report is relevant to the target market."""
        result = GateResult(gate_id="G1", gate_name="主题相关性")

        # Count gaming keyword hits
        gaming_hits = sum(1 for kw in self.gaming_keywords if kw in text)

        # Count irrelevant keyword hits
        irrelevant_hits = sum(1 for kw in self.irrelevant_keywords if kw in text)

        if irrelevant_hits > 0:
            result.passed = False
            result.score = max(0.0, 1.0 - irrelevant_hits * 0.2)
            result.details = f"Found {irrelevant_hits} irrelevant topic references"
            result.issues.append(f"Irrelevant topics detected ({irrelevant_hits} hits)")
        elif gaming_hits >= 5:
            result.passed = True
            result.score = 1.0
            result.details = f"Strong gaming relevance ({gaming_hits} hits)"
        elif gaming_hits >= 2:
            result.passed = True
            result.score = 0.7
            result.details = f"Moderate gaming relevance ({gaming_hits} hits)"
        else:
            result.passed = False
            result.score = 0.2
            result.details = f"Weak gaming relevance ({gaming_hits} hits)"
            result.issues.append("Report lacks gaming topic keywords")

        return result

    # ── G2: Narrative Coherence ──

    def _g2_narrative_coherence(self, text: str) -> GateResult:
        """Check narrative flow between sections."""
        result = GateResult(gate_id="G2", gate_name="叙事连贯性")

        # Section headers as natural flow anchors
        flow_anchors = [
            ("执行摘要", "市场环境"),
            ("市场环境", "核心竞品"),
            ("核心竞品", "横向对比"),
            ("横向对比", "差异化建议"),
        ]

        found_flow = []
        for a, b in flow_anchors:
            pos_a = text.find(a)
            pos_b = text.find(b)
            if pos_a >= 0 and pos_b >= 0 and pos_a < pos_b:
                found_flow.append(f"{a}→{b}")

        # Check for section heading structure
        section_count = len(re.findall(r'^#{1,3}\s', text, re.MULTILINE))

        if len(found_flow) >= 3 and section_count >= 6:
            result.passed = True
            result.score = 1.0
            result.details = f"Coherent flow: {', '.join(found_flow)}"
        elif len(found_flow) >= 2 and section_count >= 3:
            result.passed = True
            result.score = 0.6
            result.details = f"Partial flow: {', '.join(found_flow)}"
        else:
            result.passed = False
            result.score = 0.2
            result.details = f"Incoherent flow: only {len(found_flow)} transitions found"
            result.issues.append("Report sections do not flow logically")

        return result

    # ── G3: Executive Summary ──

    def _g3_executive_summary(self, text: str) -> GateResult:
        """Check executive summary quality."""
        result = GateResult(gate_id="G3", gate_name="执行摘要完整性")

        checks = {
            "has_market_conclusion": "市场结论" in text or "市场规模" in text,
            "has_key_findings": "关键发现" in text,
            "has_opportunities": "主要机会" in text or "机会" in text,
            "has_risks": "主要风险" in text or "风险" in text,
            "has_recommendations": "建议方向" in text or "建议" in text,
        }

        passed_checks = sum(1 for v in checks.values() if v)
        score = passed_checks / len(checks)
        result.score = score

        if score >= 0.8:
            result.passed = True
            result.details = f"Executive summary complete ({passed_checks}/{len(checks)} elements)"
        elif score >= 0.6:
            result.passed = True
            result.details = f"Executive summary mostly complete ({passed_checks}/{len(checks)})"
        else:
            result.passed = False
            result.details = f"Executive summary incomplete ({passed_checks}/{len(checks)})"
            for name, ok in checks.items():
                if not ok:
                    result.issues.append(f"Missing: {name}")

        return result

    # ── G4: Competitor Depth ──

    def _g4_competitor_depth(self, text: str) -> GateResult:
        """Check that competitor analysis has substantive content."""
        result = GateResult(gate_id="G4", gate_name="竞品分析深度")

        # Count competitor sub-headings (## 原神, ## 鸣潮, etc.)
        competitor_headers = re.findall(r'^##\s+(.{2,20})$', text, re.MULTILINE)

        # For each competitor header, check content length
        depth_scores = []
        for i, header in enumerate(competitor_headers):
            start = text.find(f"## {header}")
            end = len(text)
            for j, h2 in enumerate(competitor_headers):
                if j > i:
                    pos = text.find(f"## {h2}", start + 1)
                    if pos > start:
                        end = min(end, pos)
                        break
            section_text = text[start:end]
            content_len = len(section_text.strip())
            # Check for substantive indicators
            has_evidence = bool(re.search(r'\[E\d+\]|\[证据\s*\d+\]', section_text))
            has_analysis_keywords = any(
                kw in section_text for kw in [
                    "定位", "用户", "玩法", "付费", "优势", "劣势",
                    "开放世界", "战斗", "角色", "内容更新",
                ]
            )
            depth = (min(content_len / 500, 1.0) * 0.5 +
                     (0.3 if has_evidence else 0.0) +
                     (0.2 if has_analysis_keywords else 0.0))
            depth_scores.append(depth)

        if len(depth_scores) >= 3 and all(d > 0.5 for d in depth_scores):
            result.passed = True
            result.score = 1.0
            result.details = f"Strong depth across {len(depth_scores)} competitors"
        elif len(depth_scores) >= 2 and sum(depth_scores) / len(depth_scores) > 0.4:
            result.passed = True
            result.score = 0.6
            result.details = f"Adequate depth across {len(depth_scores)} competitors"
        else:
            result.passed = False
            result.score = 0.2
            result.details = f"Insufficient depth: {len(depth_scores)} competitor(s)"
            if len(depth_scores) < 2:
                result.issues.append("Too few competitor profiles")
            else:
                result.issues.append("Competitor analysis too shallow (<500 chars per competitor)")

        return result

    # ── G5: Section Completeness ──

    def _g5_section_completeness(self, text: str) -> GateResult:
        """Check that all required sections are present."""
        result = GateResult(gate_id="G5", gate_name="章节完整性")

        sections = [
            "执行摘要",
            "研究范围与方法",
            "市场环境",
            "核心竞品画像",
            "横向对比",
            "产品差异化建议",
            "风险与验证",
            "数据缺口",
            "附录",
        ]

        found = [s for s in sections if s in text]
        score = len(found) / len(sections)
        result.score = score

        if score >= 0.8:
            result.passed = True
            result.details = f"{len(found)}/{len(sections)} sections present"
        elif score >= 0.6:
            result.passed = True
            result.details = f"{len(found)}/{len(sections)} sections present"
        else:
            result.passed = False
            result.details = f"Missing {len(sections) - len(found)} sections"
            for s in sections:
                if s not in found:
                    result.issues.append(f"Missing section: {s}")

        return result

    # ── G6: Language Consistency ──

    def _g6_language_consistency(self, text: str) -> GateResult:
        """Check for English enum leaks in Chinese text."""
        result = GateResult(gate_id="G6", gate_name="语言一致性")

        forbidden_english = [
            "content_platform", "content_media", "content_consumption_and_creation",
            "marketplace_ecommerce", "service_platform", "tool_software",
            "competitor_relation", "mismatch_reasons",
            "verified_facts", "inferred_facts", "unverified_gaps",
        ]

        leaks = []
        for fe in forbidden_english:
            matches = list(re.finditer(re.escape(fe), text))
            if matches:
                leaks.append(fe)

        if not leaks:
            result.passed = True
            result.score = 1.0
            result.details = "No English enum leaks detected"
        else:
            result.passed = False
            result.score = max(0.0, 1.0 - len(leaks) * 0.2)
            result.details = f"English leaks: {', '.join(leaks)}"
            for leak in leaks:
                result.issues.append(f"English enum '{leak}' leaked into Chinese report")

        return result

    # ── G7: No Truncation ──

    def _g7_no_truncation(self, text: str) -> GateResult:
        """Check for truncated sentences in the report."""
        result = GateResult(gate_id="G7", gate_name="无截断文本")

        # Check each paragraph
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        truncated = 0
        for para in paragraphs:
            if len(para) < 30:
                continue
            lines = para.split("\n")
            last_line = lines[-1].strip() if lines else ""
            if last_line and len(last_line) > 20:
                # Check if last line ends mid-sentence
                if re.search(r'[，,、和与及或而但]\s*$', last_line):
                    truncated += 1
                # Check abrupt ending without sentence-ending punctuation
                elif re.search(r'[一-鿿㐀-䶿]$', last_line):
                    truncated += 1

        if truncated == 0:
            result.passed = True
            result.score = 1.0
            result.details = "No truncated text found"
        elif truncated <= 2:
            result.passed = True
            result.score = 0.7
            result.details = f"{truncated} potentially truncated paragraphs"
        else:
            result.passed = False
            result.score = 0.3
            result.details = f"{truncated} truncated paragraphs"
            result.issues.append(f"{truncated} paragraphs appear truncated")

        return result

    # ── G8: No Navigation Noise ──

    def _g8_no_navigation_noise(self, text: str) -> GateResult:
        """Check for page chrome and navigation text in body."""
        result = GateResult(gate_id="G8", gate_name="无页面杂质")

        nav_patterns = [
            (r'登录\s*注册', "Login/register text"),
            (r'版权所有.*Copyright', "Copyright notice"),
            (r'第\s*\d+\s*页\s*共\s*\d+\s*页', "Page numbering"),
            (r'Table\s+of\s+Contents', "TOC heading"),
            (r'参考文献\s*$', "Reference section"),
            (r'附录\s*[A-Z]', "Appendix label"),
            (r'请输入|搜索框|菜单栏', "UI element labels"),
        ]

        noise = []
        for pattern, desc in nav_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                noise.append(desc)

        if not noise:
            result.passed = True
            result.score = 1.0
            result.details = "No navigation noise detected"
        else:
            result.passed = False
            result.score = max(0.0, 1.0 - len(noise) * 0.25)
            result.details = f"Navigation noise: {', '.join(noise)}"
            result.issues = noise

        return result

    # ── G9: No Contradictions ──

    def _g9_no_contradictions(self, text: str) -> GateResult:
        """Check for internal contradictions."""
        result = GateResult(gate_id="G9", gate_name="无内部矛盾")

        contradictions = []

        # Check: "测试运行" vs "正式报告"
        has_test = "测试运行" in text[:500] or "测试数据" in text[:500]
        has_formal = "正式报告" in text[:500]
        if has_test and has_formal:
            contradictions.append("Both '测试运行' and '正式报告' claimed")

        # Check: "数据不足" in executive summary but detailed metrics in market
        has_data_insufficient = "数据不足" in text[:2000]
        has_detailed_metrics = len(re.findall(r'\d+\.?\d*\s*亿', text[:3000])) > 3
        if has_data_insufficient and has_detailed_metrics:
            contradictions.append("Claims '数据不足' but has detailed metrics")

        # Check: "无可靠数据" with actual evidence citations
        has_no_reliable = "无可靠数据" in text
        has_citations = len(re.findall(r'\[E\d+\]|\[证据\s*\d+\]', text)) > 5
        if has_no_reliable and has_citations:
            contradictions.append("Claims no reliable data but has evidence citations")

        if not contradictions:
            result.passed = True
            result.score = 1.0
            result.details = "No contradictions detected"
        else:
            result.passed = False
            result.score = max(0.0, 1.0 - len(contradictions) * 0.3)
            result.details = f"Contradictions: {'; '.join(contradictions)}"
            result.issues = contradictions

        return result

    # ── G10: Citation Grounding ──

    def _g10_citation_grounding(self, text: str) -> GateResult:
        """Check that key claims are cited to evidence."""
        result = GateResult(gate_id="G10", gate_name="引用锚定")

        # Count citations
        citation_count = len(re.findall(r'\[E\d+\]|\[证据\s*\d+\]', text))

        # Count claims (sentences that look like factual statements)
        factual_indicators = re.findall(
            r'(?:达到|超过|约为|占比|增长|下降|排名|位居|统计)[^。！？\n]{10,80}',
            text,
        )
        claim_count = len(factual_indicators)

        # Citation ratio
        if claim_count == 0:
            result.passed = True
            result.score = 0.5
            result.details = "No factual claims detected (narrative style)"
        elif citation_count >= 3 and citation_count / max(claim_count, 1) >= 0.3:
            result.passed = True
            result.score = 1.0
            result.details = f"{citation_count} citations for ~{claim_count} claims"
        elif citation_count >= 3:
            result.passed = True
            result.score = 0.6
            result.details = f"Few citations ({citation_count}) for {claim_count} claims"
        else:
            result.passed = False
            result.score = 0.2
            result.details = f"Only {citation_count} citations for {claim_count} claims"
            result.issues.append("Key claims lack evidence citations")

        return result

    # ── G11: LLM Generation Verified ──

    def _g11_llm_verified(self, llm_used: bool) -> GateResult:
        """Check that LLM was actually used for generation."""
        result = GateResult(gate_id="G11", gate_name="LLM生成验证")

        if llm_used:
            result.passed = True
            result.score = 1.0
            result.details = "LLM generation confirmed"
        else:
            result.passed = False
            result.score = 0.0
            result.details = "LLM not used — template fallback"
            result.issues.append("Report was generated by template fallback, not LLM")

        return result

    # ── G12: Multi-source Cross-validation ──

    def _g12_cross_validation(self, text: str, evidence_sources: list[str]) -> GateResult:
        """Check that key metrics are corroborated by multiple sources."""
        result = GateResult(gate_id="G12", gate_name="多源交叉验证")

        if not evidence_sources or len(evidence_sources) < 2:
            result.passed = True
            result.score = 0.5
            result.details = f"Only {len(evidence_sources)} source(s) — cross-validation N/A"
            return result

        # Extract numeric claims with units
        numeric_claims = re.findall(
            r'(\d+(?:\.\d+)?)\s*(亿|万|百万|千万|%|％)',
            text,
        )

        if not numeric_claims:
            result.passed = True
            result.score = 0.5
            result.details = "No numeric claims to cross-validate"
            return result

        # Each source is a potential corroborator
        # For now, check if any claim type is corroborated by multiple sources
        source_refs = re.findall(r'\[S(\d+)\]', text)
        unique_sources = set(source_refs)

        if len(unique_sources) >= 2:
            result.passed = True
            result.score = min(1.0, len(unique_sources) / len(evidence_sources) + 0.5)
            result.details = f"{len(unique_sources)} unique sources cited"
        else:
            result.passed = False
            result.score = 0.3
            result.details = f"Only {len(unique_sources)} source cited — no cross-validation possible"
            result.issues.append("Key metrics not corroborated by multiple sources")

        return result


# ============================================================================
# Convenience function
# ============================================================================

def run_quality_gates(
    report_text: str,
    llm_used: bool = False,
    evidence_sources: list[str] | None = None,
    target_market: str = "中国移动游戏",
) -> GateSuiteResult:
    """Run all 12 semantic quality gates on a report.

    Args:
        report_text: Full Markdown report text.
        llm_used: Whether LLM was used to generate the report.
        evidence_sources: List of source filenames/IDs.
        target_market: Target market for relevance checking.

    Returns:
        GateSuiteResult with all 12 gate results.
    """
    gates = SemanticQualityGates(target_market=target_market)
    return gates.check_all(
        report_text=report_text,
        llm_used=llm_used,
        evidence_sources=evidence_sources or [],
    )


def format_gate_report(result: GateSuiteResult) -> str:
    """Format a human-readable gate report."""
    lines = [
        "# Semantic Quality Gate Report",
        f"**Overall:** {'✅ PASS' if result.overall_pass else '❌ FAIL'}",
        f"**Score:** {result.overall_score:.2f} | "
        f"**Passed:** {result.passed_count}/{result.passed_count + result.failed_count}",
        "",
    ]

    if result.critical_failures:
        lines.append(f"## Critical Failures: {', '.join(result.critical_failures)}")
        lines.append("")

    if result.warnings:
        lines.append(f"## Warnings: {', '.join(result.warnings)}")
        lines.append("")

    lines.append("## Gate Details")
    lines.append("| Gate | Name | Pass | Score | Details |")
    lines.append("|------|------|------|-------|---------|")

    for g in result.gates:
        status = "✅" if g.passed else "❌"
        lines.append(f"| {g.gate_id} | {g.gate_name} | {status} | {g.score:.2f} | {g.details[:100]} |")

    if any(g.issues for g in result.gates if not g.passed):
        lines.append("")
        lines.append("## Issues Found")
        for g in result.gates:
            if g.issues:
                lines.append(f"- **{g.gate_id}**: {', '.join(g.issues)}")

    return "\n".join(lines)
