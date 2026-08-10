"""Test Stage 5 import: validation, CSV/XLSX reading, raw file archiving, dedup."""
import csv, json, os, tempfile
from pathlib import Path
from lib.stage5_import import (
    validate_import, import_file, DuplicateImportError,
    load_manifest, save_manifest,
)


def _make_csv(path: str, rows: list[dict], encoding: str = "utf-8-sig"):
    """Write a CSV file with headers from row keys."""
    if not rows:
        return
    with open(path, "w", encoding=encoding, newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _make_xlsx(path: str, rows: list[dict]):
    """Write an XLSX file."""
    try:
        import openpyxl
    except ImportError:
        raise ImportError("openpyxl required")

    wb = openpyxl.Workbook()
    ws = wb.active
    headers = list(rows[0].keys()) if rows else []
    for c, h in enumerate(headers, 1):
        ws.cell(row=1, column=c, value=h)
    for r, row in enumerate(rows, 2):
        for c, h in enumerate(headers, 1):
            ws.cell(row=r, column=c, value=row.get(h, ""))
    wb.save(path)


class TestValidateImport:
    def test_unsupported_format(self):
        result = validate_import("file.pdf", "manual")
        assert not result["valid"]
        assert any("Unsupported" in e for e in result["errors"])

    def test_missing_file(self):
        result = validate_import("nonexistent_file_xyz.csv", "manual")
        assert not result["valid"]

    def test_valid_csv_utf8(self, tmp_path):
        path = str(tmp_path / "test.csv")
        _make_csv(path, [
            {"competitor_id": "c1", "app_name": "Test", "metric_name": "rating",
             "value_numeric": "4.5", "data_type": "reported"},
        ])
        result = validate_import(path, "manual")
        assert result["valid"], f"Errors: {result['errors']}"
        assert result["row_count"] == 1

    def test_valid_csv_gbk(self, tmp_path):
        path = str(tmp_path / "test_gbk.csv")
        _make_csv(path, [
            {"competitor_id": "c1", "app_name": "测试", "metric_name": "rating",
             "value_numeric": "4.5", "data_type": "reported"},
        ], encoding="gbk")
        result = validate_import(path, "manual")
        assert result["valid"], f"Errors: {result['errors']}"

    def test_invalid_data_type_rejected(self, tmp_path):
        path = str(tmp_path / "test.csv")
        _make_csv(path, [
            {"competitor_id": "c1", "app_name": "Test", "metric_name": "rating",
             "value_numeric": "4.5", "data_type": "FAKE_TYPE_XYZ"},
        ])
        result = validate_import(path, "manual")
        assert not result["valid"]
        assert any("data_type" in e for e in result["errors"])

    def test_invalid_metric_rejected(self, tmp_path):
        path = str(tmp_path / "test.csv")
        _make_csv(path, [
            {"competitor_id": "c1", "app_name": "Test", "metric_name": "NOT_A_REAL_METRIC",
             "value_numeric": "1", "data_type": "reported"},
        ])
        result = validate_import(path, "manual")
        assert not result["valid"]

    def test_example_row_skipped(self, tmp_path):
        path = str(tmp_path / "test.csv")
        _make_csv(path, [
            {"competitor_id": "example_only=true", "app_name": "示例", "metric_name": "rating",
             "value_numeric": "1", "data_type": "reported"},
            {"competitor_id": "c1", "app_name": "Real", "metric_name": "rating",
             "value_numeric": "4.5", "data_type": "reported"},
        ])
        result = validate_import(path, "manual")
        assert result["row_count"] == 1  # only the real row

    def test_calculated_requires_methodology(self, tmp_path):
        path = str(tmp_path / "test.csv")
        _make_csv(path, [
            {"competitor_id": "c1", "app_name": "Test", "metric_name": "rating",
             "value_numeric": "5", "data_type": "calculated"},
        ])
        result = validate_import(path, "manual")
        assert not result["valid"]


class TestImportFile:
    def test_import_creates_batch(self, tmp_path):
        run_dir = tmp_path / "runs" / "test-run"
        csv_path = str(tmp_path / "data.csv")
        _make_csv(csv_path, [
            {"competitor_id": "c1", "app_name": "Test", "metric_name": "rating",
             "value_numeric": "4.5", "data_type": "reported"},
        ])

        observations, batch = import_file(csv_path, "manual", "test-run",
                                          base_dir=str(tmp_path / "runs"))
        assert batch.import_batch_id.startswith("batch-")
        assert batch.sha256 != ""
        assert len(observations) == 1
        assert observations[0].metric_name == "rating"

    def test_raw_file_archived(self, tmp_path):
        run_dir = tmp_path / "runs" / "test-run"
        csv_path = str(tmp_path / "data.csv")
        _make_csv(csv_path, [
            {"competitor_id": "c1", "app_name": "Test", "metric_name": "rating",
             "value_numeric": "4.5", "data_type": "reported"},
        ])

        observations, batch = import_file(csv_path, "manual", "test-run",
                                          base_dir=str(tmp_path / "runs"))
        raw_dir = tmp_path / "runs" / "test-run" / "05_raw_imports" / batch.import_batch_id
        assert raw_dir.exists()
        assert (raw_dir / "data.csv").exists()

    def test_duplicate_rejected(self, tmp_path):
        run_dir = tmp_path / "runs" / "test-run"
        csv_path = str(tmp_path / "data.csv")
        _make_csv(csv_path, [
            {"competitor_id": "c1", "app_name": "Test", "metric_name": "rating",
             "value_numeric": "4.5", "data_type": "reported"},
        ])

        # First import
        obs1, batch1 = import_file(csv_path, "manual", "test-run",
                                    base_dir=str(tmp_path / "runs"))
        manifest = load_manifest("test-run", base_dir=str(tmp_path / "runs"))
        manifest.setdefault("batches", []).append(batch1.to_dict())
        save_manifest("test-run", manifest, base_dir=str(tmp_path / "runs"))

        # Second import of same file
        try:
            import_file(csv_path, "manual", "test-run",
                       base_dir=str(tmp_path / "runs"))
            assert False, "Should raise DuplicateImportError"
        except DuplicateImportError:
            pass  # Expected

    def test_xlsx_import(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        xlsx_path = str(tmp_path / "data.xlsx")
        _make_xlsx(xlsx_path, [
            {"competitor_id": "c1", "app_name": "Test", "metric_name": "rating",
             "value_numeric": 4.5, "data_type": "reported"},
        ])

        observations, batch = import_file(xlsx_path, "manual", "test-run",
                                          base_dir=str(tmp_path / "runs"))
        assert len(observations) >= 1

    def test_missing_values_stay_none(self, tmp_path):
        run_dir = tmp_path / "runs" / "test-run"
        csv_path = str(tmp_path / "data.csv")
        _make_csv(csv_path, [
            {"competitor_id": "c1", "app_name": "", "metric_name": "rating",
             "value_numeric": "", "data_type": "reported", "period_start": "",
             "value_raw": "", "value_text": ""},
        ])

        observations, batch = import_file(csv_path, "manual", "test-run",
                                          base_dir=str(tmp_path / "runs"))
        obs = observations[0]
        assert obs.value_numeric is None  # Not 0
        assert obs.value_text is None or obs.value_text == ""  # May be empty string from CSV
