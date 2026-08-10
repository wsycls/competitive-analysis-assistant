"""
Market source upload state tracker — per-file state machine for Stage 8 uploads.

Tracks each file through: selected → uploading → uploaded → importing → imported → failed.
Persisted to runs/{run_id}/08_upload_state.json.

Used by:
- Upload endpoints to report progress
- Gate checks to determine if uploads are in progress
- Auto-recovery to find unimported files
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional


# ── State constants ──
STATE_SELECTED = "selected"
STATE_UPLOADING = "uploading"
STATE_UPLOADED = "uploaded"
STATE_IMPORTING = "importing"
STATE_IMPORTED = "imported"
STATE_FAILED = "failed"

VALID_STATES = {STATE_SELECTED, STATE_UPLOADING, STATE_UPLOADED,
                STATE_IMPORTING, STATE_IMPORTED, STATE_FAILED}

# Terminal states (no further transitions expected)
TERMINAL_STATES = {STATE_IMPORTED, STATE_FAILED}


class MarketUploadTracker:
    """Tracks upload/import state for market source files in a run.

    Thread-safe: uses a lock for all read/write operations.
    """

    def __init__(self, runs_base: str = "runs"):
        self.runs_base = Path(runs_base)
        self._locks: dict[str, threading.Lock] = {}

    def _get_lock(self, run_id: str) -> threading.Lock:
        if run_id not in self._locks:
            self._locks[run_id] = threading.Lock()
        return self._locks[run_id]

    def _state_path(self, run_id: str) -> Path:
        return self.runs_base / run_id / "08_upload_state.json"

    def load(self, run_id: str) -> dict:
        """Load upload state. Returns empty dict if not found."""
        path = self._state_path(run_id)
        if not path.exists():
            return {"files": {}, "summary": self._empty_summary()}
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if "files" not in data:
                data["files"] = {}
            if "summary" not in data:
                data["summary"] = self._empty_summary()
            return data
        except (json.JSONDecodeError, FileNotFoundError):
            return {"files": {}, "summary": self._empty_summary()}

    def save(self, run_id: str, data: dict) -> None:
        """Save upload state atomically."""
        path = self._state_path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        data["updated_at"] = datetime.now().isoformat()

        tmp = str(path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, str(path))

    def _empty_summary(self) -> dict:
        return {
            "total": 0,
            "selected": 0,
            "uploading": 0,
            "uploaded": 0,
            "importing": 0,
            "imported": 0,
            "failed": 0,
        }

    def _recompute_summary(self, files: dict) -> dict:
        summary = self._empty_summary()
        summary["total"] = len(files)
        for f in files.values():
            state = f.get("state", STATE_SELECTED)
            if state in summary:
                summary[state] += 1
        return summary

    # ── Public API ──

    def register_files(self, run_id: str, filenames: list[str]) -> dict:
        """Register files as 'selected' before upload begins.

        Returns the updated state data.
        """
        with self._get_lock(run_id):
            data = self.load(run_id)
            for fname in filenames:
                key = self._file_key(fname)
                if key not in data["files"]:
                    data["files"][key] = {
                        "filename": fname,
                        "state": STATE_SELECTED,
                        "size": 0,
                        "sha256": "",
                        "selected_at": datetime.now().isoformat(),
                        "uploaded_at": "",
                        "import_started_at": "",
                        "imported_at": "",
                        "error": "",
                    }
            data["summary"] = self._recompute_summary(data["files"])
            self.save(run_id, data)
            return data

    def mark_uploading(self, run_id: str, filename: str) -> dict:
        """Mark a file as 'uploading'."""
        with self._get_lock(run_id):
            data = self.load(run_id)
            key = self._file_key(filename)
            if key in data["files"]:
                data["files"][key]["state"] = STATE_UPLOADING
            else:
                data["files"][key] = {
                    "filename": filename,
                    "state": STATE_UPLOADING,
                    "size": 0, "sha256": "",
                    "selected_at": datetime.now().isoformat(),
                    "uploaded_at": "", "import_started_at": "",
                    "imported_at": "", "error": "",
                }
            data["summary"] = self._recompute_summary(data["files"])
            self.save(run_id, data)
            return data

    def mark_uploaded(self, run_id: str, filename: str,
                      size: int = 0, sha256: str = "") -> dict:
        """Mark a file as 'uploaded' (saved to disk)."""
        with self._get_lock(run_id):
            data = self.load(run_id)
            key = self._file_key(filename)
            if key in data["files"]:
                data["files"][key]["state"] = STATE_UPLOADED
                data["files"][key]["size"] = size
                data["files"][key]["sha256"] = sha256[:16] if sha256 else ""
                data["files"][key]["uploaded_at"] = datetime.now().isoformat()
            else:
                data["files"][key] = {
                    "filename": filename,
                    "state": STATE_UPLOADED,
                    "size": size, "sha256": sha256[:16] if sha256 else "",
                    "selected_at": datetime.now().isoformat(),
                    "uploaded_at": datetime.now().isoformat(),
                    "import_started_at": "", "imported_at": "", "error": "",
                }
            data["summary"] = self._recompute_summary(data["files"])
            self.save(run_id, data)
            return data

    def mark_failed(self, run_id: str, filename: str, error: str = "",
                    stage: str = "upload") -> dict:
        """Mark a file as 'failed' (upload or import failure).

        Args:
            stage: 'upload' or 'import' — which stage failed.
        """
        with self._get_lock(run_id):
            data = self.load(run_id)
            key = self._file_key(filename)
            if key in data["files"]:
                data["files"][key]["state"] = STATE_FAILED
                data["files"][key]["error"] = f"[{stage}] {error}"[:500]
            else:
                data["files"][key] = {
                    "filename": filename,
                    "state": STATE_FAILED,
                    "size": 0, "sha256": "",
                    "selected_at": datetime.now().isoformat(),
                    "uploaded_at": "", "import_started_at": "",
                    "imported_at": "",
                    "error": f"[{stage}] {error}"[:500],
                }
            data["summary"] = self._recompute_summary(data["files"])
            self.save(run_id, data)
            return data

    def mark_importing(self, run_id: str, filename: str) -> dict:
        """Mark a file as 'importing' (being parsed)."""
        with self._get_lock(run_id):
            data = self.load(run_id)
            key = self._file_key(filename)
            if key in data["files"]:
                data["files"][key]["state"] = STATE_IMPORTING
                data["files"][key]["import_started_at"] = datetime.now().isoformat()
            data["summary"] = self._recompute_summary(data["files"])
            self.save(run_id, data)
            return data

    def mark_imported(self, run_id: str, filename: str,
                      source_id: str = "") -> dict:
        """Mark a file as 'imported' (parsed + in manifest)."""
        with self._get_lock(run_id):
            data = self.load(run_id)
            key = self._file_key(filename)
            if key in data["files"]:
                data["files"][key]["state"] = STATE_IMPORTED
                data["files"][key]["source_id"] = source_id
                data["files"][key]["imported_at"] = datetime.now().isoformat()
            data["summary"] = self._recompute_summary(data["files"])
            self.save(run_id, data)
            return data

    def mark_import_failed(self, run_id: str, filename: str,
                           error: str = "") -> dict:
        """Mark a file as 'failed' during import."""
        return self.mark_failed(run_id, filename, error, stage="import")

    # ── Query API ──

    def has_uploading(self, run_id: str) -> bool:
        """Check if any files are still uploading."""
        data = self.load(run_id)
        return data["summary"].get("uploading", 0) > 0

    def has_pending_import(self, run_id: str) -> bool:
        """Check if there are uploaded files that haven't been imported."""
        data = self.load(run_id)
        return data["summary"].get("uploaded", 0) > 0

    def get_unimported_files(self, run_id: str) -> list[dict]:
        """Get list of files that are uploaded but not yet imported."""
        data = self.load(run_id)
        unimported = []
        for key, f in data.get("files", {}).items():
            if f.get("state") in (STATE_UPLOADED, STATE_IMPORTING):
                unimported.append(f)
        return unimported

    def get_failed_files(self, run_id: str) -> list[dict]:
        """Get list of files that failed upload or import."""
        data = self.load(run_id)
        return [f for f in data.get("files", {}).values()
                if f.get("state") == STATE_FAILED]

    def get_summary(self, run_id: str) -> dict:
        """Get upload state summary."""
        data = self.load(run_id)
        return data.get("summary", self._empty_summary())

    def get_status_display(self, run_id: str) -> str:
        """Human-readable status string for frontend display."""
        summary = self.get_summary(run_id)
        total = summary["total"]

        if total == 0:
            return "无文件"

        if summary["uploading"] > 0:
            done = summary["uploaded"] + summary["imported"] + summary["failed"]
            return f"正在上传 {done}/{total}"

        if summary["uploaded"] > 0:
            return f"已上传 {summary['uploaded']}个，等待导入"

        if summary["importing"] > 0:
            done = summary["imported"] + summary["failed"]
            return f"正在解析 {done}/{total}"

        if summary["failed"] > 0 and summary["imported"] > 0:
            return f"已成功导入 {summary['imported']}个，{summary['failed']}个文件解析失败"

        if summary["failed"] > 0:
            return f"{summary['failed']}个文件解析失败"

        if summary["imported"] == total:
            return f"已成功导入 {total}个"

        return f"{summary['imported']}/{total} 已导入"

    # ── Helpers ──

    @staticmethod
    def _file_key(filename: str) -> str:
        """Normalize filename to a stable key."""
        return Path(filename).name.lower()

    @staticmethod
    def compute_sha256(filepath: str) -> str:
        """Compute SHA-256 hash of a file."""
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    def scan_08_reports(self, run_id: str) -> list[str]:
        """Scan 08_reports directory for files that need importing.

        Returns list of file paths that are not yet in the manifest.
        """
        reports_dir = self.runs_base / run_id / "08_reports"
        if not reports_dir.exists():
            return []

        # Load manifest for dedup
        manifest_path = self.runs_base / run_id / "08_source_manifest.json"
        manifest_shas: set[str] = set()
        if manifest_path.exists():
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
                for s in manifest.get("sources", []):
                    sha = s.get("sha256", "")
                    if sha:
                        manifest_shas.add(sha)
            except Exception:
                pass

        # Find files to import
        to_import = []
        valid_exts = {".pdf", ".xlsx", ".csv", ".md", ".txt"}
        for f in sorted(reports_dir.iterdir()):
            if not f.is_file():
                continue
            if f.suffix.lower() not in valid_exts:
                continue
            # Dedup by SHA-256
            try:
                sha = self.compute_sha256(str(f))
            except Exception:
                continue
            if sha in manifest_shas:
                continue
            to_import.append(str(f))

        return to_import


# ── Singleton ──
_tracker: Optional[MarketUploadTracker] = None


def get_upload_tracker() -> MarketUploadTracker:
    global _tracker
    if _tracker is None:
        _tracker = MarketUploadTracker()
    return _tracker
