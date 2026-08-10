"""
Regression tests for Web Agent fixes:
- Run ID consistency
- Qimai multi-file + auto-ID
- Events and observability
- Offline safety
"""
from __future__ import annotations

import json
import os
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

import pytest


# ═══════════════════════════════════════════════════════════════
# Run ID Consistency Tests
# ═══════════════════════════════════════════════════════════════

class TestRunIdConsistency:
    """Verify prepare and start use the same run_id."""

    @pytest.fixture
    def client(self):
        from api.app import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def test_prepare_and_start_same_run_id(self, client):
        """The start endpoint must use the exact run_id from prepare."""
        # Prepare
        r1 = client.post("/api/v1/agent-runs/prepare", data={
            "description": "一致性测试产品",
            "review_mode": "exception_only",
        })
        assert r1.status_code == 200
        run_id = r1.json()["run_id"]

        # Upload a simple Qimai file first
        import io
        csv_content = b"app_name,app_id,downloads,date\nTestApp,123456,10000,2025-01-01\n"
        r_up = client.post(
            f"/api/v1/agent-runs/{run_id}/inputs/qimai",
            files=[("files", ("test.csv", io.BytesIO(csv_content), "text/csv"))],
        )
        assert r_up.status_code == 200

        # Start — must use same run_id
        r2 = client.post(f"/api/v1/agent-runs/{run_id}/start")
        assert r2.status_code == 200
        data = r2.json()

        # THE critical assertion
        assert data["run_id"] == run_id, (
            f"BUG: start returned run_id={data['run_id']} "
            f"but prepare gave run_id={run_id}"
        )

    def test_job_record_uses_original_run_id(self, client):
        """JobRecord.run_id must equal the URL run_id."""
        from api.services.job_store import get_job_store

        r1 = client.post("/api/v1/agent-runs/prepare", data={
            "description": "Job记录测试",
            "review_mode": "exception_only",
        })
        assert r1.status_code == 200
        run_id = r1.json()["run_id"]

        r2 = client.post(f"/api/v1/agent-runs/{run_id}/start")
        assert r2.status_code == 200
        job_id = r2.json()["job_id"]

        # Check job store
        job = get_job_store().get(job_id)
        assert job is not None, f"Job {job_id} not found in store"
        assert job.run_id == run_id, (
            f"BUG: job.run_id={job.run_id} != url run_id={run_id}"
        )

    def test_start_on_nonexistent_run_fails(self, client):
        """Start on a non-existent run must return 404."""
        r = client.post("/api/v1/agent-runs/nonexistent-run-999/start")
        assert r.status_code == 404

    def test_status_shows_correct_stage_progression(self, client):
        """Status should show stage 0 initially, then progress."""
        r1 = client.post("/api/v1/agent-runs/prepare", data={
            "description": "状态变化测试",
            "review_mode": "exception_only",
        })
        assert r1.status_code == 200
        run_id = r1.json()["run_id"]

        # Status should show stage 0 (prepared, not started)
        r_status = client.get(f"/api/v1/agent-runs/{run_id}")
        assert r_status.status_code == 200
        status_data = r_status.json()
        assert status_data["run_id"] == run_id
        assert "exceptions" in status_data
        assert "review_mode" in status_data
        assert "elapsed_seconds" in status_data
        assert status_data["current_stage"] in (0, None)


# ═══════════════════════════════════════════════════════════════
# Qimai Multi-File Upload Tests
# ═══════════════════════════════════════════════════════════════

class TestQimaiMultiFile:
    """Test multi-file Qimai upload with content inspection."""

    @pytest.fixture
    def client(self):
        from api.app import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def _create_run(self, client) -> str:
        r = client.post("/api/v1/agent-runs/prepare", data={
            "description": "七麦测试",
            "review_mode": "exception_only",
        })
        assert r.status_code == 200
        return r.json()["run_id"]

    def test_multiple_files_upload_success(self, client):
        """Upload 2 CSV files at once."""
        run_id = self._create_run(client)

        import io
        csv1 = b"app_name,app_id,downloads,date\nAppA,111,1000,2025-01-01\n"
        csv2 = b"app_name,app_id,downloads,date\nAppB,222,2000,2025-01-01\n"

        r = client.post(
            f"/api/v1/agent-runs/{run_id}/inputs/qimai",
            files=[
                ("files", ("file1.csv", io.BytesIO(csv1), "text/csv")),
                ("files", ("file2.csv", io.BytesIO(csv2), "text/csv")),
            ],
        )
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 2
        assert data["success"] == 2
        assert data["failed"] == 0
        assert len(data["files"]) == 2
        assert data["manifest"]["total_apps"] == 2

    def test_chinese_filename_preserved(self, client):
        """Chinese filenames should work without renaming."""
        run_id = self._create_run(client)
        import io
        csv = b"app_name,app_id\n\xe5\x8e\x9f\xe7\xa5\x9e,123456\n"

        r = client.post(
            f"/api/v1/agent-runs/{run_id}/inputs/qimai",
            files=[("files", ("原神数据.csv", io.BytesIO(csv), "text/csv"))],
        )
        assert r.status_code == 200
        data = r.json()
        assert data["files"][0]["filename"] == "原神数据.csv"

    def test_multi_app_single_file_detection(self, client):
        """Single file with multiple apps should detect all."""
        run_id = self._create_run(client)

        import tempfile, csv as csv_mod, io
        buf = io.StringIO()
        w = csv_mod.writer(buf)
        w.writerow(["应用名称", "App ID", "下载量", "日期"])
        w.writerow(["原神", "111111", "50000", "2025-01-01"])
        w.writerow(["鸣潮", "222222", "30000", "2025-01-01"])
        w.writerow(["原神", "111111", "55000", "2025-02-01"])
        csv_bytes = buf.getvalue().encode("utf-8-sig")

        r = client.post(
            f"/api/v1/agent-runs/{run_id}/inputs/qimai",
            files=[("files", ("multi_app.csv", io.BytesIO(csv_bytes), "text/csv"))],
        )
        assert r.status_code == 200
        data = r.json()
        assert data["success"] == 1
        # Should detect 2 apps (原神 and 鸣潮)
        assert data["files"][0]["status"] == "parsed"
        assert len(data["files"][0]["detected_apps"]) == 2

    def test_unidentifiable_file_creates_error(self, client):
        """A CSV with no recognizable columns should fail gracefully."""
        run_id = self._create_run(client)

        import io
        csv = b"col_x,col_y,col_z\n1,2,3\n"

        r = client.post(
            f"/api/v1/agent-runs/{run_id}/inputs/qimai",
            files=[("files", ("unknown.csv", io.BytesIO(csv), "text/csv"))],
        )
        assert r.status_code == 200
        data = r.json()
        # Should not crash — just mark as unidentifiable
        assert data["files"][0]["status"] in ("unidentifiable", "failed")

    def test_mixed_success_and_failure(self, client):
        """One good file + one bad file = partial success."""
        run_id = self._create_run(client)

        import io
        good = b"app_name,app_id,downloads\nGood,111,100\n"
        bad = b"x,y,z\n1,2,3\n"

        r = client.post(
            f"/api/v1/agent-runs/{run_id}/inputs/qimai",
            files=[
                ("files", ("good.csv", io.BytesIO(good), "text/csv")),
                ("files", ("bad.csv", io.BytesIO(bad), "text/csv")),
            ],
        )
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 2
        assert data["success"] >= 1  # At least the good one
        assert data["failed"] >= 1   # At least the bad one


# ═══════════════════════════════════════════════════════════════
# Qimai File Inspector Tests
# ═══════════════════════════════════════════════════════════════

class TestQimaiInspector:
    """Test the QimaiFileInspector content-based identification."""

    def test_csv_multi_encoding(self):
        from lib.qimai_inspector import QimaiFileInspector

        inspector = QimaiFileInspector()

        # UTF-8 BOM
        import tempfile, os
        tmp = tempfile.NamedTemporaryFile(mode="wb", suffix=".csv", delete=False)
        tmp.write("应用名称,下载量\n测试,100\n".encode("utf-8-sig"))
        tmp.close()
        r = inspector.inspect_file(tmp.name, "test_bom.csv")
        assert r["status"] == "parsed"
        assert r["row_count"] == 1
        os.unlink(tmp.name)

        # GBK (simulate with a simple ASCII-compatible file)
        tmp2 = tempfile.NamedTemporaryFile(mode="wb", suffix=".csv", delete=False)
        tmp2.write("app_name,downloads\nTestGBK,200\n".encode("gbk"))
        tmp2.close()
        r2 = inspector.inspect_file(tmp2.name, "test_gbk.csv")
        assert r2["status"] == "parsed"
        os.unlink(tmp2.name)

    def test_column_mapping_english_aliases(self):
        from lib.qimai_inspector import QimaiFileInspector

        inspector = QimaiFileInspector()
        import tempfile, os
        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8")
        tmp.write("trackName,trackId,downloads,day\nTestApp,999888,50000,2025-06-01\n")
        tmp.close()
        r = inspector.inspect_file(tmp.name, "english.csv")
        assert r["status"] == "parsed"
        cm = r["column_mapping"]
        assert cm.get("app_name") == "trackName", f"app_name not mapped: {cm}"
        assert cm.get("app_id") == "trackId", f"app_id not mapped: {cm}"
        assert cm.get("downloads") == "downloads", f"downloads not mapped: {cm}"
        os.unlink(tmp.name)

    def test_app_grouping_by_id(self):
        from lib.qimai_inspector import QimaiFileInspector

        inspector = QimaiFileInspector()
        import tempfile, os
        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8-sig")
        tmp.write("应用名称,App ID,下载量,日期\n")
        tmp.write("游戏A,111,100,2025-01-01\n")
        tmp.write("游戏B,222,200,2025-01-01\n")
        tmp.write("游戏A,111,150,2025-02-01\n")  # Same app, different month
        tmp.close()
        r = inspector.inspect_file(tmp.name, "group_test.csv")
        assert r["status"] == "parsed"
        assert len(r["app_groups"]) == 2  # 游戏A and 游戏B
        # 游戏A should have 2 rows, 游戏B 1 row
        groups = {g["app_name"]: g["row_count"] for g in r["app_groups"]}
        assert groups.get("游戏A") == 2

    def test_manifest_multi_file_merge(self):
        from lib.qimai_inspector import QimaiFileInspector, build_qimai_manifest
        import tempfile, os

        inspector = QimaiFileInspector()

        # File 1: 原神 data
        tmp1 = tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8-sig")
        tmp1.write("应用名称,App ID,下载量,日期\n原神,11111,50000,2025-01-01\n")
        tmp1.close()

        # File 2: also 原神 data (different month)
        tmp2 = tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8-sig")
        tmp2.write("应用名称,App ID,下载量,日期\n原神,11111,55000,2025-02-01\n")
        tmp2.close()

        r1 = inspector.inspect_file(tmp1.name, "yuanshen_jan.csv")
        r2 = inspector.inspect_file(tmp2.name, "yuanshen_feb.csv")
        manifest = build_qimai_manifest("merge-test", [r1, r2])

        assert manifest["total_apps"] == 1
        assert manifest["total_rows"] == 2
        assert "原神" in manifest["apps"]
        assert len(manifest["apps"]["原神"]["source_files"]) == 2

        os.unlink(tmp1.name)
        os.unlink(tmp2.name)

    def test_xlsx_multi_sheet(self):
        """XLSX with multiple sheets — should pick the one with data."""
        from lib.qimai_inspector import QimaiFileInspector
        import openpyxl, tempfile, os

        wb = openpyxl.Workbook()
        # Sheet1 is empty default
        ws1 = wb.active
        ws1.title = "说明"
        ws1.append(["这是说明页", "", ""])

        # Sheet2 has real data
        ws2 = wb.create_sheet("数据")
        ws2.append(["应用名称", "App ID", "下载量", "日期"])
        ws2.append(["测试App", "99999", "10000", "2025-03-01"])

        tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
        wb.save(tmp.name)
        wb.close()
        tmp.close()

        inspector = QimaiFileInspector()
        r = inspector.inspect_file(tmp.name, "multi_sheet.xlsx")
        assert r["status"] == "parsed"
        assert r["row_count"] >= 1
        os.unlink(tmp.name)


# ═══════════════════════════════════════════════════════════════
# Events & Observability Tests
# ═══════════════════════════════════════════════════════════════

class TestRunEvents:
    """Test event logging and heartbeats."""

    def test_events_append_and_retrieve(self):
        from api.services.run_events import RunEventLog
        import tempfile, os

        with tempfile.TemporaryDirectory() as tmp:
            evt = RunEventLog(tmp)
            rid = "test-events-1"

            evt.append(rid, "test", "Hello")
            evt.append(rid, "test2", "World")

            events = evt.get_events(rid)
            assert len(events) == 2
            assert events[0]["event"] == "test"
            assert events[1]["message"] == "World"

    def test_heartbeat_stale_detection(self):
        from api.services.run_events import RunEventLog
        import tempfile, time

        with tempfile.TemporaryDirectory() as tmp:
            evt = RunEventLog(tmp)
            rid = "test-hb-1"

            evt.heartbeat(rid, stage=3, step="running", message="OK")
            assert not evt.is_stale(rid, max_age_sec=999)  # Fresh
            assert evt.is_stale(rid, max_age_sec=0)  # Stale immediately with 0 threshold

            hb = evt.get_heartbeat(rid)
            assert hb is not None
            assert hb["current_stage"] == 3
            assert hb["current_step"] == "running"

    def test_after_filter(self):
        from api.services.run_events import RunEventLog
        import tempfile, time

        with tempfile.TemporaryDirectory() as tmp:
            evt = RunEventLog(tmp)
            rid = "test-after"

            evt.append(rid, "e1", "first")
            t0 = time.time()
            evt.append(rid, "e2", "second")

            events = evt.get_events(rid, after_unix=t0)
            assert len(events) >= 1
            assert events[-1]["message"] == "second"


# ═══════════════════════════════════════════════════════════════
# Backend Error Propagation Tests
# ═══════════════════════════════════════════════════════════════

class TestErrorPropagation:
    """Backend errors must surface in API responses, not be silently swallowed."""

    @pytest.fixture
    def client(self):
        from api.app import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def test_nonexistent_run_returns_404_on_status(self, client):
        r = client.get("/api/v1/agent-runs/nonexistent-xyz-123")
        assert r.status_code == 404

    def test_nonexistent_run_returns_404_on_events(self, client):
        r = client.get("/api/v1/agent-runs/nonexistent-xyz-123/events")
        assert r.status_code == 404

    def test_empty_files_rejected(self, client):
        r = client.post("/api/v1/agent-runs/prepare", data={
            "description": "test empty files",
            "review_mode": "exception_only",
        })
        assert r.status_code == 200
        run_id = r.json()["run_id"]

        r2 = client.post(f"/api/v1/agent-runs/{run_id}/inputs/qimai")
        assert r2.status_code in (400, 422)  # No files

    def test_invalid_review_mode_rejected(self, client):
        r = client.post("/api/v1/agent-runs/prepare", data={
            "description": "test",
            "review_mode": "garbage",
        })
        assert r.status_code == 422

    def test_web_ui_loads(self, client):
        r = client.get("/")
        assert r.status_code == 200
        assert "text/html" in r.headers.get("content-type", "")
        assert "竞品分析" in r.text


# ═══════════════════════════════════════════════════════════════
# Offline Safety
# ═══════════════════════════════════════════════════════════════

class TestOfflineSafety:
    """All default tests must run without network access."""

    def test_qimai_inspector_no_network(self):
        """Qimai inspector only reads local files — no network."""
        from lib.qimai_inspector import QimaiFileInspector
        import tempfile, os

        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8-sig")
        tmp.write("app_name,downloads\nTest,100\n")
        tmp.close()
        inspector = QimaiFileInspector()
        r = inspector.inspect_file(tmp.name)
        assert r["status"] == "parsed"
        os.unlink(tmp.name)

    def test_event_log_no_network(self):
        from api.services.run_events import RunEventLog
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            evt = RunEventLog(tmp)
            evt.append("rid", "test", "no network needed")
            assert len(evt.get_events("rid")) == 1
