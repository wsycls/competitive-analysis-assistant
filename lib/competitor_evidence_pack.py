"""
CompetitorEvidencePack: Unified, traceable, lean evidence bundle for each core competitor.

Built BEFORE stage 9 LLM calls. Avoids sending raw market report fragments
or all candidate data to the LLM. Each pack contains only the most relevant
evidence for that specific competitor.

Data source priority (competitor's own facts):
  1. Qimai structured data
  2. App Store / store metadata
  3. Official product info and version materials
  4. Stage 5 canonical facts
  5. Stage 6 classification
  6. Uploaded materials that explicitly mention this competitor
  7. General market materials → only as market_context, NOT as competitor facts

Principle: NEVER use market report fragments unrelated to a specific
competitor to prove that competitor's core gameplay, monetization,
user profile, strengths, or weaknesses.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


# ═══════════════════════════════════════════════════════════════
# ID normalization — defensive against list-typed IDs in upstream data
# ═══════════════════════════════════════════════════════════════

def _normalize_ids(value) -> list[str]:
    """Normalize any ID-shaped input into a flat, deduplicated list[str].

    Rules:
      - None / empty string → []
      - str → [str]
      - list / tuple / set → recursively flatten to list[str]
      - other types → safely converted to str, then → [str]
      - Empty strings are stripped
      - Deduplication preserves original order
      - NEVER uses str(list) — each element is individually stringified
    """
    if value is None:
        return []
    if isinstance(value, str):
        s = value.strip()
        return [s] if s else []
    if isinstance(value, (list, tuple, set)):
        result = []
        seen = set()
        for item in value:
            # Recurse: handle nested lists safely
            if isinstance(item, (list, tuple, set)):
                for sub in _normalize_ids(item):
                    if sub and sub not in seen:
                        result.append(sub)
                        seen.add(sub)
            elif item is None:
                continue
            elif isinstance(item, str):
                s = item.strip()
                if s and s not in seen:
                    result.append(s)
                    seen.add(s)
            else:
                s = str(item).strip()
                if s and s not in seen:
                    result.append(s)
                    seen.add(s)
        return result
    # Fallback: safely convert other types
    s = str(value).strip()
    return [s] if s else []


# ═══════════════════════════════════════════════════════════════
# Evidence item within a pack
# ═══════════════════════════════════════════════════════════════

@dataclass
class EvidenceAtom:
    """A single atomic fact/evidence item within a CompetitorEvidencePack.

    Every fact carries full provenance: where it came from, how confident
    we are, and whether it's about this specific competitor or the market.
    """
    field_name: str
    value: Optional[str] = None
    normalized_value: Optional[str] = None
    fact_type: str = "unknown"  # "structured" | "canonical" | "classification" | "evidence" | "market_context"
    source_type: str = ""       # "qimai" | "app_store" | "official" | "stage5" | "stage6" | "upload" | "market_report"
    source_id: str = ""
    evidence_id: str = ""
    evidence_ids: list[str] = field(default_factory=list)  # v2: full ID list, backward compat
    quote: str = ""             # evidence snippet or verbatim quote
    period: str = ""            # time period (e.g. "2024Q1")
    region: str = ""            # geographic scope (e.g. "CN", "Global")
    confidence: float = 0.0
    directness: str = "direct"  # "direct" (about THIS competitor) | "indirect" (market context)

    def __post_init__(self):
        # Merge evidence_id + evidence_ids into a unified, normalized list.
        # dict.fromkeys preserves insertion order and deduplicates.
        all_input_ids = []
        if self.evidence_ids:
            all_input_ids.extend(_normalize_ids(self.evidence_ids))
        if self.evidence_id:
            all_input_ids.extend(_normalize_ids(self.evidence_id))

        # Deduplicate while preserving order
        all_input_ids = list(dict.fromkeys(all_input_ids))

        # Fallback: auto-generate if nothing provided
        if not all_input_ids:
            auto_id = f"ev-{uuid.uuid4().hex[:8]}"
            all_input_ids = [auto_id]

        self.evidence_ids = all_input_ids
        self.evidence_id = all_input_ids[0]  # backward compat

    def to_dict(self) -> dict:
        return {
            "field_name": self.field_name,
            "value": self.value,
            "normalized_value": self.normalized_value,
            "fact_type": self.fact_type,
            "source_type": self.source_type,
            "source_id": self.source_id,
            "evidence_id": self.evidence_id,     # backward compat: first ID
            "evidence_ids": self.evidence_ids,    # v2: full ID list
            "quote": self.quote,
            "period": self.period,
            "region": self.region,
            "confidence": self.confidence,
            "directness": self.directness,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "EvidenceAtom":
        return cls(
            field_name=d.get("field_name", ""),
            value=d.get("value"),
            normalized_value=d.get("normalized_value"),
            fact_type=d.get("fact_type", "unknown"),
            source_type=d.get("source_type", ""),
            source_id=d.get("source_id", ""),
            evidence_id=d.get("evidence_id", ""),
            evidence_ids=d.get("evidence_ids", []),
            quote=d.get("quote", ""),
            period=d.get("period", ""),
            region=d.get("region", ""),
            confidence=d.get("confidence", 0.0),
            directness=d.get("directness", "direct"),
        )


# ═══════════════════════════════════════════════════════════════
# CompetitorEvidencePack
# ═══════════════════════════════════════════════════════════════

@dataclass
class CompetitorEvidencePack:
    """Unified evidence bundle for one competitor.

    Built from stages 5/6/7/8 before sending to stage 9 LLM.
    Contains only the most relevant top-K evidence for cost control.
    """
    competitor_id: str
    app_id: str = ""
    app_name: str = ""
    aliases: list[str] = field(default_factory=list)
    developer: str = ""
    platform: str = "iOS/Android"
    product_category: str = ""
    relation_type: str = "core"  # "core" | "watchlist" | "candidate"
    selection_score: float = 0.0
    selection_reason: str = ""

    # Structured facts extracted from canonical data
    structured_facts: list[EvidenceAtom] = field(default_factory=list)
    # Stage 6 classifications
    classifications: list[EvidenceAtom] = field(default_factory=list)
    # App Store / Qimai facts
    app_store_facts: list[EvidenceAtom] = field(default_factory=list)
    qimai_facts: list[EvidenceAtom] = field(default_factory=list)
    # Official product facts
    official_product_facts: list[EvidenceAtom] = field(default_factory=list)
    # Market context (NOT competitor-specific — used only as background)
    market_context_evidence: list[EvidenceAtom] = field(default_factory=list)
    # Competitor-specific evidence from uploads/RAG
    competitor_specific_evidence: list[EvidenceAtom] = field(default_factory=list)

    # Traceability
    source_ids: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)

    # Metadata
    schema_version: int = 1
    fingerprint: str = ""
    generated_at: str = ""

    def __post_init__(self):
        if not self.generated_at:
            self.generated_at = datetime.now().isoformat()
        if not self.fingerprint:
            self.fingerprint = self._compute_fingerprint()
        if not self.app_id and self.app_name:
            self.app_id = self._generate_stable_id()

    def _generate_stable_id(self) -> str:
        """Generate a stable internal ID from normalized name + developer."""
        key = f"{self.app_name}|{self.developer}"
        return f"gen-{hashlib.sha256(key.encode()).hexdigest()[:12]}"

    def _compute_fingerprint(self) -> str:
        """Compute a content fingerprint for cache invalidation."""
        key_data = {
            "competitor_id": self.competitor_id,
            "app_name": self.app_name,
            "fact_count": len(self.all_facts()),
            "evidence_count": len(self.competitor_specific_evidence),
            "market_evidence_count": len(self.market_context_evidence),
            "missing_fields": sorted(self.missing_fields),
            "schema_version": self.schema_version,
        }
        return hashlib.sha256(
            json.dumps(key_data, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:16]

    def all_facts(self) -> list[EvidenceAtom]:
        """All facts across all categories."""
        return (
            self.structured_facts
            + self.classifications
            + self.app_store_facts
            + self.qimai_facts
            + self.official_product_facts
            + self.competitor_specific_evidence
        )

    def direct_evidence_count(self) -> int:
        """Count evidence items that are about THIS competitor (not market context)."""
        return sum(
            1 for f in self.all_facts()
            if f.directness == "direct"
        ) + len(self.competitor_specific_evidence)

    def market_evidence_count(self) -> int:
        """Count market context evidence items."""
        return len(self.market_context_evidence)

    def fact_count(self) -> int:
        """Total fact count excluding market context."""
        return len(self.all_facts())

    def to_dict(self) -> dict:
        return {
            "competitor_id": self.competitor_id,
            "app_id": self.app_id,
            "app_name": self.app_name,
            "aliases": self.aliases,
            "developer": self.developer,
            "platform": self.platform,
            "product_category": self.product_category,
            "relation_type": self.relation_type,
            "selection_score": self.selection_score,
            "selection_reason": self.selection_reason,
            "structured_facts": [f.to_dict() for f in self.structured_facts],
            "classifications": [f.to_dict() for f in self.classifications],
            "app_store_facts": [f.to_dict() for f in self.app_store_facts],
            "qimai_facts": [f.to_dict() for f in self.qimai_facts],
            "official_product_facts": [f.to_dict() for f in self.official_product_facts],
            "market_context_evidence": [f.to_dict() for f in self.market_context_evidence],
            "competitor_specific_evidence": [f.to_dict() for f in self.competitor_specific_evidence],
            "source_ids": self.source_ids,
            "evidence_ids": self.evidence_ids,
            "missing_fields": self.missing_fields,
            "schema_version": self.schema_version,
            "fingerprint": self.fingerprint,
            "generated_at": self.generated_at,
            "fact_count": self.fact_count(),
            "direct_evidence_count": self.direct_evidence_count(),
            "market_evidence_count": self.market_evidence_count(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CompetitorEvidencePack":
        pack = cls(
            competitor_id=d.get("competitor_id", ""),
            app_id=d.get("app_id", ""),
            app_name=d.get("app_name", ""),
            aliases=d.get("aliases", []),
            developer=d.get("developer", ""),
            platform=d.get("platform", "iOS/Android"),
            product_category=d.get("product_category", ""),
            relation_type=d.get("relation_type", "core"),
            selection_score=d.get("selection_score", 0.0),
            selection_reason=d.get("selection_reason", ""),
            structured_facts=[EvidenceAtom.from_dict(f) for f in d.get("structured_facts", [])],
            classifications=[EvidenceAtom.from_dict(f) for f in d.get("classifications", [])],
            app_store_facts=[EvidenceAtom.from_dict(f) for f in d.get("app_store_facts", [])],
            qimai_facts=[EvidenceAtom.from_dict(f) for f in d.get("qimai_facts", [])],
            official_product_facts=[EvidenceAtom.from_dict(f) for f in d.get("official_product_facts", [])],
            market_context_evidence=[EvidenceAtom.from_dict(f) for f in d.get("market_context_evidence", [])],
            competitor_specific_evidence=[EvidenceAtom.from_dict(f) for f in d.get("competitor_specific_evidence", [])],
            source_ids=d.get("source_ids", []),
            evidence_ids=d.get("evidence_ids", []),
            missing_fields=d.get("missing_fields", []),
            schema_version=d.get("schema_version", 1),
            fingerprint=d.get("fingerprint", ""),
            generated_at=d.get("generated_at", ""),
        )
        return pack


# ═══════════════════════════════════════════════════════════════
# Pack manifest
# ═══════════════════════════════════════════════════════════════

@dataclass
class CompetitorPackManifest:
    """Summary manifest for all competitor evidence packs in a run."""
    run_id: str = ""
    core_competitor_count: int = 0
    watchlist_count: int = 0
    candidate_count: int = 0
    packs: list[dict] = field(default_factory=list)
    total_facts: int = 0
    total_direct_evidence: int = 0
    total_market_evidence: int = 0
    total_data_gaps: int = 0
    fingerprint: str = ""
    schema_version: int = 1
    generated_at: str = ""

    def __post_init__(self):
        if not self.generated_at:
            self.generated_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "core_competitor_count": self.core_competitor_count,
            "watchlist_count": self.watchlist_count,
            "candidate_count": self.candidate_count,
            "packs": self.packs,
            "total_facts": self.total_facts,
            "total_direct_evidence": self.total_direct_evidence,
            "total_market_evidence": self.total_market_evidence,
            "total_data_gaps": self.total_data_gaps,
            "fingerprint": self.fingerprint,
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
        }


# ═══════════════════════════════════════════════════════════════
# Builder: construct packs from stage 5/6/7/8 data
# ═══════════════════════════════════════════════════════════════

# Known field name aliases for normalization
_NAME_ALIASES = ["app_name", "name", "track_name", "product_name", "title"]
_ID_ALIASES = ["app_id", "competitor_id", "track_id", "adam_id", "product_id"]
_DEVELOPER_ALIASES = ["developer", "seller_name", "company_name", "publisher"]

# Platform / community products that must NOT enter game competitor analysis
_NON_GAME_PLATFORMS = [
    "taptap", "tap tap", "米游社", "bilibili", "b站", "好游快爆",
    "steam", "epic", "discord", "twitch", "斗鱼", "虎牙",
]

# Products clearly unrelated to target game genre that should be downgraded
_IRRELEVANT_GENRE_KEYWORDS = [
    "传奇", "挂机", "放置", "棋牌", "捕鱼", "消消乐", "三消",
    "slots", "casino",
]


def _resolve_field(raw: dict, aliases: list[str], default: str = "") -> str:
    """Resolve a field value from multiple possible key names."""
    for alias in aliases:
        val = raw.get(alias)
        if val and str(val).strip():
            return str(val).strip()
    return default


def _is_platform_product(app_name: str, developer: str = "", category: str = "") -> bool:
    """Check if the product is a platform/community, not a game."""
    name_lower = app_name.lower()
    for kw in _NON_GAME_PLATFORMS:
        if kw in name_lower:
            return True
    return False


def _is_irrelevant_genre(category: str, description: str = "") -> bool:
    """Check if the product genre is clearly irrelevant."""
    combined = f"{category} {description}".lower()
    for kw in _IRRELEVANT_GENRE_KEYWORDS:
        if kw in combined:
            return True
    return False


def _lookup_canonical_facts(competitor_id: str, app_id: str, app_name: str,
                            canonical_facts: list[dict]) -> list[EvidenceAtom]:
    """Extract stage 5 canonical facts for a specific competitor."""
    atoms = []
    for cf in canonical_facts:
        cid = cf.get("competitor_id", cf.get("app_id", ""))
        cname = cf.get("app_name", cf.get("name", ""))
        if cid == competitor_id or cid == app_id or cname == app_name:
            metric = cf.get("metric_name", cf.get("field_name", ""))
            value = cf.get("canonical_text", cf.get("canonical_value", ""))
            if value:
                atoms.append(EvidenceAtom(
                    field_name=metric,
                    value=str(value),
                    normalized_value=str(value),
                    fact_type="canonical",
                    source_type="stage5",
                    source_id=cf.get("source_id", ""),
                    evidence_id=cf.get("selected_observation_id", ""),
                    quote=str(value)[:200],
                    confidence=cf.get("confidence", 0.7),
                    directness="direct",
                ))
    return atoms


def _lookup_classifications(competitor_id: str, app_id: str, app_name: str,
                            classifications: list[dict]) -> list[EvidenceAtom]:
    """Extract stage 6 classifications for a specific competitor."""
    atoms = []
    for cls in classifications:
        cid = cls.get("competitor_id", cls.get("app_id", ""))
        cname = cls.get("app_name", cls.get("name", ""))
        if cid == competitor_id or cid == app_id or cname == app_name:
            dim = cls.get("classification_dimension", cls.get("dimension", ""))
            val = cls.get("classification_value", cls.get("value", ""))
            if val and dim:
                # Normalize evidence IDs — may be list[str] or str
                raw_ev_ids = cls.get("evidence_fact_ids", cls.get("evidence_id", []))
                norm_ev_ids = _normalize_ids(raw_ev_ids)
                atoms.append(EvidenceAtom(
                    field_name=dim,
                    value=str(val),
                    normalized_value=str(val),
                    fact_type="classification",
                    source_type="stage6",
                    source_id=cls.get("source_id", ""),
                    evidence_id=norm_ev_ids[0] if norm_ev_ids else "",
                    evidence_ids=norm_ev_ids,
                    quote=str(val)[:200],
                    confidence=cls.get("confidence", 0.5),
                    directness="direct",
                ))
    return atoms


def _lookup_app_store_facts(competitor_data: list[dict], competitor_id: str,
                            app_id: str, app_name: str) -> list[EvidenceAtom]:
    """Extract App Store metadata facts."""
    atoms = []
    store_fields = [
        ("version", "version"), ("rating", "rating"), ("rating_count", "rating_count"),
        ("developer", "developer"), ("last_updated", "last_updated"),
        ("published_at", "published_at"), ("downloads", "downloads"),
        ("app_store_rating", "app_store_rating"),
    ]
    for comp in competitor_data:
        cid = comp.get("competitor_id", comp.get("app_id", ""))
        cname = comp.get("app_name", comp.get("name", ""))
        if cid == competitor_id or cid == app_id or cname == app_name:
            for field_key, field_label in store_fields:
                val = comp.get(field_key)
                if val and str(val).strip():
                    atoms.append(EvidenceAtom(
                        field_name=field_label,
                        value=str(val),
                        normalized_value=str(val),
                        fact_type="structured",
                        source_type="app_store",
                        source_id=comp.get("source_id", ""),
                        quote=str(val)[:200],
                        confidence=0.9 if field_label in ("version", "developer") else 0.7,
                        directness="direct",
                    ))
    return atoms


def _lookup_competitor_evidence(competitor_id: str, app_id: str, app_name: str,
                                aliases: list[str], verified_evidence: list[dict],
                                top_k: int = 12) -> list[EvidenceAtom]:
    """Extract competitor-specific evidence from stage 8 verified evidence.

    Only returns evidence that explicitly mentions this competitor by name/ID/alias.
    General market evidence is routed to market_context_evidence separately.
    """
    atoms = []
    search_terms = [app_name.lower(), app_id.lower()] + [a.lower() for a in aliases]
    search_terms = [t for t in search_terms if t]

    for ev in verified_evidence:
        ev_text = str(ev.get("cleaned_text", ev.get("evidence_snippet", ""))).lower()
        ev_comp_id = str(ev.get("competitor_id", "")).lower()
        ev_comp_name = str(ev.get("competitor_name", ev.get("app_name", ""))).lower()

        # Check if this evidence is about this competitor
        is_about_this = False
        if ev_comp_id and (ev_comp_id == competitor_id.lower() or ev_comp_id == app_id.lower()):
            is_about_this = True
        elif ev_comp_name and any(t == ev_comp_name for t in search_terms):
            is_about_this = True
        elif any(t in ev_text for t in search_terms if len(t) > 3):
            is_about_this = True

        if not is_about_this:
            continue

        snippet = str(ev.get("cleaned_text", ev.get("evidence_snippet", "")))[:300]
        if not snippet.strip():
            continue

        atoms.append(EvidenceAtom(
            field_name=ev.get("topic", ev.get("section", "evidence")),
            value=snippet[:200],
            normalized_value=snippet[:200],
            fact_type="evidence",
            source_type="upload",
            source_id=str(ev.get("source_id", "")),
            evidence_id=str(ev.get("evidence_id", "")),
            quote=snippet,
            period=str(ev.get("period_start", ev.get("point_in_time", ""))),
            region=str(ev.get("geography", "")),
            confidence=ev.get("confidence", 0.5),
            directness="direct",
        ))

        if len(atoms) >= top_k:
            break

    return atoms


def _lookup_market_context(verified_evidence: list[dict], top_k: int = 6) -> list[EvidenceAtom]:
    """Extract general market context evidence (NOT competitor-specific).

    Limited to top-K to control costs. These are used as background only.
    """
    atoms = []
    for ev in verified_evidence:
        # Skip evidence that's tagged to a specific competitor
        comp_id = ev.get("competitor_id", "")
        comp_name = ev.get("competitor_name", ev.get("app_name", ""))
        if comp_id or comp_name:
            continue

        snippet = str(ev.get("cleaned_text", ev.get("evidence_snippet", "")))[:300]
        if not snippet.strip() or len(snippet) < 20:
            continue

        atoms.append(EvidenceAtom(
            field_name=ev.get("topic", ev.get("section", "market")),
            value=snippet[:200],
            normalized_value=snippet[:200],
            fact_type="market_context",
            source_type="market_report",
            source_id=str(ev.get("source_id", "")),
            evidence_id=str(ev.get("evidence_id", "")),
            quote=snippet,
            period=str(ev.get("period_start", ev.get("point_in_time", ""))),
            region=str(ev.get("geography", "")),
            confidence=ev.get("confidence", 0.5),
            directness="indirect",
        ))

        if len(atoms) >= top_k:
            break

    return atoms


def build_competitor_pack(
    comp: dict,
    canonical_facts: list[dict],
    classifications: list[dict],
    competitor_data: list[dict],
    verified_evidence: list[dict],
    selection_score: float = 0.0,
    selection_reason: str = "",
    relation_type: str = "core",
    evidence_top_k: int = 12,
    market_context_top_k: int = 6,
) -> CompetitorEvidencePack:
    """Build a CompetitorEvidencePack for one competitor.

    Args:
        comp: Core competitor dict from stage 7
        canonical_facts: Stage 5 canonical facts
        classifications: Stage 6 classifications
        competitor_data: Stage 5 competitor data
        verified_evidence: Stage 8 verified evidence
        selection_score: Weighted score from stage 7
        selection_reason: Reason for selection
        relation_type: "core" | "watchlist" | "candidate"
        evidence_top_k: Max competitor-specific evidence items
        market_context_top_k: Max market context items
    """
    # Normalize field names
    app_name = _resolve_field(comp, _NAME_ALIASES)
    app_id = _resolve_field(comp, _ID_ALIASES)
    developer = _resolve_field(comp, _DEVELOPER_ALIASES)
    platform = comp.get("platform", "iOS/Android")
    product_category = comp.get("category", comp.get("product_category", ""))
    aliases = comp.get("aliases", [])

    # Validate: missing app_name → warning, cannot send to LLM
    if not app_name:
        raise ValueError(
            f"Cannot build CompetitorEvidencePack: missing app_name for competitor. "
            f"Raw keys: {list(comp.keys())[:10]}"
        )

    # Ensure app_id
    if not app_id:
        stable_id = hashlib.sha256(
            f"{app_name}|{developer}".encode()
        ).hexdigest()[:12]
        app_id = f"gen-{stable_id}"

    # Collect evidence
    structured_facts = _lookup_canonical_facts(
        app_id, app_id, app_name, canonical_facts
    )
    classifications_atoms = _lookup_classifications(
        app_id, app_id, app_name, classifications
    )
    app_store_facts = _lookup_app_store_facts(
        competitor_data, app_id, app_id, app_name
    )
    competitor_specific = _lookup_competitor_evidence(
        app_id, app_id, app_name, aliases, verified_evidence, top_k=evidence_top_k
    )
    market_context = _lookup_market_context(
        verified_evidence, top_k=market_context_top_k
    )

    # Collect all source and evidence IDs — expand evidence_ids from each atom
    all_facts_list = (
        structured_facts + classifications_atoms + app_store_facts + competitor_specific
    )
    # Gather and normalize every source_id (defensive: may be list in the future)
    _raw_source_ids = []
    for f in all_facts_list:
        _raw_source_ids.extend(_normalize_ids(f.source_id))
    source_ids = list(dict.fromkeys(_raw_source_ids))  # dedup, preserve order

    # Gather and flatten every evidence_ids from each atom
    _raw_ev_ids = []
    for f in all_facts_list:
        # Expand evidence_ids (v2), fall back to evidence_id (v1 compat)
        ids = f.evidence_ids if f.evidence_ids else _normalize_ids(f.evidence_id)
        _raw_ev_ids.extend(ids)
    evidence_ids_list = list(dict.fromkeys(_raw_ev_ids))  # dedup, preserve order

    # Detect missing fields
    known_field_names = {f.field_name for f in all_facts_list if f.value}
    expected_fields = [
        "product_positioning", "target_audience", "monetization_model",
        "core_features", "strengths", "weaknesses", "rating",
        "developer", "version", "downloads",
    ]
    missing_fields = [f for f in expected_fields if f not in known_field_names]

    pack = CompetitorEvidencePack(
        competitor_id=app_id,
        app_id=app_id,
        app_name=app_name,
        aliases=aliases,
        developer=developer,
        platform=platform,
        product_category=product_category,
        relation_type=relation_type,
        selection_score=selection_score,
        selection_reason=selection_reason,
        structured_facts=structured_facts,
        classifications=classifications_atoms,
        app_store_facts=app_store_facts,
        qimai_facts=[],
        official_product_facts=[],
        market_context_evidence=market_context,
        competitor_specific_evidence=competitor_specific,
        source_ids=source_ids,
        evidence_ids=evidence_ids_list,
        missing_fields=missing_fields,
        schema_version=1,
    )
    return pack


def build_all_packs(
    core_competitors: list[dict],
    watchlist: list[dict] | None,
    canonical_facts: list[dict],
    classifications: list[dict],
    competitor_data: list[dict],
    verified_evidence: list[dict],
    evidence_top_k: int = 12,
    market_context_top_k: int = 6,
    max_watchlist: int = 10,
) -> tuple[list[CompetitorEvidencePack], CompetitorPackManifest]:
    """Build evidence packs for all core and watchlist competitors.

    Returns:
        (packs, manifest) — packs for core + watchlist, plus summary manifest
    """
    packs = []
    pack_summaries = []

    # Tier 1: Core competitors (3-5)
    for comp in core_competitors:
        try:
            score = comp.get("score", comp.get("selection_score", 0.0))
            reason = comp.get("selection_reason", comp.get("reason", ""))
            pack = build_competitor_pack(
                comp=comp,
                canonical_facts=canonical_facts,
                classifications=classifications,
                competitor_data=competitor_data,
                verified_evidence=verified_evidence,
                selection_score=float(score) if score else 0.0,
                selection_reason=str(reason),
                relation_type="core",
                evidence_top_k=evidence_top_k,
                market_context_top_k=market_context_top_k,
            )
            packs.append(pack)
            pack_summaries.append({
                "competitor_id": pack.competitor_id,
                "app_name": pack.app_name,
                "relation_type": "core",
                "fact_count": pack.fact_count(),
                "direct_evidence_count": pack.direct_evidence_count(),
                "market_evidence_count": pack.market_evidence_count(),
                "missing_fields": pack.missing_fields,
                "fingerprint": pack.fingerprint,
            })
        except ValueError as e:
            print(f"  WARNING: Skipping core competitor — {e}")

    # Tier 2: Watchlist competitors (up to max_watchlist)
    watchlist = watchlist or []
    for comp in watchlist[:max_watchlist]:
        try:
            pack = build_competitor_pack(
                comp=comp,
                canonical_facts=canonical_facts,
                classifications=classifications,
                competitor_data=competitor_data,
                verified_evidence=verified_evidence,
                relation_type="watchlist",
                evidence_top_k=min(evidence_top_k, 6),
                market_context_top_k=min(market_context_top_k, 3),
            )
            packs.append(pack)
            pack_summaries.append({
                "competitor_id": pack.competitor_id,
                "app_name": pack.app_name,
                "relation_type": "watchlist",
                "fact_count": pack.fact_count(),
                "direct_evidence_count": pack.direct_evidence_count(),
                "market_evidence_count": pack.market_evidence_count(),
                "missing_fields": pack.missing_fields,
                "fingerprint": pack.fingerprint,
            })
        except ValueError:
            pass

    # Build manifest
    manifest = CompetitorPackManifest(
        run_id="",
        core_competitor_count=sum(1 for p in packs if p.relation_type == "core"),
        watchlist_count=sum(1 for p in packs if p.relation_type == "watchlist"),
        candidate_count=len(core_competitors) + len(watchlist or []),
        packs=pack_summaries,
        total_facts=sum(ps["fact_count"] for ps in pack_summaries),
        total_direct_evidence=sum(ps["direct_evidence_count"] for ps in pack_summaries),
        total_market_evidence=sum(ps["market_evidence_count"] for ps in pack_summaries),
        total_data_gaps=sum(len(ps["missing_fields"]) for ps in pack_summaries),
        fingerprint=hashlib.sha256(
            json.dumps(pack_summaries, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:16],
        schema_version=1,
    )
    return packs, manifest


def save_packs(packs: list[CompetitorEvidencePack], manifest: CompetitorPackManifest,
               run_dir: str) -> dict:
    """Save all packs and manifest to disk.

    Returns:
        {"packs_dir": str, "manifest_path": str, "count": int}
    """
    packs_dir = Path(run_dir) / "09_competitor_packs"
    packs_dir.mkdir(parents=True, exist_ok=True)

    for pack in packs:
        filename = f"{pack.competitor_id}.json" if pack.competitor_id else f"{pack.app_name}.json"
        # Sanitize filename
        safe_name = "".join(c for c in filename if c.isalnum() or c in "._-")
        path = packs_dir / safe_name
        tmp = str(path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(pack.to_dict(), f, ensure_ascii=False, indent=2)
        tmp_path = Path(tmp)
        tmp_path.replace(path)

    manifest_path = Path(run_dir) / "09_competitor_pack_manifest.json"
    tmp = str(manifest_path) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(manifest.to_dict(), f, ensure_ascii=False, indent=2)
    Path(tmp).replace(manifest_path)

    return {
        "packs_dir": str(packs_dir),
        "manifest_path": str(manifest_path),
        "count": len(packs),
    }


def load_packs(run_dir: str) -> tuple[list[CompetitorEvidencePack], CompetitorPackManifest | None]:
    """Load previously saved packs and manifest."""
    manifest_path = Path(run_dir) / "09_competitor_pack_manifest.json"
    packs_dir = Path(run_dir) / "09_competitor_packs"

    manifest = None
    if manifest_path.exists():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest = CompetitorPackManifest(
                run_id=data.get("run_id", ""),
                core_competitor_count=data.get("core_competitor_count", 0),
                watchlist_count=data.get("watchlist_count", 0),
                candidate_count=data.get("candidate_count", 0),
                packs=data.get("packs", []),
                total_facts=data.get("total_facts", 0),
                total_direct_evidence=data.get("total_direct_evidence", 0),
                total_market_evidence=data.get("total_market_evidence", 0),
                total_data_gaps=data.get("total_data_gaps", 0),
                fingerprint=data.get("fingerprint", ""),
                schema_version=data.get("schema_version", 1),
                generated_at=data.get("generated_at", ""),
            )
        except Exception as e:
            print(f"  WARNING: Failed to load pack manifest: {e}")

    packs = []
    if packs_dir.exists():
        for f in sorted(packs_dir.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                packs.append(CompetitorEvidencePack.from_dict(data))
            except Exception as e:
                print(f"  WARNING: Failed to load pack {f.name}: {e}")

    return packs, manifest
