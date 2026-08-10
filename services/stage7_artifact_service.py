"""
Stage 7 Artifact Service — unified stage 7 data access layer.

Used by CLI, API, AutoReviewer, and WorkflowOrchestrator.
No module should parse stage 7 files directly — all access goes through this service.

Contract:
- Pre-confirmation: 07_core_recommendations.json (field: "recommendations")
- Post-confirmation: 07_core_competitors.json (field: "core_competitors")
- Status: 07_stage_status.json
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


# ═══════════════════════════════════════════════════════════════════
# Data models
# ═══════════════════════════════════════════════════════════════════

@dataclass
class ReviewMetrics:
    """Metrics computed during auto-review of stage 7 recommendations."""
    recommended_count: int = 0
    unique_product_count: int = 0
    reference_recall: float = 0.0
    average_confidence: float = 0.0
    average_data_completeness: float = 0.0
    stage7_required_data_completeness: float = 0.0
    optional_data_completeness: float = 0.0
    top_k_score_gap: float = 0.0
    score_gap_3_to_4: float = 0.0
    tied_top_count: int = 0
    tie_at_boundary: bool = False
    invalid_fact_binding_count: int = 0
    duplicate_known_family_count: int = 0
    missing_product_family_count: int = 0

    def to_dict(self) -> dict:
        return {
            "recommended_count": self.recommended_count,
            "unique_product_count": self.unique_product_count,
            "reference_recall": self.reference_recall,
            "average_confidence": self.average_confidence,
            "average_data_completeness": self.average_data_completeness,
            "stage7_required_data_completeness": self.stage7_required_data_completeness,
            "optional_data_completeness": self.optional_data_completeness,
            "top_k_score_gap": self.top_k_score_gap,
            "score_gap_3_to_4": self.score_gap_3_to_4,
            "tied_top_count": self.tied_top_count,
            "tie_at_boundary": self.tie_at_boundary,
            "invalid_fact_binding_count": self.invalid_fact_binding_count,
            "duplicate_known_family_count": self.duplicate_known_family_count,
            "missing_product_family_count": self.missing_product_family_count,
        }


# ═══════════════════════════════════════════════════════════════════
# Service
# ═══════════════════════════════════════════════════════════════════

class Stage7ArtifactService:
    """Unified stage 7 artifact access — single source of truth."""

    def __init__(self, runs_base: str = "runs"):
        self.runs_base = Path(runs_base)

    def _run_dir(self, run_id: str) -> Path:
        return self.runs_base / run_id

    def _load_json(self, run_id: str, filename: str) -> dict | None:
        path = self._run_dir(run_id) / filename
        if not path.exists():
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, FileNotFoundError):
            return None

    def _save_json(self, run_id: str, filename: str, data: dict) -> None:
        path = self._run_dir(run_id) / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ── Loading ──

    def has_recommendations(self, run_id: str) -> bool:
        """Check if 07_core_recommendations.json exists."""
        return (self._run_dir(run_id) / "07_core_recommendations.json").exists()

    def has_core_competitors(self, run_id: str) -> bool:
        """Check if 07_core_competitors.json exists."""
        return (self._run_dir(run_id) / "07_core_competitors.json").exists()

    def load_recommendations(self, run_id: str) -> dict | None:
        """Load 07_core_recommendations.json. Returns None if not found."""
        return self._load_json(run_id, "07_core_recommendations.json")

    def load_core_competitors(self, run_id: str) -> dict | None:
        """Load 07_core_competitors.json. Returns None if not found."""
        return self._load_json(run_id, "07_core_competitors.json")

    def load_stage_status(self, run_id: str) -> dict | None:
        """Load 07_stage_status.json. Returns None if not found."""
        return self._load_json(run_id, "07_stage_status.json")

    def load_stage7_data(self, run_id: str,
                         stage7_data: dict | None = None) -> dict | None:
        """Load stage 7 data with priority:
        1. Caller-provided stage7_data
        2. 07_core_recommendations.json
        3. 07_core_competitors.json (historical compatibility only)
        """
        if stage7_data is not None:
            return stage7_data
        recs = self.load_recommendations(run_id)
        if recs:
            return recs
        return self.load_core_competitors(run_id)

    def get_recommendations(self, run_id: str,
                            stage7_data: dict | None = None) -> list[dict]:
        """Get the recommendations list from stage 7 data.

        Returns the 'recommendations' field from 07_core_recommendations.json,
        or falls back to 'core_competitors' from 07_core_competitors.json.
        """
        data = self.load_stage7_data(run_id, stage7_data)
        if not data:
            return []
        recs = data.get("recommendations", [])
        if recs:
            return recs
        # Historical fallback
        return data.get("core_competitors", [])

    def get_non_selected(self, run_id: str,
                         stage7_data: dict | None = None) -> list[dict]:
        """Get non-selected competitors from stage 7 data."""
        data = self.load_stage7_data(run_id, stage7_data)
        if not data:
            return []
        return data.get("non_selected", [])

    # ── Validation ──

    def validate_recommendations(self, recommendations: list[dict]) -> list[str]:
        """Validate recommendation structure. Returns list of error messages."""
        errors = []
        if not recommendations:
            errors.append("recommendations is empty")
            return errors

        required_fields = ["competitor_id", "app_name", "rank", "total_score"]
        seen_ids = set()
        for i, rec in enumerate(recommendations):
            for field in required_fields:
                if field not in rec:
                    errors.append(f"Recommendation[{i}] missing field: {field}")
            cid = rec.get("competitor_id", "")
            if cid and cid in seen_ids:
                errors.append(f"Duplicate competitor_id in recommendations: {cid}")
            seen_ids.add(cid)

            # Validate component_scores structure
            comps = rec.get("component_scores", {})
            if not comps:
                errors.append(f"Recommendation[{i}] ({cid}): no component_scores")

        return errors

    # ── Metrics ──

    def calculate_review_metrics(
        self,
        recommendations: list[dict],
        canonical_facts: dict | None = None,
        stage4_data: dict | None = None,
        reference_products: list[str] | None = None,
        non_selected: list[dict] | None = None,
    ) -> ReviewMetrics:
        """Calculate all review metrics for auto-review."""
        metrics = ReviewMetrics()
        metrics.recommended_count = len(recommendations)

        # Unique product count (by competitor_id)
        cids = {r.get("competitor_id", "") for r in recommendations}
        metrics.unique_product_count = len(cids)

        # Average confidence
        confs = [r.get("confidence", 0) for r in recommendations if r.get("confidence")]
        if confs:
            metrics.average_confidence = round(sum(confs) / len(confs), 4)

        # Average data completeness
        comps = []
        for r in recommendations:
            cs = r.get("component_scores", {})
            dc = cs.get("data_completeness", {})
            if isinstance(dc, dict):
                raw = dc.get("raw_score")
                if raw is not None:
                    comps.append(raw)
        if comps:
            metrics.average_data_completeness = round(sum(comps) / len(comps), 2)

        # Tied top count
        if recommendations:
            top_score = recommendations[0].get("total_score", 0)
            metrics.tied_top_count = sum(
                1 for r in recommendations
                if abs(r.get("total_score", 0) - top_score) < 0.001
            )

        # Invalid fact binding count
        metrics.invalid_fact_binding_count = self._count_invalid_bindings(
            recommendations, canonical_facts)

        # Duplicate product family count (only known, non-empty families)
        metrics.duplicate_known_family_count = self._count_duplicate_families(recommendations)
        metrics.missing_product_family_count = self._count_missing_families(recommendations)

        # Stage 7 required vs optional data completeness
        metrics.stage7_required_data_completeness = self._compute_required_completeness(
            recommendations, canonical_facts)
        metrics.optional_data_completeness = self._compute_optional_completeness(
            recommendations, canonical_facts)

        # Score gap 3 to 4 (from non_selected)
        non_sel = non_selected or []
        if recommendations and non_sel:
            try:
                score3 = float(recommendations[-1].get("total_score", 0))
                score4 = float(non_sel[0].get("total_score", 0))
                metrics.score_gap_3_to_4 = round(abs(score3 - score4), 4)
            except (ValueError, IndexError, TypeError):
                pass

        # Tie at boundary
        if non_sel and recommendations:
            last_rec_score = recommendations[-1].get("total_score", 0)
            first_non_score = non_sel[0].get("total_score", 0)
            metrics.tie_at_boundary = abs(last_rec_score - first_non_score) < 0.001

        # Reference recall — use cleaned reference names
        if reference_products:
            from lib.stage7_recommend import clean_reference_product_names
            clean_refs = clean_reference_product_names(reference_products)
            metrics.reference_recall = self._compute_reference_recall(
                recommendations, clean_refs, canonical_facts)
        else:
            metrics.reference_recall = 1.0  # No refs specified
            metrics.reference_recall = self._compute_reference_recall(
                recommendations, reference_products, canonical_facts)

        return metrics

    def _count_invalid_bindings(self, recommendations: list[dict],
                                canonical_facts: dict | None) -> int:
        """Count fact_id references that don't belong to the right competitor."""
        if not canonical_facts:
            return 0
        facts_list = canonical_facts.get("canonical_facts", []) if isinstance(canonical_facts, dict) else []
        # Build fact_id → competitor_id map
        fact_to_comp = {}
        for f in facts_list:
            if isinstance(f, dict):
                obs_id = f.get("selected_observation_id", "")
                if obs_id:
                    fact_to_comp[obs_id] = f.get("competitor_id", "")

        invalid_count = 0
        for rec in recommendations:
            rec_cid = rec.get("competitor_id", "")
            comps = rec.get("component_scores", {})
            for comp_name, comp in comps.items():
                if isinstance(comp, dict):
                    for fid in comp.get("fact_ids", []):
                        fact_cid = fact_to_comp.get(fid, "")
                        if fact_cid and fact_cid != rec_cid:
                            invalid_count += 1
        return invalid_count

    # Sentinel values that should NOT be treated as real product families
    NON_FAMILY_VALUES = {"", None, "unknown", "unclassified", "focus",
                         "watch", "complement", "pending", "auto_excluded"}

    def _count_duplicate_families(self, recommendations: list[dict]) -> int:
        """Count duplicate product families — only non-empty, known families.

        Empty strings, null, 'unknown', 'focus', 'watch' etc. are NOT families.
        Only same non-empty canonical product_family counts as duplicate.
        """
        families = []
        for rec in recommendations:
            fam = rec.get("product_family", rec.get("represented_category", ""))
            if fam and fam not in self.NON_FAMILY_VALUES and str(fam).strip():
                families.append(str(fam).strip())
        if not families:
            return 0
        return len(families) - len(set(families))

    def _count_missing_families(self, recommendations: list[dict]) -> int:
        """Count recommendations without a valid product_family."""
        count = 0
        for rec in recommendations:
            fam = rec.get("product_family", rec.get("represented_category", ""))
            if not fam or fam in self.NON_FAMILY_VALUES or not str(fam).strip():
                count += 1
        return count

    def _compute_required_completeness(self, recommendations: list[dict],
                                        canonical_facts: dict | None) -> float:
        """Compute average stage 7 required data completeness across recommendations.

        Uses only stage 7 available fields (App Store data), not future-stage fields.
        """
        from lib.stage7_recommend import STAGE7_REQUIRED_FIELDS
        if not recommendations:
            return 0.0
        scores = []
        for rec in recommendations:
            cid = rec.get("competitor_id", "")
            comp_facts = self.get_facts_for_competitor(canonical_facts, cid)
            available = sum(
                1 for k in STAGE7_REQUIRED_FIELDS
                if k in comp_facts and (comp_facts[k].get("canonical_value") is not None
                                        or comp_facts[k].get("canonical_text"))
            )
            scores.append(available / max(len(STAGE7_REQUIRED_FIELDS), 1) * 100)
        return round(sum(scores) / len(scores), 2)

    def _compute_optional_completeness(self, recommendations: list[dict],
                                        canonical_facts: dict | None) -> float:
        """Compute average optional (Qimai/external) data completeness."""
        from lib.stage7_recommend import STAGE7_OPTIONAL_FIELDS
        if not recommendations:
            return 0.0
        scores = []
        for rec in recommendations:
            cid = rec.get("competitor_id", "")
            comp_facts = self.get_facts_for_competitor(canonical_facts, cid)
            available = sum(
                1 for k in STAGE7_OPTIONAL_FIELDS
                if k in comp_facts and (comp_facts[k].get("canonical_value") is not None
                                        or comp_facts[k].get("canonical_text"))
            )
            scores.append(available / max(len(STAGE7_OPTIONAL_FIELDS), 1) * 100)
        return round(sum(scores) / len(scores), 2)

    def _compute_reference_recall(self, recommendations: list[dict],
                                  reference_products: list[str],
                                  canonical_facts: dict | None) -> float:
        """Compute reference product recall rate."""
        if not reference_products:
            return 1.0
        from lib.normalize import normalize_app_name
        ref_norms = set()
        for r in reference_products:
            r = str(r).strip()
            if r:
                ref_norms.add(normalize_app_name(r).lower())

        rec_names = set()
        for rec in recommendations:
            name = str(rec.get("app_name", "")).strip()
            if name:
                rec_names.add(normalize_app_name(name).lower())

        found = 0
        for rn in ref_norms:
            for rcn in rec_names:
                if rn and (rn in rcn or rcn in rn):
                    found += 1
                    break
        return round(found / max(len(ref_norms), 1), 4)

    # ── Confirmation ──

    def confirm_recommendations(
        self,
        run_id: str,
        recommendations: list[dict] | None = None,
        confirmation_source: str = "auto_review",
        review_mode: str = "exception_only",
    ) -> dict:
        """Convert recommendations to formal core_competitors format.

        Args:
            run_id: The run ID.
            recommendations: The recommendations list. If None, loads from file.
            confirmation_source: "auto_review" or "human_review" or
                                "human_accepted_auto_recommendation".
            review_mode: The review mode for the confirmation record.

        Returns:
            The core_competitors dict suitable for writing to 07_core_competitors.json.
        """
        if recommendations is None:
            recommendations = self.get_recommendations(run_id)
        if not recommendations:
            raise ValueError("No recommendations available to confirm")

        confirmed_at = datetime.now().isoformat()
        core_competitors = []
        for rec in recommendations:
            entry = {
                "competitor_id": rec.get("competitor_id", ""),
                "app_name": rec.get("app_name", ""),
                "rank": rec.get("rank", 0),
                "total_score": rec.get("total_score", 0),
                "component_scores": rec.get("component_scores", {}),
                "selection_reason": rec.get("selection_reason", ""),
                "represented_category": rec.get("represented_category", ""),
                "data_gaps": rec.get("data_gaps", []),
                "confidence": rec.get("confidence", 0),
                "evidence": rec.get("evidence", ""),
                "confirmed_at": confirmed_at,
            }
            core_competitors.append(entry)

        # Load non-selected for evidence_refs
        non_selected = self.get_non_selected(run_id)

        result = {
            "run_id": run_id,
            "core_competitors": core_competitors,
            "count": len(core_competitors),
            "stage7_complete": True,
            "confirmation_source": confirmation_source,
            "decision_source": confirmation_source,
            "review_mode": review_mode,
            "confirmed_at": confirmed_at,
            "evidence_refs": [
                "07_core_recommendations.json",
                "07_core_scorecard.xlsx",
                "07_stage_status.json",
                "05_canonical_facts.json",
                "06_competitor_classifications.json",
            ],
            "non_selected_count": len(non_selected),
        }
        return result

    def persist_core_competitors(self, run_id: str, data: dict) -> None:
        """Write 07_core_competitors.json."""
        self._save_json(run_id, "07_core_competitors.json", data)

    def update_stage_status(self, run_id: str, stage7_complete: bool = False,
                            confirmation_source: str = "",
                            status: str = "awaiting_confirmation") -> None:
        """Update 07_stage_status.json."""
        existing = self.load_stage_status(run_id) or {}
        st = {
            "stage": 7,
            "run_id": run_id,
            "stage7_status": "complete" if stage7_complete else status,
            "stage7_complete": stage7_complete,
            "formal_complete": stage7_complete,
            "final": stage7_complete,
            "not_for_final_report": not stage7_complete,
            "draft": False,
            "recommendation_status": existing.get("recommendation_status", "ok"),
            "recommended_count": existing.get("recommended_count", 0),
            "requested_count": existing.get("requested_count", 3),
            "confirmation_source": confirmation_source,
            "generated_at": datetime.now().isoformat(),
        }
        self._save_json(run_id, "07_stage_status.json", st)

    # ── Fact binding helpers ──

    def group_facts_by_competitor(self, canonical_facts: dict | None) -> dict[str, list[dict]]:
        """Group canonical facts by competitor_id.

        Returns: {competitor_id: [fact_dict, ...]}
        """
        if not canonical_facts:
            return {}
        facts_list = canonical_facts.get("canonical_facts", []) if isinstance(canonical_facts, dict) else []
        grouped = {}
        for f in facts_list:
            if isinstance(f, dict):
                cid = f.get("competitor_id", "")
                if cid not in grouped:
                    grouped[cid] = []
                grouped[cid].append(f)
        return grouped

    def get_facts_for_competitor(self, canonical_facts: dict | None,
                                 competitor_id: str) -> dict[str, dict]:
        """Get canonical facts for a specific competitor, keyed by metric_name.

        Returns: {metric_name: fact_dict}
        """
        grouped = self.group_facts_by_competitor(canonical_facts)
        comp_facts = grouped.get(competitor_id, [])
        return {f.get("metric_name", ""): f for f in comp_facts}

    def validate_fact_binding(self, fact_id: str, competitor_id: str,
                              canonical_facts: dict | None) -> bool:
        """Check that a fact_id belongs to the given competitor_id."""
        if not canonical_facts or not fact_id:
            return True  # Can't validate without data
        facts_list = canonical_facts.get("canonical_facts", []) if isinstance(canonical_facts, dict) else []
        for f in facts_list:
            if isinstance(f, dict) and f.get("selected_observation_id") == fact_id:
                return f.get("competitor_id", "") == competitor_id
        return True  # Fact not found in canonical — can't validate, assume OK

    # ── Reference product analysis ──

    def find_reference_products(
        self,
        run_id: str,
        recommendations: list[dict] | None = None,
        non_selected: list[dict] | None = None,
    ) -> dict:
        """Analyze whether user reference products were found and recommended.

        Returns dict with: found_in_top, found_not_selected, not_found, recall_rate
        """
        brief = self._load_json(run_id, "01_product_brief.json") or {}
        refs = brief.get("reference_products", [])
        if isinstance(refs, dict):
            refs = refs.get("value", []) or []
        if isinstance(refs, str):
            refs = [refs]

        if not refs:
            return {"found_in_top": [], "found_not_selected": [],
                    "not_found": [], "recall_rate": 1.0,
                    "note": "No reference products specified"}

        from lib.normalize import normalize_app_name

        ref_norms = {str(r).strip(): normalize_app_name(str(r).strip()).lower()
                     for r in refs if str(r).strip()}

        if recommendations is None:
            recommendations = self.get_recommendations(run_id)
        if non_selected is None:
            non_selected = self.get_non_selected(run_id)

        all_candidates = list(recommendations) + list(non_selected)
        all_names = {}
        for c in all_candidates:
            name = str(c.get("app_name", "")).strip()
            cid = c.get("competitor_id", "")
            all_names[cid] = normalize_app_name(name).lower()

        found_in_top = []
        found_not_selected = []
        not_found = []

        for ref_orig, ref_norm in ref_norms.items():
            matched = False
            for i, rec in enumerate(recommendations):
                cid = rec.get("competitor_id", "")
                rec_norm = all_names.get(cid, "")
                if ref_norm and (ref_norm in rec_norm or rec_norm in ref_norm):
                    found_in_top.append({
                        "reference_product": ref_orig,
                        "matched_competitor_id": cid,
                        "matched_app_name": rec.get("app_name", ""),
                        "rank": rec.get("rank", i + 1),
                        "in_recommendations": True,
                    })
                    matched = True
                    break
            if not matched:
                for ns in non_selected:
                    cid = ns.get("competitor_id", "")
                    ns_norm = all_names.get(cid, "")
                    if ref_norm and (ref_norm in ns_norm or ns_norm in ref_norm):
                        found_not_selected.append({
                            "reference_product": ref_orig,
                            "matched_competitor_id": cid,
                            "matched_app_name": ns.get("app_name", ""),
                            "total_score": ns.get("total_score", 0),
                            "exclusion_reason": ns.get("exclusion_reason", ""),
                            "in_recommendations": False,
                        })
                        matched = True
                        break
            if not matched:
                not_found.append({
                    "reference_product": ref_orig,
                    "reason": "Not found in any competitor candidate",
                })

        recall_rate = (len(found_in_top) + len(found_not_selected)) / max(len(ref_norms), 1)
        return {
            "found_in_top": found_in_top,
            "found_not_selected": found_not_selected,
            "not_found": not_found,
            "recall_rate": round(recall_rate, 4),
        }


# Singleton
_stage7_service: Optional[Stage7ArtifactService] = None


def get_stage7_service(runs_base: str = "runs") -> Stage7ArtifactService:
    global _stage7_service
    if _stage7_service is None:
        _stage7_service = Stage7ArtifactService(runs_base)
    return _stage7_service


def reset_stage7_service() -> None:
    global _stage7_service
    _stage7_service = None
