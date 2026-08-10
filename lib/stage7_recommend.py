"""
Stage 7: Core competitor scoring and recommendation engine.

Weighted multi-dimensional scoring: product_relevance(30%), user_scale(20%),
market_representativeness(15%), growth(15%), differentiation(10%), data_completeness(10%).

Strict data comparability rules. Never mixes incomparable metrics.
Uses competition ranking (1,1,1,4) for ties.
Each competitor scored against its OWN facts only.
"""
from __future__ import annotations

import hashlib, json, math, uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# ================================================================
# Default scoring config
# ================================================================

DEFAULT_WEIGHTS = {
    "product_relevance": 0.30,
    "user_or_market_scale": 0.20,
    "market_representativeness": 0.15,
    "growth": 0.15,
    "differentiation": 0.10,
    "data_completeness": 0.10,
}

VALID_COUNTS = {3, 4, 5}

# Stage 7 required data fields (available from App Store stage 5)
STAGE7_REQUIRED_FIELDS = [
    "rating", "rating_count", "app_name", "developer", "version",
    "first_release_date", "current_version_release_date",
]

# Optional data fields (require Qimai/market/analysis — stages 5-9)
STAGE7_OPTIONAL_FIELDS = [
    "download_count", "dau", "mau",
]

# Future-stage fields (NOT available at stage 7)
STAGE7_FUTURE_FIELDS = [
    "product_positioning", "target_audience", "core_features", "monetization_model",
]

# Sentinel values that should NOT be treated as real product families
NON_FAMILY_VALUES = {"", None, "unknown", "unclassified", "focus", "watch", "complement", "pending", "auto_excluded"}


def validate_weights(weights: dict) -> list[str]:
    """Validate scoring weights. Returns list of error messages."""
    errors = []
    total = sum(weights.values())
    if abs(total - 1.0) > 0.001:
        errors.append(f"Weight sum must be 1.0, got {total:.4f}")
    for k, v in weights.items():
        if v < 0 or v > 1:
            errors.append(f"Weight '{k}'={v} must be in [0, 1]")
    return errors


def clean_reference_product_names(raw_refs: list) -> list[str]:
    """Clean mis-parsed reference product names from user input.

    Handles cases like:
    - '的产品有原神' → '原神'
    - '鸣潮等等' → '鸣潮'
    - '类似原神' → '原神'
    """
    import re
    cleaned = []
    for ref in raw_refs:
        r = str(ref).strip()
        if not r:
            continue
        # Remove common leading/trailing noise phrases
        for noise in ['的产品有', '类似', '比如', '例如', '包括', '等等', '等', '这样的', '之类的']:
            r = r.replace(noise, '')
        # Remove punctuation artifacts
        r = re.sub(r'[、，,。.！!？?\s]+', '', r)
        if r and len(r) >= 1:
            cleaned.append(r)
    return cleaned


# ================================================================
# Score models
# ================================================================

@dataclass
class ScoreComponent:
    name: str
    raw_score: Optional[float]  # 0-100, null if missing
    weight: float
    weighted_contribution: float  # raw_score * weight, 0 if raw_score is None
    evidence: str = ""
    fact_ids: list[str] = field(default_factory=list)
    missing_reason: str = ""  # set when raw_score is None
    conflicted: bool = False

    def to_dict(self) -> dict:
        return {
            "name": self.name, "raw_score": self.raw_score,
            "weight": self.weight, "weighted_contribution": self.weighted_contribution,
            "evidence": self.evidence, "fact_ids": self.fact_ids,
            "missing_reason": self.missing_reason, "conflicted": self.conflicted,
        }


@dataclass
class CoreRecommendation:
    rank: int
    competitor_id: str
    app_name: str = ""
    total_score: float = 0.0
    component_scores: dict = field(default_factory=dict)
    selection_reason: str = ""
    represented_category: str = ""
    product_family: str = ""
    canonical_name: str = ""
    is_cloud_variant: bool = False
    is_reference_product: bool = False
    matched_reference: str = ""
    data_gaps: list[str] = field(default_factory=list)
    confidence: float = 0.0
    evidence: str = ""

    def to_dict(self) -> dict:
        return {
            "rank": self.rank, "competitor_id": self.competitor_id,
            "app_name": self.app_name, "total_score": self.total_score,
            "component_scores": {k: v.to_dict() if isinstance(v, ScoreComponent) else v
                                 for k, v in self.component_scores.items()},
            "selection_reason": self.selection_reason,
            "represented_category": self.represented_category,
            "product_family": self.product_family,
            "canonical_name": self.canonical_name,
            "is_cloud_variant": self.is_cloud_variant,
            "is_reference_product": self.is_reference_product,
            "matched_reference": self.matched_reference,
            "data_gaps": self.data_gaps, "confidence": self.confidence,
            "evidence": self.evidence,
        }


@dataclass
class NonSelected:
    competitor_id: str
    app_name: str = ""
    total_score: float = 0.0
    exclusion_reason: str = ""
    product_family: str = ""
    is_reference_product: bool = False
    matched_reference: str = ""
    missing_data: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "competitor_id": self.competitor_id, "app_name": self.app_name,
            "total_score": self.total_score, "exclusion_reason": self.exclusion_reason,
            "product_family": self.product_family,
            "is_reference_product": self.is_reference_product,
            "matched_reference": self.matched_reference,
            "missing_data": self.missing_data,
        }


# ================================================================
# Scoring logic
# ================================================================

def score_competitors(
    competitors: list[dict],
    observations: list[dict],
    canonical_facts: dict,
    stage4_data: dict,
    weights: dict = None,
    reference_products: list[str] | None = None,
) -> tuple[list[dict], list[dict], dict]:
    """Score all eligible competitors and rank them.

    Each competitor is scored against its OWN facts only.
    Facts are grouped by competitor_id — no cross-competitor fact sharing.

    Returns: (scored_competitors, non_selected, config_snapshot)
    """
    if weights is None:
        weights = dict(DEFAULT_WEIGHTS)
    if reference_products is None:
        reference_products = []

    config_hash = hashlib.sha256(
        json.dumps(weights, sort_keys=True).encode()).hexdigest()[:16]

    config_snapshot = {
        "weights": weights, "config_hash": config_hash,
        "generated_at": datetime.now().isoformat(),
        "total_competitors": len(competitors),
    }

    # Clean reference product names
    clean_refs = clean_reference_product_names(reference_products)
    from lib.normalize import normalize_app_name
    ref_norms = {r: normalize_app_name(r).lower() for r in clean_refs}

    # Group canonical facts by competitor_id — critical for correct binding
    facts_by_competitor = _group_facts_by_competitor(canonical_facts)

    # Build observation lookup by observation_id
    obs_by_id = {}
    for o in observations:
        if isinstance(o, dict):
            obs_by_id[o.get("observation_id", o.get("id", ""))] = o

    # Build product_family / canonical_name lookup from stage 5 data
    entity_info = _build_entity_info(competitors, canonical_facts)

    scored = []
    invalid_bindings = []
    for comp in competitors:
        cid = comp.get("competitor_id", "")
        relation = comp.get("stage4_pool", "")
        is_direct = relation == "focus"
        is_complementary = relation == "complement"

        # Skip complementary by default
        if is_complementary:
            continue

        # Get THIS competitor's facts only
        comp_facts = facts_by_competitor.get(cid, {})

        # Check if this is a reference product match
        matched_ref = _match_reference_product(
            comp.get("app_name", ""), ref_norms)
        is_ref = matched_ref is not None

        components = _score_all_dimensions(comp, observations, comp_facts, weights,
                                           is_direct, is_ref, cid, canonical_facts)

        # Validate fact bindings
        comp_bindings = _validate_fact_bindings(components, cid, canonical_facts, obs_by_id)
        if comp_bindings:
            invalid_bindings.extend(comp_bindings)

        total = sum(c.weighted_contribution for c in components.values())

        # Get entity info
        ei = entity_info.get(cid, {})

        scored.append({
            "competitor_id": cid,
            "app_name": comp.get("app_name", ""),
            "total_score": round(total, 2),
            "components": {k: v.to_dict() for k, v in components.items()},
            "is_direct": is_direct,
            "is_reference_product": is_ref,
            "matched_reference": matched_ref or "",
            "relation": relation,
            "product_family": ei.get("product_family", ""),
            "canonical_name": ei.get("canonical_name", ""),
            "is_cloud_variant": ei.get("is_cloud_variant", False),
            "invalid_fact_bindings": comp_bindings,
        })

    # ── Multi-level tie-break sorting ──
    def _sort_key(item):
        comps = item.get("components", {})
        pr = comps.get("product_relevance", {})
        dc = comps.get("data_completeness", {})
        us = comps.get("user_or_market_scale", {})

        pr_raw = pr.get("raw_score", 0) or 0
        dc_raw = dc.get("raw_score", 0) or 0
        us_raw = us.get("raw_score", 0) or 0

        return (
            -item["total_score"],      # 1. total_score desc
            -item["is_direct"],        # 2. direct first
            -item["is_reference_product"],  # 3. reference match
            -(pr_raw or 0),            # 4. relevance desc
            -(dc_raw or 0),            # 5. data completeness desc
            -(us_raw or 0),            # 6. scale desc
        )

    scored.sort(key=_sort_key)

    top_selected = scored[:min(5, len(scored))]
    non_selected = [
        NonSelected(
            competitor_id=s["competitor_id"], app_name=s.get("app_name", ""),
            total_score=s["total_score"],
            exclusion_reason="Lower score" if s["total_score"] < (top_selected[-1]["total_score"] if top_selected else 0)
            else f"Beyond top {min(5, len(scored))}",
            product_family=s.get("product_family", ""),
            is_reference_product=s.get("is_reference_product", False),
            matched_reference=s.get("matched_reference", ""),
        ).to_dict()
        for s in scored[min(5, len(scored)):]
    ]

    return top_selected, non_selected, config_snapshot


def _build_entity_info(competitors: list[dict], canonical_facts: dict) -> dict[str, dict]:
    """Build product_family / canonical_name / cloud variant info from stage 5 data."""
    info = {}
    for comp in competitors:
        cid = comp.get("competitor_id", "")
        info[cid] = {
            "product_family": comp.get("product_family", ""),
            "canonical_name": comp.get("canonical_name", comp.get("normalized_name", "")),
            "is_cloud_variant": comp.get("is_cloud_variant", False),
            "canonical_product_id": comp.get("canonical_product_id", cid),
            "variant_names": comp.get("variant_names", []),
            "source_app_ids": comp.get("source_app_ids", []),
        }
    return info


def _match_reference_product(app_name: str, ref_norms: dict[str, str]) -> Optional[str]:
    """Check if app_name matches any reference product. Returns the matched reference name or None.

    Handles series/franchise names: '崩坏系列' matches '崩坏3', '崩坏：星穹铁道' etc.
    """
    from lib.normalize import normalize_app_name
    app_norm = normalize_app_name(str(app_name)).lower()
    for ref_orig, ref_norm in ref_norms.items():
        if not ref_norm:
            continue
        # Direct match
        if ref_norm in app_norm or app_norm in ref_norm:
            return ref_orig
        # Series/franchise match: remove '系列' suffix and retry
        if '系列' in ref_norm:
            base = ref_norm.replace('系列', '')
            if base and (base in app_norm or app_norm.startswith(base)):
                return ref_orig
        # Remove '等等' suffix and retry
        if ref_norm.endswith('等等'):
            base = ref_norm[:-2]
            if base and (base in app_norm or app_norm in base):
                return ref_orig
    return None


def _group_facts_by_competitor(canonical_facts: dict) -> dict[str, dict[str, dict]]:
    """Group canonical facts by competitor_id, then by metric_name."""
    grouped = {}
    facts_list = canonical_facts.get("canonical_facts", []) if isinstance(canonical_facts, dict) else []
    if not isinstance(facts_list, list):
        facts_list = []
    for cf in facts_list:
        if isinstance(cf, dict):
            cid = cf.get("competitor_id", "")
            if cid not in grouped:
                grouped[cid] = {}
            grouped[cid][cf.get("metric_name", "")] = cf
    return grouped


def _validate_fact_bindings(components: dict, competitor_id: str,
                            canonical_facts: dict,
                            obs_by_id: dict) -> list[dict]:
    """Validate that all fact_ids used in scoring belong to the given competitor."""
    invalid = []
    facts_list = canonical_facts.get("canonical_facts", []) if isinstance(canonical_facts, dict) else []
    if not isinstance(facts_list, list):
        return invalid

    fact_to_comp = {}
    for f in facts_list:
        if isinstance(f, dict):
            obs_id = f.get("selected_observation_id", "")
            if obs_id:
                fact_to_comp[obs_id] = f.get("competitor_id", "")

    for comp_name, comp in components.items():
        if hasattr(comp, 'fact_ids'):
            fids = comp.fact_ids
        elif isinstance(comp, dict):
            fids = comp.get("fact_ids", [])
        else:
            continue

        for fid in fids:
            actual_cid = fact_to_comp.get(fid, "")
            if actual_cid and actual_cid != competitor_id:
                invalid.append({
                    "fact_id": fid,
                    "used_by_competitor": competitor_id,
                    "belongs_to_competitor": actual_cid,
                    "component": comp_name,
                })

    return invalid


def _score_all_dimensions(comp, observations, comp_facts, weights, is_direct,
                          is_reference, competitor_id="", canonical_facts=None):
    """Score all dimensions using only this competitor's facts."""
    components = {}

    # 1. Product relevance — boosted for reference products
    components["product_relevance"] = _score_relevance(comp, is_direct, is_reference, weights["product_relevance"])

    # 2. User/market scale — uses THIS competitor's facts only
    components["user_or_market_scale"] = _score_scale(comp, observations, comp_facts, weights["user_or_market_scale"], competitor_id)

    # 3. Market representativeness
    components["market_representativeness"] = _score_representativeness(comp, comp_facts, weights["market_representativeness"])

    # 4. Growth
    components["growth"] = _score_growth(comp, observations, comp_facts, weights["growth"])

    # 5. Differentiation
    components["differentiation"] = _score_differentiation(comp, is_direct, weights["differentiation"])

    # 6. Data completeness — split into required and optional
    components["data_completeness"] = _score_completeness(comp, comp_facts, weights["data_completeness"])

    return components


def _score_relevance(comp, is_direct, is_reference, weight) -> ScoreComponent:
    """Score product relevance. Reference products get a boost."""
    if is_reference and is_direct:
        raw = 95.0
        evidence = "Stage 4 confirmed direct competitor + user reference product match"
    elif is_direct:
        raw = 85.0
        evidence = "Stage 4 confirmed direct competitor"
    elif is_reference:
        raw = 70.0
        evidence = "User reference product match (indirect classification)"
    else:
        raw = 45.0
        evidence = "Stage 4 indirect/alternative competitor"
    return ScoreComponent(
        name="product_relevance", raw_score=raw, weight=weight,
        weighted_contribution=round(raw * weight, 2),
        evidence=evidence, fact_ids=[],
    )


def _score_scale(comp, observations, comp_facts, weight, competitor_id="") -> ScoreComponent:
    """Score user/market scale using this competitor's facts only.

    Uses rating_count as primary differentiator (log-scale, no ceiling).
    Rating is used as secondary signal.
    """
    rating_fact = comp_facts.get("rating", {})
    download_fact = comp_facts.get("download_count", {})
    rating_count_fact = comp_facts.get("rating_count", {})

    # Priority 1: download count (best scale metric)
    if download_fact and download_fact.get("canonical_value"):
        try:
            val_float = float(download_fact["canonical_value"])
            if val_float > 0:
                raw = min(100, max(5, math.log10(val_float) * 12))
            else:
                raw = 5
        except (ValueError, TypeError):
            raw = 50
        return ScoreComponent(
            name="user_or_market_scale", raw_score=round(raw, 1),
            weight=weight, weighted_contribution=round(raw * weight, 2),
            evidence=f"Downloads: {download_fact['canonical_value']}",
            fact_ids=[download_fact.get("selected_observation_id", "")],
        )

    # Priority 2: rating_count + rating as combined scale proxy
    # Use log-scale WITHOUT ceiling for rating_count to differentiate
    if rating_count_fact and rating_count_fact.get("canonical_value"):
        try:
            rc = float(rating_count_fact["canonical_value"])
            if rc > 0:
                # Log-scale: 1K→30, 10K→50, 100K→70, 1M→90, 10M→110
                raw = min(100, math.log10(rc + 1) * 14)
            else:
                raw = 10
        except (ValueError, TypeError):
            raw = 30

        fact_ids = [rating_count_fact.get("selected_observation_id", "")]
        evidence = f"Rating count: {int(rc):,}"

        # Rating provides fine-tuning within same order of magnitude
        if rating_fact and rating_fact.get("canonical_value"):
            try:
                rv = float(rating_fact["canonical_value"])
                rating_adj = (rv - 3.5) * 5  # 3.5→0, 4.0→2.5, 4.5→5, 5.0→7.5
                raw += max(-10, min(10, rating_adj))
                evidence += f" | Rating: {rv:.2f}"
                fact_ids.append(rating_fact.get("selected_observation_id", ""))
            except (ValueError, TypeError):
                pass

        return ScoreComponent(
            name="user_or_market_scale", raw_score=round(raw, 1),
            weight=weight, weighted_contribution=round(raw * weight, 2),
            evidence=evidence, fact_ids=fact_ids,
        )

    # Priority 3: rating only
    if rating_fact and rating_fact.get("canonical_value"):
        try:
            val_float = float(rating_fact["canonical_value"])
            raw = max(10, val_float * 15)  # 3.0→45, 4.0→60, 5.0→75
        except (ValueError, TypeError):
            raw = 30
        return ScoreComponent(
            name="user_or_market_scale", raw_score=round(raw, 1),
            weight=weight, weighted_contribution=round(raw * weight, 2),
            evidence=f"Rating only: {rating_fact['canonical_value']}",
            fact_ids=[rating_fact.get("selected_observation_id", "")],
        )

    return ScoreComponent(
        name="user_or_market_scale", raw_score=None, weight=weight,
        weighted_contribution=0.0,
        evidence="", missing_reason="No comparable scale metric available",
    )


def _score_representativeness(comp, comp_facts, weight) -> ScoreComponent:
    """Score market representativeness using this competitor's facts only."""
    fact_ids = []
    evidence_parts = []

    rank_fact = comp_facts.get("store_rank", {})
    if rank_fact and rank_fact.get("canonical_value"):
        val = rank_fact["canonical_value"]
        raw = max(0, 100 - val * 10)
        evidence_parts.append(f"Store rank: {val}")
        fact_ids.append(rank_fact.get("selected_observation_id", ""))

    cat_rank_fact = comp_facts.get("category_rank", {})
    if cat_rank_fact and cat_rank_fact.get("canonical_value"):
        val = cat_rank_fact["canonical_value"]
        if not evidence_parts:
            raw = max(0, 100 - val * 10)
        evidence_parts.append(f"Category rank: {val}")
        fact_ids.append(cat_rank_fact.get("selected_observation_id", ""))

    if evidence_parts:
        return ScoreComponent(
            name="market_representativeness", raw_score=round(raw, 1),
            weight=weight, weighted_contribution=round(raw * weight, 2),
            evidence="; ".join(evidence_parts), fact_ids=fact_ids,
        )

    return ScoreComponent(
        name="market_representativeness", raw_score=None, weight=weight,
        weighted_contribution=0.0, missing_reason="No representativeness data",
    )


def _score_growth(comp, observations, comp_facts, weight) -> ScoreComponent:
    """Growth requires at least 2 comparable time points."""
    # Check for version history as minimal growth signal
    first_release = comp_facts.get("first_release_date", {})
    current_release = comp_facts.get("current_version_release_date", {})
    if first_release and current_release:
        ft = first_release.get("canonical_text", "")
        ct = current_release.get("canonical_text", "")
        if ft and ct and ft != ct:
            # Has update history — minimal growth signal
            raw = 30.0
            return ScoreComponent(
                name="growth", raw_score=raw, weight=weight,
                weighted_contribution=round(raw * weight, 2),
                evidence=f"Has version history (first={ft[:10]}, latest={ct[:10]})",
                fact_ids=[
                    first_release.get("selected_observation_id", ""),
                    current_release.get("selected_observation_id", ""),
                ],
            )

    return ScoreComponent(
        name="growth", raw_score=None, weight=weight,
        weighted_contribution=0.0,
        missing_reason="insufficient_time_series",
    )


def _score_differentiation(comp, is_direct, weight) -> ScoreComponent:
    if not is_direct:
        raw = 60.0
        return ScoreComponent(
            name="differentiation", raw_score=raw, weight=weight,
            weighted_contribution=round(raw * weight, 2),
            evidence="Indirect/alternative competitor — different product form",
        )
    raw = 20.0
    return ScoreComponent(
        name="differentiation", raw_score=raw, weight=weight,
        weighted_contribution=round(raw * weight, 2),
        evidence="Direct competitor — similar product form",
    )


def _score_completeness(comp, comp_facts, weight) -> ScoreComponent:
    """Score data completeness using stage 7 available fields only.

    Splits into:
    - core_identity: app_name, developer, version (App Store baseline)
    - app_store_metrics: rating, rating_count, first_release_date, current_version_release_date
    - optional: download_count, dau, mau (Qimai/external)
    - future: product_positioning, target_audience, etc. (NOT counted for stage 7)

    Stage 7 denominator = STAGE7_REQUIRED_FIELDS (7 fields from App Store).
    Optional fields contribute bonus, not penalty.
    """
    # Core stage 7 fields from App Store
    available_required = sum(
        1 for k in STAGE7_REQUIRED_FIELDS
        if k in comp_facts and (comp_facts[k].get("canonical_value") is not None
                                or comp_facts[k].get("canonical_text"))
    )
    required_pct = (available_required / len(STAGE7_REQUIRED_FIELDS)) * 100

    # Optional bonus (Qimai/external)
    available_optional = sum(
        1 for k in STAGE7_OPTIONAL_FIELDS
        if k in comp_facts and (comp_facts[k].get("canonical_value") is not None
                                or comp_facts[k].get("canonical_text"))
    )
    optional_bonus = (available_optional / max(len(STAGE7_OPTIONAL_FIELDS), 1)) * 10

    raw = min(100, required_pct + optional_bonus)

    return ScoreComponent(
        name="data_completeness", raw_score=round(raw, 1),
        weight=weight, weighted_contribution=round(raw * weight, 2),
        evidence=f"{available_required}/{len(STAGE7_REQUIRED_FIELDS)} stage7 fields (+{available_optional} optional)",
    )


# ================================================================
# Competition ranking (1,1,1,4 — not 1,1,2)
# ================================================================

def recommend_core(
    scored: list[dict],
    count: int = 3,
    close_rank_threshold: float = 0.01,
) -> tuple[list[CoreRecommendation], list[NonSelected], dict]:
    """Select top N core competitors from scored list.

    Uses COMPETITION ranking: tied scores get same rank, next rank skips.
    Example: 50,50,50,49 → ranks 1,1,1,4

    At top-K boundary with ties, all tied candidates are included in
    tie_candidates for human review — no arbitrary truncation.
    """
    if count not in VALID_COUNTS:
        raise ValueError(f"count must be 3, 4, or 5, got {count}")

    if len(scored) < count:
        return [], [], {
            "recommendation_status": "insufficient_eligible_candidates",
            "eligible_count": len(scored),
            "required_count": count,
            "stage7_complete": False,
        }

    # ── Competition ranking computation ──
    rank_before_tiebreak = {}
    for i, s in enumerate(scored):
        rank_before_tiebreak[s.get("competitor_id", "")] = i + 1

    # Assign competition ranks
    current_rank = 1
    prev_score = None
    for i, s in enumerate(scored):
        score = s.get("total_score", 0)
        if prev_score is not None and abs(score - prev_score) > 0.001:
            current_rank = i + 1  # Competition ranking: skip tied positions
        s["competition_rank"] = current_rank
        s["rank_before_tiebreak"] = rank_before_tiebreak.get(s.get("competitor_id", ""), i + 1)
        prev_score = score

    # ── Top-K boundary handling ──
    # If the K-th position has ties extending beyond K, include all tied in
    # a tie_candidates pool for human decision.
    selected = []
    tie_candidates = []
    seen_ranks = set()

    for s in scored:
        comp_rank = s.get("competition_rank", 1)
        if comp_rank <= count:
            if comp_rank not in seen_ranks or len(selected) < count:
                selected.append(s)
                seen_ranks.add(comp_rank)
        elif len(selected) < count:
            # Boundary tie: this candidate has same score as position K
            selected.append(s)
        else:
            break

    # Detect boundary ties
    boundary_tied = []
    if len(scored) > len(selected):
        last_selected_score = selected[-1].get("total_score", 0) if selected else 0
        for s in scored[len(selected):]:
            if abs(s.get("total_score", 0) - last_selected_score) < 0.001:
                boundary_tied.append(s)
            else:
                break

    non_selected_list = scored[len(selected):]

    # ── Build recommendations ──
    recommendations = []
    for i, s in enumerate(selected):
        comp_rank = s.get("competition_rank", i + 1)
        tie_reasons = []

        # Check if tied with previous
        if i > 0:
            prev = selected[i - 1].get("total_score", 0)
            curr = s.get("total_score", 0)
            if abs(curr - prev) < 0.001:
                tie_reasons.append(f"competition_rank={comp_rank} (tied)")

        # Check close rank to next non-selected
        score_gap_to_next = None
        if i == len(selected) - 1 and non_selected_list:
            next_score = non_selected_list[0].get("total_score", 0)
            score_gap_to_next = round(abs(s["total_score"] - next_score), 4)
            if score_gap_to_next < close_rank_threshold:
                tie_reasons.append(f"Close rank with next (gap={score_gap_to_next})")
        elif i < len(selected) - 1:
            score_gap_to_next = round(abs(s["total_score"] - selected[i + 1]["total_score"]), 4)

        recommendations.append(CoreRecommendation(
            rank=comp_rank,
            competitor_id=s["competitor_id"],
            app_name=s.get("app_name", ""),
            total_score=s["total_score"],
            component_scores=s.get("components", {}),
            selection_reason=(
                f"Competition rank {comp_rank}, score={s['total_score']:.1f}"
                + (f" (tie-broken)" if tie_reasons else "")
            ),
            represented_category=s.get("relation", "unknown"),
            product_family=s.get("product_family", ""),
            canonical_name=s.get("canonical_name", ""),
            is_cloud_variant=s.get("is_cloud_variant", False),
            is_reference_product=s.get("is_reference_product", False),
            matched_reference=s.get("matched_reference", ""),
            data_gaps=_find_data_gaps(s),
            confidence=0.7 if s.get("is_direct") else 0.5,
        ))

        s["final_rank"] = comp_rank
        s["tie_break_reasons"] = tie_reasons
        s["score_gap_to_next"] = score_gap_to_next

    non_sel = []
    for s in non_selected_list:
        non_sel.append(NonSelected(
            competitor_id=s["competitor_id"],
            app_name=s.get("app_name", ""),
            total_score=s["total_score"],
            exclusion_reason=(
                "Tied at boundary — needs human review"
                if any(abs(s.get("total_score", 0) - b.get("total_score", 0)) < 0.001
                       for b in boundary_tied)
                else f"Outside top {count}"
            ),
            product_family=s.get("product_family", ""),
            is_reference_product=s.get("is_reference_product", False),
            matched_reference=s.get("matched_reference", ""),
        ))

    # Add boundary-tied metadata
    status = {"recommendation_status": "ok"}
    if boundary_tied:
        status["boundary_tie"] = True
        status["tie_candidates"] = [
            {"competitor_id": b["competitor_id"], "app_name": b.get("app_name", ""),
             "total_score": b["total_score"]}
            for b in boundary_tied
        ]

    return recommendations, non_sel, status


def _find_data_gaps(scored: dict) -> list[str]:
    gaps = []
    comps = scored.get("components", {})
    for name, comp in comps.items():
        c = comp if isinstance(comp, dict) else comp.to_dict()
        if c.get("missing_reason"):
            gaps.append(f"{name}: {c['missing_reason']}")
    return gaps
