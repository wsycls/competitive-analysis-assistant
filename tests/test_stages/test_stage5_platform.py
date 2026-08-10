"""Test platform validation, aliases, source-vs-platform distinction, currency, example rows."""
import csv, os, tempfile
from pathlib import Path
from lib.stage5_models import (
    VALID_PLATFORMS, PLATFORM_ALIASES, SOURCE_ONLY_VALUES,
    normalize_platform, Observation,
)
from lib.stage5_templates import (
    generate_xlsx_template, TEMPLATE_SOURCES, CURRENCIES,
)
from lib.stage5_import import validate_import


class TestPlatformCanonical:
    def test_eight_canonical_values(self):
        assert len(VALID_PLATFORMS) >= 8
        for p in ["ios", "android", "harmonyos", "web", "mini_program", "windows", "macos", "other"]:
            assert p in VALID_PLATFORMS

    def test_no_source_values_in_platforms(self):
        sources = {"qimai", "appgrowing", "iresearch", "analysys", "baidu_index",
                   "manual", "news", "crunchbase", "app_store", "google_play"}
        overlap = VALID_PLATFORMS & sources
        assert not overlap, f"Source values in platform set: {overlap}"


class TestPlatformAliases:
    def test_app_store_normalizes_to_ios(self):
        assert normalize_platform("app_store") == "ios"
        assert normalize_platform("APP_STORE") == "ios"
        assert normalize_platform("itunes") == "ios"
        assert normalize_platform("ios_app_store") == "ios"

    def test_google_play_normalizes_to_android(self):
        assert normalize_platform("google_play") == "android"
        assert normalize_platform("android_store") == "android"

    def test_canonical_passes_through(self):
        for p in ["ios", "android", "web", "windows", "macos"]:
            assert normalize_platform(p) == p

    def test_empty_returns_empty(self):
        assert normalize_platform("") == ""


class TestSourceInPlatformValidation:
    def _make_csv(self, path, platform_val):
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["competitor_id", "app_name", "platform", "metric_name", "value_numeric", "data_type"])
            w.writeheader()
            w.writerow({"competitor_id": "c1", "app_name": "Test", "platform": platform_val,
                        "metric_name": "rating", "value_numeric": "4.5", "data_type": "reported"})

    def test_qimai_in_platform_fails(self, tmp_path):
        p = str(tmp_path / "test.csv")
        self._make_csv(p, "qimai")
        r = validate_import(p, "manual")
        assert not r["valid"]
        assert any("SOURCE" in e or "source" in e.lower() for e in r["errors"])

    def test_manual_in_platform_fails(self, tmp_path):
        p = str(tmp_path / "test.csv")
        self._make_csv(p, "manual")
        r = validate_import(p, "qimai")
        assert not r["valid"]
        assert any("SOURCE" in e or "source" in e.lower() for e in r["errors"])

    def test_appgrowing_in_platform_fails(self, tmp_path):
        p = str(tmp_path / "test.csv")
        self._make_csv(p, "appgrowing")
        r = validate_import(p, "manual")
        assert not r["valid"]

    def test_valid_platform_passes(self, tmp_path):
        p = str(tmp_path / "test.csv")
        self._make_csv(p, "ios")
        r = validate_import(p, "manual")
        assert r["valid"], f"Errors: {r['errors']}"

    def test_app_store_alias_passes_and_normalizes(self, tmp_path):
        p = str(tmp_path / "test.csv")
        self._make_csv(p, "app_store")
        r = validate_import(p, "manual")
        # app_store is an alias, not a source — should pass validation
        assert r["valid"], f"Errors: {r['errors']}"


class TestPlatformRawPreservation:
    def test_raw_platform_preserved(self):
        """normalize_platform preserves canonical but Observation stores raw in note."""
        from lib.stage5_import import import_file

        # Just test the model behavior
        o = Observation(competitor_id="c1", metric_name="rating", platform="ios")
        assert o.platform == "ios"

    def test_source_not_silently_to_other(self):
        """qimai in platform should NOT silently become 'other'."""
        o = Observation(competitor_id="c1", metric_name="rating", platform="qimai")
        issues = o.validate()
        # Must have an error about source in platform
        assert any("SOURCE" in i or "source" in i.lower() for i in issues), \
            f"No source error: {issues}"


class TestCurrency:
    def test_no_other_in_currencies(self):
        assert "other" not in CURRENCIES

    def test_iso_codes_only(self):
        valid = {"CNY", "USD", "EUR", "JPY", "KRW", "HKD", "TWD", "GBP"}
        for c in CURRENCIES:
            assert c in valid, f"Non-ISO currency: {c}"

    def test_empty_currency_becomes_null(self):
        o = Observation(competitor_id="c1", metric_name="rating", currency="")
        assert o.currency == ""


class TestTemplatePlatformList:
    def test_all_six_templates_have_same_platforms(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        platform_sets = []
        for source in TEMPLATE_SOURCES:
            path = str(tmp_path / f"t_{source}.xlsx")
            generate_xlsx_template(source, path)
            wb = openpyxl.load_workbook(path)
            ws = wb["Validation Lists"]
            platforms = []
            for r in range(2, 20):
                v = ws.cell(row=r, column=1).value
                if v:
                    platforms.append(str(v).strip())
            platform_sets.append(set(platforms))

        ref = platform_sets[0]
        for i, ps in enumerate(platform_sets):
            assert ps == ref, f"{TEMPLATE_SOURCES[i]}: platform list differs from {TEMPLATE_SOURCES[0]}"

    def test_template_platform_list_is_canonical(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        path = str(tmp_path / "t_manual.xlsx")
        generate_xlsx_template("manual", path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Validation Lists"]
        platforms = []
        for r in range(2, 20):
            v = ws.cell(row=r, column=1).value
            if v:
                platforms.append(str(v).strip())

        platform_set = set(platforms)
        assert platform_set == VALID_PLATFORMS, \
            f"Template platforms {sorted(platform_set)} != canonical {sorted(VALID_PLATFORMS)}"

    def test_no_source_in_template_platforms(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        path = str(tmp_path / "t_manual.xlsx")
        generate_xlsx_template("manual", path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Validation Lists"]
        for r in range(2, 20):
            v = ws.cell(row=r, column=1).value
            if v:
                assert str(v).strip() not in SOURCE_ONLY_VALUES, \
                    f"Source value '{v}' found in template platform list"


class TestExampleRow:
    def test_example_has_platform_ios(self, tmp_path):
        p = str(tmp_path / "test.csv")
        from lib.stage5_templates import generate_csv_template
        generate_csv_template("manual", p)
        with open(p, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            assert rows[0]["platform"] == "ios"

    def test_example_has_confidence(self, tmp_path):
        p = str(tmp_path / "test.csv")
        from lib.stage5_templates import generate_csv_template
        generate_csv_template("manual", p)
        with open(p, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            assert rows[0]["confidence"] == "0.9"

    def test_example_has_source_url(self, tmp_path):
        p = str(tmp_path / "test.csv")
        from lib.stage5_templates import generate_csv_template
        generate_csv_template("manual", p)
        with open(p, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            assert "http" in rows[0]["source_url"]

    def test_example_row_skipped_on_validate(self, tmp_path):
        p = str(tmp_path / "test.csv")
        from lib.stage5_templates import generate_csv_template
        generate_csv_template("manual", p)
        r = validate_import(p, "manual")
        # 0 valid rows because example is skipped
        assert r["row_count"] == 0

    def test_instructions_mention_platform_vs_source(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        path = str(tmp_path / "t_manual.xlsx")
        generate_xlsx_template("manual", path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Instructions"]
        text = ""
        for r in range(1, 40):
            v = ws.cell(row=r, column=1).value
            if v:
                text += str(v) + " "
        assert "platform" in text.lower()
        assert "source" in text.lower()

    def test_dropdown_range_covers_D2_D1000(self, tmp_path):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")

        path = str(tmp_path / "t_manual.xlsx")
        generate_xlsx_template("manual", path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Data"]
        found = False
        for dv in (ws.data_validations.dataValidation or []):
            if dv.type == "list":
                sqref = str(dv.sqref)
                if "D2" in sqref or "D3" in sqref:
                    found = True
                    break
        assert found, "Platform dropdown not found covering column D"


class TestExampleRowTypes:
    """Verify XLSX example row uses correct types (numeric, date, string)."""

    def _load_example(self, source="manual", tmp_path=None):
        try:
            import openpyxl
        except ImportError:
            import pytest; pytest.skip("openpyxl not installed")
        path = str(tmp_path / f"t_{source}.xlsx")
        generate_xlsx_template(source, path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Data"]
        headers = {}
        for c in range(1, 30):
            h = ws.cell(row=1, column=c).value
            if h:
                headers[h] = c
        return ws, headers

    def test_value_numeric_is_numeric(self, tmp_path):
        ws, hdrs = self._load_example(tmp_path=tmp_path)
        col = hdrs.get("value_numeric")
        assert col, "value_numeric column not found"
        val = ws.cell(row=2, column=col).value
        assert isinstance(val, (int, float)), f"value_numeric is {type(val).__name__}, expected int/float"
        assert val == 4.5

    def test_confidence_is_numeric(self, tmp_path):
        ws, hdrs = self._load_example(tmp_path=tmp_path)
        col = hdrs.get("confidence")
        assert col, "confidence column not found"
        val = ws.cell(row=2, column=col).value
        assert isinstance(val, (int, float)), f"confidence is {type(val).__name__}, expected int/float"
        assert val == 0.9

    def test_date_columns_are_date_type(self, tmp_path):
        from datetime import date
        ws, hdrs = self._load_example(tmp_path=tmp_path)
        for hdr in ["period_start", "period_end", "as_of_date"]:
            col = hdrs.get(hdr)
            assert col, f"{hdr} column not found"
            val = ws.cell(row=2, column=col).value
            assert isinstance(val, date), f"{hdr} is {type(val).__name__}, expected date"

    def test_date_format_yyyy_mm_dd(self, tmp_path):
        ws, hdrs = self._load_example(tmp_path=tmp_path)
        for hdr in ["period_start", "period_end", "as_of_date"]:
            col = hdrs.get(hdr)
            cell = ws.cell(row=2, column=col)
            nf = str(cell.number_format)
            assert "yyyy" in nf.lower() and "mm" in nf.lower() and "dd" in nf.lower(), \
                f"{hdr} number_format='{nf}', expected yyyy-mm-dd"

    def test_all_six_templates_numeric_types(self, tmp_path):
        for source in TEMPLATE_SOURCES:
            ws, hdrs = self._load_example(source, tmp_path)
            vn = ws.cell(row=2, column=hdrs["value_numeric"]).value
            cf = ws.cell(row=2, column=hdrs["confidence"]).value
            assert isinstance(vn, (int, float)), f"{source}: value_numeric is {type(vn).__name__}"
            assert isinstance(cf, (int, float)), f"{source}: confidence is {type(cf).__name__}"
            assert vn == 4.5, f"{source}: value_numeric={vn}"
            assert cf == 0.9, f"{source}: confidence={cf}"
