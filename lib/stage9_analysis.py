"""
Stage 9: Core competitor deep analysis engine (v4).

Supports four analysis conclusion types:
  1. fact       — directly supported by structured data or source materials
  2. inference  — derived from facts with explicit reasoning
  3. hypothesis — limited evidence but important for product decisions
  4. unknown    — NOT a body conclusion; only goes into critical_data_gaps

Constrained inference rules:
  - At least 2 mutually-supporting pieces of evidence, OR
  - 1 high-confidence direct competitor fact + 1 related market fact, OR
  - 1 structured product fact + clear industry mechanism reasoning

Every inference must form: evidence → reasoning → conclusion → product implication

Never fabricates data. All claims must reference evidence/observation IDs.
Missing data → not output (unless critical decision variable → critical_data_gaps).
"""
from __future__ import annotations
import hashlib, json, os, uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

VALID_STATUS = {"verified", "inferred", "hypothesis", "unknown"}
VALID_FACT_TYPES = {"fact", "inference", "hypothesis", "unknown"}


# ═══════════════════════════════════════════════════════════════
# Analysis output types (v4)
# ═══════════════════════════════════════════════════════════════

@dataclass
class AnalysisFact:
    """A fact directly supported by structured data or source materials.

    Required fields: claim, evidence_ids, source_ids, confidence, fact_type.
    """
    claim: str
    evidence_ids: list[str] = field(default_factory=list)
    source_ids: list[str] = field(default_factory=list)
    confidence: float = 0.0
    fact_type: str = "fact"
    claim_id: str = ""
    competitor_id: str = ""

    def __post_init__(self):
        if not self.claim_id:
            self.claim_id = f"fact-{uuid.uuid4().hex[:10]}"

    def to_dict(self) -> dict:
        return {
            "claim_id": self.claim_id,
            "competitor_id": self.competitor_id,
            "claim": self.claim,
            "fact_type": self.fact_type,
            "confidence": self.confidence,
            "evidence_ids": self.evidence_ids,
            "source_ids": self.source_ids,
        }


@dataclass
class AnalysisInference:
    """An inference derived from facts with explicit reasoning.

    Required: claim, based_on_claim_ids or evidence_ids, reasoning,
              confidence, decision_implication.
    """
    claim: str
    based_on_claim_ids: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    reasoning: str = ""
    confidence: float = 0.0
    decision_implication: str = ""
    inference_id: str = ""
    competitor_id: str = ""

    def __post_init__(self):
        if not self.inference_id:
            self.inference_id = f"inf-{uuid.uuid4().hex[:10]}"

    def to_dict(self) -> dict:
        return {
            "inference_id": self.inference_id,
            "competitor_id": self.competitor_id,
            "claim": self.claim,
            "based_on_claim_ids": self.based_on_claim_ids,
            "evidence_ids": self.evidence_ids,
            "reasoning": self.reasoning,
            "confidence": self.confidence,
            "decision_implication": self.decision_implication,
        }


@dataclass
class AnalysisHypothesis:
    """A hypothesis: limited evidence but important for product decisions.

    Required: hypothesis, basis, confidence, validation_method, decision_impact.
    """
    hypothesis: str
    basis: str = ""
    confidence: float = 0.0
    validation_method: str = ""
    decision_impact: str = ""
    hypothesis_id: str = ""
    competitor_id: str = ""

    def __post_init__(self):
        if not self.hypothesis_id:
            self.hypothesis_id = f"hyp-{uuid.uuid4().hex[:10]}"

    def to_dict(self) -> dict:
        return {
            "hypothesis_id": self.hypothesis_id,
            "competitor_id": self.competitor_id,
            "hypothesis": self.hypothesis,
            "basis": self.basis,
            "confidence": self.confidence,
            "validation_method": self.validation_method,
            "decision_impact": self.decision_impact,
        }


# ═══════════════════════════════════════════════════════════════
# Legacy types (maintained for backward compat)
# ═══════════════════════════════════════════════════════════════

@dataclass
class AnalysisField:
    """A single analysis field with full provenance. (Legacy, v3)"""
    field: str
    value: Optional[str] = None
    value_numeric: Optional[float] = None
    status: str = "unknown"
    data_type: str = "unknown"
    confidence: float = 0.0
    source_ids: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    observation_ids: list[str] = field(default_factory=list)
    basis: str = ""
    data_gap: bool = True

    def to_dict(self) -> dict:
        return {
            "field": self.field, "value": self.value, "value_numeric": self.value_numeric,
            "status": self.status, "data_type": self.data_type, "confidence": self.confidence,
            "source_ids": self.source_ids, "evidence_ids": self.evidence_ids,
            "observation_ids": self.observation_ids, "basis": self.basis, "data_gap": self.data_gap,
        }


@dataclass
class CompetitorAnalysis:
    """Deep analysis for one core competitor. (Legacy, v3)"""
    competitor_id: str
    app_name: str
    fields: dict[str, AnalysisField] = field(default_factory=dict)
    data_gaps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "competitor_id": self.competitor_id, "app_name": self.app_name,
            "fields": {k: v.to_dict() for k, v in self.fields.items()},
            "data_gaps": self.data_gaps,
        }


@dataclass
class ComparisonPoint:
    """One comparison dimension across competitors."""
    dimension: str
    values: dict[str, Optional[str]] = field(default_factory=dict)
    comparable: bool = True
    comparability_note: str = ""
    source_ids: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "dimension": self.dimension, "values": self.values,
            "comparable": self.comparable, "comparability_note": self.comparability_note,
            "source_ids": self.source_ids, "evidence_ids": self.evidence_ids,
        }


@dataclass
class CoreClaim:
    """A traceable claim for a core competitor. (v4 — fixed contract)

    Valid fields (as per contract):
      - competitor_id, claim, claim_type, claim_id, status, confidence,
        evidence_ids, observation_ids, source_ids, traceability_path

    FORBIDDEN fields (must NOT be passed):
      - app_name, field_name, value, data_type, basis
    """
    competitor_id: str
    claim: str = ""
    claim_type: str = ""
    claim_id: str = ""
    status: str = "unknown"
    confidence: float = 0.0
    evidence_ids: list[str] = field(default_factory=list)
    observation_ids: list[str] = field(default_factory=list)
    source_ids: list[str] = field(default_factory=list)
    traceability_path: str = ""

    def __post_init__(self):
        if not self.claim_id:
            self.claim_id = f"cclaim-{uuid.uuid4().hex[:10]}"

    def to_dict(self) -> dict:
        return {
            "claim_id": self.claim_id, "competitor_id": self.competitor_id,
            "claim": self.claim, "claim_type": self.claim_type,
            "status": self.status, "confidence": self.confidence,
            "evidence_ids": self.evidence_ids, "observation_ids": self.observation_ids,
            "source_ids": self.source_ids, "traceability_path": self.traceability_path,
        }


# ═══════════════════════════════════════════════════════════════
# v4 Competitor profile output
# ═══════════════════════════════════════════════════════════════

@dataclass
class CompetitorProfile:
    """Structured competitor profile output from stage 9 (v4).

    Contains facts, inferences, and hypotheses — not just verified/unknown.
    Missing fields are omitted, not filled with placeholder text.
    """
    competitor_id: str = ""
    app_name: str = ""
    app_id: str = ""
    platform: str = ""
    developer: str = ""

    # Profile dimensions — all optional, only populated when evidence exists
    product_positioning: Optional[str] = None
    target_audience: Optional[str] = None
    core_gameplay_loop: Optional[str] = None
    combat_or_interaction_system: Optional[str] = None
    content_structure: Optional[str] = None
    progression_system: Optional[str] = None
    monetization_model: Optional[str] = None
    social_or_community_model: Optional[str] = None
    strengths: list[str] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    player_pain_points: list[str] = field(default_factory=list)
    differentiation: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    transferable_lessons: list[str] = field(default_factory=list)
    avoidable_patterns: list[str] = field(default_factory=list)
    decision_implications: list[str] = field(default_factory=list)
    critical_data_gaps: list[str] = field(default_factory=list)
    confidence: float = 0.0
    assumptions: list[str] = field(default_factory=list)

    # Analysis metadata
    facts: list[AnalysisFact] = field(default_factory=list)
    inferences: list[AnalysisInference] = field(default_factory=list)
    hypotheses: list[AnalysisHypothesis] = field(default_factory=list)

    # Counts
    fact_count: int = 0
    inference_count: int = 0
    hypothesis_count: int = 0
    direct_evidence_count: int = 0
    analysis_source: str = "deterministic"
    schema_version: int = 1
    generated_at: str = ""

    def __post_init__(self):
        if not self.generated_at:
            self.generated_at = datetime.now().isoformat()
        self.fact_count = len(self.facts)
        self.inference_count = len(self.inferences)
        self.hypothesis_count = len(self.hypotheses)
        self.direct_evidence_count = sum(
            len(f.evidence_ids) for f in self.facts
        ) + sum(
            len(inf.evidence_ids) for inf in self.inferences
        )

    def has_any_content(self) -> bool:
        """Check if this profile has any meaningful content."""
        return bool(
            self.product_positioning or self.target_audience or
            self.core_gameplay_loop or self.monetization_model or
            self.strengths or self.weaknesses or
            self.facts or self.inferences
        )

    def to_dict(self) -> dict:
        return {
            "competitor_id": self.competitor_id,
            "app_name": self.app_name,
            "app_id": self.app_id,
            "platform": self.platform,
            "developer": self.developer,
            "product_positioning": self.product_positioning,
            "target_audience": self.target_audience,
            "core_gameplay_loop": self.core_gameplay_loop,
            "combat_or_interaction_system": self.combat_or_interaction_system,
            "content_structure": self.content_structure,
            "progression_system": self.progression_system,
            "monetization_model": self.monetization_model,
            "social_or_community_model": self.social_or_community_model,
            "strengths": self.strengths,
            "weaknesses": self.weaknesses,
            "player_pain_points": self.player_pain_points,
            "differentiation": self.differentiation,
            "risks": self.risks,
            "transferable_lessons": self.transferable_lessons,
            "avoidable_patterns": self.avoidable_patterns,
            "decision_implications": self.decision_implications,
            "critical_data_gaps": self.critical_data_gaps,
            "confidence": self.confidence,
            "assumptions": self.assumptions,
            "facts": [f.to_dict() for f in self.facts],
            "inferences": [inf.to_dict() for inf in self.inferences],
            "hypotheses": [hyp.to_dict() for hyp in self.hypotheses],
            "fact_count": self.fact_count,
            "inference_count": self.inference_count,
            "hypothesis_count": self.hypothesis_count,
            "direct_evidence_count": self.direct_evidence_count,
            "analysis_source": self.analysis_source,
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CompetitorProfile":
        return cls(
            competitor_id=d.get("competitor_id", ""),
            app_name=d.get("app_name", ""),
            app_id=d.get("app_id", ""),
            platform=d.get("platform", ""),
            developer=d.get("developer", ""),
            product_positioning=d.get("product_positioning"),
            target_audience=d.get("target_audience"),
            core_gameplay_loop=d.get("core_gameplay_loop"),
            combat_or_interaction_system=d.get("combat_or_interaction_system"),
            content_structure=d.get("content_structure"),
            progression_system=d.get("progression_system"),
            monetization_model=d.get("monetization_model"),
            social_or_community_model=d.get("social_or_community_model"),
            strengths=d.get("strengths", []),
            weaknesses=d.get("weaknesses", []),
            player_pain_points=d.get("player_pain_points", []),
            differentiation=d.get("differentiation", []),
            risks=d.get("risks", []),
            transferable_lessons=d.get("transferable_lessons", []),
            avoidable_patterns=d.get("avoidable_patterns", []),
            decision_implications=d.get("decision_implications", []),
            critical_data_gaps=d.get("critical_data_gaps", []),
            confidence=d.get("confidence", 0.0),
            assumptions=d.get("assumptions", []),
            facts=[AnalysisFact(
                claim=f.get("claim", ""),
                evidence_ids=f.get("evidence_ids", []),
                source_ids=f.get("source_ids", []),
                confidence=f.get("confidence", 0.0),
                fact_type=f.get("fact_type", "fact"),
                claim_id=f.get("claim_id", ""),
                competitor_id=f.get("competitor_id", d.get("competitor_id", "")),
            ) for f in d.get("facts", [])],
            inferences=[AnalysisInference(
                claim=inf.get("claim", ""),
                based_on_claim_ids=inf.get("based_on_claim_ids", []),
                evidence_ids=inf.get("evidence_ids", []),
                reasoning=inf.get("reasoning", ""),
                confidence=inf.get("confidence", 0.0),
                decision_implication=inf.get("decision_implication", ""),
                inference_id=inf.get("inference_id", ""),
                competitor_id=inf.get("competitor_id", d.get("competitor_id", "")),
            ) for inf in d.get("inferences", [])],
            hypotheses=[AnalysisHypothesis(
                hypothesis=hyp.get("hypothesis", ""),
                basis=hyp.get("basis", ""),
                confidence=hyp.get("confidence", 0.0),
                validation_method=hyp.get("validation_method", ""),
                decision_impact=hyp.get("decision_impact", ""),
                hypothesis_id=hyp.get("hypothesis_id", ""),
                competitor_id=hyp.get("competitor_id", d.get("competitor_id", "")),
            ) for hyp in d.get("hypotheses", [])],
            analysis_source=d.get("analysis_source", "deterministic"),
            schema_version=d.get("schema_version", 1),
            generated_at=d.get("generated_at", ""),
        )


# ═══════════════════════════════════════════════════════════════
# Helper constructors
# ═══════════════════════════════════════════════════════════════

def _mk_field(field, value=None, value_numeric=None, status="unknown", dtype="unknown", confidence=0.0,
              source_ids=None, evidence_ids=None, obs_ids=None, basis="", data_gap=True):
    return AnalysisField(field=field, value=value, value_numeric=value_numeric,
        status=status, data_type=dtype, confidence=confidence,
        source_ids=source_ids or [], evidence_ids=evidence_ids or [],
        observation_ids=obs_ids or [], basis=basis, data_gap=data_gap)


# ═══════════════════════════════════════════════════════════════
# Legacy deterministic analysis (maintained for fallback)
# ═══════════════════════════════════════════════════════════════

def _lookup_facts(cid, canonical):
    """Get canonical facts for a competitor. Returns flat dict."""
    facts = {}
    for cf in (canonical.get("canonical_facts", []) if isinstance(canonical, dict) else canonical):
        if cf.get("competitor_id") == cid:
            facts[cf.get("metric_name", "")] = cf
    return facts


def _lookup_classifications(cid, s6):
    """Get stage6 classifications for a competitor."""
    results = {}
    for c in (s6.get("classifications", []) if isinstance(s6, dict) else s6):
        if c.get("competitor_id") == cid:
            dim = c.get("classification_dimension", "")
            if dim:
                results[dim] = c
    return results


def _lookup_evidence(cid, verified_evidence):
    """Find evidence relevant to a competitor."""
    return [e for e in verified_evidence if e.get("competitor_id", "") == cid
            or cid in str(e.get("evidence_snippet", ""))]


def analyze_competitor(comp, canonical, s6, verified_evidence) -> CompetitorAnalysis:
    """Deep analysis for one core competitor. (Legacy, v3)"""
    cid = comp["competitor_id"]
    name = comp.get("app_name", "")
    facts = _lookup_facts(cid, canonical)
    cls = _lookup_classifications(cid, s6)
    ev = _lookup_evidence(cid, verified_evidence)

    fields = {}
    # Product positioning
    pos_fact = facts.get("product_positioning", {})
    fields["product_positioning"] = _mk_field("product_positioning",
        value=pos_fact.get("canonical_text", ""),
        status="verified" if pos_fact.get("canonical_text") else "unknown",
        dtype=pos_fact.get("data_type", "reported") if pos_fact else "unknown",
        confidence=0.8 if pos_fact else 0.0,
        obs_ids=[pos_fact.get("selected_observation_id", "")] if pos_fact else [],
        basis="Stage 5 canonical fact" if pos_fact else "No data available",
        data_gap=not bool(pos_fact))

    # Target audience
    aud_fact = facts.get("target_audience", {})
    fields["target_audience"] = _mk_field("target_audience",
        value=aud_fact.get("canonical_text", ""),
        status="verified" if aud_fact.get("canonical_text") else "unknown",
        dtype=aud_fact.get("data_type", "reported") if aud_fact else "unknown",
        confidence=0.7 if aud_fact else 0.0,
        obs_ids=[aud_fact.get("selected_observation_id", "")] if aud_fact else [],
        basis="Stage 5 canonical fact" if aud_fact else "No data available",
        data_gap=not bool(aud_fact))

    # Core needs (from stage6 classification)
    need_cls = cls.get("core_need", {})
    fields["core_needs"] = _mk_field("core_needs",
        value=need_cls.get("classification_value", ""),
        status="inferred", dtype="inferred", confidence=need_cls.get("confidence", 0.5),
        evidence_ids=[need_cls.get("evidence_fact_ids", "")] if need_cls else [],
        basis="Stage 6 classification (rule-based)" if need_cls else "No classification",
        data_gap=not bool(need_cls))

    # Slogan
    fields["slogan"] = _mk_field("slogan", status="unknown", basis="No source available", data_gap=True)

    # Development history
    first_rel = facts.get("first_release_date", {})
    version = facts.get("version", {})
    history_parts = []
    if first_rel.get("canonical_text"):
        history_parts.append(f"First release: {first_rel['canonical_text']}")
    if version.get("canonical_text"):
        history_parts.append(f"Current version: {version['canonical_text']}")
    fields["development_history"] = _mk_field("development_history",
        value="; ".join(history_parts) if history_parts else None,
        status="verified" if history_parts else "unknown",
        dtype="reported" if history_parts else "unknown",
        confidence=0.9 if history_parts else 0.0,
        obs_ids=[first_rel.get("selected_observation_id", ""), version.get("selected_observation_id", "")],
        basis="App Store metadata" if history_parts else "No version history data",
        data_gap=not bool(history_parts))

    # Demographics — all unknown without source
    for demo in ["gender_distribution", "age_distribution", "region_distribution", "interest_attributes"]:
        fields[demo] = _mk_field(demo, status="unknown", basis="No demographic source available", data_gap=True)

    # Monetization
    mon_fact = facts.get("monetization_model", {})
    fields["monetization_model"] = _mk_field("monetization_model",
        value=mon_fact.get("canonical_text", ""),
        status="verified" if mon_fact.get("canonical_text") else "unknown",
        dtype=mon_fact.get("data_type", "reported") if mon_fact else "unknown",
        confidence=0.7 if mon_fact else 0.0,
        obs_ids=[mon_fact.get("selected_observation_id", "")] if mon_fact else [],
        basis="Stage 5 canonical fact" if mon_fact else "No data available",
        data_gap=not bool(mon_fact))

    # Product mode (from stage6)
    pm_cls = cls.get("product_mode", {})
    fields["product_mode"] = _mk_field("product_mode",
        value=pm_cls.get("classification_value", ""),
        status="inferred", dtype="inferred", confidence=pm_cls.get("confidence", 0.5),
        basis="Stage 6 classification" if pm_cls else "No classification",
        data_gap=not bool(pm_cls))

    # Core features
    feat_fact = facts.get("core_features", {})
    fields["core_features"] = _mk_field("core_features",
        value=feat_fact.get("canonical_text", ""),
        status="verified" if feat_fact.get("canonical_text") else "unknown",
        dtype=feat_fact.get("data_type", "reported") if feat_fact else "unknown",
        confidence=0.7 if feat_fact else 0.0,
        obs_ids=[feat_fact.get("selected_observation_id", "")] if feat_fact else [],
        basis="Stage 5 canonical fact" if feat_fact else "No data available",
        data_gap=not bool(feat_fact))

    # Competitive advantage (from evidence or classification)
    strengths_fact = facts.get("strengths", {})
    fields["competitive_advantage"] = _mk_field("competitive_advantage",
        value=strengths_fact.get("canonical_text", ""),
        status="verified" if strengths_fact.get("canonical_text") else "inferred",
        dtype=strengths_fact.get("data_type", "reported") if strengths_fact else "inferred",
        confidence=0.6 if strengths_fact else 0.3,
        obs_ids=[strengths_fact.get("selected_observation_id", "")] if strengths_fact else [],
        basis="Stage 5 canonical fact" if strengths_fact else "Inferred from product mode and classification",
        data_gap=not bool(strengths_fact))

    # Weaknesses
    weak_fact = facts.get("weaknesses", {})
    fields["main_weaknesses"] = _mk_field("main_weaknesses",
        value=weak_fact.get("canonical_text", ""),
        status="verified" if weak_fact.get("canonical_text") else "unknown",
        dtype=weak_fact.get("data_type", "reported") if weak_fact else "unknown",
        confidence=0.6 if weak_fact else 0.0,
        obs_ids=[weak_fact.get("selected_observation_id", "")] if weak_fact else [],
        basis="Stage 5 canonical fact" if weak_fact else "No source available",
        data_gap=not bool(weak_fact))

    # Rating (App Store)
    rating_fact = facts.get("rating", {})
    rval = rating_fact.get("canonical_value")
    fields["rating"] = _mk_field("rating",
        value=str(rval) if rval else None, value_numeric=rval,
        status="verified" if rval else "unknown",
        dtype="observed" if rval else "unknown",
        confidence=0.9 if rval else 0.0,
        obs_ids=[rating_fact.get("selected_observation_id", "")] if rating_fact else [],
        basis="App Store public rating" if rval else "No rating data",
        data_gap=not bool(rval))

    # Build data gaps
    gaps = [f.field for f in fields.values() if f.data_gap]

    return CompetitorAnalysis(competitor_id=cid, app_name=name, fields=fields, data_gaps=gaps)


def build_comparison(analyses, canonical, s6) -> list[ComparisonPoint]:
    """Build cross-competitor comparison table."""
    dimensions = [
        ("product_positioning", "定位差异"),
        ("target_audience", "用户差异"),
        ("core_features", "功能差异"),
        ("monetization_model", "商业模式差异"),
        ("competitive_advantage", "竞争优势"),
        ("main_weaknesses", "风险与短板"),
    ]
    comparisons = []
    for dim_key, dim_label in dimensions:
        vals = {}
        for a in analyses:
            f = a.fields.get(dim_key)
            vals[a.app_name] = f.value if f and f.value else "(no data)"
        cp = ComparisonPoint(dimension=dim_label, values=vals, comparable=True,
            comparability_note="Qualitative comparison — based on available data")
        comparisons.append(cp)
    return comparisons


def build_claims(analyses) -> list[CoreClaim]:
    """Generate traceable claims from legacy CompetitorAnalysis objects."""
    claims = []
    for a in analyses:
        for fname, f in a.fields.items():
            if f.status == "verified":
                claims.append(CoreClaim(
                    competitor_id=a.competitor_id,
                    claim=f"[{a.app_name}] {fname}: {f.value}",
                    claim_type=fname,
                    status="verified",
                    confidence=f.confidence,
                    observation_ids=f.observation_ids,
                    evidence_ids=f.evidence_ids,
                    source_ids=f.source_ids,
                    traceability_path=f"cid={a.competitor_id} → obs={f.observation_ids} → src={f.source_ids}"))
            elif f.status == "inferred":
                claims.append(CoreClaim(
                    competitor_id=a.competitor_id,
                    claim=f"[{a.app_name}] {fname}: {f.value}",
                    claim_type=fname,
                    status="inferred",
                    confidence=f.confidence,
                    observation_ids=f.observation_ids,
                    evidence_ids=f.evidence_ids,
                    source_ids=f.source_ids,
                    traceability_path=f"cid={a.competitor_id} → inference (basis: {f.basis})"))
    return claims


# ═══════════════════════════════════════════════════════════════
# v4: Adaptive analysis — build CompetitorProfile from evidence pack
# ═══════════════════════════════════════════════════════════════

def build_profile_from_pack(
    pack,  # CompetitorEvidencePack
    s5c: dict,
    s6: dict,
) -> CompetitorProfile:
    """Build a CompetitorProfile from a CompetitorEvidencePack (deterministic).

    This is the fallback when LLM is unavailable. It extracts whatever
    structured data is available without fabricating anything.

    Only populates fields that have actual evidence. Missing fields
    are left as None and will be omitted from output.
    """
    profile = CompetitorProfile(
        competitor_id=pack.competitor_id,
        app_name=pack.app_name,
        app_id=pack.app_id,
        platform=pack.platform,
        developer=pack.developer,
        analysis_source="deterministic",
        schema_version=1,
    )

    # Extract facts from the pack
    for atom in pack.structured_facts + pack.app_store_facts:
        profile.facts.append(AnalysisFact(
            claim=f"{atom.field_name}: {atom.value}",
            evidence_ids=[atom.evidence_id] if atom.evidence_id else [],
            source_ids=[atom.source_id] if atom.source_id else [],
            confidence=atom.confidence,
            fact_type="fact",
            competitor_id=pack.competitor_id,
        ))

    # Classification-based inferences
    for atom in pack.classifications:
        profile.inferences.append(AnalysisInference(
            claim=f"分类: {atom.field_name}={atom.value}",
            evidence_ids=[atom.evidence_id] if atom.evidence_id else [],
            reasoning=f"Stage 6 rule-based classification: {atom.field_name}",
            confidence=atom.confidence,
            decision_implication=f"该竞品在{atom.field_name}维度属于{atom.value}",
            competitor_id=pack.competitor_id,
        ))

    # Competitor-specific evidence
    for ev in pack.competitor_specific_evidence:
        if ev.confidence >= 0.6:
            profile.facts.append(AnalysisFact(
                claim=ev.quote[:200],
                evidence_ids=[ev.evidence_id] if ev.evidence_id else [],
                source_ids=[ev.source_id] if ev.source_id else [],
                confidence=ev.confidence,
                fact_type="fact",
                competitor_id=pack.competitor_id,
            ))
        elif ev.confidence >= 0.25:
            profile.hypotheses.append(AnalysisHypothesis(
                hypothesis=ev.quote[:200],
                basis=f"来源: {ev.source_type}",
                confidence=ev.confidence,
                validation_method="需进一步验证来源可靠性",
                decision_impact="中等 — 可能影响产品定位判断",
                competitor_id=pack.competitor_id,
            ))

    # Populate profile dimensions from available facts
    _populate_profile_dimensions(profile, pack)

    # Recompute counts after populating facts/inferences/hypotheses
    profile.fact_count = len(profile.facts)
    profile.inference_count = len(profile.inferences)
    profile.hypothesis_count = len(profile.hypotheses)
    profile.direct_evidence_count = sum(
        len(f.evidence_ids) for f in profile.facts
    ) + sum(
        len(inf.evidence_ids) for inf in profile.inferences
    )

    # Build missing fields list
    profile.critical_data_gaps = [
        f for f in pack.missing_fields
        if f in ("product_positioning", "monetization_model", "target_audience",
                 "core_features", "strengths", "weaknesses")
    ]

    return profile


def _populate_profile_dimensions(profile: CompetitorProfile, pack) -> None:
    """Populate profile dimensions from pack facts — only if evidence exists."""
    fact_map = {}
    for atom in pack.structured_facts + pack.app_store_facts + pack.classifications:
        key = atom.field_name.lower().replace(" ", "_")
        fact_map[key] = atom.value

    # One-line product positioning
    pos_parts = []
    if fact_map.get("product_positioning"):
        pos_parts.append(fact_map["product_positioning"])
    if pack.product_category:
        pos_parts.append(f"品类: {pack.product_category}")
    if pos_parts:
        profile.product_positioning = "；".join(pos_parts)

    # Target audience
    if fact_map.get("target_audience"):
        profile.target_audience = fact_map["target_audience"]

    # Monetization
    if fact_map.get("monetization_model"):
        profile.monetization_model = fact_map["monetization_model"]

    # Strengths
    strengths_val = fact_map.get("strengths")
    if strengths_val:
        profile.strengths = [s.strip() for s in str(strengths_val).split("；") if s.strip()]

    # Weaknesses
    weaknesses_val = fact_map.get("weaknesses")
    if weaknesses_val:
        profile.weaknesses = [w.strip() for w in str(weaknesses_val).split("；") if w.strip()]

    # Core features
    features_val = fact_map.get("core_features")
    if features_val:
        profile.core_gameplay_loop = str(features_val)[:200]


# ═══════════════════════════════════════════════════════════════
# Utility: convert LLM analysis dict to CompetitorProfile
# ═══════════════════════════════════════════════════════════════

def convert_llm_to_profile(
    llm_analysis: dict,
    competitor_id: str,
    app_name: str,
    app_id: str = "",
    platform: str = "",
    developer: str = "",
    analysis_source: str = "llm",
) -> CompetitorProfile:
    """Convert LLM analysis output to a structured CompetitorProfile.

    Extracts facts, inferences, hypotheses from the LLM JSON output
    and maps them to the canonical profile structure.
    """
    profile = CompetitorProfile(
        competitor_id=competitor_id,
        app_name=app_name,
        app_id=app_id,
        platform=platform,
        developer=developer,
        analysis_source=analysis_source,
        schema_version=1,
    )

    analysis = llm_analysis if isinstance(llm_analysis, dict) else {}

    # ── Product positioning ──
    pp = analysis.get("product_positioning", {})
    if isinstance(pp, dict) and pp.get("summary"):
        profile.product_positioning = pp["summary"]
        eids = pp.get("evidence_ids", [])
        if pp["summary"]:
            profile.facts.append(AnalysisFact(
                claim=pp["summary"],
                evidence_ids=eids if isinstance(eids, list) else [],
                confidence=0.8 if eids else 0.5,
                fact_type="fact" if eids else "inference",
                competitor_id=competitor_id,
            ))

    # ── Target audience ──
    ta = analysis.get("target_audience", {})
    if isinstance(ta, dict) and ta.get("summary"):
        profile.target_audience = ta["summary"]
        eids = ta.get("evidence_ids", [])
        if ta["summary"]:
            profile.facts.append(AnalysisFact(
                claim=ta["summary"],
                evidence_ids=eids if isinstance(eids, list) else [],
                confidence=0.7 if eids else 0.4,
                fact_type="fact" if eids else "inference",
                competitor_id=competitor_id,
            ))

    # ── Core gameplay loop ──
    cgl = analysis.get("core_gameplay_loop", {})
    if isinstance(cgl, dict) and cgl.get("summary"):
        profile.core_gameplay_loop = cgl["summary"]
        eids = cgl.get("evidence_ids", [])
        if cgl["summary"]:
            profile.facts.append(AnalysisFact(
                claim=cgl["summary"],
                evidence_ids=eids if isinstance(eids, list) else [],
                confidence=0.75 if eids else 0.45,
                fact_type="fact" if eids else "inference",
                competitor_id=competitor_id,
            ))

    # ── Combat system ──
    cs = analysis.get("combat_system", {})
    if isinstance(cs, dict) and cs.get("summary"):
        profile.combat_or_interaction_system = cs["summary"]
        eids = cs.get("evidence_ids", [])
        if cs["summary"]:
            profile.facts.append(AnalysisFact(
                claim=cs["summary"],
                evidence_ids=eids if isinstance(eids, list) else [],
                confidence=0.7 if eids else 0.4,
                fact_type="fact" if eids else "inference",
                competitor_id=competitor_id,
            ))

    # ── Character/progression ──
    cap = analysis.get("character_and_progression", {})
    if isinstance(cap, dict):
        if cap.get("progression_system"):
            profile.progression_system = cap["progression_system"]
        if cap.get("summary"):
            profile.facts.append(AnalysisFact(
                claim=cap["summary"],
                evidence_ids=cap.get("evidence_ids", []) if isinstance(cap.get("evidence_ids"), list) else [],
                confidence=0.65,
                fact_type="inference",
                competitor_id=competitor_id,
            ))

    # ── Content update strategy → content_structure ──
    cus = analysis.get("content_update_strategy", {})
    if isinstance(cus, dict) and cus.get("summary"):
        profile.content_structure = cus["summary"]

    # ── Monetization model ──
    mm = analysis.get("monetization_model", {})
    if isinstance(mm, dict) and mm.get("summary"):
        profile.monetization_model = mm["summary"]
        eids = mm.get("evidence_ids", [])
        if mm["summary"]:
            profile.facts.append(AnalysisFact(
                claim=mm["summary"],
                evidence_ids=eids if isinstance(eids, list) else [],
                confidence=0.8 if eids else 0.5,
                fact_type="fact" if eids else "inference",
                competitor_id=competitor_id,
            ))

    # ── Social/UGC ──
    su = analysis.get("social_and_ugc", {})
    if isinstance(su, dict) and su.get("summary"):
        profile.social_or_community_model = su["summary"]

    # ── Strengths ──
    for s in analysis.get("strengths", []):
        if isinstance(s, dict) and s.get("point"):
            profile.strengths.append(s["point"])
            item_type = s.get("type", "inference")
            eids = s.get("evidence_ids", [])
            if item_type == "fact":
                profile.facts.append(AnalysisFact(
                    claim=s["point"], evidence_ids=eids if isinstance(eids, list) else [],
                    confidence=0.75, fact_type="fact", competitor_id=competitor_id,
                ))
            else:
                profile.inferences.append(AnalysisInference(
                    claim=s["point"], evidence_ids=eids if isinstance(eids, list) else [],
                    reasoning=f"LLM analysis: strength identification",
                    confidence=0.5, decision_implication=f"可作为目标产品的对标参考",
                    competitor_id=competitor_id,
                ))

    # ── Weaknesses ──
    for w in analysis.get("weaknesses", []):
        if isinstance(w, dict) and w.get("point"):
            profile.weaknesses.append(w["point"])
            item_type = w.get("type", "inference")
            eids = w.get("evidence_ids", [])
            if item_type == "fact":
                profile.facts.append(AnalysisFact(
                    claim=w["point"], evidence_ids=eids if isinstance(eids, list) else [],
                    confidence=0.7, fact_type="fact", competitor_id=competitor_id,
                ))
            else:
                profile.inferences.append(AnalysisInference(
                    claim=w["point"], evidence_ids=eids if isinstance(eids, list) else [],
                    reasoning=f"LLM analysis: weakness identification",
                    confidence=0.45, decision_implication=f"目标产品应避免此问题",
                    competitor_id=competitor_id,
                ))

    # ── Player pain points ──
    for p in analysis.get("player_pain_points", []):
        if isinstance(p, dict) and p.get("point"):
            profile.player_pain_points.append(p["point"])

    # ── Differentiation opportunities ──
    for d in analysis.get("differentiation_opportunities", []):
        if isinstance(d, dict) and d.get("opportunity"):
            profile.differentiation.append(d["opportunity"])
            profile.decision_implications.append(
                f"差异化机会: {d.get('opportunity', '')} — {d.get('rationale', '')}"
            )

    # ── Risks ──
    for r in analysis.get("risks", []):
        if isinstance(r, dict) and r.get("risk"):
            profile.risks.append(r["risk"])

    # ── Transferable lessons & avoidable patterns ──
    # Derived from strengths + weaknesses + differentiation
    for s in profile.strengths[:3]:
        profile.transferable_lessons.append(f"借鉴: {s}")
    for w in profile.weaknesses[:3]:
        profile.avoidable_patterns.append(f"避免: {w}")

    # ── Data gaps ──
    profile.critical_data_gaps = [
        g for g in analysis.get("data_gaps", [])
        if isinstance(g, str) and g.strip()
    ]

    # ── Assumptions ──
    profile.assumptions = analysis.get("assumptions", [])

    # ── Confidence ──
    profile.confidence = analysis.get("confidence", 0.5)

    # Recompute counts after populating
    profile.fact_count = len(profile.facts)
    profile.inference_count = len(profile.inferences)
    profile.hypothesis_count = len(profile.hypotheses)
    profile.direct_evidence_count = sum(
        len(f.evidence_ids) for f in profile.facts
    ) + sum(
        len(inf.evidence_ids) for inf in profile.inferences
    )

    return profile
