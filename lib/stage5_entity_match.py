"""
Stage 5 entity matching: match imported data to stage 4 competitors.

Priority:
1. platform + app_id exact match
2. platform + app_name + developer exact match
3. Normalized name + developer match
4. Fuzzy name match → requires human confirmation

Never auto-confirm on name similarity alone.
"""

from __future__ import annotations

import hashlib
import re
from typing import Optional


def _normalize(s: str) -> str:
    """Normalize for comparison: lowercase, strip non-alphanumeric, collapse spaces."""
    s = s.lower().strip()
    s = re.sub(r"[^\w\s]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _similarity(s1: str, s2: str) -> float:
    """Levenshtein-based similarity 0-1."""
    n1, n2 = _normalize(s1), _normalize(s2)
    if not n1 and not n2:
        return 1.0
    if not n1 or not n2:
        return 0.0
    # Simple Levenshtein
    if len(n1) < len(n2):
        n1, n2 = n2, n1
    prev = list(range(len(n2) + 1))
    for i, c1 in enumerate(n1):
        curr = [i + 1]
        for j, c2 in enumerate(n2):
            curr.append(min(prev[j + 1] + 1, curr[j] + 1, prev[j] + (c1 != c2)))
        prev = curr
    d = prev[-1]
    mx = max(len(n1), len(n2))
    return 1.0 - (d / mx) if mx > 0 else 1.0


def match_entity(
    competitor_id: str | None,
    app_name: str,
    app_id: str,
    platform: str,
    developer: str,
    competitors: list[dict],
) -> dict:
    """Match an imported record to a stage 4 competitor.

    Returns: {
        matched: bool,
        competitor_id: str,
        match_score: float,
        match_reason: str,
        needs_human_confirm: bool,
    }
    """
    # Priority 1: competitor_id provided and found
    if competitor_id:
        for comp in competitors:
            if comp.get("competitor_id") == competitor_id:
                return {
                    "matched": True,
                    "competitor_id": competitor_id,
                    "match_score": 1.0,
                    "match_reason": "competitor_id exact match",
                    "needs_human_confirm": False,
                }
        # competitor_id provided but not found → suggest fuzzy match
        return _fuzzy_match(app_name, app_id, platform, developer, competitors)

    # Priority 2: platform + app_id exact match
    if app_id and platform:
        for comp in competitors:
            comp_aid = comp.get("app_id", "")
            comp_plat = comp.get("platform", "")
            if comp_aid and comp_plat and comp_aid.strip() == app_id.strip() and comp_plat.strip() == platform.strip():
                return {
                    "matched": True,
                    "competitor_id": comp["competitor_id"],
                    "match_score": 1.0,
                    "match_reason": "platform + app_id exact match",
                    "needs_human_confirm": False,
                }

    # Priority 3: platform + app_name + developer exact match
    if app_name and developer and platform:
        for comp in competitors:
            if (_normalize(comp.get("app_name", "")) == _normalize(app_name)
                    and _normalize(comp.get("developer", "")) == _normalize(developer)
                    and comp.get("platform", "") == platform):
                return {
                    "matched": True,
                    "competitor_id": comp["competitor_id"],
                    "match_score": 0.95,
                    "match_reason": "platform + app_name + developer exact match",
                    "needs_human_confirm": False,
                }

    # Priority 4: fuzzy → always needs human confirm
    return _fuzzy_match(app_name, app_id, platform, developer, competitors)


def _fuzzy_match(app_name, app_id, platform, developer, competitors) -> dict:
    """Fuzzy matching — ALWAYS requires human confirmation."""
    best = None
    best_score = 0.0
    for comp in competitors:
        ns = _similarity(app_name, comp.get("app_name", ""))
        ds = _similarity(developer, comp.get("developer", ""))
        score = (ns * 0.7 + ds * 0.3) if developer else ns
        if score > best_score:
            best_score = score
            best = comp

    if best and best_score >= 0.75:
        return {
            "matched": False,
            "competitor_id": best["competitor_id"],
            "match_score": round(best_score, 3),
            "match_reason": f"fuzzy: name_sim={_similarity(app_name, best.get('app_name', '')):.2f} "
                           f"dev_sim={_similarity(developer, best.get('developer', '')):.2f}",
            "needs_human_confirm": True,
        }

    return {
        "matched": False,
        "competitor_id": "",
        "match_score": 0.0,
        "match_reason": "no match found",
        "needs_human_confirm": True,
    }


def generate_entity_mapping_rows(
    observations: list,
    competitors: list[dict],
) -> list[dict]:
    """Generate rows for 05_entity_mapping_review.xlsx."""
    rows = []
    seen_ids = set()
    for obs in observations:
        key = (obs.competitor_id or obs.app_name or "", obs.platform)
        if key in seen_ids:
            continue
        seen_ids.add(key)
        result = match_entity(
            obs.competitor_id if obs.competitor_id else None,
            getattr(obs, "app_name", ""),
            getattr(obs, "app_id", ""),
            obs.platform,
            getattr(obs, "developer", ""),
            competitors,
        )
        rows.append({
            "observation_id": obs.observation_id,
            "source_name": obs.source_name,
            "source_app_id": getattr(obs, "app_id", ""),
            "source_app_name": getattr(obs, "app_name", ""),
            "candidate_competitor_id": result["competitor_id"],
            "candidate_app_name": "",
            "match_score": result["match_score"],
            "match_reason": result["match_reason"],
            "needs_human_confirm": "yes" if result["needs_human_confirm"] else "no",
            "human_confirm": "",
            "human_note": "",
        })
    return rows
