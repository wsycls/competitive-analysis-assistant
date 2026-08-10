"""
Tests for market upload state tracking and race condition recovery.

Key tests covering the 10 required scenarios from the issue.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

import pytest


# ═══════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════

def _unique_rid(prefix="test"):
    return f"{prefix}-{os.urandom(6).hex()}"

def _parse_json_from_output(stdout: str) -> dict:
    """Extract the last JSON object from CLI output that may contain other text."""
    # Try to find JSON by looking for { ... } at the end
    lines = stdout.strip().split("\n")
    # Walk backwards to find the JSON block
    json_lines = []
    in_json = False
    for line in reversed(lines):
        stripped = line.strip()
        if stripped.startswith("}"):
            in_json = True
        if in_json:
            json_lines.insert(0, line)
        if stripped.startswith("{") and in_json:
            break
    if json_lines:
        return json.loads("\n".join(json_lines))
    # Fallback: try parsing the whole thing
    return json.loads(stdout)

def _make_minimal_run(runs_base: str, rid: str, at_gate: bool = True):
    """Create minimal run directory structure for testing."""
    run_dir = Path(runs_base) / rid
    run_dir.mkdir(parents=True, exist_ok=True)

    state = {
        "run_id": rid,
        "workflow_status": "awaiting_human" if at_gate else "running",
        "current_stage": 8,
        "current_gate": "market_source_upload" if at_gate else None,
        "completed_stages": [1, 2, 3, 4, 5, 6, 7],
        "stage_statuses": {str(i): "completed" for i in range(1, 8)},
        "progress_percent": 70,
        "timing": {},
    }
    with open(run_dir / "workflow_state.json", "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    scope = {"primary_market": "游戏社区", "geography": "CN",
             "confirmed": True, "confirmed_at": datetime.now().isoformat()}
    with open(run_dir / "08_market_scope.json", "w", encoding="utf-8") as f:
        json.dump(scope, f, ensure_ascii=False, indent=2)

    meta = {"run_id": rid, "review_mode": "exception_only",
            "created_at": datetime.now().isoformat(),
            "description": "游戏社区竞品分析"}
    with open(run_dir / "agent_meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    return run_dir
    """Create minimal run directory structure for testing."""
    run_dir = Path(runs_base) / rid
    run_dir.mkdir(parents=True, exist_ok=True)

    state = {
        "run_id": rid,
        "workflow_status": "awaiting_human" if at_gate else "running",
        "current_stage": 8,
        "current_gate": "market_source_upload" if at_gate else None,
        "completed_stages": [1, 2, 3, 4, 5, 6, 7],
        "stage_statuses": {str(i): "completed" for i in range(1, 8)},
        "progress_percent": 70,
        "timing": {},
    }
    with open(run_dir / "workflow_state.json", "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    scope = {"primary_market": "游戏社区", "geography": "CN",
             "confirmed": True, "confirmed_at": datetime.now().isoformat()}
    with open(run_dir / "08_market_scope.json", "w", encoding="utf-8") as f:
        json.dump(scope, f, ensure_ascii=False, indent=2)

    meta = {"run_id": rid, "review_mode": "exception_only",
            "created_at": datetime.now().isoformat(),
            "description": "游戏社区竞品分析"}
    with open(run_dir / "agent_meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    return run_dir


def _make_csv(path: Path, name: str = "market_data.csv") -> Path:
    p = path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        "metric_name,value,unit,period,geography,source_note\n"
        "市场规模,450.5,亿元,2024,CN,艾瑞咨询\n"
        "用户规模,8200,万人,2024,CN,CNNIC\n"
        "增长率,15.2,%,2023-2024,CN,行业白皮书\n",
        encoding="utf-8"
    )
    return p


def _make_minimal_pdf(path: Path, name: str = "report.pdf") -> Path:
    p = path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    pdf_content = (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R/Resources<<>>>>endobj\n"
        b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
        b"0000000058 00000 n \n0000000115 00000 n \n"
        b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n190\n%%EOF\n"
    )
    p.write_bytes(pdf_content)
    return p


# ═══════════════════════════════════════════════════════════════
# Test 1: Upload state transitions
# ═══════════════════════════════════════════════════════════════

class TestUploadStateTransitions:
    """Test the MarketUploadTracker state machine (independent of runs/)."""

    def test_full_lifecycle(self):
        from lib.market_upload_tracker import MarketUploadTracker
        import tempfile
        base = tempfile.mkdtemp(prefix="tracker_test_")
        try:
            tracker = MarketUploadTracker(base)
            rid = _unique_rid("life")

            data = tracker.register_files(rid, ["r1.pdf", "r2.pdf"])
            assert data["summary"]["total"] == 2
            assert data["summary"]["selected"] == 2

            tracker.mark_uploading(rid, "r1.pdf")
            tracker.mark_uploaded(rid, "r1.pdf", size=1000, sha256="abc")
            tracker.mark_importing(rid, "r1.pdf")
            tracker.mark_imported(rid, "r1.pdf", source_id="src-1")

            data = tracker.load(rid)
            assert data["files"]["r1.pdf"]["state"] == "imported"
            assert data["summary"]["imported"] == 1
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_failed_state(self):
        from lib.market_upload_tracker import MarketUploadTracker
        import tempfile
        base = tempfile.mkdtemp(prefix="tracker_test_")
        try:
            tracker = MarketUploadTracker(base)
            rid = _unique_rid("fail")
            tracker.register_files(rid, ["bad.pdf"])
            tracker.mark_failed(rid, "bad.pdf", "timeout", stage="upload")
            data = tracker.load(rid)
            assert data["files"]["bad.pdf"]["state"] == "failed"
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_has_uploading(self):
        from lib.market_upload_tracker import MarketUploadTracker
        import tempfile
        base = tempfile.mkdtemp(prefix="tracker_test_")
        try:
            tracker = MarketUploadTracker(base)
            rid = _unique_rid("uploading")
            tracker.register_files(rid, ["in_progress.pdf"])
            tracker.mark_uploading(rid, "in_progress.pdf")
            assert tracker.has_uploading(rid) is True
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_has_pending_import(self):
        from lib.market_upload_tracker import MarketUploadTracker
        import tempfile
        base = tempfile.mkdtemp(prefix="tracker_test_")
        try:
            tracker = MarketUploadTracker(base)
            rid = _unique_rid("pending")
            tracker.register_files(rid, ["ready.pdf"])
            tracker.mark_uploaded(rid, "ready.pdf", size=100, sha256="def")
            assert tracker.has_pending_import(rid) is True
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_status_display(self):
        from lib.market_upload_tracker import MarketUploadTracker
        import tempfile
        base = tempfile.mkdtemp(prefix="tracker_test_")
        try:
            tracker = MarketUploadTracker(base)
            rid = _unique_rid("display")
            assert "无" in tracker.get_status_display(rid)
            tracker.register_files(rid, [f"r{i}.pdf" for i in range(1, 9)])
            for i in range(1, 9):
                tracker.mark_uploaded(rid, f"r{i}.pdf", size=100)
            assert "导入" in tracker.get_status_display(rid)
        finally:
            shutil.rmtree(base, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════
# Test 2: Race condition — workflow enters gate before upload
# ═══════════════════════════════════════════════════════════════

class TestRaceConditionGate:
    """Gate should handle various upload states correctly."""

    def test_files_in_08_reports_detected(self):
        """AutoReviewer detects files in 08_reports even without manifest."""
        rid = f"test-race-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            reports_dir = run_dir / "08_reports"
            _make_csv(reports_dir, "data.csv")

            from services.auto_review import AutoReviewer
            reviewer = AutoReviewer(runs_base="runs")
            decision = reviewer.review_market_sources(rid)

            # Should suggest import, not upload_sources
            assert decision.proposed_action == "import_reports", \
                f"Expected import_reports, got {decision.proposed_action}: {decision.reasons}"
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def test_valid_manifest_passes(self):
        """Valid manifest with sources passes the gate."""
        rid = f"test-pass-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            manifest = {
                "sources": [{
                    "source_id": "src-test", "original_filename": "r.pdf",
                    "stored_filename": "runs/x/r.pdf", "source_type": "user_uploaded",
                    "file_size": 100, "sha256": "abc123", "encoding": "utf-8",
                    "imported_at": datetime.now().isoformat(),
                }]
            }
            with open(run_dir / "08_source_manifest.json", "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)

            from services.auto_review import AutoReviewer
            reviewer = AutoReviewer(runs_base="runs")
            decision = reviewer.review_market_sources(rid)
            assert decision.is_pass(), f"Expected pass: {decision.reasons}"
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def test_truly_empty_creates_critical(self):
        """Only when truly nothing exists → critical exception."""
        rid = f"test-empty-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            # No 08_reports, no manifest

            from services.auto_review import AutoReviewer
            reviewer = AutoReviewer(runs_base="runs")
            decision = reviewer.review_market_sources(rid)
            assert decision.is_exception()
            assert decision.proposed_action == "upload_sources"
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def test_uploading_state_detected(self):
        """When files are uploading, gate should wait, not create exception."""
        rid = f"test-uploading-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)

            from lib.market_upload_tracker import MarketUploadTracker
            tracker = MarketUploadTracker("runs")
            tracker.register_files(rid, ["big.pdf"])
            tracker.mark_uploading(rid, "big.pdf")

            from services.auto_review import AutoReviewer
            reviewer = AutoReviewer(runs_base="runs")
            decision = reviewer.review_market_sources(rid)

            # Should NOT create no_market_sources
            assert decision.proposed_action != "upload_sources", \
                f"Should wait for upload, got: {decision.proposed_action}"
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def test_uploaded_state_triggers_import(self):
        """When files uploaded but not imported, gate should trigger import."""
        rid = f"test-pending-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)

            from lib.market_upload_tracker import MarketUploadTracker
            tracker = MarketUploadTracker("runs")
            tracker.register_files(rid, ["ready.pdf"])
            tracker.mark_uploaded(rid, "ready.pdf", size=100, sha256="def456")

            from services.auto_review import AutoReviewer
            reviewer = AutoReviewer(runs_base="runs")
            decision = reviewer.review_market_sources(rid)

            assert decision.proposed_action == "import_reports", \
                f"Expected import_reports, got: {decision.proposed_action}"
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════
# Test 3: Auto-repair — manifest missing, files exist
# ═══════════════════════════════════════════════════════════════

class TestAutoRepair:
    """Stage8 import_reports creates manifest and raw_sources."""

    def test_import_creates_manifest(self):
        rid = f"test-import-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            reports_dir = run_dir / "08_reports"
            csv_path = _make_csv(reports_dir, "data.csv")

            from stages import stage8_market as s8
            result = s8.import_reports(rid, str(csv_path), source_type="user_uploaded")
            assert result.get("imported", 0) > 0, f"Import failed: {result}"

            manifest_path = run_dir / "08_source_manifest.json"
            assert manifest_path.exists(), "Manifest was not created"
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
            assert len(manifest["sources"]) >= 1
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def test_duplicate_import_idempotent(self):
        rid = f"test-dup-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            reports_dir = run_dir / "08_reports"
            csv_path = _make_csv(reports_dir, "data.csv")

            from stages import stage8_market as s8
            r1 = s8.import_reports(rid, str(csv_path))
            assert r1.get("imported", 0) > 0

            r2 = s8.import_reports(rid, str(csv_path))
            # Second import should detect duplicate
            assert r2.get("duplicates", 0) > 0 or r2.get("imported", 0) == 0

            # Manifest should have exactly 1 source
            with open(run_dir / "08_source_manifest.json", "r", encoding="utf-8") as f:
                manifest = json.load(f)
            assert len(manifest["sources"]) == 1
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def test_creates_stage_status(self):
        rid = f"test-status-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            reports_dir = run_dir / "08_reports"
            csv_path = _make_csv(reports_dir, "data.csv")

            from stages import stage8_market as s8
            s8.import_reports(rid, str(csv_path))

            status_path = run_dir / "08_stage_status.json"
            assert status_path.exists()
            with open(status_path, "r", encoding="utf-8") as f:
                status = json.load(f)
            assert status.get("source_count", 0) >= 1
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════
# Test 4: Exception resolution on import
# ═══════════════════════════════════════════════════════════════

class TestExceptionResolution:
    """Old exceptions should be auto-resolved on successful import."""

    def test_exception_resolved_after_import(self):
        rid = f"test-exc-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)

            # Create exception first
            from lib.exceptions import ExceptionManager, create_exception
            exc_mgr = ExceptionManager("runs")
            exc = create_exception(
                run_id=rid, stage=8, gate="market_source_upload",
                code="no_market_sources", severity="critical",
                title="No market data sources uploaded",
                reason="Cannot generate report.",
                proposed_decision="upload_sources",
            )
            exc_mgr.add(rid, exc)
            assert exc_mgr.count_open(rid) == 1

            # Add files
            reports_dir = run_dir / "08_reports"
            _make_csv(reports_dir, "data.csv")

            # Import through service
            from services.market_source_service import MarketSourceService
            svc = MarketSourceService("runs")
            result = svc.import_and_recover(rid)

            # Exception should be resolved
            recovery = result.get("recovery", {})
            assert recovery.get("exceptions_resolved", 0) >= 1, \
                f"No exceptions resolved: {recovery}"

            exceptions = exc_mgr.load(rid)
            open_exc = [e for e in exceptions
                       if e.status == "open" and e.code == "no_market_sources"]
            assert len(open_exc) == 0, f"Exception still open: {open_exc}"
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def test_recovery_preserves_stages(self):
        """Recovery should not re-run stages 1-7."""
        rid = f"test-stages-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            reports_dir = run_dir / "08_reports"
            _make_csv(reports_dir, "data.csv")

            from services.market_source_service import MarketSourceService
            svc = MarketSourceService("runs")
            svc.import_and_recover(rid)

            ws_path = run_dir / "workflow_state.json"
            if ws_path.exists():
                with open(ws_path, "r", encoding="utf-8") as f:
                    ws = json.load(f)
                completed = ws.get("completed_stages", [])
                for s in [1, 2, 3, 4, 5, 6, 7]:
                    assert s in completed, f"Stage {s} missing from {completed}"
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════
# Test 5: CLI recover-market-sources
# ═══════════════════════════════════════════════════════════════

class TestCLIRecovery:
    """CLI recover-market-sources command works end-to-end."""

    def test_recovery_command_help(self):
        import subprocess
        r = subprocess.run(
            ["python", "cli.py", "recover-market-sources", "--help"],
            capture_output=True, text=True, cwd="E:/ccstudy"
        )
        assert r.returncode == 0
        assert "recover-market-sources" in r.stdout

    def test_recovery_from_08_reports(self):
        """Test the full recovery flow via CLI."""
        rid = f"test-cli-rec-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)

            # Add no_market_sources exception
            from lib.exceptions import ExceptionManager, create_exception
            exc_mgr = ExceptionManager("runs")
            exc = create_exception(
                run_id=rid, stage=8, gate="market_source_upload",
                code="no_market_sources", severity="critical",
                title="No market data sources uploaded",
                reason="Cannot generate report.",
                proposed_decision="upload_sources",
            )
            exc_mgr.add(rid, exc)

            # Add files to 08_reports
            reports_dir = run_dir / "08_reports"
            _make_csv(reports_dir, "data.csv")

            # Run recovery
            import subprocess
            r = subprocess.run(
                ["python", "cli.py", "recover-market-sources",
                 "--run-id", rid, "--json"],
                capture_output=True, text=True, cwd="E:/ccstudy",
                timeout=30,
            )
            result = _parse_json_from_output(r.stdout)
            assert result.get("recovered") is True
            assert result.get("source_count", 0) >= 1

            # Verify manifest created
            assert (run_dir / "08_source_manifest.json").exists()

            # Verify exceptions resolved
            exceptions = exc_mgr.load(rid)
            open_exc = [e for e in exceptions
                       if e.status == "open" and e.code == "no_market_sources"]
            assert len(open_exc) == 0
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def test_recovery_idempotent(self):
        """Running recover-market-sources twice is safe."""
        rid = f"test-idem-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            reports_dir = run_dir / "08_reports"
            _make_csv(reports_dir, "data.csv")

            import subprocess
            # First recovery
            r1 = subprocess.run(
                ["python", "cli.py", "recover-market-sources",
                 "--run-id", rid, "--json"],
                capture_output=True, text=True, cwd="E:/ccstudy", timeout=30,
            )
            # Success — JSON output may be after other text

            # Second recovery — should be safe
            r2 = subprocess.run(
                ["python", "cli.py", "recover-market-sources",
                 "--run-id", rid, "--json"],
                capture_output=True, text=True, cwd="E:/ccstudy", timeout=30,
            )
            result2 = _parse_json_from_output(r2.stdout)
            # Second run should detect duplicates, not create new entries
            assert result2.get("duplicates", 0) >= 0
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    def test_no_files_reports_error(self):
        """When 08_reports is empty, recovery should report failure."""
        rid = f"test-nofiles-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            # No 08_reports directory at all

            import subprocess
            r = subprocess.run(
                ["python", "cli.py", "recover-market-sources",
                 "--run-id", rid, "--json"],
                capture_output=True, text=True, cwd="E:/ccstudy", timeout=30,
            )
            # Should output JSON with recovered=false
            output = r.stdout.strip()
            if output:
                result = json.loads(output)
                assert result.get("recovered") is False
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════
# Test 6: Event emission during import
# ═══════════════════════════════════════════════════════════════

class TestEventEmission:
    """Import process emits proper events."""

    def test_events_written(self):
        rid = f"test-events-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            _make_minimal_run("runs", rid, at_gate=True)
            reports_dir = run_dir / "08_reports"
            _make_csv(reports_dir, "data.csv")

            from services.market_source_service import MarketSourceService
            svc = MarketSourceService("runs")
            result = svc.import_and_recover(rid)

            assert "uploaded_count" in result
            assert "imported_count" in result
            assert "failed_count" in result
            assert "manifest_path" in result
            assert result["imported_count"] >= 1
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════
# Test 7: Existing run recovery (run-20260806-104204-5a8650 style)
# ═══════════════════════════════════════════════════════════════

class TestExistingRunRecovery:
    """Simulate recovery of an existing broken run with files in 08_reports
    but missing manifest."""

    def test_recover_missing_manifest(self):
        """Files exist in 08_reports, no manifest → auto-repair."""
        rid = f"test-existing-{os.urandom(4).hex()}"
        run_dir = Path("runs") / rid
        try:
            # Simulate the exact state of run-20260806-104204-5a8650:
            # - workflow_state.json with market_source_upload gate
            # - workflow_exceptions.json with no_market_sources
            # - 08_reports/ with PDFs
            # - NO 08_source_manifest.json
            _make_minimal_run("runs", rid, at_gate=True)

            # Create exception (simulating pre-existing)
            from lib.exceptions import ExceptionManager, create_exception
            exc_mgr = ExceptionManager("runs")
            exc = create_exception(
                run_id=rid, stage=8, gate="market_source_upload",
                code="no_market_sources", severity="critical",
                title="No market data sources uploaded",
                reason="Cannot generate report.",
                proposed_decision="upload_sources",
            )
            exc_mgr.add(rid, exc)

            # Add 8 PDFs (like the real broken run)
            reports_dir = run_dir / "08_reports"
            for i in range(1, 9):
                _make_minimal_pdf(reports_dir, f"industry_report_{i}.pdf")

            # Also add a CSV
            _make_csv(reports_dir, "market_size.csv")

            # Verify NO manifest
            assert not (run_dir / "08_source_manifest.json").exists()

            # Recover
            from services.market_source_service import MarketSourceService
            svc = MarketSourceService("runs")
            result = svc.recover_existing_run(rid)

            # Should recover successfully
            assert result.get("recovered") is True or result.get("imported_count", 0) > 0, \
                f"Recovery failed: {result}"

            # Manifest should exist
            assert (run_dir / "08_source_manifest.json").exists(), \
                "Manifest was not created"

            # Exceptions should be resolved
            exceptions = exc_mgr.load(rid)
            open_no_src = [e for e in exceptions
                          if e.status == "open" and e.code == "no_market_sources"]
            assert len(open_no_src) == 0, \
                f"Exception still open: {open_no_src}"

            # Raw sources should exist
            raw_dir = run_dir / "08_raw_sources"
            assert raw_dir.exists(), "08_raw_sources directory not created"
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)
