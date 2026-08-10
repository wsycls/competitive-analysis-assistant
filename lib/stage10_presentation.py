"""
Stage 10: Unified report view model + content sanitization.

All three output formats (MD, DOCX, XLSX) read from ONE ReportViewModel.
Never exposes raw dicts, None, or truncated internal fields in output.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
from lib.unit_converter import convert_unit


@dataclass
class ReportViewModel:
    product_concept: str = ""
    generated_at: str = ""
    is_test_run: bool = False

    # Counts
    candidate_count: int = 0
    reviewed_competitor_count: int = 0
    pending_competitor_count: int = 0
    core_competitor_count: int = 0
    market_claim_count: int = 0
    verified_fact_count: int = 0
    inference_count: int = 0
    hypothesis_count: int = 0
    unknown_claim_count: int = 0
    source_count: int = 0
    data_gap_count: int = 0

    # Stage 8 dependency flags
    s8_formal_complete: bool = False
    s8_not_for_final: bool = True
    s8_garbled_verified: int = 0
    s8_pest_independent: int = 0

    # Structured data
    candidate_pool: list[dict] = field(default_factory=list)
    competitor_data: list[dict] = field(default_factory=list)
    classifications: list[dict] = field(default_factory=list)
    core_selection: list[dict] = field(default_factory=list)
    core_analyses: list[dict] = field(default_factory=list)
    market_scope: dict = field(default_factory=dict)
    market_evidence: list[dict] = field(default_factory=list)
    pest_analysis: list[dict] = field(default_factory=list)
    competitive_landscape: dict = field(default_factory=dict)
    claims: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    data_gaps: dict = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)
    stage4_summary: dict = field(default_factory=dict)

    # ── v4: Extended fields ──
    executive_findings: list[str] = field(default_factory=list)
    verified_market_facts: list[dict] = field(default_factory=list)
    market_inferences: list[dict] = field(default_factory=list)
    core_competitor_profiles: list[dict] = field(default_factory=list)
    comparison_dimensions: list[dict] = field(default_factory=list)
    opportunity_signals: list[dict] = field(default_factory=list)
    product_recommendations: list[dict] = field(default_factory=list)
    risk_signals: list[dict] = field(default_factory=list)
    critical_hypotheses: list[dict] = field(default_factory=list)
    critical_data_gaps: list[str] = field(default_factory=list)
    source_index: dict = field(default_factory=dict)
    evidence_index: dict = field(default_factory=dict)
    report_status: str = "draft"  # "draft" | "formal"
    analysis_source: str = "deterministic"  # "llm" | "deterministic"
    llm_written: bool = False
    # Stage 9 status
    s9_complete: bool = False
    s9_fact_count: int = 0
    s9_inference_count: int = 0
    s9_hypothesis_count: int = 0
    s9_decision_implications: int = 0
    s9_comparison_dimension_count: int = 0
    # Pack manifest
    pack_manifest: dict = field(default_factory=dict)


def _is_empty_value(v) -> bool:
    """Check if a value is semantically empty (None, empty string, null string)."""
    if v is None:
        return True
    if isinstance(v, str) and v.strip() in ("", "None", "null", "暂无数据", "暂无可靠数据"):
        return True
    if isinstance(v, (list, dict)) and len(v) == 0:
        return True
    return False


def _fmt_val(v, default="暂无可靠数据"):
    """Format a single value for display. Never returns None, 'None', or raw dict.

    For dict values: extracts 'value' key first, then 'human_value', then 'proposed_value'.
    For list values: joins string elements.
    Never returns raw Python repr strings like "{'value': '...'}".
    """
    if v is None or v == "None" or v == "":
        return default
    if isinstance(v, dict):
        # Extract the most relevant value from nested dicts
        for key in ("value", "human_value", "proposed_value", "display_value", "text", "name"):
            inner = v.get(key)
            if inner is not None and str(inner).strip() not in ("", "None", "null"):
                return str(inner).strip()
        # If no standard keys found, return first non-empty string value
        for inner_val in v.values():
            if inner_val is not None and str(inner_val).strip() not in ("", "None", "null"):
                return str(inner_val).strip()
        return default
    if isinstance(v, list):
        parts = [str(x) for x in v if x is not None and str(x).strip() not in ("", "None", "null")]
        return "、".join(parts) if parts else default
    s = str(v).strip()
    if s in ("None", "null", ""):
        return default
    # Guard: if the string itself is a Python dict/literal repr
    if s.startswith("{'") or s.startswith('{"') or s.startswith('['):
        return default
    return s


def strip_markdown(text: str) -> str:
    """Remove Markdown formatting markers for use in non-MD formats (DOCX, XLSX, PDF).

    Strips: **bold**, *italic*, ## headings, `code`, --- hr, | tables, - list markers.
    Does NOT strip content - only the formatting markup.
    """
    import re
    if not text or not isinstance(text, str):
        return str(text) if text else ""

    # Strip bold markers **text** → text
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    # Strip orphan ** markers (unmatched, e.g., from truncated text)
    text = re.sub(r'\*\*', '', text)
    # Strip italic markers *text* → text (but not bullet points which are "- ")
    text = re.sub(r'(?<!\*)\*([^*\n]+?)\*(?!\*)', r'\1', text)
    # Strip heading markers ###, ##, # at line start
    text = re.sub(r'^#{1,6}\s+', '', text, flags=re.MULTILINE)
    # Strip horizontal rules ---, ***, ___
    text = re.sub(r'^[-*_]{3,}\s*$', '', text, flags=re.MULTILINE)
    # Strip inline code backticks
    text = re.sub(r'`([^`]+)`', r'\1', text)
    # Strip markdown link syntax [text](url) → text
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    # Strip bullet markers at line start (but preserve content)
    text = re.sub(r'^\s*[-*+]\s+', '• ', text, flags=re.MULTILINE)
    # Strip numbered list markers
    text = re.sub(r'^\s*\d+[.)]\s+', '', text, flags=re.MULTILINE)
    # Strip table row separators
    text = re.sub(r'^\|?[-:| ]+\|?$', '', text, flags=re.MULTILINE)
    # Collapse multiple blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)

    return text.strip()


def _fmt_unit(raw_val, raw_unit):
    """Human-readable unit formatting using the unit_converter module.

    Returns display string only. For full provenance, use convert_unit() directly.
    """
    result = convert_unit(raw_val, raw_unit)
    if result.raw_value is None and result.conversion_note == "null_input":
        return "暂无可靠数据"
    return result.display_value


def _fmt_value_with_unit(raw_val, raw_unit, default="暂无可靠数据"):
    """Format value with unit, preserving raw and display for traceability."""
    if _is_empty_value(raw_val):
        return {"display": default, "raw_value": None, "raw_unit": raw_unit or "",
                "display_value": default, "display_unit": ""}
    result = convert_unit(raw_val, raw_unit)
    return {
        "display": result.display_value,
        "raw_value": result.raw_value,
        "raw_unit": result.raw_unit,
        "display_value": result.display_value,
        "display_unit": result.display_unit,
    }


STATUS_LABELS = {
    "verified": "已验证",
    "inferred": "推断",
    "hypothesis": "假设",
    "unknown": "未知",
    "reported": "已报告",
    "verified_fact": "已验证",
    "analysis_inference": "分析推断",
    "observed": "观测",
    "unverified": "未验证",
}

DTYPE_LABELS = {
    "reported": "报告数据",
    "observed": "观测数据",
    "estimated": "估算数据",
    "calculated": "计算数据",
    "inferred": "推断数据",
    "unknown": "未知类型",
}

# ── Comprehensive Chinese field name mapping ──
# All snake_case internal field names -> Chinese display labels
FIELD_CN = {
    # Core product fields
    "product_positioning": "产品定位",
    "target_audience": "目标人群",
    "core_needs": "核心需求",
    "core_features": "核心功能",
    "slogan": "品牌口号",
    "development_history": "发展历程",
    # User demographic fields
    "gender_distribution": "性别分布",
    "age_distribution": "年龄分布",
    "region_distribution": "地域分布",
    "interest_attributes": "兴趣属性",
    # Business model fields
    "monetization_model": "盈利模式",
    "product_mode": "产品模式",
    "competitive_advantage": "竞争优势",
    "main_weaknesses": "主要缺点",
    # Market metric fields
    "download_count": "下载量",
    "funding_status": "融资情况",
    "market_size": "市场规模",
    "user_scale": "用户规模",
    "growth_rate": "增长率",
    "competitive_landscape": "竞争格局",
    "methodology": "数据方法与口径",
    # Rating
    "rating": "评分",
    # Additional
    "market_status": "市场现状",
    "market_representativeness": "市场代表性",
    "growth": "增长情况",
    "version": "版本号",
    "last_updated": "最近更新",
    "publisher": "发行商",
}

# Inverse mapping for validation
CN_FIELD = {v: k for k, v in FIELD_CN.items()}

# Fields that are universal data gaps (always unknown across all competitors)
# These are used to detect when gap consolidation is appropriate
GAP_CONSOLIDATION_THRESHOLD = 3  # Merge when >=3 unknown fields per competitor

# ── Citation system ──

# Maximum number of citation markers visible inline in body text.
# Full evidence mapping is always preserved in citation_index.json.
MAX_VISIBLE_CITATIONS = 5

# Maximum citations visible in table cells (narrower space).
MAX_TABLE_CITATIONS = 3


class CitationIndex:
    """Maps internal evidence/source/observation IDs to short body-text labels.

    Body text uses [E1], [E2], [S1], [S2] format.
    Appendix preserves full internal IDs for traceability.
    """

    def __init__(self):
        self._evidence_map: dict[str, str] = {}  # evid-xxx -> E1
        self._source_map: dict[str, str] = {}    # src-xxx -> S1
        self._obs_map: dict[str, str] = {}       # obs-xxx -> O1
        self._e_counter = 0
        self._s_counter = 0
        self._o_counter = 0
        # Reverse maps for appendix
        self._e_reverse: dict[str, str] = {}
        self._s_reverse: dict[str, str] = {}
        self._o_reverse: dict[str, str] = {}

    def register_evidence(self, eid: str) -> str:
        """Register an evidence ID and return its short label."""
        eid = str(eid).strip()
        if not eid or eid in ("", "None", "null", "[]", "[[]]"):
            return ""
        if eid not in self._evidence_map:
            self._e_counter += 1
            label = f"E{self._e_counter}"
            self._evidence_map[eid] = label
            self._e_reverse[label] = eid
        return self._evidence_map[eid]

    def register_source(self, sid: str) -> str:
        """Register a source ID and return its short label."""
        sid = str(sid).strip()
        if not sid or sid in ("", "None", "null", "[]", "[[]]"):
            return ""
        if sid not in self._source_map:
            self._s_counter += 1
            label = f"S{self._s_counter}"
            self._source_map[sid] = label
            self._s_reverse[label] = sid
        return self._source_map[sid]

    def register_observation(self, oid: str) -> str:
        """Register an observation ID and return its short label."""
        oid = str(oid).strip()
        if not oid or oid in ("", "None", "null", "[]", "[[]]"):
            return ""
        if oid not in self._obs_map:
            self._o_counter += 1
            label = f"O{self._o_counter}"
            self._obs_map[oid] = label
            self._o_reverse[label] = oid
        return self._obs_map[oid]

    def format_citation(self, evidence_ids=None, source_ids=None, observation_ids=None,
                        max_visible: int = MAX_VISIBLE_CITATIONS) -> str:
        """Format evidence/source/observation IDs into body-text citation string.

        Returns e.g. "[E1][E2][S1]" or "" if no valid IDs.
        When total citations exceed max_visible, shows first N plus count:
        "[E1][E2][E3] 等共34条证据"

        Full evidence mapping is always preserved in the appendix table
        and citation_index.json.
        """
        parts = []
        for eid in self._ensure_list(evidence_ids):
            label = self.register_evidence(eid)
            if label:
                parts.append(f"[{label}]")
        for sid in self._ensure_list(source_ids):
            label = self.register_source(sid)
            if label:
                parts.append(f"[{label}]")
        for oid in self._ensure_list(observation_ids):
            label = self.register_observation(oid)
            if label:
                parts.append(f"[{label}]")

        total = len(parts)
        if total == 0:
            return ""
        if total <= max_visible:
            return "".join(parts)
        # Truncate visible citations but indicate total count
        visible = "".join(parts[:max_visible])
        return f"{visible} 等共{total}条证据"

    @staticmethod
    def _ensure_list(val):
        """Normalize a value to a flat list of strings."""
        if val is None:
            return []
        if isinstance(val, str):
            return [val] if val.strip() and val.strip() not in ("None", "null", "[]", "[[]]") else []
        if isinstance(val, (list, tuple)):
            result = []
            for item in val:
                if isinstance(item, str):
                    result.append(item)
                elif isinstance(item, (list, tuple)):
                    for sub in item:
                        if isinstance(sub, str):
                            result.append(sub)
                else:
                    result.append(str(item))
            return [r for r in result if r.strip() and r.strip() not in ("None", "null", "[]", "[[]]", "")]
        return [str(val)] if str(val).strip() and str(val).strip() not in ("None", "null", "[]", "[[]]") else []

    def build_appendix_table(self) -> list[dict]:
        """Build the evidence/source mapping appendix table."""
        rows = []
        for label, eid in sorted(self._e_reverse.items(), key=lambda x: int(x[0][1:])):
            rows.append({"label": label, "type": "证据", "internal_id": eid})
        for label, sid in sorted(self._s_reverse.items(), key=lambda x: int(x[0][1:])):
            rows.append({"label": label, "type": "来源", "internal_id": sid})
        for label, oid in sorted(self._o_reverse.items(), key=lambda x: int(x[0][1:])):
            rows.append({"label": label, "type": "观测", "internal_id": oid})
        return rows

    @property
    def evidence_count(self) -> int:
        return self._e_counter

    @property
    def source_count(self) -> int:
        return self._s_counter

    @property
    def total_count(self) -> int:
        return self._e_counter + self._s_counter + self._o_counter


# ── Evidence deduplication ──

import hashlib
import logging

logger = logging.getLogger(__name__)

# Maximum number of evidence items that can be merged into a single fact.
# Beyond this threshold, a warning is emitted and the key is refined.
MAX_MERGE_PER_FACT = 50

# Minimum number of non-empty key parts required to trust a dedup key.
# If too few key parts are non-empty, the key is degenerate and items
# with different content may be incorrectly merged.
MIN_NONEMPTY_KEY_PARTS = 2


def _extract_evidence_value(ev: dict) -> str:
    """Extract the best available value text from an evidence dict.

    Properly handles value=None by falling through to value_text,
    claim_text, evidence_snippet, and exact_quote.
    Never returns empty string for records that have some textual content.
    """
    # Try each field in order, accepting only non-None, non-empty values
    for field in ("value", "value_text", "claim_text", "evidence_snippet", "exact_quote"):
        raw = ev.get(field)
        if raw is not None and str(raw).strip() not in ("", "None", "null"):
            return str(raw).strip()
    return ""


def _stable_hash(text: str, max_len: int = 64) -> str:
    """Compute a stable hash for long text to use in dedup keys.

    Uses SHA-256 truncated to max_len hex chars. This allows full-text
    comparison without blowing up key sizes.
    """
    if not text:
        return ""
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:max_len]


def deduplicate_market_facts(evidence_list: list) -> list[dict]:
    """Deduplicate market facts by normalizing and merging evidence supporting the same claim.

    Normalization dimensions: metric, value (with proper None fallback), unit,
    period, geography, platform, data_type.

    Uses content hashing for long text values to avoid false merges from
    truncated keys. Includes safety protections against degenerate keys.

    Returns deduplicated list where each fact has a merged_evidence_ids list
    preserving ALL original evidence, but the fact text appears only once.
    """
    if not evidence_list:
        return []

    input_count = len(evidence_list)
    groups: dict[tuple, list[dict]] = {}
    degenerate_warned = False

    for ev in evidence_list:
        if not isinstance(ev, dict):
            continue

        # Build normalization key with proper None handling
        metric = _normalize_key_part(
            ev.get("metric_name") or ev.get("claim_type") or "")

        # Fix: use _extract_evidence_value which properly handles value=None
        raw_value = _extract_evidence_value(ev)
        # For long text values, use a stable hash instead of truncation
        if len(raw_value) > 50:
            value = _stable_hash(raw_value)
        else:
            value = _normalize_key_part(raw_value)

        unit = _normalize_key_part(ev.get("unit") or "")
        period = _normalize_key_part(
            str(ev.get("period_start") or ev.get("point_in_time") or ""))
        geo = _normalize_key_part(str(ev.get("geography") or ""))
        platform = _normalize_key_part(str(ev.get("platform") or ""))
        dtype = _normalize_key_part(str(ev.get("data_type") or ""))

        # Also include evidence_id as a uniqueness discriminator when all
        # other fields are empty (prevents degenerate key merging)
        claim_snippet = _normalize_key_part(
            str(ev.get("claim_text") or ev.get("evidence_snippet") or "")[:80])

        key = (metric, value, unit, period, geo, platform, dtype, claim_snippet)

        # Detect degenerate keys (too many empty parts)
        nonempty_parts = sum(1 for p in key if p)
        if nonempty_parts < MIN_NONEMPTY_KEY_PARTS and not degenerate_warned:
            # Use evidence_id as final fallback to prevent collapse
            eid = str(ev.get("evidence_id", ""))
            if eid and eid not in ("", "None", "null"):
                key = key + (_stable_hash(eid),)
            else:
                # Last resort: use position to keep items separate
                key = key + (str(len(groups)),)
            if not degenerate_warned:
                logger.warning(
                    "deduplicate_market_facts: degenerate dedup key detected "
                    "(nonempty_parts=%d < %d). Keys with metric=%r value_empty=%r. "
                    "Using evidence_id/position disambiguator to prevent false merges.",
                    nonempty_parts, MIN_NONEMPTY_KEY_PARTS,
                    metric[:40] if metric else "<empty>",
                    not bool(raw_value))
                degenerate_warned = True

        groups.setdefault(key, []).append(ev)

    # Safety check: detect oversized merge groups
    for key, items in list(groups.items()):
        if len(items) > MAX_MERGE_PER_FACT:
            logger.warning(
                "deduplicate_market_facts: oversized merge group (%d items) "
                "for key=%r. This indicates a degenerate dedup key. "
                "Splitting into individual facts.",
                len(items), tuple(p[:30] for p in key[:4]))
            # Split: keep first item as representative, rest as individual facts
            # Actually, better: keep them all separate since the key is degenerate
            del groups[key]
            for item in items:
                # Give each item its own unique key
                eid = str(item.get("evidence_id", id(item)))
                groups[(eid,)] = [item]

    # Build deduplicated list
    result = []
    for key, items in groups.items():
        primary = dict(items[0])  # Use first as primary
        # Merge evidence_ids from all items
        all_evidence = []
        all_sources = []
        for item in items:
            eids = item.get("evidence_id", item.get("evidence_ids", []))
            if isinstance(eids, str):
                all_evidence.append(eids)
            elif isinstance(eids, list):
                all_evidence.extend(eids)
            sids = item.get("source_id", item.get("source_ids", []))
            if isinstance(sids, str):
                all_sources.append(sids)
            elif isinstance(sids, list):
                all_sources.extend(sids)
        # Deduplicate while preserving order
        seen_e = set()
        merged_eids = []
        for e in all_evidence:
            e_str = str(e).strip()
            if e_str and e_str not in ("None", "null", "", "[]", "[[]]") and e_str not in seen_e:
                merged_eids.append(e_str)
                seen_e.add(e_str)
        seen_s = set()
        merged_sids = []
        for s in all_sources:
            s_str = str(s).strip()
            if s_str and s_str not in ("None", "null", "", "[]", "[[]]") and s_str not in seen_s:
                merged_sids.append(s_str)
                seen_s.add(s_str)

        primary["merged_evidence_ids"] = merged_eids
        primary["merged_source_ids"] = merged_sids
        primary["merge_count"] = len(items)
        # Compute merged confidence (average)
        confs = [it.get("confidence", 0) for it in items if isinstance(it.get("confidence"), (int, float))]
        primary["merged_confidence"] = sum(confs) / len(confs) if confs else 0.5
        result.append(primary)

    # Diagnostics
    group_sizes = [len(items) for items in groups.values()]
    max_group = max(group_sizes) if group_sizes else 0
    logger.info(
        "deduplicate_market_facts: input=%d, dedup_groups=%d, output=%d, "
        "max_group=%d, avg_group=%.1f",
        input_count, len(groups), len(result),
        max_group, sum(group_sizes) / len(group_sizes) if group_sizes else 0)

    return result


def _normalize_key_part(val) -> str:
    """Normalize a value for dedup key comparison.

    Handles None, empty strings, and numeric normalization.
    For long text, the caller should use _stable_hash() instead.
    """
    if val is None:
        return ""
    s = str(val).strip().lower()
    if s in ("", "none", "null"):
        return ""
    # Normalize numeric values: round to 2 decimal places
    try:
        f = float(s.replace(",", "").replace(" ", ""))
        return f"{f:.2f}"
    except (ValueError, TypeError):
        pass
    return s[:50]  # Truncate long text keys


# ── Core analysis gap consolidation ──

def consolidate_core_analysis(app_name: str, fields: dict, field_cn: dict = None) -> dict:
    """Consolidate core competitor analysis fields into verified/inferred/gaps groups.

    Returns dict with:
        verified_items: list of (cn_label, value, status_label, confidence, data_type) tuples
        inferred_items: list of (cn_label, value, status_label, confidence, basis) tuples
        gap_fields: list of Chinese field names that are data gaps
        gap_summary: single Chinese sentence summarizing data gaps
    """
    if field_cn is None:
        field_cn = FIELD_CN

    verified_items = []
    inferred_items = []
    gap_fields_cn = []

    for fn, f in (fields or {}).items():
        if not isinstance(f, dict):
            continue
        f = enforce_status_invariant(f)
        cn_label = field_cn.get(fn, fn)
        status = f.get("status", "unknown")
        val = f.get("value")
        conf = f.get("confidence", 0)
        dtype = DTYPE_LABELS.get(f.get("data_type", ""), f.get("data_type", "未知"))
        basis = f.get("basis", "")

        is_gap = f.get("data_gap", False) or _is_empty_value(val)

        if is_gap:
            gap_fields_cn.append(cn_label)
        elif status in ("verified", "verified_fact", "observed"):
            verified_items.append((cn_label, _fmt_val(val), STATUS_LABELS.get(status, status), conf, dtype))
        elif status in ("inferred", "analysis_inference", "hypothesis"):
            inferred_items.append((cn_label, _fmt_val(val), STATUS_LABELS.get(status, status), conf, basis))
        else:
            # Unknown but has a value — edge case
            gap_fields_cn.append(cn_label)

    # Build gap summary
    if gap_fields_cn:
        gap_summary = f"数据缺口：{'、'.join(gap_fields_cn)}等{len(gap_fields_cn)}个字段缺少可靠来源。"
    else:
        gap_summary = ""

    return {
        "app_name": app_name,
        "verified_items": verified_items,
        "inferred_items": inferred_items,
        "gap_fields_cn": gap_fields_cn,
        "gap_summary": gap_summary,
        "total_gaps": len(gap_fields_cn),
    }


def fmt_field_name_cn(field_key: str) -> str:
    """Convert a snake_case field name to its Chinese display label."""
    return FIELD_CN.get(field_key, field_key)

# ── Status invariant enforcement ──
# Fields that are empty/null CANNOT have status verified/inferred/reported.
# They MUST be "unknown" with confidence=0.
INVALID_EMPTY_STATUSES = {"verified", "inferred", "reported", "hypothesis"}


def enforce_status_invariant(field_dict: dict) -> dict:
    """Enforce status invariants on a competitor analysis field.

    Rules:
    1. If value is empty/null → status MUST be 'unknown', confidence=0, data_gap=true
    2. If status is 'inferred' but value is empty → status → 'unknown'
    3. Never return "暂无可靠数据（推断）" — if no data, it's "unknown" not "inferred"
    """
    if not isinstance(field_dict, dict):
        return field_dict

    value = field_dict.get("value", field_dict.get("value_text", None))
    status = field_dict.get("status", "unknown")
    is_empty = _is_empty_value(value)

    if is_empty and status in INVALID_EMPTY_STATUSES:
        field_dict = dict(field_dict)  # Don't mutate original
        field_dict["status"] = "unknown"
        field_dict["confidence"] = 0.0
        field_dict["data_type"] = "unknown"
        field_dict["data_gap"] = True
        field_dict["_status_corrected"] = True
        field_dict["_original_status"] = status

    return field_dict


def _is_structured_evidence(ev: dict) -> bool:
    """Check if evidence has structured numeric fields (value + unit) vs raw text."""
    val = ev.get("value")
    unit = ev.get("unit", "")
    # Has explicit numeric value and unit → structured
    if val is not None and str(val).strip() not in ("", "None", "null") and unit:
        try:
            float(str(val).strip().replace(",", ""))
            return True
        except (ValueError, TypeError):
            pass
    return False


def _is_raw_english_text(text: str) -> bool:
    """Detect if text is raw English evidence (not a Chinese summary)."""
    if not text or not isinstance(text, str):
        return False
    t = text.strip()
    if len(t) < 15:
        return False
    # Contains markdown markers
    if "**" in t or " - " in t:
        return True
    # Starts with bullet
    if t.startswith("•") or t.startswith("-"):
        return True
    # Contains English sentences mixed with source references
    en_words = ["Source:", "Methodology:", "billion", "million", "market size",
                 "China", "Global", "Report", "Section", "Chapter",
                 "dominated by", "including", "ecosystem", "platform",
                 "revenue", "user", "growth", "penetration", "active users"]
    en_count = sum(1 for w in en_words if w.lower() in t.lower())
    if en_count >= 2:
        return True
    # Predominantly ASCII/latin text (not Chinese) AND long → likely raw English
    # Chinese characters are in the range 一-鿿
    import re
    chinese_chars = len(re.findall(r'[一-鿿]', t))
    total_chars = len(t.replace(' ', ''))
    if total_chars > 30 and chinese_chars < 5:
        return True
    return False


def _summarize_evidence(ev: dict, max_len: int = 80) -> str:
    """Generate a concise Chinese summary from evidence dict.

    For structured evidence (numeric value + unit): use _fmt_metric().
    For unstructured evidence (raw English text): extract key metrics and
    produce a Chinese summary with evidence ID reference.
    Never returns raw markdown or English evidence text.
    """
    import re

    eid = ev.get("evidence_id", "")
    eid_short = str(eid)[:16] if eid else "?"

    # Structured evidence → use _fmt_metric
    if _is_structured_evidence(ev):
        return _fmt_metric(ev)

    # Unstructured evidence → extract key info
    text = str(ev.get("value_text") or ev.get("evidence_snippet") or "")
    text = strip_markdown(text)

    # Skip raw dict representations
    if text.startswith("{") or "'metric_name'" in text:
        return f"结构化数据（证据 {eid_short}）"

    # Try to extract numeric values and key terms
    # Pattern: "280 billion CNY" → "2800亿元"
    billion_cny = re.search(r'(\d+\.?\d*)\s*billion\s*CNY', text, re.IGNORECASE)
    million_mau = re.search(r'(\d+\.?\d*)\s*million\s*(MAU|monthly active)', text, re.IGNORECASE)
    trillion_cny = re.search(r'(\d+\.?\d*)\s*trillion\s*CNY', text, re.IGNORECASE)
    pct_val = re.search(r'(\d+\.?\d*)%\s*(growth|penetration|share|CAGR)', text, re.IGNORECASE)
    topN_share = re.search(r'(top\s*[53]|(?:Douyin|Kuaishou|TikTok|Bytedance))', text, re.IGNORECASE)

    parts = []
    if billion_cny:
        val = float(billion_cny.group(1))
        parts.append(f"市场规模{val * 10:.0f}亿元" if val >= 10 else f"市场规模{val * 10:.1f}亿元")
    if trillion_cny:
        val = float(trillion_cny.group(1))
        parts.append(f"市场规模{val * 10000:.0f}亿元")
    if million_mau:
        val = float(million_mau.group(1))
        if val >= 100:
            parts.append(f"月活{val / 100:.1f}亿")
        else:
            parts.append(f"月活{val * 100:.0f}万")
    if pct_val:
        parts.append(f"{pct_val.group(1)}%（{pct_val.group(2)}）")
    if topN_share:
        parts.append(f"头部集中度高")

    # Extract relevant Chinese geography
    if "China" in text or "CN" in text:
        geo = "中国"
    elif "Global" in text:
        geo = "全球"
    else:
        geo = ""

    # Extract period
    period_match = re.search(r'(20\d{2})', text)
    period = period_match.group(1) if period_match else ""

    if parts:
        summary = "；".join(parts)
        if period:
            summary = f"{period}，{geo}，" + summary if geo else f"{period}，" + summary
        return summary  # Return clean summary without raw evidence ID

    # Fallback: generate a brief Chinese label based on claim_type
    ct = str(ev.get("claim_type", ""))
    ct_cn = {
        "market_size": "市场规模数据", "market_status": "市场现状描述",
        "user_scale": "用户规模数据", "growth": "增长率数据",
        "competitive_landscape": "竞争格局分析", "political": "政策环境信息",
        "economic": "经济环境信息", "social": "社会环境信息",
        "technological": "技术环境信息", "methodology": "方法论说明",
    }
    label = ct_cn.get(ct, "市场证据")
    return label  # Return clean label without raw evidence ID


def _fmt_metric(ev, default="暂无可靠数据"):
    """Format evidence as natural language. Never returns raw machine units or English text."""
    val = ev.get("value") or ev.get("value_text", "")
    if not val or str(val).strip() in ("None", "null", ""):
        return default

    # If value_text is raw English/markdown (not a simple value), summarize it
    val_str = str(val).strip()
    if _is_raw_english_text(val_str) or len(val_str) > 100:
        return _summarize_evidence(ev)

    unit = str(ev.get("unit", ""))
    geo = ev.get("geography", "")
    period = ev.get("period_start", ev.get("point_in_time", ""))
    parts = []
    if period:
        parts.append(str(period)[:10])
    if geo and geo != "global":
        geo_labels = {"CN": "中国", "US": "美国", "JP": "日本", "EU": "欧盟",
                      "中国大陆": "中国", "全球": "全球"}
        parts.append(geo_labels.get(geo, geo))
    parts.append(_fmt_unit(val, unit))
    return "，".join(p for p in parts if p) if parts else str(val)


def build_view_model(stage_data: dict) -> ReportViewModel:
    """Build unified view model from all upstream stage data."""
    vm = ReportViewModel()
    vm.is_test_run = stage_data.get("is_test", True)
    vm.generated_at = datetime.now().isoformat()
    vm.product_concept = stage_data.get("product_concept", "未指定品类")

    # Stage 8 dependency
    vm.s8_formal_complete = stage_data.get("s8_formal_complete", False)
    vm.s8_not_for_final = stage_data.get("s8_not_for_final", True)
    vm.s8_garbled_verified = stage_data.get("s8_garbled_verified", 0)
    vm.s8_pest_independent = stage_data.get("s8_pest_independent", 0)

    # Stage 4
    s4 = stage_data.get("s4", {})
    vm.stage4_summary = s4
    vm.candidate_count = len(stage_data.get("candidate_pool", []))
    vm.reviewed_competitor_count = s4.get("human_reviewed_count", 0)
    vm.pending_competitor_count = s4.get("pending_human_review_count", 0)

    # Candidate pool + ensure core competitors are in it
    vm.candidate_pool = list(stage_data.get("candidate_pool", []))
    vm.core_selection = stage_data.get("core_selection", [])
    vm.core_competitor_count = len(vm.core_selection)
    pool_ids = {c.get("competitor_id", "") for c in vm.candidate_pool}
    for c in vm.core_selection:
        cid = c.get("competitor_id", "")
        if cid and cid not in pool_ids:
            vm.candidate_pool.append({**c, "selection_source": "human_confirmed", "added_by_human": True})
            pool_ids.add(cid)
    vm.candidate_count = len(vm.candidate_pool)

    # Stage 5
    vm.competitor_data = stage_data.get("competitor_data", [])

    # Stage 6
    vm.classifications = stage_data.get("classifications", [])

    # Stage 7
    vm.core_selection = stage_data.get("core_selection", [])
    vm.core_competitor_count = len(vm.core_selection)

    # Stage 8
    vm.market_scope = stage_data.get("market_scope", {})
    vm.market_evidence = stage_data.get("market_evidence", [])
    vm.data_gaps = stage_data.get("data_gaps", {})

    # ── PEST analysis: ensure four independent dimensions ──
    raw_pest = stage_data.get("pest_analysis", [])
    raw_evidence = stage_data.get("market_evidence", [])
    vm.pest_analysis = _normalize_pest(raw_pest, market_evidence=raw_evidence)

    vm.competitive_landscape = stage_data.get("competitive_landscape", {})

    # Stage 9
    raw_analyses = stage_data.get("core_analyses", [])
    vm.core_analyses = _normalize_core_analyses(raw_analyses)

    # ── v4: Extract stage 9 profiles (fact/inference/hypothesis counts) ──
    _populate_s9_fields(vm, raw_analyses, stage_data)

    if not vm.data_gaps:
        vm.data_gaps = stage_data.get("data_gaps", {})
    vm.data_gap_count = vm.data_gaps.get("gap_instance_count", vm.data_gaps.get("unique_gap_field_count", 0))

    # Claims
    vm.claims = stage_data.get("claims", [])

    # Sources
    vm.sources = stage_data.get("sources", [])
    vm.source_count = len(vm.sources)

    # Counts
    vm.market_claim_count = len(vm.market_evidence)
    vm.verified_fact_count = sum(1 for c in vm.claims if c.get("fact_or_inference") == "verified_fact")
    vm.inference_count = sum(1 for c in vm.claims if c.get("fact_or_inference") == "analysis_inference")
    vm.limitations = [
        "本报告基于测试数据生成，不可用于正式商业决策",
        "下载量、DAU、MAU、融资数据缺失",
        "用户画像数据为推断或未知",
    ]

    # ── v4: Populate core competitor profiles for display ──
    vm.core_competitor_profiles = [
        a for a in vm.core_analyses
        if a.get("app_name") and (
            a.get("product_positioning") or a.get("facts") or a.get("inferences")
        )
    ]

    # ── v4: Derive report status ──
    vm.report_status = _derive_report_status(vm)

    return vm


def _populate_s9_fields(vm: ReportViewModel, raw_analyses: list[dict], stage_data: dict) -> None:
    """Extract stage 9 v4 fields: facts, inferences, hypotheses, decision implications."""
    vm.s9_fact_count = 0
    vm.s9_inference_count = 0
    vm.s9_hypothesis_count = 0
    vm.s9_decision_implications = 0

    for a in raw_analyses:
        vm.s9_fact_count += a.get("fact_count", 0)
        vm.s9_inference_count += a.get("inference_count", 0)
        vm.s9_hypothesis_count += a.get("hypothesis_count", 0)
        vm.s9_decision_implications += len(a.get("decision_implications", []) or [])

    # Check if stage 9 used LLM
    for a in raw_analyses:
        if a.get("analysis_source") == "llm":
            vm.analysis_source = "llm"
            break

    vm.s9_complete = len(raw_analyses) > 0

    # Comparison dimensions from stage 9
    vm.s9_comparison_dimension_count = stage_data.get("s9_comparison_dimension_count", 0)

    # Decision implications
    for a in raw_analyses:
        for di in (a.get("decision_implications", []) or []):
            if di:
                vm.product_recommendations.append({"recommendation": str(di), "source": a.get("app_name", "")})


def _derive_report_status(vm: ReportViewModel) -> str:
    """Derive report status: formal only if all conditions met."""
    if vm.is_test_run:
        return "draft"
    if not vm.s8_formal_complete:
        return "draft"
    if not vm.s9_complete:
        return "draft"
    if vm.core_competitor_count < 1:
        return "draft"
    if not vm.llm_written and vm.analysis_source != "llm":
        return "draft"
    return "formal"


def _normalize_pest(raw_pest: list, market_evidence: list | None = None) -> list[dict]:
    """Ensure PEST has exactly 4 independent dimensions: political, economic, social, technological.

    Fixes:
    - Detects when all content is crammed into one dimension
    - Splits composite facts containing multiple PEST dimensions
    - Ensures each dimension has its own verified_facts, unknowns, analysis, opportunities, risks
    - Each fact preserves its evidence_ids across ALL relevant dimensions
    - Evidence_ids can be shared across dimensions (same evidence → multiple dimensions)
    - Facts, analysis, assumptions, opportunities, risks, unknowns are separate categories
    - When market_evidence is provided, uses FULL evidence_snippet text
      (not truncated PEST facts) for dimension detection
    """
    import re
    EXPECTED_DIMENSIONS = ["political", "economic", "social", "technological"]

    # Build evidence lookup: evidence_id → full evidence snippet
    evidence_lookup: dict[str, str] = {}
    if market_evidence:
        for ev in market_evidence:
            eid = ev.get("evidence_id", "")
            snippet = ev.get("evidence_snippet", "")
            if eid and snippet:
                snippet_str = str(snippet)
                # Skip raw dict representations — they are not real text snippets
                if snippet_str.startswith("{") or "'metric_name'" in snippet_str:
                    continue
                evidence_lookup[str(eid)] = snippet_str

    # Dimension boundary detection patterns
    DIM_BOUNDARY_PATTERNS = {
        "political": re.compile(r'\b[pP]olitical\s*:'),
        "economic": re.compile(r'\b[eE]conomic\s*:'),
        "social": re.compile(r'\b[sS]ocial\s*:'),
        "technological": re.compile(r'\b[Tt]echnolog(?:ical|y)\s*:'),
    }

    # Dimension content keywords (for splitting composite facts)
    # Only specific multi-character keywords to avoid false matches.
    # Short strings like "ai", "ar", "vr" are excluded because they
    # falsely match common words (market, domain, etc.).
    DIM_KEYWORDS = {
        "political": ["regulation", "policy", "government", "regulatory", "compliance",
                       "license", "censorship", "political", "content regulation"],
        "economic": ["economic", "revenue", "market size", "gdp", "growth rate",
                      "spending", "investment", "funding", "capital", "monetization",
                      "trillion", "billion", "million", "cny", "usd", "rmb", "yuan"],
        "social": ["social", "demographic", "user behavior", "penetration", "engagement",
                    "consumer", "lifestyle", "education", "culture", "trend", "population",
                    "age group", "mau", "dau", "monthly active", "daily active"],
        "technological": ["technolog", "artificial intelligence", "algorithm",
                           "infrastructure", "digital transformation", "cloud computing",
                           "big data", "machine learning", "recommendation system",
                           "deep learning", "neural network", "computer vision",
                           "automation", "5g network", "blockchain", "edge computing"],
    }

    # Fast pre-check for short-but-safe tech keywords using regex word boundaries
    _TECH_WORD_BOUNDARY_PATTERNS = [
        re.compile(r'\bAI\b', re.IGNORECASE),
        re.compile(r'\bAR\b', re.IGNORECASE),
        re.compile(r'\bVR\b', re.IGNORECASE),
        re.compile(r'\bIoT\b', re.IGNORECASE),
        re.compile(r'\bNLP\b', re.IGNORECASE),
        re.compile(r'\b5G\b'),
    ]

    def _split_composite_fact(fact: str) -> dict[str, str]:
        """Split a composite PEST fact string into per-dimension fragments.

        Returns dict mapping dimension -> extracted content for that dimension.
        """
        import re
        fragments = {dim: "" for dim in EXPECTED_DIMENSIONS}
        fact_str = str(fact).strip()

        # Find all dimension boundary positions
        boundaries = []
        for dim, pattern in DIM_BOUNDARY_PATTERNS.items():
            for m in pattern.finditer(fact_str):
                boundaries.append((m.start(), dim))
        boundaries.sort()

        # ── Always run keyword matching as supplement ──
        # This catches dimensions that are present in the text but lack
        # explicit "Dimension:" markers (e.g., "AI technology" without
        # a "Technological:" header).
        fact_lower = fact_str.lower()
        kw_matched_dims = set()
        for dim in EXPECTED_DIMENSIONS:
            if any(kw in fact_lower for kw in DIM_KEYWORDS[dim]):
                kw_matched_dims.add(dim)
        # Supplement technological detection with word-boundary patterns
        # (avoids false matches like "ar" in "market")
        if "technological" not in kw_matched_dims:
            for pat in _TECH_WORD_BOUNDARY_PATTERNS:
                if pat.search(fact_str):
                    kw_matched_dims.add("technological")
                    break

        if len(boundaries) <= 1:
            # Single dimension or no explicit boundaries — use keyword matching
            if kw_matched_dims:
                for dim in kw_matched_dims:
                    fragments[dim] = fact_str
            else:
                fragments["political"] = fact_str  # fallback
            return fragments

        # Multiple boundaries found — extract per-dimension content
        for i, (pos, dim) in enumerate(boundaries):
            start = pos
            end = boundaries[i + 1][0] if i + 1 < len(boundaries) else len(fact_str)
            content = fact_str[start:end].strip()
            # Strip the dimension label prefix
            content = DIM_BOUNDARY_PATTERNS[dim].sub('', content, count=1).strip()
            # Remove trailing separators
            content = re.sub(r'\s*[-–—•*]+\s*$', '', content).strip()
            # Remove trailing truncated dimension markers (e.g., "Soc", "Tec", "Eco")
            for other_dim in EXPECTED_DIMENSIONS:
                for trunc_len in (3, 4):
                    trunc = other_dim.capitalize()[:trunc_len]
                    if len(trunc) >= 3 and content.rstrip().endswith(trunc):
                        content = content.rstrip()[:-len(trunc)].rstrip()
            if content:
                fragments[dim] = content

        # ── Supplement: keyword-matched dimensions without explicit markers ──
        # If the text mentions technological/social/economic content but lacks
        # an explicit "Technological:" (etc.) marker, assign the full fact.
        boundary_dims = {b[1] for b in boundaries}
        for dim in kw_matched_dims - boundary_dims:
            fragments[dim] = fact_str

        return fragments

    if not raw_pest:
        return [_make_empty_pest_dim(d) for d in EXPECTED_DIMENSIONS]

    # ── Collect facts and evidence_ids PER DIMENSION ──
    # Fix: each dimension maintains its OWN evidence_id set, not a shared global set
    dim_evidence_ids: dict[str, set] = {dim: set() for dim in EXPECTED_DIMENSIONS}
    source_facts = {dim: [] for dim in EXPECTED_DIMENSIONS}  # facts that map to each dim
    existing_analyses = {dim: {} for dim in EXPECTED_DIMENSIONS}
    existing_unknowns = {dim: [] for dim in EXPECTED_DIMENSIONS}

    for p in raw_pest:
        d = p if isinstance(p, dict) else (p.to_dict() if hasattr(p, 'to_dict') else {})
        dim_name = (d.get("dimension", "") or "").lower()
        facts = d.get("verified_facts", [])
        eids = d.get("evidence_ids", [])

        # Collect evidence IDs PER dimension (not globally)
        if dim_name in EXPECTED_DIMENSIONS:
            for eid in eids:
                if eid:
                    dim_evidence_ids[dim_name].add(str(eid))

            # Collect analysis data per existing dimension
            existing_analyses[dim_name] = {
                "analysis": d.get("analysis", ""),
                "opportunity_signal": d.get("opportunity_signal", ""),
                "risk_signal": d.get("risk_signal", ""),
                "assumptions": d.get("assumptions", []),
                "confidence": d.get("confidence", 0.0),
                "source_ids": d.get("source_ids", []),
            }
            existing_unknowns[dim_name] = d.get("unknowns", [])
        else:
            # Unknown dimension — still collect evidence IDs but don't assign
            # them to any specific known dimension
            pass

        # Process each fact — it may contain content for multiple dimensions
        # Also supplement with FULL evidence snippets (not truncated PEST facts)
        for fact in facts:
            if not fact or not str(fact).strip():
                continue
            split = _split_composite_fact(fact)
            for dim in EXPECTED_DIMENSIONS:
                if split.get(dim):
                    source_facts[dim].append(split[dim])
                    # Track which dimension this evidence applies to
                    for eid in eids:
                        if eid:
                            dim_evidence_ids[dim].add(str(eid))

        # Supplement: use FULL evidence snippets for dimensions that still lack facts
        # This fixes the case where PEST analysis has truncated fact text
        # but the market evidence has the complete text with all 4 dimensions
        if evidence_lookup and any(not source_facts[d] for d in EXPECTED_DIMENSIONS):
            for eid, full_snippet in evidence_lookup.items():
                if not full_snippet or not str(full_snippet).strip():
                    continue
                # Check if this evidence text contains dimension markers or keywords
                split = _split_composite_fact(full_snippet)
                for dim in EXPECTED_DIMENSIONS:
                    if not source_facts[dim] and split.get(dim):
                        source_facts[dim].append(split[dim])
                        # Track this evidence for this dimension
                        dim_evidence_ids[dim].add(eid)

    # ── Build final 4 dimensions ──
    result = []
    for dim in EXPECTED_DIMENSIONS:
        facts = source_facts.get(dim, [])
        existing = existing_analyses.get(dim, {})

        # Clean facts: strip markdown
        cleaned_facts = []
        for f in facts:
            cf = strip_markdown(str(f)).strip()
            # Remove empty/trivial facts
            if cf and len(cf) > 5 and cf.lower() not in ("none", "null", "暂无可靠数据"):
                # Avoid duplicating the dimension prefix in the fact
                prefix_pattern = re.compile(r'^[pP]olitical\s*:|^[eE]conomic\s*:|^[sS]ocial\s*:|^[Tt]echnolog(?:ical|y)\s*:')
                cf = prefix_pattern.sub('', cf, count=1).strip()
                if cf:
                    cleaned_facts.append(cf)

        unknowns = existing_unknowns.get(dim, [])
        # If we now have facts (from split), remove stale "no evidence" unknowns
        if cleaned_facts:
            unknowns = [
                u for u in unknowns
                if "no verified evidence" not in str(u).lower()
                and "no tech data" not in str(u).lower()
                and "no economic data" not in str(u).lower()
                and "no social data" not in str(u).lower()
                and "no political data" not in str(u).lower()
            ]
        else:
            if f"No verified evidence for {dim} dimension" not in str(unknowns):
                unknowns.append(f"No verified evidence for {dim} dimension")

        # Build enriched analysis structure
        raw_analysis = existing.get("analysis", "")
        # Detect if analysis is just a mechanical summary (not a real analysis judgment)
        is_mechanical = (
            not raw_analysis
            or raw_analysis.strip() in ("", "null", "None")
            or raw_analysis.strip().startswith("Based on")
            or raw_analysis.strip().startswith("Based on verified evidence")
        )
        analysis_judgment = "" if is_mechanical else raw_analysis
        if not analysis_judgment:
            analysis_judgment = "证据不足，暂不形成确定性判断" if not cleaned_facts else "基于已验证事实，暂不形成额外分析判断"

        # Build opportunity signals
        raw_opp = existing.get("opportunity_signal", "")
        opportunity_signals = [raw_opp] if raw_opp and raw_opp.strip() and raw_opp.strip() not in ("", "null", "None") else []
        if not opportunity_signals:
            opportunity_signals = ["暂无已验证信号"]

        # Build risk signals
        raw_risk = existing.get("risk_signal", "")
        risk_signals = [raw_risk] if raw_risk and raw_risk.strip() and raw_risk.strip() not in ("", "null", "None") else []
        if not risk_signals:
            risk_signals = ["暂无已验证信号"]

        # Build unknowns
        if not unknowns:
            unknowns = ["暂无待验证项"]

        result.append({
            "dimension": dim,
            "verified_facts": cleaned_facts,
            "evidence_ids": sorted(dim_evidence_ids.get(dim, set())) if cleaned_facts else [],
            "analysis": existing.get("analysis", ""),  # Keep legacy field for compatibility
            "analysis_judgment": analysis_judgment,
            "opportunity_signal": existing.get("opportunity_signal", ""),  # Legacy
            "opportunity_signals": opportunity_signals,
            "risk_signal": existing.get("risk_signal", ""),  # Legacy
            "risk_signals": risk_signals,
            "assumptions": existing.get("assumptions", []),
            "confidence": existing.get("confidence", 0.0),
            "unknowns": unknowns,
            "source_ids": existing.get("source_ids", []),
        })

    return result


def _clean_pest_dimension(d: dict, dim_name: str) -> dict:
    """Clean a single PEST dimension entry ensuring proper structure."""
    return {
        "dimension": dim_name,
        "verified_facts": d.get("verified_facts", []),
        "evidence_ids": d.get("evidence_ids", []),
        "analysis": d.get("analysis", ""),
        "analysis_judgment": d.get("analysis_judgment", d.get("analysis", "")),
        "opportunity_signal": d.get("opportunity_signal", ""),
        "opportunity_signals": d.get("opportunity_signals", [d.get("opportunity_signal", "")] if d.get("opportunity_signal") else []),
        "risk_signal": d.get("risk_signal", ""),
        "risk_signals": d.get("risk_signals", [d.get("risk_signal", "")] if d.get("risk_signal") else []),
        "assumptions": d.get("assumptions", []),
        "confidence": d.get("confidence", 0.0),
        "unknowns": d.get("unknowns", []),
        "source_ids": d.get("source_ids", []),
    }


def _make_empty_pest_dim(dim_name: str) -> dict:
    """Create an empty PEST dimension entry with enriched structure."""
    return {
        "dimension": dim_name,
        "verified_facts": [],
        "evidence_ids": [],
        "analysis": "",
        "analysis_judgment": "证据不足，暂不形成确定性判断",
        "opportunity_signal": "",
        "opportunity_signals": ["暂无已验证信号"],
        "risk_signal": "",
        "risk_signals": ["暂无已验证信号"],
        "assumptions": [],
        "confidence": 0.0,
        "unknowns": ["暂无待验证项"],
        "source_ids": [],
    }


def sanitize_body_text(text: str) -> str:
    """Remove test fixture artifacts and internal markers from body text.

    Strips:
    - acceptance_test_fixture_only=true
    - Page N: prefixes
    - ACCEPTANCE TEST FIXTURE ONLY (from body, not banner)
    - Raw internal field markers
    - Truncated English evidence that reads poorly as Chinese report body

    Does NOT strip: the red warning banner (handled separately).
    """
    import re
    if not text or not isinstance(text, str):
        return text or ""

    t = text.strip()

    # Remove acceptance_test_fixture_only=true (case insensitive)
    t = re.sub(r'acceptance_test_fixture_only\s*=\s*true', '', t, flags=re.IGNORECASE)

    # Remove "ACCEPTANCE TEST FIXTURE ONLY" from body text
    # (keep the banner which is added explicitly via the red warning)
    t = re.sub(r'ACCEPTANCE\s+TEST\s+FIXTURE\s+ONLY\s*[-—–]*\s*', '', t, flags=re.IGNORECASE)

    # Remove "Page N:" or "Page N —" prefixes
    t = re.sub(r'^Page\s+\d+\s*[:：—–-]\s*', '', t, flags=re.IGNORECASE)
    t = re.sub(r'\s+Page\s+\d+\s*[:：—–-]\s*', ' ', t, flags=re.IGNORECASE)

    # Remove "Source: XXX" and "Methodology: XXX" patterns (these belong in footnotes)
    # But KEEP them if they are in a dedicated source section
    t = re.sub(r'\s*[-–—•]\s*Source:\s*[^.,;]+[.,;]?\s*', ' ', t, flags=re.IGNORECASE)
    t = re.sub(r'\s*[-–—•]\s*Methodology:\s*[^.,;]+[.,;]?\s*', ' ', t, flags=re.IGNORECASE)

    # Remove acceptance_test_fixture from labels
    t = re.sub(r'acceptance_test_fixture', '', t, flags=re.IGNORECASE)

    # Clean up multiple spaces
    t = re.sub(r'\s{2,}', ' ', t)

    # Clean up orphan punctuation
    t = re.sub(r'^\s*[-–—•]\s*$', '', t)
    t = re.sub(r'^\s*[-–—•]\s+', '', t)

    return t.strip()


def _normalize_core_analyses(raw_analyses: list) -> list[dict]:
    """Normalize core competitor analyses: enforce status invariants and fix empty values."""
    if not raw_analyses:
        return []

    normalized = []
    for a in raw_analyses:
        if not isinstance(a, dict):
            continue
        ana = dict(a)
        fields = ana.get("fields", {})
        normalized_fields = {}
        for fn, f in (fields or {}).items():
            if isinstance(f, dict):
                normalized_fields[fn] = enforce_status_invariant(f)
            else:
                normalized_fields[fn] = f
        ana["fields"] = normalized_fields

        # Recalculate data_gaps after normalization
        gaps = []
        for fn, f in normalized_fields.items():
            if isinstance(f, dict):
                if f.get("data_gap") or _is_empty_value(f.get("value")):
                    gaps.append(fn)
        ana["data_gaps"] = gaps
        normalized.append(ana)

    return normalized
