"""
Stage 5 conflict detection: find observations that disagree on the same dimension keys.
"""

from __future__ import annotations

import uuid
from typing import Optional

from lib.stage5_models import Observation, ConflictGroup


def detect_conflicts(observations: list[Observation]) -> list[ConflictGroup]:
    """Group observations by conflict key and detect value disagreements.

    Returns list of ConflictGroup where values differ.
    """
    groups: dict[str, list[Observation]] = {}
    for obs in observations:
        ck = obs.conflict_key()
        if ck not in groups:
            groups[ck] = []
        groups[ck].append(obs)

    conflicts = []
    for ck, obs_list in groups.items():
        if len(obs_list) < 2:
            continue
        # Check if numeric values differ
        numerics = [o.value_numeric for o in obs_list if o.value_numeric is not None]
        if len(numerics) >= 2 and len(set(numerics)) >= 2:
            cg = ConflictGroup(
                conflict_group_id=f"cg-{uuid.uuid4().hex[:10]}",
                conflict_key=ck,
                observation_ids=[o.observation_id for o in obs_list],
                values=numerics,
                resolved=False,
            )
            conflicts.append(cg)
        elif len(obs_list) >= 2:
            # Check text values
            texts = [o.value_text for o in obs_list if o.value_text is not None]
            if len(set(texts)) >= 2:
                cg = ConflictGroup(
                    conflict_group_id=f"cg-{uuid.uuid4().hex[:10]}",
                    conflict_key=ck,
                    observation_ids=[o.observation_id for o in obs_list],
                    values=[],
                    resolved=False,
                )
                conflicts.append(cg)

    return conflicts


def select_canonical(
    observations: list[Observation],
    competitor_id: str,
    metric_name: str,
) -> Optional[dict]:
    """Select the best canonical value for a given competitor + metric.

    Selection considers: source reliability, data_type, definition completeness,
    recency, geography/platform match, and conflict status.

    Returns canonical fact dict or None if no observations exist.
    """
    matching = [o for o in observations
                if o.competitor_id == competitor_id and o.metric_name == metric_name]
    if not matching:
        return None

    # Score each observation
    def score(obs: Observation) -> float:
        s = 0.0
        # Source reliability
        source_scores = {
            "app_store": 0.9, "google_play": 0.9, "qimai": 0.7,
            "appgrowing": 0.7, "iresearch": 0.7, "analysys": 0.7,
            "baidu_index": 0.6, "manual": 0.5, "other": 0.3,
        }
        s += source_scores.get(obs.source_name, 0.3) * 0.3
        # Data type
        dt_scores = {"reported": 1.0, "observed": 0.9, "calculated": 0.7,
                      "estimated": 0.4, "inferred": 0.3, "unknown": 0.2}
        s += dt_scores.get(obs.data_type, 0.2) * 0.2
        # Definition completeness
        if obs.data_definition and len(str(obs.data_definition)) > 5:
            s += 0.15
        if obs.period_start and obs.period_end:
            s += 0.15
        if obs.geography:
            s += 0.10
        # Recency
        if obs.as_of_date:
            try:
                age_days = (__import__('datetime').datetime.now() -
                           __import__('datetime').datetime.strptime(obs.as_of_date[:10], "%Y-%m-%d")).days
                if age_days < 90:
                    s += 0.10
            except (ValueError, TypeError):
                pass
        # Confidence
        s += obs.confidence * 0.10
        return s

    matching.sort(key=score, reverse=True)
    best = matching[0]

    # Check for conflicts
    other_ids = [o.observation_id for o in matching[1:]]
    has_conflict = False
    if best.value_numeric is not None:
        for o in matching[1:]:
            if o.value_numeric is not None and abs(o.value_numeric - best.value_numeric) > 0.001:
                has_conflict = True
                break

    reasons = []
    reasons.append(f"source_reliability: {best.source_name}")
    reasons.append(f"data_type: {best.data_type}")
    if best.as_of_date:
        reasons.append(f"as_of: {best.as_of_date}")

    return {
        "competitor_id": competitor_id,
        "metric_name": metric_name,
        "canonical_value": best.value_numeric,
        "canonical_text": best.value_text,
        "selected_observation_id": best.observation_id,
        "selection_reason": "; ".join(reasons),
        "other_observation_ids": other_ids,
        "conflict_status": "unresolved" if has_conflict else "none",
        "conflict_group_id": "",
        "unit": best.unit,
        "period_start": best.period_start,
        "period_end": best.period_end,
        "geography": best.geography,
    }
