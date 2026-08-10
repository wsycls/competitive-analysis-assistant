"""
Step 1: App Store Competitor Discovery.

Input: search keywords, country, limits, exclusion keywords
Output: runs/{run_id}/01_competitor_candidates.json

Uses App Store iTunes Search API. Each keyword searched separately.
Deduplicates by App ID. Merges multiple keyword matches per app.
Filters out platform tools, dev tools, system tools.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional


@dataclass
class CompetitorCandidate:
    """A single competitor candidate from App Store discovery."""
    app_id: str = ""
    app_name: str = ""
    developer: str = ""
    app_store_url: str = ""
    primary_genre: str = ""
    matched_keywords: list[str] = field(default_factory=list)
    search_positions: dict = field(default_factory=dict)  # {keyword: position}
    discovered_at: str = ""
    source: str = "app_store"
    preliminary_relevance_score: float = 0.0
    icon_url: str = ""
    snippet: str = ""
    version: str = ""
    current_version_release_date: str = ""
    rating: float = 0.0
    rating_count: int = 0


# Keywords to filter out (platforms, dev tools, system tools)
_EXCLUDE_CATEGORIES = {
    "Developer Tools", "Utilities", "Graphics & Design", "System Utilities",
    "软件开发工具", "工具", "系统工具",
}

_EXCLUDE_NAME_PATTERNS = [
    r"(?i)\b(ide|editor|compiler|debugger|emulator|terminal|console)\b",
    r"(?i)\b(launcher|cleaner|booster|antivirus|vpn|proxy|firewall)\b",
    r"(?i)\b(file manager|calculator|calendar|clock|weather|notes)\b",
    r"(?i)\b(qr.?code|scanner|barcode|pdf|zip|rar|unzip)\b",
    r"(?i)\b(wifi|bluetooth|battery|wallpaper|ringtone|launcher)\b",
]


def _filter_candidate(app_name: str, primary_genre: str, description: str = "") -> bool:
    """Return True if candidate should be KEPT (not filtered out)."""
    if not app_name or not app_name.strip():
        return False

    # Check category-based filtering
    if primary_genre in _EXCLUDE_CATEGORIES:
        return False

    # Check name-based filtering
    for pattern in _EXCLUDE_NAME_PATTERNS:
        if re.search(pattern, app_name):
            return False

    return True


def _compute_preliminary_relevance(
    app_name: str, description: str, primary_genre: str,
    matched_keywords: list[str], task_description: str
) -> float:
    """Compute a preliminary relevance score (0.0-1.0) without LLM."""
    score = 0.0

    # Keyword match density
    if matched_keywords:
        score += min(len(matched_keywords) * 0.15, 0.45)

    # Task description keywords in app name
    if task_description:
        task_lower = task_description.lower()
        name_lower = app_name.lower()
        # Simple token overlap
        task_tokens = set(re.findall(r'\w+', task_lower))
        name_tokens = set(re.findall(r'\w+', name_lower))
        if task_tokens and name_tokens:
            overlap = len(task_tokens & name_tokens)
            score += min(overlap * 0.08, 0.25)

    # Description relevance (simple keyword match)
    if description and task_description:
        desc_lower = description.lower()
        task_tokens = set(re.findall(r'\w+', task_description.lower()))
        desc_tokens = set(re.findall(r'\w+', desc_lower))
        if task_tokens and desc_tokens:
            overlap = len(task_tokens & desc_tokens) / max(len(task_tokens), 1)
            score += min(overlap * 0.3, 0.3)

    return min(score, 1.0)


def _search_app_store(
    keyword: str, country: str = "cn", limit: int = 20
) -> list[dict]:
    """Search App Store for a single keyword. Returns list of raw results."""
    from adapters.app_store import AppStoreAdapter
    adapter = AppStoreAdapter()
    results = adapter.search(keyword, limit=limit, country=country)
    return results


def run(ctx, task_description: str = "", keywords: list[str] | None = None,
        country: str = "cn", limit_per_keyword: int = 20,
        max_candidates: int = 100, exclude_keywords: list[str] | None = None,
        previous_data: dict | None = None) -> dict:
    """
    Execute Step 1: App Store competitor discovery.

    Args:
        ctx: OrchCtx context object
        task_description: Description of target product / competitor needs
        keywords: List of search keywords (multi-line/tag input)
        country: App Store country code (default: cn)
        limit_per_keyword: Max results per keyword
        max_candidates: Max total candidate pool size
        exclude_keywords: Optional keywords to exclude from results
        previous_data: Previous step output (for retry)

    Returns:
        dict with keys: candidates, stats, search_metadata
    """
    if keywords is None:
        keywords = []

    if exclude_keywords is None:
        exclude_keywords = []

    all_raw_results = []
    search_stats = {"keywords_searched": 0, "total_raw": 0, "errors": []}

    ctx.log(f"Step 1: Searching App Store with {len(keywords)} keywords")

    # Search each keyword
    for kw in keywords:
        kw_stripped = kw.strip()
        if not kw_stripped:
            continue

        ctx.log(f"  Searching: '{kw_stripped}' (country={country}, limit={limit_per_keyword})")
        try:
            results = _search_app_store(kw_stripped, country=country, limit=limit_per_keyword)
            search_stats["keywords_searched"] += 1
            search_stats["total_raw"] += len(results)

            # Tag with search metadata
            for i, r in enumerate(results):
                r["_search_keyword"] = kw_stripped
                r["_search_position"] = i + 1
                r["_searched_at"] = datetime.now().isoformat()

            all_raw_results.extend(results)
            ctx.log(f"    {len(results)} results")
        except Exception as e:
            ctx.error(f"    Search failed for '{kw_stripped}': {e}")
            search_stats["errors"].append({"keyword": kw_stripped, "error": str(e)})

    ctx.log(f"  Total raw results: {len(all_raw_results)}")

    # ── Failure protection ──
    total_attempted = len([kw for kw in keywords if kw.strip()])
    total_errors = len(search_stats["errors"])
    if total_attempted > 0 and total_errors == total_attempted:
        raise RuntimeError(
            f"Step 1 失败：所有 {total_attempted} 个关键词搜索均报错，"
            f"无法继续进入第2步。错误摘要: {search_stats['errors']}"
        )
    if total_attempted > 0 and total_errors == 0 and len(all_raw_results) == 0:
        raise RuntimeError(
            f"Step 1 失败：{total_attempted} 个关键词均无报错但 App Store 返回 0 条结果，"
            f"请检查关键词、地区({country})或接口响应。"
        )

    # Deduplicate by App ID
    seen_ids = {}
    for r in all_raw_results:
        app_id = str(r.get("app_id", r.get("trackId", "")))
        if not app_id:
            continue

        if app_id not in seen_ids:
            seen_ids[app_id] = {
                "app_id": app_id,
                "app_name": r.get("app_name", r.get("trackName", "")),
                "developer": r.get("developer", r.get("artistName", "")),
                "icon_url": r.get("icon_url", r.get("artworkUrl60", "")),
                "primary_genre": r.get("category", r.get("primaryGenreName", "")),
                "snippet": r.get("snippet", r.get("description", "")),
                "version": r.get("version", ""),
                "current_version_release_date": r.get(
                    "last_updated", r.get("currentVersionReleaseDate", "")
                ),
                "rating": r.get("rating", r.get("averageUserRating", 0)) or 0,
                "rating_count": r.get("rating_count", r.get("userRatingCount", 0)) or 0,
                "matched_keywords": [],
                "search_positions": {},
            }

        kw = r.get("_search_keyword", "")
        pos = r.get("_search_position", 0)
        if kw not in seen_ids[app_id]["search_positions"]:
            seen_ids[app_id]["search_positions"][kw] = pos
            seen_ids[app_id]["matched_keywords"].append(kw)

    ctx.log(f"  Unique by App ID: {len(seen_ids)}")

    # Filter
    filtered = {}
    filter_stats = {"kept": 0, "filtered_empty_name": 0, "filtered_category": 0, "filtered_name": 0}
    for app_id, data in seen_ids.items():
        name = data["app_name"]
        genre = data["primary_genre"]
        desc = data["snippet"]

        if not name or not name.strip():
            filter_stats["filtered_empty_name"] += 1
            continue

        if not _filter_candidate(name, genre, desc):
            filter_stats["filtered_category"] += 1
            continue

        # Apply exclude keywords
        should_exclude = False
        for ekw in exclude_keywords:
            if ekw.lower() in name.lower():
                should_exclude = True
                break
        if should_exclude:
            filter_stats["filtered_name"] += 1
            continue

        # Compute preliminary relevance
        relevance = _compute_preliminary_relevance(
            name, desc, genre, data["matched_keywords"], task_description
        )

        filtered[app_id] = CompetitorCandidate(
            app_id=app_id,
            app_name=name,
            developer=data["developer"],
            app_store_url=f"https://apps.apple.com/{country}/app/id{app_id}",
            primary_genre=genre,
            matched_keywords=data["matched_keywords"],
            search_positions=data["search_positions"],
            discovered_at=datetime.now().isoformat(),
            source="app_store",
            preliminary_relevance_score=round(relevance, 3),
            icon_url=data["icon_url"],
            snippet=desc[:500] if desc else "",
            version=str(data.get("version", "") or ""),
            current_version_release_date=str(
                data.get("current_version_release_date", "") or ""
            ),
            rating=float(data.get("rating", 0) or 0),
            rating_count=int(data.get("rating_count", 0) or 0),
        )
        filter_stats["kept"] += 1

    ctx.log(f"  After filtering: {filter_stats['kept']} kept "
            f"(empty={filter_stats['filtered_empty_name']}, "
            f"category={filter_stats['filtered_category']}, "
            f"name={filter_stats['filtered_name']})")

    # Limit to max_candidates
    candidates_list = sorted(
        filtered.values(),
        key=lambda c: (c.preliminary_relevance_score, len(c.matched_keywords)),
        reverse=True,
    )
    if len(candidates_list) > max_candidates:
        ctx.log(f"  Trimming from {len(candidates_list)} to {max_candidates}")
        candidates_list = candidates_list[:max_candidates]

    # Build output
    output = {
        "step": 1,
        "step_name": "竞品发现",
        "generated_at": datetime.now().isoformat(),
        "search_metadata": {
            "keywords": keywords,
            "country": country,
            "limit_per_keyword": limit_per_keyword,
            "max_candidates": max_candidates,
            "exclude_keywords": exclude_keywords,
            "search_time": datetime.now().isoformat(),
        },
        "stats": {
            "total_raw_results": len(all_raw_results),
            "deduped_count": len(seen_ids),
            "filtered_count": filter_stats["filtered_empty_name"] + filter_stats["filtered_category"] + filter_stats["filtered_name"],
            "final_candidate_count": len(candidates_list),
            "keywords_searched": search_stats["keywords_searched"],
            "keyword_coverage": {kw: sum(1 for c in candidates_list if kw in c.matched_keywords) for kw in keywords},
        },
        "candidates": [asdict(c) for c in candidates_list],
    }

    ctx.log(f"Step 1 complete: {len(candidates_list)} candidates")
    return output
