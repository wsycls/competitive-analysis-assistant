"""
Stage 10: PDF generation from DOCX — delegates to unified lib.pdf_converter.

All DOCX→PDF conversion is handled by lib/pdf_converter.py.
This module provides the manifest builder and re-exports the unified converter.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from typing import Optional

# Re-export the unified converter as the single entry point
from lib.pdf_converter import convert_docx_to_pdf  # noqa: F401


def build_report_manifest(
    base_dir: str,
    prefix: str,
    pdf_result: dict | None = None,
) -> dict:
    """Build the 10_report_manifest.json with all artifact hashes.

    Args:
        base_dir: run directory (e.g., "runs/accept67-...")
        prefix: "10_" or "10_draft_"
        pdf_result: optional dict from convert_docx_to_pdf()

    Returns:
        dict with files, docx_sha256, pdf_sha256, pdf_generated_from_docx_sha256, etc.
    """
    manifest = {
        "files": {},
        "generated_at": datetime.now().isoformat(),
    }

    # Hash all report artifacts
    for fn in [
        "competitive_analysis_report.md",
        "competitive_analysis_report.docx",
        "competitive_analysis_data.xlsx",
        "report_claims.jsonl",
        "citation_index.json",
        "source_catalog.json",
        "data_quality_summary.json",
        "data_quality_summary.md",
    ]:
        fp = os.path.join(base_dir, f"{prefix}{fn}")
        if os.path.exists(fp):
            manifest["files"][fn] = {
                "sha256": hashlib.sha256(open(fp, "rb").read()).hexdigest(),
                "size": os.path.getsize(fp),
            }

    # Add PDF-specific fields
    pdf_fn = "competitive_analysis_report.pdf"
    pdf_fp = os.path.join(base_dir, f"{prefix}{pdf_fn}")

    if pdf_result and pdf_result.get("success"):
        manifest["pdf_sha256"] = pdf_result.get("pdf_sha256")
        manifest["pdf_generated_from_docx_sha256"] = pdf_result.get("docx_sha256")
        manifest["pdf_pages"] = pdf_result.get("pdf_pages")
        manifest["converter"] = pdf_result.get("converter")
        manifest["converter_version"] = pdf_result.get("converter_version")
        manifest["conversion_exit_code"] = pdf_result.get("exit_code")
        manifest["conversion_duration_seconds"] = pdf_result.get("duration_seconds")
        if pdf_result.get("pdf_sha256") and os.path.exists(pdf_fp):
            manifest["files"][pdf_fn] = {
                "sha256": pdf_result["pdf_sha256"],
                "size": os.path.getsize(pdf_fp),
            }
    elif os.path.exists(pdf_fp):
        # PDF exists from previous run — record its hash
        pdf_hash = hashlib.sha256(open(pdf_fp, "rb").read()).hexdigest()
        manifest["pdf_sha256"] = pdf_hash
        if "competitive_analysis_report.docx" in manifest.get("files", {}):
            manifest["pdf_generated_from_docx_sha256"] = ""
            manifest["pdf_sync_warning"] = (
                "PDF may be out of sync with current DOCX — "
                "pdf_generated_from_docx_sha256 is empty (PDF was not regenerated)"
            )

    # DOCX hash for cross-reference
    docx_key = "competitive_analysis_report.docx"
    if docx_key in manifest.get("files", {}):
        manifest["docx_sha256"] = manifest["files"][docx_key]["sha256"]

    return manifest
