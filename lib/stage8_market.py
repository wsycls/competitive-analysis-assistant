"""
Stage 8: Market analysis engine — scope definition, evidence model, PEST, competitive landscape.

Market evidence model with strict comparability rules.
Never fabricates data. All claims must reference source evidence.
"""
from __future__ import annotations

import hashlib, json, os, uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

# ================================================================
# Market Scope
# ================================================================

@dataclass
class MarketScope:
    primary_market: str = ""
    adjacent_markets: list[str] = field(default_factory=list)
    geography: str = "CN"
    analysis_period: str = ""
    platform_scope: str = ""
    target_population: str = ""
    inclusion_criteria: list[str] = field(default_factory=list)
    exclusion_criteria: list[str] = field(default_factory=list)
    market_size_definition: str = ""
    user_scale_definition: str = ""
    tam_definition: str = ""
    sam_definition: str = ""
    som_definition: str = ""
    ambiguities: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    confirmed: bool = False
    confirmed_at: str = ""
    confirmed_by: str = ""

    def to_dict(self) -> dict:
        return {
            "primary_market": self.primary_market,
            "adjacent_markets": self.adjacent_markets,
            "geography": self.geography,
            "analysis_period": self.analysis_period,
            "platform_scope": self.platform_scope,
            "target_population": self.target_population,
            "inclusion_criteria": self.inclusion_criteria,
            "exclusion_criteria": self.exclusion_criteria,
            "market_size_definition": self.market_size_definition,
            "user_scale_definition": self.user_scale_definition,
            "tam_definition": self.tam_definition,
            "sam_definition": self.sam_definition,
            "som_definition": self.som_definition,
            "ambiguities": self.ambiguities,
            "assumptions": self.assumptions,
            "confirmed": self.confirmed,
            "confirmed_at": self.confirmed_at,
            "confirmed_by": self.confirmed_by,
        }


def propose_market_scope(brief: dict, core_competitors: list, classifications: dict) -> MarketScope:
    """Generate market scope proposal from product concept and competitor data."""
    cat = str(brief.get("category", "")).lower()
    features = brief.get("core_features", [])
    if isinstance(features, dict): features = features.get("value", []) or []
    users = brief.get("target_users", [])
    if isinstance(users, dict): users = users.get("value", []) or []

    scope = MarketScope()
    scope.primary_market = _infer_primary_market(cat, features)
    scope.adjacent_markets = _infer_adjacent_markets(cat, features)
    scope.geography = "CN"
    scope.analysis_period = f"{datetime.now().year - 1}-{datetime.now().year}"
    scope.platform_scope = "iOS + Android"
    scope.target_population = ", ".join(str(u) for u in users) if users else "待确认"
    scope.inclusion_criteria = [f"产品属于{scope.primary_market}品类", "在中国区App Store或主要Android商店上架"]
    scope.exclusion_criteria = ["纯工具类产品（无内容消费或社交属性）", "已停止运营超过6个月的产品"]
    scope.market_size_definition = "行业年度营收规模（人民币）"
    scope.user_scale_definition = "月活跃用户数（MAU）"
    scope.tam_definition = f"中国{scope.primary_market}市场总用户规模"
    scope.sam_definition = f"中国{scope.primary_market}移动端用户规模"
    scope.som_definition = f"基于阶段7核心竞品覆盖范围的{scope.primary_market}细分市场"
    scope.ambiguities = ["市场规模数据需从第三方行业报告获取", "用户规模定义需明确口径"]
    scope.assumptions = ["移动端为主要交互平台", "用户规模参照行业通用MAU口径"]
    return scope


def _infer_primary_market(cat, features) -> str:
    text = (cat + " " + " ".join(str(f) for f in (features or []))).lower()
    if "短视频" in text: return "短视频社交市场"
    if "音乐" in text: return "在线音乐流媒体市场"
    if "游戏" in text: return "移动游戏市场"
    if "教育" in text: return "在线教育市场"
    if "健身" in text: return "数字健身市场"
    if "记账" in text or "理财" in text: return "个人财务管理市场"
    if "电商" in text or "购物" in text: return "移动电商市场"
    if "社交" in text: return "移动社交市场"
    return "移动互联网市场"


def _infer_adjacent_markets(cat, features) -> list[str]:
    text = (cat + " " + " ".join(str(f) for f in (features or []))).lower()
    adj = []
    if "短视频" in text:
        adj = ["直播市场", "内容创作工具市场", "移动广告市场", "视频编辑工具市场"]
    elif "音乐" in text:
        adj = ["播客市场", "直播市场", "K歌市场"]
    elif "社交" in text:
        adj = ["即时通讯市场", "内容社区市场", "直播市场"]
    return adj


# ================================================================
# Market Evidence
# ================================================================

@dataclass
class MarketEvidence:
    evidence_id: str = ""
    source_id: str = ""
    # ── RAG linkage ──
    chunk_id: str = ""             # stable chunk identifier in RAG index
    page_number: int = 0           # page number (1-indexed) in source document
    exact_quote: str = ""          # verbatim text from source
    claim_text: str = ""           # human-readable claim derived from quote
    # ── Classification ──
    claim_type: str = ""  # market_status, market_size, user_scale, growth, trend, competitive_landscape, political, economic, social, technological
    metric_name: str = ""
    value: Optional[float] = None
    value_text: Optional[str] = None
    unit: str = ""
    currency: str = ""
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    point_in_time: Optional[str] = None
    geography: str = ""
    platform: str = ""
    target_population: str = ""
    market_scope: str = ""
    statistical_scope: str = ""
    sample_size: Optional[int] = None
    methodology: str = ""
    data_type: str = "unknown"  # reported, observed, estimated, calculated, inferred, unknown
    confidence: float = 0.5
    source_title: str = ""
    publisher: str = ""
    publication_date: str = ""
    source_url: str = ""
    locator: str = ""
    evidence_snippet: str = ""
    extraction_method: str = ""
    extracted_at: str = ""
    extraction_quality: str = ""  # good, partial, failed, requires_ocr
    quality_reason: str = ""       # why quality was set to this level
    requires_ocr: bool = False     # True when text extraction failed and OCR is needed
    # ── Verification fields ──
    relevance_score: float = 0.0          # 0.0-1.0 relevance to market scope
    verification_score: float = 0.0       # 0.0-1.0 verification confidence
    verification_status: str = "extracted"  # extracted | filtered_out | auto_verified | auto_rejected | needs_human_review | extraction_failed
    verification_reasons: list[str] = field(default_factory=list)
    review_source: str = ""               # auto | human | llm
    market_scope_relevance: bool = False   # relevant to confirmed market scope
    competitor_relevance: bool = False     # relevant to core competitors
    extraction_quality_details: dict = field(default_factory=dict)  # detailed quality metrics
    # ── Review ──
    needs_review: bool = True
    review_status: str = "pending"  # pending, accepted, rejected, revised
    notes: str = ""

    def __post_init__(self):
        if not self.evidence_id:
            self.evidence_id = f"evid-{uuid.uuid4().hex[:10]}"
        if not self.extracted_at:
            self.extracted_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "evidence_id": self.evidence_id, "source_id": self.source_id,
            "chunk_id": self.chunk_id, "page_number": self.page_number,
            "exact_quote": self.exact_quote, "claim_text": self.claim_text,
            "claim_type": self.claim_type, "metric_name": self.metric_name,
            "value": self.value, "value_text": self.value_text,
            "unit": self.unit, "currency": self.currency,
            "period_start": self.period_start, "period_end": self.period_end,
            "point_in_time": self.point_in_time, "geography": self.geography,
            "platform": self.platform, "target_population": self.target_population,
            "market_scope": self.market_scope, "statistical_scope": self.statistical_scope,
            "sample_size": self.sample_size, "methodology": self.methodology,
            "data_type": self.data_type, "confidence": self.confidence,
            "source_title": self.source_title, "publisher": self.publisher,
            "publication_date": self.publication_date, "source_url": self.source_url,
            "locator": self.locator, "evidence_snippet": self.evidence_snippet,
            "extraction_method": self.extraction_method, "extracted_at": self.extracted_at,
            "extraction_quality": self.extraction_quality, "quality_reason": self.quality_reason,
            "requires_ocr": self.requires_ocr,
            "relevance_score": self.relevance_score,
            "verification_score": self.verification_score,
            "verification_status": self.verification_status,
            "verification_reasons": self.verification_reasons,
            "review_source": self.review_source,
            "market_scope_relevance": self.market_scope_relevance,
            "competitor_relevance": self.competitor_relevance,
            "extraction_quality_details": self.extraction_quality_details,
            "needs_review": self.needs_review, "review_status": self.review_status,
            "notes": self.notes,
        }

    def comparability_key(self) -> str:
        """Generate comparability key for grouping compatible evidence."""
        parts = [self.metric_name or "", self.unit or "", self.currency or "",
                 self.geography or "", self.platform or "", self.target_population or "",
                 self.statistical_scope or ""]
        return "|".join(parts)


# ================================================================
# Market Claim
# ================================================================

@dataclass
class MarketClaim:
    claim_id: str = ""
    claim: str = ""
    claim_type: str = ""
    evidence_ids: list[str] = field(default_factory=list)
    source_ids: list[str] = field(default_factory=list)
    confidence: float = 0.5
    fact_or_inference: str = "unknown"  # verified_fact, calculated_result, analysis_inference, hypothesis, unknown
    analysis_method: str = ""
    limitations: list[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.claim_id: self.claim_id = f"claim-{uuid.uuid4().hex[:10]}"

    def to_dict(self) -> dict:
        return {
            "claim_id": self.claim_id, "claim": self.claim,
            "claim_type": self.claim_type,
            "evidence_ids": self.evidence_ids, "source_ids": self.source_ids,
            "confidence": self.confidence, "fact_or_inference": self.fact_or_inference,
            "analysis_method": self.analysis_method, "limitations": self.limitations,
        }


# ================================================================
# PEST Analysis
# ================================================================

@dataclass
class PESTEntry:
    dimension: str  # political, economic, social, technological
    verified_facts: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    analysis: str = ""
    opportunity_signal: str = ""
    risk_signal: str = ""
    assumptions: list[str] = field(default_factory=list)
    confidence: float = 0.5
    unknowns: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "dimension": self.dimension,
            "verified_facts": self.verified_facts,
            "evidence_ids": self.evidence_ids,
            "analysis": self.analysis,
            "opportunity_signal": self.opportunity_signal,
            "risk_signal": self.risk_signal,
            "assumptions": self.assumptions,
            "confidence": self.confidence,
            "unknowns": self.unknowns,
        }


# ================================================================
# Source Manifest Entry
# ================================================================

@dataclass
class SourceEntry:
    source_id: str = ""
    original_filename: str = ""
    stored_filename: str = ""
    source_type: str = "user_uploaded"
    file_size: int = 0
    sha256: str = ""
    encoding: str = ""
    page_count: int = 0
    sheet_names: list[str] = field(default_factory=list)
    imported_at: str = ""
    report_name: str = ""
    publisher: str = ""
    publication_date: str = ""
    source_url: str = ""
    requires_ocr: bool = False
    notes: str = ""

    def __post_init__(self):
        if not self.source_id: self.source_id = f"src-{uuid.uuid4().hex[:10]}"
        if not self.imported_at: self.imported_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "source_id": self.source_id, "original_filename": self.original_filename,
            "stored_filename": self.stored_filename, "source_type": self.source_type,
            "file_size": self.file_size, "sha256": self.sha256, "encoding": self.encoding,
            "page_count": self.page_count, "sheet_names": self.sheet_names,
            "imported_at": self.imported_at, "report_name": self.report_name,
            "publisher": self.publisher, "publication_date": self.publication_date,
            "source_url": self.source_url, "requires_ocr": self.requires_ocr,
            "notes": self.notes,
        }


# ================================================================
# Growth calculation
# ================================================================

def calc_cagr(start_value: float, end_value: float, start_year: int, end_year: int) -> dict:
    """Calculate CAGR. Returns None if inputs invalid."""
    years = end_year - start_year
    if years <= 0 or start_value <= 0 or end_value <= 0:
        return {"result": None, "error": "invalid_inputs"}
    cagr = ((end_value / start_value) ** (1.0 / years) - 1.0) * 100
    return {
        "result": round(cagr, 2),
        "start_value": start_value, "end_value": end_value,
        "start_year": start_year, "end_year": end_year,
        "number_of_years": years,
        "formula": f"(({end_value}/{start_value})^(1/{years})-1)*100",
    }
