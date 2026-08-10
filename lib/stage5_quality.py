"""
Stage 5 data quality reporter.

Generates: DataQualityReport, markdown report, JSON report.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from lib.stage5_models import (
    Observation, DataQualityReport, VALID_METRICS,
)


KEY_MISSING_FIELDS = [
    "download_count", "dau", "mau", "funding_status",
    "product_positioning", "target_audience", "core_features",
    "monetization_model",
]


def compute_quality_report(
    observations: list[Observation],
    competitor_ids: list[str],
    competitors: list[dict],
) -> DataQualityReport:
    """Compute comprehensive data quality report."""
    report = DataQualityReport()
    report.competitor_count = len(competitor_ids)
    report.observation_count = len(observations)

    # Source counts
    sources: dict[str, int] = {}
    for obs in observations:
        s = obs.source_name or "unknown"
        sources[s] = sources.get(s, 0) + 1
    report.sources = sources

    # Metric coverage (per unique competitor)
    metric_coverage: dict[str, int] = {}
    seen = set()
    for obs in observations:
        key = (obs.competitor_id, obs.metric_name)
        if key not in seen and obs.competitor_id in competitor_ids:
            seen.add(key)
            metric_coverage[obs.metric_name] = metric_coverage.get(obs.metric_name, 0) + 1
    report.metric_coverage = metric_coverage

    # Field missing rate per competitor
    for cid in competitor_ids:
        comp_obs = [o for o in observations if o.competitor_id == cid]
        covered = set(o.metric_name for o in comp_obs)
        total_metrics = len(VALID_METRICS)
        missing = total_metrics - len(covered)
        report.field_missing_rate[cid] = round(missing / total_metrics * 100, 1) if total_metrics > 0 else 0

    # Count by data type
    report.unknown_count = sum(1 for o in observations if o.data_type == "unknown")
    report.estimated_count = sum(1 for o in observations if o.data_type == "estimated")
    report.inferred_count = sum(1 for o in observations if o.data_type == "inferred")

    # Low confidence
    report.low_confidence_count = sum(1 for o in observations if o.confidence < 0.5)

    # Stale data (> 1 year old)
    one_year_ago = (datetime.now() - timedelta(days=365)).isoformat()[:10]
    report.stale_data_count = sum(
        1 for o in observations
        if o.as_of_date and o.as_of_date < one_year_ago
    )

    # Incomplete definition
    report.incomplete_definition_count = sum(
        1 for o in observations
        if not o.data_definition or len(str(o.data_definition).strip()) < 3
    )

    # Key missing fields
    report.key_missing_fields = {}
    for field in KEY_MISSING_FIELDS:
        covered_count = sum(1 for _ in seen if _[1] == field)
        report.key_missing_fields[field] = report.competitor_count - covered_count

    return report


def generate_quality_report_md(report: DataQualityReport) -> str:
    """Generate a markdown quality report."""
    lines = []
    lines.append("# Stage 5 — Data Quality Report")
    lines.append(f"\nGenerated: {report.generated_at}")
    lines.append(f"\n## Summary")
    lines.append(f"- Competitors: {report.competitor_count}")
    lines.append(f"- Observations: {report.observation_count}")
    lines.append(f"- Unknown: {report.unknown_count}")
    lines.append(f"- Estimated: {report.estimated_count}")
    lines.append(f"- Inferred: {report.inferred_count}")
    lines.append(f"- Low confidence: {report.low_confidence_count}")
    lines.append(f"- Stale (> 1 year): {report.stale_data_count}")
    lines.append(f"- Incomplete definition: {report.incomplete_definition_count}")

    lines.append(f"\n## Sources")
    for src, count in sorted(report.sources.items(), key=lambda x: -x[1]):
        lines.append(f"- {src}: {count}")

    lines.append(f"\n## Metric Coverage")
    for metric, count in sorted(report.metric_coverage.items(), key=lambda x: -x[1]):
        pct = round(count / report.competitor_count * 100, 1) if report.competitor_count else 0
        lines.append(f"- {metric}: {count}/{report.competitor_count} ({pct}%)")

    lines.append(f"\n## Key Missing Fields")
    for field, missing in sorted(report.key_missing_fields.items(), key=lambda x: -x[1]):
        lines.append(f"- {field}: {missing} competitors missing")

    lines.append(f"\n## Field Missing Rate (top 10)")
    for cid, rate in sorted(report.field_missing_rate.items(), key=lambda x: -x[1])[:10]:
        app_name = cid[:20]
        lines.append(f"- {app_name}: {rate}%")

    return "\n".join(lines)


def save_quality_report(report: DataQualityReport, run_id: str, base_dir: str = "runs", prefix: str = "05_"):
    """Save quality report as JSON and MD."""
    out_dir = os.path.join(base_dir, run_id)
    Path(out_dir).mkdir(parents=True, exist_ok=True)

    json_path = os.path.join(out_dir, f"{prefix}data_quality_report.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report.to_dict(), f, ensure_ascii=False, indent=2)

    md_path = os.path.join(out_dir, f"{prefix}data_quality_report.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(generate_quality_report_md(report))
