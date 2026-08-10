"""
Step 2: Base Data Collection.

For each candidate in the pool, collect App Store details via Lookup API.
Outputs: runs/{run_id}/02_competitor_base_data.json

Public fields come from App Store. Extended fields are marked with source type.
No fabrication of downloads, DAU, MAU, revenue, or financing data.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional


@dataclass
class ExtendedField:
    """Wrapper for extended data fields with source tracking."""
    value: Optional[str] = None
    data_status: str = "unavailable"  # public_fact | third_party_estimate | manual_input | analysis_inference | unavailable
    source_type: str = ""
    source_url: str = ""
    observed_at: str = ""
    confidence: float = 0.0


@dataclass
class CompetitorBaseData:
    """Base data for a single competitor."""
    app_id: str = ""
    app_name: str = ""
    developer: str = ""
    version: str = ""
    current_version_release_date: str = ""
    original_release_date: str = ""
    primary_genre: str = ""
    genres: list[str] = field(default_factory=list)
    price: float = 0.0
    currency: str = "CNY"
    rating: float = 0.0
    rating_count: int = 0
    description: str = ""
    app_store_url: str = ""
    supported_devices: list[str] = field(default_factory=list)
    minimum_os_version: str = ""
    content_advisory: str = ""
    language_codes: list[str] = field(default_factory=list)
    file_size: str = ""
    last_collected_at: str = ""

    # Extended fields — NOT from App Store public data
    estimated_downloads: Optional[str] = None
    estimated_downloads_period: str = ""
    dau: Optional[str] = None
    mau: Optional[str] = None
    financing_status: str = ""
    product_positioning: str = ""
    core_features: list[str] = field(default_factory=list)
    advantages: list[str] = field(default_factory=list)
    disadvantages: list[str] = field(default_factory=list)

    # Source tracking for extended fields
    field_sources: dict = field(default_factory=dict)

    # Track which fields are missing from API (not "value is 0")
    # Keys are field names; True = field was present in API response
    _field_present: dict = field(default_factory=dict)


def _lookup_app_store(app_id: str, country: str = "cn") -> dict | None:
    """Look up a single app by ID from App Store.

    Returns the raw data dict from a successful lookup, or None if the
    lookup failed.  Failures are logged so the caller can report them.
    """
    from adapters.app_store import AppStoreAdapter
    adapter = AppStoreAdapter()
    try:
        result = adapter.fetch_app_info(app_id, country=country)
        if result.success:
            return result.data if isinstance(result.data, dict) else {}
        else:
            print(f"[_lookup_app_store] Lookup failed for '{app_id}': {result.error}")
            return None
    except Exception as exc:
        print(f"[_lookup_app_store] Exception for '{app_id}': {type(exc).__name__}: {exc}")
        return None


def _safe_str(val) -> str:
    """Convert value to safe string, handling None. Returns "未获取" for None."""
    if val is None:
        return "未获取"
    return str(val)


def _safe_float(val, default: float = 0.0) -> float:
    """Convert value to safe float. Returns default for None/missing."""
    try:
        return float(val) if val is not None else default
    except (ValueError, TypeError):
        return default


def _safe_int(val, default: int = 0) -> int:
    """Convert value to safe int. Returns default for None/missing."""
    try:
        return int(val) if val is not None else default
    except (ValueError, TypeError):
        return default


# Fields that are considered "just collected" from App Store public data
_APP_STORE_PUBLIC_FIELDS = [
    "trackName", "artistName", "version", "currentVersionReleaseDate",
    "releaseDate", "primaryGenreName", "genres", "price", "currency",
    "averageUserRating", "userRatingCount", "description", "trackViewUrl",
    "supportedDevices", "minimumOsVersion", "contentAdvisoryRating",
    "languageCodesISO2A", "fileSizeBytes",
]


def _build_field_source(status: str, source_type: str = "", source_url: str = "",
                        confidence: float = 0.0) -> dict:
    """Build a field_source entry."""
    return {
        "data_status": status,
        "source_type": source_type,
        "source_url": source_url,
        "observed_at": datetime.now().isoformat() if status != "unavailable" else "",
        "confidence": confidence,
    }


def run(ctx, candidates: list[dict] | None = None, country: str = "cn",
        previous_data: dict | None = None, task_description: str = "") -> dict:
    """
    Execute Step 2: Base data collection for all candidates.

    Args:
        ctx: OrchCtx context object
        candidates: List of competitor candidates from Step 1
        country: App Store country code
        previous_data: Previous step output (for retry)
        task_description: Task description for context

    Returns:
        dict with keys: competitors, stats, data_sources
    """
    if candidates is None:
        candidates = []

    if isinstance(candidates, dict):
        candidates = candidates.get("candidates", [])

    ctx.log(f"Step 2: Collecting base data for {len(candidates)} candidates")

    collected = []
    failure_reasons: list[dict] = []
    stats = {
        "total": len(candidates),
        "successful_lookups": 0,
        "failed_lookups": 0,
        "public_fields": len(_APP_STORE_PUBLIC_FIELDS),
        "extended_fields_unavailable": 0,
        "failure_reasons": failure_reasons,
    }

    for i, candidate in enumerate(candidates):
        app_id = str(candidate.get("app_id", ""))
        app_name = candidate.get("app_name", "Unknown")

        if not app_id:
            ctx.log(f"  [{i+1}/{len(candidates)}] Skipping {app_name}: no app_id")
            continue

        ctx.log(f"  [{i+1}/{len(candidates)}] Looking up: {app_name} ({app_id})")

        lookup_result = _lookup_app_store(app_id, country=country)

        if lookup_result is None:
            # Build minimal entry from candidate data
            base = CompetitorBaseData(
                app_id=app_id,
                app_name=app_name,
                developer=candidate.get("developer", ""),
                version=str(candidate.get("version", "") or "未获取"),
                current_version_release_date=str(
                    candidate.get("current_version_release_date", "") or "未获取"
                ),
                primary_genre=candidate.get("primary_genre", ""),
                rating=_safe_float(candidate.get("rating", 0)),
                rating_count=_safe_int(candidate.get("rating_count", 0)),
                description=str(candidate.get("snippet", "") or "")[:2000],
                app_store_url=candidate.get("app_store_url", ""),
                last_collected_at=datetime.now().isoformat(),
                _field_present={
                    "version": bool(candidate.get("version")),
                    "currentVersionReleaseDate": bool(
                        candidate.get("current_version_release_date")
                    ),
                    "averageUserRating": candidate.get("rating") is not None,
                    "userRatingCount": candidate.get("rating_count") is not None,
                },
            )
            stats["failed_lookups"] += 1
            failure_reasons.append({
                "app_id": app_id,
                "app_name": app_name,
                "reason": "lookup_failed",
            })
        else:
            lr = lookup_result

            # Track which fields are present vs missing
            field_present = {}
            for fkey in _APP_STORE_PUBLIC_FIELDS:
                field_present[fkey] = fkey in lr and lr.get(fkey) is not None

            base = CompetitorBaseData(
                app_id=app_id,
                app_name=_safe_str(lr.get("trackName", app_name)),
                developer=_safe_str(lr.get("artistName", candidate.get("developer", ""))),
                version=_safe_str(lr.get("version", "")) if field_present.get("version") else "未获取",
                current_version_release_date=_safe_str(lr.get("currentVersionReleaseDate", ""))
                    if field_present.get("currentVersionReleaseDate") else "未获取",
                original_release_date=_safe_str(lr.get("releaseDate", ""))
                    if field_present.get("releaseDate") else "未获取",
                primary_genre=_safe_str(lr.get("primaryGenreName", candidate.get("primary_genre", ""))),
                genres=lr.get("genres", []) if isinstance(lr.get("genres"), list) else [],
                price=_safe_float(lr.get("price", 0)) if field_present.get("price") else 0.0,
                currency=_safe_str(lr.get("currency", "CNY")),
                rating=_safe_float(lr.get("averageUserRating")) if field_present.get("averageUserRating") else 0.0,
                rating_count=_safe_int(lr.get("userRatingCount")) if field_present.get("userRatingCount") else 0,
                description=_safe_str(lr.get("description", ""))[:2000],
                app_store_url=f"https://apps.apple.com/{country}/app/id{app_id}",
                supported_devices=lr.get("supportedDevices", []) if isinstance(lr.get("supportedDevices"), list) else [],
                minimum_os_version=_safe_str(lr.get("minimumOsVersion", "")),
                content_advisory=_safe_str(lr.get("contentAdvisoryRating", "")),
                language_codes=lr.get("languageCodesISO2A", []) if isinstance(lr.get("languageCodesISO2A"), list) else [],
                file_size=_safe_str(lr.get("fileSizeBytes", "")),
                last_collected_at=datetime.now().isoformat(),
                _field_present=field_present,
            )
            stats["successful_lookups"] += 1

        # Mark extended fields with source tracking
        base.field_sources = {
            "estimated_downloads": _build_field_source("unavailable"),
            "dau": _build_field_source("unavailable"),
            "mau": _build_field_source("unavailable"),
            "financing_status": _build_field_source("unavailable"),
            "product_positioning": _build_field_source("unavailable"),
            "core_features": _build_field_source("unavailable"),
            "advantages": _build_field_source("unavailable"),
            "disadvantages": _build_field_source("unavailable"),
        }

        collected.append(asdict(base))

    # Log summary with failure reasons
    ctx.log(f"Step 2 complete: {stats['successful_lookups']} lookups succeeded, "
            f"{stats['failed_lookups']} failed")
    if failure_reasons:
        ctx.log(f"  Failure summary:")
        for fr in failure_reasons[:10]:
            ctx.log(f"    - {fr['app_name']} ({fr['app_id']}): {fr['reason']}")
        if len(failure_reasons) > 10:
            ctx.log(f"    ... and {len(failure_reasons) - 10} more")

    return {
        "step": 2,
        "step_name": "基础数据采集",
        "generated_at": datetime.now().isoformat(),
        "stats": stats,
        "competitors": collected,
    }
