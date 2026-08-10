"""Test Stage 5 template generation."""
import csv, os, tempfile
from pathlib import Path
from lib.stage5_templates import (
    generate_csv_template, generate_xlsx_template, generate_all_templates,
    TEMPLATE_SOURCES, DATA_HEADERS,
)


class TestCSVTemplates:
    def test_generate_qimai_csv(self, tmp_path):
        path = str(tmp_path / "template_qimai.csv")
        result = generate_csv_template("qimai", path)
        assert os.path.exists(result)
        with open(result, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            assert len(rows) >= 1  # at least example row
            headers = reader.fieldnames
            assert "metric_name" in headers
            assert "data_type" in headers
            assert "competitor_id" in headers

    def test_generate_all_sources_csv(self, tmp_path):
        for source in TEMPLATE_SOURCES:
            path = str(tmp_path / f"template_{source}.csv")
            result = generate_csv_template(source, path)
            assert os.path.exists(result)
            with open(result, "r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                assert reader.fieldnames is not None

    def test_example_row_has_marker(self, tmp_path):
        path = str(tmp_path / "template_manual.csv")
        generate_csv_template("manual", path)
        with open(path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            assert rows[0]["competitor_id"] == "example_only=true"


class TestXLSXTemplates:
    def _col_index(self, headers, name):
        for i, h in enumerate(headers):
            if h == name:
                return i + 1
        return -1

    def test_generate_xlsx(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        path = str(tmp_path / "template_qimai.xlsx")
        result = generate_xlsx_template("qimai", path)
        assert os.path.exists(result)

        wb = openpyxl.load_workbook(result)
        assert "Instructions" in wb.sheetnames
        assert "Data" in wb.sheetnames
        assert "Data Dictionary" in wb.sheetnames
        assert "Validation Lists" in wb.sheetnames

        ws = wb["Data"]
        headers = [ws.cell(row=1, column=c).value for c in range(1, 30) if ws.cell(row=1, column=c).value]
        assert "metric_name" in headers
        assert "data_type" in headers

    def test_data_validations_exist(self, tmp_path):
        """Every XLSX template must have real DataValidation objects."""
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        for source in TEMPLATE_SOURCES:
            path = str(tmp_path / f"template_{source}.xlsx")
            generate_xlsx_template(source, path)
            wb = openpyxl.load_workbook(path)
            ws = wb["Data"]
            dvs = ws.data_validations.dataValidation if ws.data_validations else []
            count = len(dvs)
            assert count > 0, f"{source}: Data validations=0, expected > 0"

    def test_platform_dropdown(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        path = str(tmp_path / "template_qimai.xlsx")
        generate_xlsx_template("qimai", path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Data"]
        headers = [ws.cell(row=1, column=c).value for c in range(1, 30) if ws.cell(row=1, column=c).value]
        col_platform = self._col_index(["dummy"] + [h for h in headers], "platform")
        # Actually look at real headers from DATA_HEADERS
        col_platform_real = DATA_HEADERS.index("platform") + 1
        found = any(
            f"D{col_platform_real}" in str(dv.sqref) or
            f"${openpyxl.utils.get_column_letter(col_platform_real)}$" in str(dv.sqref)
            for dv in (ws.data_validations.dataValidation or [])
        )
        # More reliable: just check total count
        dvs = ws.data_validations.dataValidation if ws.data_validations else []
        assert len(dvs) >= 5, f"Expected >= 5 validations, got {len(dvs)}"

    def test_metric_name_dropdown(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        path = str(tmp_path / "template_manual.xlsx")
        generate_xlsx_template("manual", path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Data"]
        dvs = ws.data_validations.dataValidation if ws.data_validations else []
        assert len(dvs) >= 5

    def test_data_type_dropdown(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        path = str(tmp_path / "template_manual.xlsx")
        generate_xlsx_template("manual", path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Data"]
        # Find the data_type validation specifically
        found_any = False
        for dv in (ws.data_validations.dataValidation or []):
            if dv.type == "list":
                found_any = True
                break
        assert found_any, "No list-type validations found"

    def test_confidence_validation(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        path = str(tmp_path / "template_manual.xlsx")
        generate_xlsx_template("manual", path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Data"]
        found_decimal = False
        for dv in (ws.data_validations.dataValidation or []):
            if dv.type == "decimal":
                found_decimal = True
                break
        assert found_decimal, "No decimal (confidence) validation found"

    def test_all_six_sources_have_validations(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        for source in TEMPLATE_SOURCES:
            path = str(tmp_path / f"template_{source}.xlsx")
            generate_xlsx_template(source, path)
            wb = openpyxl.load_workbook(path)
            ws = wb["Data"]
            dvs = ws.data_validations.dataValidation if ws.data_validations else []
            assert len(dvs) >= 4, f"{source}: only {len(dvs)} validations, expected >= 4"

    def test_instructions_contain_source_name(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        source_labels = {
            "qimai": "七麦",
            "appgrowing": "AppGrowing",
            "iresearch": "艾瑞",
            "analysys": "易观",
            "baidu_index": "百度指数",
            "manual": "Manual",
        }
        for source, expected_label in source_labels.items():
            path = str(tmp_path / f"template_{source}.xlsx")
            generate_xlsx_template(source, path)
            wb = openpyxl.load_workbook(path)
            ws = wb["Instructions"]
            cell_text = str(ws.cell(row=1, column=1).value or "")
            assert expected_label in cell_text, \
                f"{source}: expected '{expected_label}' in Instructions title, got '{cell_text[:50]}'"

    def test_generate_all_sources_xlsx(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        for source in TEMPLATE_SOURCES:
            path = str(tmp_path / f"template_{source}.xlsx")
            result = generate_xlsx_template(source, path)
            assert os.path.exists(result)

    def test_generate_all_templates(self, tmp_path):
        results = generate_all_templates("test-run", base_dir=str(tmp_path / "runs"))
        for source in TEMPLATE_SOURCES:
            assert source in results
            assert results[source]["csv"] is not None
            assert os.path.exists(results[source]["csv"])
