"""Secure file upload handling for workflow gate actions."""

from __future__ import annotations

import hashlib
import os
import uuid
from datetime import datetime
from pathlib import Path

from api.errors import ApiError

# ── Configuration ──

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB
ALLOWED_EXTENSIONS = {
    ".xlsx", ".xlsm", ".csv", ".pdf", ".md", ".txt",
    ".json", ".jsonl", ".png", ".jpg", ".jpeg",
}
# Extensions for specific gates
REVIEW_EXTENSIONS = {".xlsx", ".xlsm", ".csv"}
REPORT_EXTENSIONS = {".pdf", ".xlsx", ".csv", ".md", ".txt"}


def validate_filename(filename: str) -> str:
    """Validate and sanitize a filename. Returns sanitized name."""
    if not filename or not filename.strip():
        raise ApiError("FILE_VALIDATION_FAILED", "Filename is empty")

    # Reject path traversal
    if ".." in filename:
        raise ApiError("PATH_TRAVERSAL_REJECTED",
                       f"Path traversal rejected: {filename}")
    if "/" in filename or "\\" in filename:
        raise ApiError("PATH_TRAVERSAL_REJECTED",
                       f"Path separators in filename: {filename}")

    # Use Path.name to strip any path components
    safe_name = Path(filename).name
    if not safe_name or safe_name != filename:
        raise ApiError("PATH_TRAVERSAL_REJECTED",
                       f"Invalid filename after sanitization: {safe_name}")

    return safe_name


def validate_extension(filename: str,
                       allowed: set[str] = ALLOWED_EXTENSIONS) -> str:
    """Validate file extension. Returns lowercase extension."""
    ext = os.path.splitext(filename)[1].lower()
    if ext not in allowed:
        raise ApiError("UNSUPPORTED_FILE_TYPE",
                       f"Unsupported file type: {ext}. Allowed: {sorted(allowed)}")
    return ext


def validate_file_size(size: int, max_size: int = MAX_FILE_SIZE) -> None:
    """Validate file size."""
    if size <= 0:
        raise ApiError("FILE_VALIDATION_FAILED", "File is empty")
    if size > max_size:
        raise ApiError("FILE_TOO_LARGE",
                       f"File size {size} exceeds limit of {max_size} bytes")


def compute_sha256(content: bytes) -> str:
    """Compute SHA-256 hash of content."""
    return hashlib.sha256(content).hexdigest()


def save_upload(run_id: str, filename: str, content: bytes,
                source: str = "upload") -> dict:
    """Save an uploaded file to the run's upload directory.

    Returns metadata dict.
    """
    sha = compute_sha256(content)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    upload_dir = Path("runs") / run_id / "uploads" / f"{timestamp}-{sha[:12]}"
    upload_dir.mkdir(parents=True, exist_ok=True)

    dest = upload_dir / filename
    dest.write_bytes(content)

    meta = {
        "original_filename": filename,
        "stored_path": str(dest),
        "size": len(content),
        "sha256": sha,
        "source": source,
        "uploaded_at": datetime.now().isoformat(),
    }

    # Save metadata alongside the file
    meta_path = upload_dir / "upload_meta.json"
    import json
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    return meta


def save_review_file(run_id: str, filename: str, content: bytes,
                     review_type: str) -> dict:
    """Save a review file (XLSX/CSV) to the run directory directly.

    For gate actions that need the file at a specific path.
    """
    sha = compute_sha256(content)
    run_dir = Path("runs") / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Always save original copy to uploads
    meta = save_upload(run_id, filename, content, source=review_type)

    # Also save a working copy at the expected path for the gate
    dest = run_dir / filename
    dest.write_bytes(content)

    meta["working_copy"] = str(dest)
    return meta
