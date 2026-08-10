"""
Market source service — unified import and auto-recovery for Stage 8.

Single source of truth for:
1. Importing market report files from 08_reports → source manifest
2. SHA-256 dedup (idempotent re-import)
3. Auto-recovery: import → manifest → gate re-eval → resolve exceptions → resume
4. Event emission for frontend observability
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from lib.market_upload_tracker import (
    MarketUploadTracker, get_upload_tracker,
    STATE_IMPORTING, STATE_IMPORTED, STATE_FAILED,
)


class MarketSourceService:
    """Unified market source import and auto-recovery service."""

    def __init__(self, runs_base: str = "runs"):
        self.runs_base = Path(runs_base)
        self.tracker = get_upload_tracker()
        self._import_locks: dict[str, threading.Lock] = {}

    def _get_import_lock(self, run_id: str) -> threading.Lock:
        if run_id not in self._import_locks:
            self._import_locks[run_id] = threading.Lock()
        return self._import_locks[run_id]

    # ── Public API ──

    def import_and_recover(self, run_id: str) -> dict:
        """Full import + recovery pipeline. Idempotent.

        1. Scan 08_reports for unimported files
        2. Import each file via stage8_market.import_reports
        3. Emit events for each file
        4. Re-evaluate market_source_upload gate
        5. Resolve stale no_market_sources exceptions
        6. Resume workflow if stuck at market_source_upload

        Returns summary dict.
        """
        with self._get_import_lock(run_id):
            return self._import_and_recover_locked(run_id)

    def _import_and_recover_locked(self, run_id: str) -> dict:
        """Internal: import + recover under lock."""
        from lib.market_upload_tracker import MarketUploadTracker

        # ── Emit import_started event ──
        self._emit_event(run_id, "market_import_started",
                        "Starting market source import",
                        {"run_id": run_id})

        # ── Scan for unimported files ──
        files_to_import = self.tracker.scan_08_reports(run_id)

        # Also check upload state for files marked 'uploaded' but not in 08_reports
        upload_state = self.tracker.load(run_id)
        for key, finfo in upload_state.get("files", {}).items():
            if finfo.get("state") == "uploaded":
                fpath = self.runs_base / run_id / "08_reports" / finfo["filename"]
                if fpath.exists():
                    fpath_str = str(fpath)
                    if fpath_str not in files_to_import:
                        # Check if already in manifest
                        manifest_shas = self._get_manifest_shas(run_id)
                        try:
                            sha = MarketUploadTracker.compute_sha256(fpath_str)
                            if sha not in manifest_shas:
                                files_to_import.append(fpath_str)
                        except Exception:
                            pass

        if not files_to_import:
            self._emit_event(run_id, "market_import_completed",
                            "No new files to import",
                            {"uploaded_count": 0, "imported_count": 0,
                             "failed_count": 0, "manifest_path": ""})
            # Still try to recover gate
            return self._recover_gate(run_id, uploaded_count=0,
                                      imported_count=0, failed_count=0)

        # ── Import each file ──
        uploaded_count = len(files_to_import)
        imported_count = 0
        failed_count = 0
        file_results = []

        from stages import stage8_market as s8

        for fp in files_to_import:
            fname = Path(fp).name
            self.tracker.mark_importing(run_id, fname)

            try:
                result = s8.import_reports(run_id, fp, source_type="user_uploaded")
                if result.get("imported", 0) > 0:
                    imported_count += 1
                    self.tracker.mark_imported(run_id, fname)
                    self._emit_event(run_id, "market_file_imported",
                                    f"Imported: {fname}",
                                    {"filename": fname, "result": result})
                    file_results.append({"filename": fname, "status": "imported",
                                        "result": result})
                elif result.get("duplicates", 0) > 0:
                    imported_count += 1  # Already in manifest = effectively imported
                    self.tracker.mark_imported(run_id, fname)
                    self._emit_event(run_id, "market_file_imported",
                                    f"Already imported (duplicate): {fname}",
                                    {"filename": fname, "status": "duplicate"})
                    file_results.append({"filename": fname, "status": "duplicate"})
                elif result.get("error"):
                    failed_count += 1
                    self.tracker.mark_import_failed(run_id, fname, result["error"])
                    self._emit_event(run_id, "market_file_failed",
                                    f"Import failed: {fname} — {result['error']}",
                                    {"filename": fname, "error": result["error"]})
                    file_results.append({"filename": fname, "status": "failed",
                                        "error": result["error"]})
                else:
                    # No files matched extension filter
                    imported_count += 1
                    self.tracker.mark_imported(run_id, fname)
                    file_results.append({"filename": fname, "status": "skipped_no_match"})
            except Exception as e:
                failed_count += 1
                err_msg = str(e)[:300]
                self.tracker.mark_import_failed(run_id, fname, err_msg)
                self._emit_event(run_id, "market_file_failed",
                                f"Import error: {fname} — {err_msg}",
                                {"filename": fname, "error": err_msg})
                file_results.append({"filename": fname, "status": "failed",
                                    "error": err_msg})

        # ── Determine manifest path ──
        manifest_path = str(self.runs_base / run_id / "08_source_manifest.json")
        if not Path(manifest_path).exists():
            manifest_path = ""

        # ── Emit import_completed event ──
        self._emit_event(run_id, "market_import_completed",
                        f"Import done: {imported_count} imported, {failed_count} failed",
                        {"uploaded_count": uploaded_count,
                         "imported_count": imported_count,
                         "failed_count": failed_count,
                         "manifest_path": manifest_path,
                         "file_results": file_results})

        # ── Recover gate ──
        recovery_result = self._recover_gate(
            run_id, uploaded_count=uploaded_count,
            imported_count=imported_count, failed_count=failed_count)

        return {
            "uploaded_count": uploaded_count,
            "imported_count": imported_count,
            "failed_count": failed_count,
            "manifest_path": manifest_path,
            "file_results": file_results,
            "recovery": recovery_result,
        }

    def _recover_gate(self, run_id: str, uploaded_count: int = 0,
                      imported_count: int = 0, failed_count: int = 0) -> dict:
        """Re-evaluate market_source_upload gate and recover workflow if possible.

        Checks if:
        1. The workflow is stuck at market_source_upload
        2. The manifest now has valid sources
        3. Old no_market_sources exceptions can be resolved
        4. Workflow can be resumed
        """
        # Check if workflow is at market_source_upload gate
        state = self._load_workflow_state(run_id)
        if state is None:
            return {"recovered": False, "reason": "No workflow state found"}

        current_gate = state.get("current_gate", "")
        workflow_status = state.get("workflow_status", "")

        if current_gate != "market_source_upload":
            return {"recovered": False,
                    "reason": f"Not at market_source_upload gate (current: {current_gate})"}

        # ── Re-evaluate gate ──
        manifest = self._load_manifest(run_id)
        sources = manifest.get("sources", []) if manifest else []
        has_valid_sources = len(sources) > 0

        if not has_valid_sources:
            return {"recovered": False,
                    "reason": "No valid sources in manifest after import"}

        # ── Gate passes: resolve old exceptions ──
        from lib.exceptions import ExceptionManager
        exc_mgr = ExceptionManager(str(self.runs_base))
        exceptions = exc_mgr.load(run_id)
        resolved_count = 0

        for e in exceptions:
            if (e.status == "open" and e.gate == "market_source_upload"
                    and e.code == "no_market_sources"):
                e.status = "resolved"
                e.resolution = (f"Market sources imported: {imported_count} files. "
                               f"Manifest now has {len(sources)} source(s).")
                e.resolved_at = datetime.now().isoformat()
                resolved_count += 1

        if resolved_count > 0:
            # Add resolved_by extension field
            for e in exceptions:
                if e.status == "resolved" and e.gate == "market_source_upload":
                    if not hasattr(e, 'resolved_by'):
                        e.resolved_by = "system"
                    else:
                        e.resolved_by = "system"
            exc_mgr.save(run_id, exceptions)

        # ── Resume workflow ──
        resume_result = {"resumed": False, "reason": ""}
        if has_valid_sources:
            try:
                from services.workflow_orchestrator import WorkflowOrchestrator
                orch = WorkflowOrchestrator(str(self.runs_base))
                # Set state to running so resume can proceed
                state["workflow_status"] = "running"
                state["current_gate"] = None
                self._save_workflow_state(run_id, state)
                new_state = orch.resume(run_id)
                resume_result = {
                    "resumed": True,
                    "new_status": new_state.workflow_status if new_state else "unknown",
                }
            except Exception as e:
                resume_result = {"resumed": False, "reason": str(e)[:300]}

        return {
            "recovered": resolved_count > 0 or resume_result.get("resumed", False),
            "gate_passed": has_valid_sources,
            "exceptions_resolved": resolved_count,
            "sources_available": len(sources),
            "resume": resume_result,
        }

    def recover_existing_run(self, run_id: str) -> dict:
        """Idempotent recovery for an existing run with files in 08_reports.

        Used by CLI recover-market-sources command.
        Suitable for runs where files exist but manifest is missing.
        """
        reports_dir = self.runs_base / run_id / "08_reports"
        if not reports_dir.exists() or not any(reports_dir.iterdir()):
            return {"recovered": False,
                    "reason": "No files in 08_reports directory"}

        # Sync upload state from filesystem
        self._sync_upload_state_from_disk(run_id)

        # Run full import + recover
        return self.import_and_recover(run_id)

    def _sync_upload_state_from_disk(self, run_id: str) -> None:
        """Sync upload tracker state from actual files on disk.

        If files exist in 08_reports but aren't in the tracker, mark them as uploaded.
        """
        reports_dir = self.runs_base / run_id / "08_reports"
        if not reports_dir.exists():
            return

        manifest_shas = self._get_manifest_shas(run_id)
        valid_exts = {".pdf", ".xlsx", ".csv", ".md", ".txt"}

        for f in sorted(reports_dir.iterdir()):
            if not f.is_file():
                continue
            if f.suffix.lower() not in valid_exts:
                continue
            try:
                sha = self.tracker.compute_sha256(str(f))
            except Exception:
                continue

            if sha in manifest_shas:
                self.tracker.mark_imported(run_id, f.name, source_id="recovered")
            else:
                self.tracker.mark_uploaded(run_id, f.name,
                                          size=f.stat().st_size, sha256=sha)

    # ── Helpers ──

    def _load_manifest(self, run_id: str) -> dict | None:
        path = self.runs_base / run_id / "08_source_manifest.json"
        if not path.exists():
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _get_manifest_shas(self, run_id: str) -> set[str]:
        manifest = self._load_manifest(run_id)
        if not manifest:
            return set()
        return {s.get("sha256", "") for s in manifest.get("sources", [])
                if s.get("sha256")}

    def _load_workflow_state(self, run_id: str) -> dict | None:
        path = self.runs_base / run_id / "workflow_state.json"
        if not path.exists():
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _save_workflow_state(self, run_id: str, state: dict) -> None:
        path = self.runs_base / run_id / "workflow_state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        import os
        os.replace(tmp, str(path))

    def _emit_event(self, run_id: str, event_type: str,
                    message: str, data: dict | None = None) -> None:
        """Emit an event to the run event log."""
        try:
            from api.services.run_events import get_event_log
            evt = get_event_log()
            evt.append(run_id, event_type, message, data or {})
        except Exception:
            pass


# ── Singleton ──
_service: Optional[MarketSourceService] = None


def get_market_source_service() -> MarketSourceService:
    global _service
    if _service is None:
        _service = MarketSourceService()
    return _service
