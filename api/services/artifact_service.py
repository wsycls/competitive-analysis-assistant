"""Secure artifact listing and download for workflow runs."""

from __future__ import annotations

import hashlib
import os
from datetime import datetime
from pathlib import Path

from api.errors import ApiError

# ── Whitelisted artifact patterns ──

ARTIFACT_PATTERNS = {
    # Stage output files
    "01_product_brief.json": {"type": "stage_output", "stage": 1},
    "02_keywords.json": {"type": "stage_output", "stage": 2},
    "03_discoveries.json": {"type": "stage_output", "stage": 3},
    "04_provisional_competitors.json": {"type": "stage_output", "stage": 4},
    "04_filtered_competitors.json": {"type": "stage_output", "stage": 4},
    "04_competitor_review.xlsx": {"type": "review_excel", "stage": 4},
    "05_stage_status.json": {"type": "stage_status", "stage": 5},
    "05_competitors.json": {"type": "stage_output", "stage": 5},
    "05_canonical_facts.json": {"type": "stage_output", "stage": 5},
    "05_skip_optional_data.json": {"type": "stage_output", "stage": 5},
    "05_data_quality_report.json": {"type": "quality_report", "stage": 5},
    "05_data_quality_report.md": {"type": "quality_report", "stage": 5},
    "06_taxonomy.json": {"type": "stage_output", "stage": 6},
    "06_competitor_classifications.json": {"type": "stage_output", "stage": 6},
    "06_stage_status.json": {"type": "stage_status", "stage": 6},
    "06_classification_summary.md": {"type": "summary", "stage": 6},
    "06_classification_matrix.xlsx": {"type": "matrix", "stage": 6},
    "07_core_recommendations.json": {"type": "stage_output", "stage": 7},
    "07_core_competitors.json": {"type": "stage_output", "stage": 7},
    "07_core_review.xlsx": {"type": "review_excel", "stage": 7},
    "07_core_scorecard.xlsx": {"type": "scorecard", "stage": 7},
    "07_stage_status.json": {"type": "stage_status", "stage": 7},
    "07_core_selection_audit.jsonl": {"type": "audit", "stage": 7},
    "08_market_scope.json": {"type": "stage_output", "stage": 8},
    "08_market_scope_proposal.json": {"type": "stage_output", "stage": 8},
    "08_market_scope_review.xlsx": {"type": "review_excel", "stage": 8},
    "08_source_manifest.json": {"type": "stage_output", "stage": 8},
    "08_source_index.json": {"type": "stage_output", "stage": 8},
    "08_market_evidence.jsonl": {"type": "stage_output", "stage": 8},
    "08_market_evidence_review.xlsx": {"type": "review_excel", "stage": 8},
    "08_verified_market_evidence.jsonl": {"type": "stage_output", "stage": 8},
    "08_market_analysis.json": {"type": "stage_output", "stage": 8},
    "08_market_analysis.md": {"type": "summary", "stage": 8},
    "08_pest_analysis.json": {"type": "stage_output", "stage": 8},
    "08_competitive_landscape.json": {"type": "stage_output", "stage": 8},
    "08_market_data_table.xlsx": {"type": "matrix", "stage": 8},
    "08_data_gap_report.json": {"type": "stage_output", "stage": 8},
    "08_data_gap_report.md": {"type": "summary", "stage": 8},
    "08_stage_status.json": {"type": "stage_status", "stage": 8},
    "09_core_competitor_analysis.json": {"type": "stage_output", "stage": 9},
    "09_stage_status.json": {"type": "stage_status", "stage": 9},
    "10_competitive_analysis_report.md": {"type": "final_report", "stage": 10},
    "10_competitive_analysis_report.docx": {"type": "final_report", "stage": 10},
    "10_competitive_analysis_report.pdf": {"type": "final_report", "stage": 10},
    "10_competitive_analysis_data.xlsx": {"type": "final_report", "stage": 10},
    "10_report_claims.jsonl": {"type": "stage_output", "stage": 10},
    "10_citation_index.json": {"type": "stage_output", "stage": 10},
    "10_source_catalog.json": {"type": "stage_output", "stage": 10},
    "10_data_quality_summary.json": {"type": "quality_report", "stage": 10},
    "10_report_manifest.json": {"type": "stage_output", "stage": 10},
    "10_stage_status.json": {"type": "stage_status", "stage": 10},
    # Workflow-level files
    "metadata.json": {"type": "metadata", "stage": None},
    "workflow_state.json": {"type": "workflow_state", "stage": None},
    "workflow_audit.jsonl": {"type": "audit", "stage": None},
    "workflow_errors.jsonl": {"type": "error_log", "stage": None},
}

# Additional glob-based patterns for numbered files
ARTIFACT_GLOBS = [
    ("0?_stage_status.json", "stage_status"),
    ("0?_draft_stage_status.json", "stage_status"),
    ("0?_*.md", "summary"),
    ("0?_*.xlsx", "matrix"),
    ("0?_*.jsonl", "stage_output"),
]


def _classify_artifact(filename: str) -> dict:
    """Classify an artifact file. Returns type and stage info."""
    if filename in ARTIFACT_PATTERNS:
        return dict(ARTIFACT_PATTERNS[filename])

    # Fallback classification
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".json":
        return {"type": "stage_output", "stage": None}
    elif ext == ".jsonl":
        return {"type": "audit", "stage": None}
    elif ext == ".xlsx":
        return {"type": "matrix", "stage": None}
    elif ext == ".md":
        return {"type": "summary", "stage": None}
    return {"type": "unknown", "stage": None}


def is_artifact_accessible(run_id: str, filename: str) -> bool:
    """Check if an artifact is in the whitelist or matches allowed patterns."""
    if filename in ARTIFACT_PATTERNS:
        return True
    # Also allow files matching stage patterns (e.g., 0X_*)
    basename = os.path.basename(filename)
    for i in range(1, 11):
        prefix = f"{i:02d}_"
        if basename.startswith(prefix):
            return True
    # Allow common workflow files
    if basename in ("metadata.json", "workflow_state.json",
                    "workflow_audit.jsonl", "workflow_errors.jsonl"):
        return True
    # Allow upload metadata files
    if basename == "upload_meta.json" and "/uploads/" in filename:
        return True
    return False


def list_artifacts(run_id: str) -> list[dict]:
    """List all accessible artifacts for a run."""
    run_dir = Path("runs") / run_id
    if not run_dir.is_dir():
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    artifacts = []
    for fpath in sorted(run_dir.glob("*")):
        if not fpath.is_file():
            continue
        filename = fpath.name
        if filename.startswith(".") or filename.endswith(".lock"):
            continue

        info = _classify_artifact(filename)
        stat = fpath.stat()
        sha = None
        try:
            if stat.st_size < 10 * 1024 * 1024:  # Only hash files < 10MB
                sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        except Exception:
            pass

        artifacts.append({
            "filename": filename,
            "artifact_type": info["type"],
            "stage": info.get("stage"),
            "size": stat.st_size,
            "sha256": sha,
            "created_at": datetime.fromtimestamp(stat.st_ctime).isoformat(),
            "downloadable": True,
        })

    return artifacts


def get_artifact_path(run_id: str, filename: str) -> Path:
    """Get the safe path for an artifact. Raises on security violations."""
    # Reject path traversal
    if ".." in filename or "/" in filename or "\\" in filename:
        raise ApiError("PATH_TRAVERSAL_REJECTED",
                       f"Path traversal rejected: {filename}", run_id=run_id)

    run_dir = Path("runs") / run_id
    if not run_dir.is_dir():
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    file_path = run_dir / filename
    # Resolve to absolute and verify it's still under run_dir
    resolved = file_path.resolve()
    if not str(resolved).startswith(str(run_dir.resolve())):
        raise ApiError("PATH_TRAVERSAL_REJECTED",
                       f"Access denied: {filename}", run_id=run_id)

    if not resolved.is_file():
        raise ApiError("ARTIFACT_NOT_FOUND",
                       f"Artifact not found: {filename}", run_id=run_id)

    if not is_artifact_accessible(run_id, filename):
        raise ApiError("ARTIFACT_NOT_FOUND",
                       f"Artifact not in whitelist: {filename}", run_id=run_id)

    return resolved
