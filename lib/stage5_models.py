"""
Stage 5 data models: Competitor entities, Observations (long table), Canonical facts.

Design:
- Entity table: one row per competitor
- Observation table: one row per (competitor, metric, source, time, geography)
- Canonical facts: selected best value with provenance
- Never merge: different sources, times, geographies, or units are separate observations
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


# ============================================================================
# Unified metric dictionary
# ============================================================================

VALID_METRICS = {
    # Basic attributes
    "app_name", "app_id", "platform", "developer",
    "version", "current_version_release_date", "first_release_date",
    # Scale & performance
    "download_count", "store_rank", "rating", "rating_count",
    "dau", "mau", "baidu_index",
    # Business & funding
    "funding_status", "funding_round", "funding_amount",
    "revenue", "monetization_model",
    # Product analysis
    "product_positioning", "target_audience", "core_features",
    "product_model", "strengths", "weaknesses",
}

VALID_DATA_TYPES = {
    "reported", "observed", "estimated", "calculated", "inferred", "unknown",
}

# Canonical product platform values (NOT data sources)
VALID_PLATFORMS = {
    "ios", "android", "harmonyos", "web", "mini_program",
    "windows", "macos", "other",
}

# Platform aliases → canonical values (import-time normalization)
PLATFORM_ALIASES: dict[str, str] = {
    "app_store": "ios",
    "itunes": "ios",
    "ios_app_store": "ios",
    "apple": "ios",
    "google_play": "android",
    "android_store": "android",
    "play_store": "android",
    "windows_store": "windows",
    "microsoft_store": "windows",
    "wechat_mini": "mini_program",
    "alipay_mini": "mini_program",
    "harmony_next": "harmonyos",
}

# Values that are SOURCES, not platforms — reject if found in platform field
# Note: app_store and google_play are PLATFORM ALIASES (→ ios/android), not rejected
SOURCE_ONLY_VALUES = {
    "qimai", "appgrowing", "iresearch", "analysys", "baidu_index",
    "manual", "news", "crunchbase",
}

VALID_SOURCE_TYPES = {
    "api", "csv_import", "xlsx_import", "manual_entry", "web_scrape",
    "report", "press_release", "unknown",
}


def normalize_platform(raw: str) -> str:
    """Normalize a platform value: alias → canonical, preserve other valid values."""
    if not raw:
        return ""
    cleaned = raw.strip().lower().replace(" ", "_")
    if cleaned in PLATFORM_ALIASES:
        return PLATFORM_ALIASES[cleaned]
    if cleaned in VALID_PLATFORMS:
        return cleaned
    return cleaned  # Return as-is for validation to catch

# Dimension keys that prevent merging
CONFLICT_KEYS = [
    "competitor_id", "metric_name",
    "period_start", "period_end",
    "geography", "platform", "unit",
]


# ============================================================================
# Competitor entity
# ============================================================================

@dataclass
class Competitor:
    """One row in the competitor entity table."""
    competitor_id: str
    app_name: str
    app_id: str
    platform: str
    developer: str = ""
    storefront: str = ""
    country_or_region: str = "CN"
    stage4_pool: str = ""          # focus / watch / complement / auto_excluded
    decision_source: str = ""       # human_reviewed / llm_auto / pending_human_review
    identity_confidence: float = 1.0
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now().isoformat()
        if not self.updated_at:
            self.updated_at = self.created_at

    def to_dict(self) -> dict:
        return {
            "competitor_id": self.competitor_id,
            "app_name": self.app_name,
            "app_id": self.app_id,
            "platform": self.platform,
            "developer": self.developer,
            "storefront": self.storefront,
            "country_or_region": self.country_or_region,
            "stage4_pool": self.stage4_pool,
            "decision_source": self.decision_source,
            "identity_confidence": self.identity_confidence,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @staticmethod
    def make_id(app_id: str, platform: str) -> str:
        """Generate a stable competitor_id from app_id + platform."""
        h = hashlib.sha256(f"{platform}:{app_id}".encode()).hexdigest()[:12]
        return f"comp-{h}"


# ============================================================================
# Observation (long table)
# ============================================================================

@dataclass
class Observation:
    """One row in the observation long table.

    Same metric from different sources, times, or geographies are DIFFERENT rows.
    Missing values are None (never "", "N/A", or 0).
    """
    competitor_id: str
    observation_id: str = ""
    metric_name: str = ""
    value_raw: Optional[str] = None
    value_numeric: Optional[float] = None
    value_text: Optional[str] = None
    value_json: Optional[str] = None
    unit: str = ""
    currency: str = ""
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    as_of_date: Optional[str] = None
    geography: str = ""
    platform: str = ""
    source_name: str = ""
    source_type: str = ""
    source_url: str = ""
    collected_at: str = ""
    data_type: str = "unknown"
    confidence: float = 0.5
    confidence_reason: str = ""
    methodology: str = ""
    data_definition: str = ""
    import_batch_id: str = ""
    source_record_id: str = ""
    original_column: str = ""
    note: str = ""

    def __post_init__(self):
        if not self.observation_id:
            self.observation_id = f"obs-{uuid.uuid4().hex[:16]}"
        if not self.collected_at:
            self.collected_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "observation_id": self.observation_id,
            "competitor_id": self.competitor_id,
            "metric_name": self.metric_name,
            "value_raw": self.value_raw,
            "value_numeric": self.value_numeric,
            "value_text": self.value_text,
            "value_json": self.value_json,
            "unit": self.unit,
            "currency": self.currency,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "as_of_date": self.as_of_date,
            "geography": self.geography,
            "platform": self.platform,
            "source_name": self.source_name,
            "source_type": self.source_type,
            "source_url": self.source_url,
            "collected_at": self.collected_at,
            "data_type": self.data_type,
            "confidence": self.confidence,
            "confidence_reason": self.confidence_reason,
            "methodology": self.methodology,
            "data_definition": self.data_definition,
            "import_batch_id": self.import_batch_id,
            "source_record_id": self.source_record_id,
            "original_column": self.original_column,
            "note": self.note,
        }

    def conflict_key(self) -> str:
        """Generate a conflict detection key."""
        parts = [
            self.competitor_id,
            self.metric_name,
            str(self.period_start or ""),
            str(self.period_end or ""),
            self.geography,
            self.platform,
            self.unit,
        ]
        return "|".join(parts)

    @staticmethod
    def from_dict(d: dict) -> "Observation":
        return Observation(**{k: v for k, v in d.items() if k in Observation.__dataclass_fields__})

    def validate(self) -> list[str]:
        """Validate this observation and return list of issues."""
        issues = []
        if self.metric_name not in VALID_METRICS:
            issues.append(f"invalid metric_name: {self.metric_name}")
        if self.data_type not in VALID_DATA_TYPES:
            issues.append(f"invalid data_type: {self.data_type}")
        if self.platform:
            p = self.platform.lower().strip()
            if p in SOURCE_ONLY_VALUES:
                issues.append(f"SOURCE value '{self.platform}' in platform field — "
                             f"platform must be a product platform (ios/android/web/...), not a data source")
            elif p not in VALID_PLATFORMS and p not in PLATFORM_ALIASES:
                issues.append(f"invalid platform: '{self.platform}' — "
                             f"must be one of {sorted(VALID_PLATFORMS)}")
        if self.source_type and self.source_type not in VALID_SOURCE_TYPES:
            issues.append(f"invalid source_type: {self.source_type}")
        if self.confidence < 0 or self.confidence > 1:
            issues.append(f"confidence out of range: {self.confidence}")
        if self.data_type == "calculated" and not self.methodology:
            issues.append("calculated data_type requires methodology (formula)")
        if self.data_type == "inferred" and not self.confidence_reason:
            issues.append("inferred data_type requires confidence_reason")
        if self.metric_name == "download_count" and not self.period_start:
            issues.append("download_count missing period_start")
        return issues


# ============================================================================
# Canonical Fact (wide view)
# ============================================================================

@dataclass
class CanonicalFact:
    """Selected best value for a metric, with full provenance."""
    competitor_id: str
    metric_name: str
    canonical_value: Optional[float] = None
    canonical_text: Optional[str] = None
    selected_observation_id: str = ""
    selection_reason: str = ""
    other_observation_ids: list[str] = field(default_factory=list)
    conflict_status: str = ""  # none / resolved / unresolved
    conflict_group_id: str = ""
    unit: str = ""
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    geography: str = ""

    def to_dict(self) -> dict:
        return {
            "competitor_id": self.competitor_id,
            "metric_name": self.metric_name,
            "canonical_value": self.canonical_value,
            "canonical_text": self.canonical_text,
            "selected_observation_id": self.selected_observation_id,
            "selection_reason": self.selection_reason,
            "other_observation_ids": self.other_observation_ids,
            "conflict_status": self.conflict_status,
            "conflict_group_id": self.conflict_group_id,
            "unit": self.unit,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "geography": self.geography,
        }


# ============================================================================
# Conflict Group
# ============================================================================

@dataclass
class ConflictGroup:
    """Group of observations that conflict on the same dimension keys."""
    conflict_group_id: str
    conflict_key: str
    observation_ids: list[str] = field(default_factory=list)
    values: list[float] = field(default_factory=list)
    resolved: bool = False
    resolved_by: str = ""
    resolution_note: str = ""

    def to_dict(self) -> dict:
        return {
            "conflict_group_id": self.conflict_group_id,
            "conflict_key": self.conflict_key,
            "observation_ids": self.observation_ids,
            "values": self.values,
            "resolved": self.resolved,
            "resolved_by": self.resolved_by,
            "resolution_note": self.resolution_note,
        }


# ============================================================================
# Import Batch
# ============================================================================

@dataclass
class ImportBatch:
    """Record of a single file import."""
    import_batch_id: str = ""
    original_filename: str = ""
    stored_filename: str = ""
    source: str = ""
    imported_at: str = ""
    file_size: int = 0
    sha256: str = ""
    encoding: str = ""
    sheet_names: list[str] = field(default_factory=list)
    row_count: int = 0
    importer_version: str = "1.0.0"
    observation_count: int = 0
    error_count: int = 0
    status: str = ""  # success / partial / failed

    def __post_init__(self):
        if not self.import_batch_id:
            self.import_batch_id = f"batch-{uuid.uuid4().hex[:12]}"

    def to_dict(self) -> dict:
        return {
            "import_batch_id": self.import_batch_id,
            "original_filename": self.original_filename,
            "stored_filename": self.stored_filename,
            "source": self.source,
            "imported_at": self.imported_at,
            "file_size": self.file_size,
            "sha256": self.sha256,
            "encoding": self.encoding,
            "sheet_names": self.sheet_names,
            "row_count": self.row_count,
            "importer_version": self.importer_version,
            "observation_count": self.observation_count,
            "error_count": self.error_count,
            "status": self.status,
        }


# ============================================================================
# Data Quality Report
# ============================================================================

@dataclass
class DataQualityReport:
    """Comprehensive data quality report for stage 5."""
    generated_at: str = ""
    competitor_count: int = 0
    observation_count: int = 0
    sources: dict[str, int] = field(default_factory=dict)
    metric_coverage: dict[str, int] = field(default_factory=dict)
    field_missing_rate: dict[str, float] = field(default_factory=dict)
    unknown_count: int = 0
    estimated_count: int = 0
    inferred_count: int = 0
    conflict_count: int = 0
    duplicate_import_count: int = 0
    unmatched_entity_count: int = 0
    low_confidence_count: int = 0
    stale_data_count: int = 0
    incomplete_definition_count: int = 0
    key_missing_fields: dict[str, int] = field(default_factory=dict)

    def __post_init__(self):
        if not self.generated_at:
            self.generated_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "generated_at": self.generated_at,
            "competitor_count": self.competitor_count,
            "observation_count": self.observation_count,
            "sources": self.sources,
            "metric_coverage": self.metric_coverage,
            "field_missing_rate": self.field_missing_rate,
            "unknown_count": self.unknown_count,
            "estimated_count": self.estimated_count,
            "inferred_count": self.inferred_count,
            "conflict_count": self.conflict_count,
            "duplicate_import_count": self.duplicate_import_count,
            "unmatched_entity_count": self.unmatched_entity_count,
            "low_confidence_count": self.low_confidence_count,
            "stale_data_count": self.stale_data_count,
            "incomplete_definition_count": self.incomplete_definition_count,
            "key_missing_fields": self.key_missing_fields,
        }
