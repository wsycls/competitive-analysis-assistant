"""
Stage 5 import system: validate, import, and deduplicate files.

Supports: CSV (UTF-8, GBK), XLSX
Stores raw files permanently. Never modifies originals.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from lib.stage5_models import (
    Observation, ImportBatch, VALID_METRICS, VALID_DATA_TYPES,
    VALID_PLATFORMS, PLATFORM_ALIASES, SOURCE_ONLY_VALUES,
    normalize_platform, VALID_SOURCE_TYPES,
)


def _ensure_dir(path: str) -> None:
    Path(path).mkdir(parents=True, exist_ok=True)


def _file_sha256(filepath: str) -> str:
    """Compute SHA256 hash of a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _detect_encoding(filepath: str) -> str:
    """Detect file encoding. Returns 'utf-8', 'gbk', or 'utf-8-sig'."""
    with open(filepath, "rb") as f:
        raw = f.read(4096)
    # Check for UTF-8 BOM
    if raw[:3] == b"\xef\xbb\xbf":
        return "utf-8-sig"
    # Try UTF-8
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    # Try GBK
    try:
        raw.decode("gbk")
        return "gbk"
    except UnicodeDecodeError:
        pass
    return "unknown"


def validate_import(filepath: str, source: str) -> dict:
    """Validate an import file. Returns {valid: bool, errors: list, warnings: list, row_count: int}."""
    errors = []
    warnings = []
    row_count = 0
    ext = os.path.splitext(filepath)[1].lower()

    if ext not in (".csv", ".xlsx"):
        return {"valid": False, "errors": [f"Unsupported format: {ext}. Only .csv and .xlsx are supported."],
                "warnings": [], "row_count": 0}

    if source not in ("qimai", "appgrowing", "iresearch", "analysys", "baidu_index", "manual", "other"):
        errors.append(f"Unknown source: {source}")

    try:
        if ext == ".csv":
            rows = _read_csv(filepath)
        else:
            rows = _read_xlsx(filepath)

        for i, row in enumerate(rows, 2):
            # Skip example row
            if str(row.get("competitor_id", "")).strip() == "example_only=true":
                continue
            # Skip empty rows
            if all(not str(v).strip() for v in row.values()):
                continue
            row_count += 1
            row_errors = _validate_row(row, i)
            errors.extend(row_errors)

    except Exception as e:
        errors.append(f"Failed to read file: {type(e).__name__}: {e}")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "row_count": row_count,
    }


def import_file(filepath: str, source: str, run_id: str, base_dir: str = "runs") -> tuple[list[Observation], ImportBatch]:
    """Import a file: validate, save raw copy, parse observations.

    Returns: (observations, import_batch)
    """
    ext = os.path.splitext(filepath)[1].lower()
    sha = _file_sha256(filepath)
    encoding = _detect_encoding(filepath) if ext == ".csv" else ""

    # Check for duplicate import
    duplicate = _check_duplicate_sha(sha, run_id, base_dir)
    if duplicate:
        raise DuplicateImportError(
            f"File {os.path.basename(filepath)} already imported as batch {duplicate}",
            duplicate)

    # Generate batch ID and store raw copy
    batch_id = f"batch-{uuid.uuid4().hex[:12]}"
    raw_dir = os.path.join(base_dir, run_id, "05_raw_imports", batch_id)
    _ensure_dir(raw_dir)
    stored_path = os.path.join(raw_dir, os.path.basename(filepath))
    shutil.copy2(filepath, stored_path)

    # Read rows
    if ext == ".csv":
        rows = _read_csv(filepath)
        sheet_names = []
    else:
        rows = _read_xlsx(filepath)
        sheet_names = ["Data"]  # simplified

    file_size = os.path.getsize(filepath)

    # Parse observations
    observations = []
    error_count = 0
    for row in rows:
        cid = str(row.get("competitor_id", "")).strip()
        if cid == "example_only=true":
            continue
        if all(not str(v).strip() for v in row.values()):
            continue
        obs = _row_to_observation(row, source, batch_id, run_id)
        obs_errors = obs.validate()
        if obs_errors:
            error_count += 1
            obs.note = "; ".join(obs_errors)
        observations.append(obs)

    batch = ImportBatch(
        import_batch_id=batch_id,
        original_filename=os.path.basename(filepath),
        stored_filename=os.path.basename(stored_path),
        source=source,
        imported_at=datetime.now().isoformat(),
        file_size=file_size,
        sha256=sha,
        encoding=encoding,
        sheet_names=sheet_names,
        row_count=len(observations),
        importer_version="1.0.0",
        observation_count=len(observations),
        error_count=error_count,
        status="success" if error_count == 0 else "partial",
    )

    return observations, batch


class DuplicateImportError(Exception):
    def __init__(self, message: str, batch_id: str):
        super().__init__(message)
        self.batch_id = batch_id


def _check_duplicate_sha(sha: str, run_id: str, base_dir: str) -> Optional[str]:
    """Check if a file with this SHA256 has already been imported."""
    manifest_path = os.path.join(base_dir, run_id, "05_import_manifest.json")
    if not os.path.exists(manifest_path):
        return None
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    for batch in manifest.get("batches", []):
        if batch.get("sha256") == sha:
            return batch.get("import_batch_id")
    return None


def _read_csv(filepath: str) -> list[dict]:
    """Read CSV, trying UTF-8 first, then GBK."""
    encodings = [_detect_encoding(filepath), "utf-8-sig", "utf-8", "gbk", "gb18030"]
    for enc in encodings:
        if enc == "unknown":
            continue
        try:
            with open(filepath, "r", encoding=enc, newline="") as f:
                reader = csv.DictReader(f)
                return [row for row in reader]
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ValueError(f"Cannot decode CSV file: {filepath}")


def _read_xlsx(filepath: str) -> list[dict]:
    """Read first sheet of XLSX file."""
    try:
        import openpyxl
    except ImportError:
        raise ImportError("openpyxl required for XLSX. Run: pip install openpyxl")

    wb = openpyxl.load_workbook(filepath, data_only=True)
    ws = wb.active
    headers = []
    rows = []
    for r, row in enumerate(ws.iter_rows(min_row=1, values_only=True), 1):
        if r == 1:
            headers = [str(c) if c else "" for c in row]
        else:
            d = {}
            for c, val in enumerate(row):
                if c < len(headers):
                    d[headers[c]] = val
            rows.append(d)
    return rows


def _validate_row(row: dict, line_num: int) -> list[str]:
    """Validate a single data row."""
    errors = []
    metric = str(row.get("metric_name", "")).strip()
    data_type = str(row.get("data_type", "")).strip().lower()
    platform = str(row.get("platform", "")).strip().lower()

    if metric and metric not in VALID_METRICS:
        errors.append(f"Row {line_num}: invalid metric_name '{metric}'")
    if data_type and data_type not in VALID_DATA_TYPES:
        errors.append(f"Row {line_num}: invalid data_type '{data_type}'")
    if data_type == "calculated" and not str(row.get("methodology", "")).strip():
        errors.append(f"Row {line_num}: calculated data_type requires methodology")
    if data_type == "inferred" and not str(row.get("note", "")).strip():
        errors.append(f"Row {line_num}: inferred data_type requires note (evidence)")

    # Platform validation: source values in platform = error
    if platform and platform in SOURCE_ONLY_VALUES:
        errors.append(
            f"Row {line_num}: SOURCE value '{platform}' in platform column — "
            f"platform must be a product platform (ios/android/web/...), "
            f"not a data source. Use the --source CLI parameter for data source.")
    elif platform and platform not in VALID_PLATFORMS and platform not in PLATFORM_ALIASES:
        errors.append(
            f"Row {line_num}: unknown platform '{platform}' — "
            f"must be one of {sorted(VALID_PLATFORMS)} or an alias")

    return errors


def _row_to_observation(row: dict, source: str, batch_id: str, run_id: str) -> Observation:
    """Convert a row dict to an Observation."""
    def _opt_float(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def _opt_str(v, default=""):
        if v is None:
            return default
        return str(v).strip()

    raw_platform = _opt_str(row.get("platform"))
    canonical_platform = normalize_platform(raw_platform) if raw_platform else ""

    obs = Observation(
        observation_id=f"obs-{uuid.uuid4().hex[:16]}",
        competitor_id=_opt_str(row.get("competitor_id")),
        metric_name=_opt_str(row.get("metric_name")),
        value_raw=_opt_str(row.get("value_raw")) or None,
        value_numeric=_opt_float(row.get("value_numeric")),
        value_text=_opt_str(row.get("value_text")) or None,
        unit=_opt_str(row.get("unit")),
        currency=_opt_str(row.get("currency")) or None if not row.get("currency") else _opt_str(row.get("currency")),
        period_start=_opt_str(row.get("period_start")) or None,
        period_end=_opt_str(row.get("period_end")) or None,
        as_of_date=_opt_str(row.get("as_of_date")) or None,
        geography=_opt_str(row.get("geography")),
        platform=canonical_platform,
        source_name=source,
        source_type="csv_import" if str(row.get("source_type", "")).strip() == "" else _opt_str(row.get("source_type")),
        source_url=_opt_str(row.get("source_url")),
        collected_at=datetime.now().isoformat(),
        data_type=_opt_str(row.get("data_type"), "unknown"),
        confidence=_opt_float(row.get("confidence")) or 0.5,
        confidence_reason=_opt_str(row.get("confidence_reason", "")),
        methodology=_opt_str(row.get("methodology")),
        data_definition=_opt_str(row.get("data_definition")),
        import_batch_id=batch_id,
        source_record_id=_opt_str(row.get("source_record_id", "")),
        original_column=_opt_str(row.get("original_column", "")),
        note=_opt_str(row.get("note")),
    )

    # Preserve raw platform for audit if it was normalized
    if raw_platform and raw_platform != canonical_platform:
        obs.note = (obs.note + "; " if obs.note else "") + f"platform_raw={raw_platform}"

    return obs


def load_manifest(run_id: str, base_dir: str = "runs") -> dict:
    """Load or create the import manifest."""
    manifest_path = os.path.join(base_dir, run_id, "05_import_manifest.json")
    if os.path.exists(manifest_path):
        with open(manifest_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"run_id": run_id, "batches": [], "created_at": datetime.now().isoformat()}


def save_manifest(run_id: str, manifest: dict, base_dir: str = "runs"):
    """Save the import manifest."""
    manifest_path = os.path.join(base_dir, run_id, "05_import_manifest.json")
    _ensure_dir(os.path.dirname(manifest_path))
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
