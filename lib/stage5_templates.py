"""
Stage 5 template generator — produces CSV and XLSX templates for each data source.

Sources: qimai, appgrowing, iresearch, analysys, baidu_index, manual
Each template includes: Instructions, Data, Data Dictionary, Validation Lists sheets.
"""

from __future__ import annotations

import csv
import io
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from lib.stage5_models import VALID_METRICS, VALID_DATA_TYPES, VALID_PLATFORMS

TEMPLATE_SOURCES = ["qimai", "appgrowing", "iresearch", "analysys", "baidu_index", "manual"]

DATA_HEADERS = [
    "competitor_id", "app_name", "app_id", "platform", "developer",
    "metric_name", "value_raw", "value_numeric", "value_text",
    "unit", "currency", "period_start", "period_end", "as_of_date",
    "geography", "source_url", "data_type", "data_definition",
    "methodology", "confidence", "note",
]

DATA_DICT = {
    "competitor_id": "stage4 competitor ID (e.g., comp-abc123)",
    "app_name": "product name",
    "app_id": "App Store / Google Play app ID, or unique identifier",
    "platform": f"one of: {', '.join(sorted(VALID_PLATFORMS))}",
    "developer": "developer or company name",
    "metric_name": f"one of: {', '.join(sorted(VALID_METRICS))}",
    "value_raw": "raw value as shown in source (e.g., '1.2M', '50万')",
    "value_numeric": "numeric value (e.g., 1200000, 500000)",
    "value_text": "text value if not numeric (e.g., 'Series B', 'active')",
    "unit": "unit of measure (e.g., 'downloads', 'users', 'CNY')",
    "currency": "ISO 4217 currency code (e.g., CNY, USD)",
    "period_start": "ISO date for period start (YYYY-MM-DD)",
    "period_end": "ISO date for period end (YYYY-MM-DD)",
    "as_of_date": "ISO date of data snapshot (YYYY-MM-DD)",
    "geography": "country/region (e.g., CN, US, global)",
    "source_url": "URL or document reference",
    "data_type": f"one of: {', '.join(sorted(VALID_DATA_TYPES))}",
    "data_definition": "what exactly this metric measures",
    "methodology": "formula (for calculated) or collection method",
    "confidence": "0.0 to 1.0",
    "note": "free-text note",
}

CURRENCIES = ["CNY", "USD", "EUR", "JPY", "KRW", "HKD", "TWD", "GBP"]
GEOGRAPHIES = ["CN", "US", "JP", "KR", "TW", "HK", "global", "other"]
SOURCE_NAMES = {
    "qimai": "七麦数据",
    "appgrowing": "AppGrowing",
    "iresearch": "艾瑞数据",
    "analysys": "易观千帆",
    "baidu_index": "百度指数",
    "manual": "手工填写",
}


def _ensure_dir(path: str) -> None:
    Path(path).mkdir(parents=True, exist_ok=True)


def generate_csv_template(source: str, output_path: str) -> str:
    """Generate a CSV template for the given source."""
    _ensure_dir(os.path.dirname(output_path))
    with open(output_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(DATA_HEADERS)
        # Add one example row marked for exclusion
        example_map = {
            "competitor_id": "example_only=true",
            "app_name": "示例产品",
            "app_id": "",
            "platform": "ios",
            "developer": "",
            "metric_name": "rating",
            "value_raw": "4.5",
            "value_numeric": "4.5",
            "value_text": "",
            "unit": "stars",
            "currency": "",
            "period_start": "2024-01-01",
            "period_end": "2024-06-30",
            "as_of_date": "2024-06-30",
            "geography": "CN",
            "source_url": "https://example.com/source",
            "data_type": "observed",
            "data_definition": "App Store displayed rating",
            "methodology": "Observed from public app listing",
            "confidence": "0.9",
            "note": "",
        }
        example = []
        for h in DATA_HEADERS:
            example.append(example_map.get(h, ""))
        writer.writerow(example)
    return output_path


def generate_xlsx_template(source: str, output_path: str) -> str:
    """Generate an XLSX template with real DataValidation dropdowns."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.worksheet.datavalidation import DataValidation
    except ImportError:
        raise ImportError("openpyxl required for XLSX templates. Run: pip install openpyxl")

    _ensure_dir(os.path.dirname(output_path))
    wb = openpyxl.Workbook()
    source_name = SOURCE_NAMES.get(source, source)

    # ── Instructions (source-specific) ──
    ws_inst = wb.active
    ws_inst.title = "Instructions"
    inst_lines = _build_source_instructions(source, source_name)
    for r, line in enumerate(inst_lines, 1):
        cell = ws_inst.cell(row=r, column=1, value=line)
        if r == 1:
            cell.font = Font(bold=True, size=14)
    ws_inst.column_dimensions["A"].width = 90

    # ── Data sheet ──
    ws_data = wb.create_sheet("Data")
    hdr_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF")
    thin_border = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin"),
    )
    MAX_ROWS = 1000

    # Column → header name mapping
    col_map = {}
    for c, h in enumerate(DATA_HEADERS, 1):
        cell = ws_data.cell(row=1, column=c, value=h)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.border = thin_border
        col_map[h] = c

    # Example row (skipped on import) — numeric and date values are typed
    from datetime import date
    example_row = {
        "competitor_id": "example_only=true",
        "app_name": "示例产品",
        "app_id": "",
        "platform": "ios",
        "developer": "",
        "metric_name": "rating",
        "value_raw": "4.5",
        "value_numeric": 4.5,          # numeric, not string
        "value_text": "",
        "unit": "stars",
        "currency": "",
        "period_start": date(2024, 1, 1),    # Excel date
        "period_end": date(2024, 6, 30),     # Excel date
        "as_of_date": date(2024, 6, 30),     # Excel date
        "geography": "CN",
        "source_url": "https://example.com/source",
        "data_type": "observed",
        "data_definition": "App Store displayed rating",
        "methodology": "Observed from public app listing",
        "confidence": 0.9,              # numeric, not string
        "note": "",
    }
    date_headers = {"period_start", "period_end", "as_of_date"}
    for c, h in enumerate(DATA_HEADERS, 1):
        val = example_row.get(h, "")
        cell = ws_data.cell(row=2, column=c, value=val)
        if h in date_headers and isinstance(val, date):
            cell.number_format = "yyyy-mm-dd"
    ws_data.freeze_panes = "A2"
    for c in range(1, len(DATA_HEADERS) + 1):
        ws_data.column_dimensions[openpyxl.utils.get_column_letter(c)].width = 16

    # ── Data Dictionary ──
    ws_dict = wb.create_sheet("Data Dictionary")
    ws_dict.cell(row=1, column=1, value="Field").font = Font(bold=True)
    ws_dict.cell(row=1, column=2, value="Description").font = Font(bold=True)
    for r, (field, desc) in enumerate(DATA_DICT.items(), 2):
        ws_dict.cell(row=r, column=1, value=field)
        ws_dict.cell(row=r, column=2, value=desc)
    ws_dict.column_dimensions["A"].width = 22
    ws_dict.column_dimensions["B"].width = 70

    # ── Validation Lists sheet (visible, not hidden) ──
    ws_val = wb.create_sheet("Validation Lists")
    validation_data = {
        "platform": sorted(VALID_PLATFORMS),
        "metric_name": sorted(VALID_METRICS),
        "data_type": sorted(VALID_DATA_TYPES),
        "currency": CURRENCIES,
        "geography": GEOGRAPHIES,
    }
    val_ranges = {}
    for col_idx, (name, values) in enumerate(validation_data.items(), 1):
        ws_val.cell(row=1, column=col_idx, value=name)
        ws_val.cell(row=1, column=col_idx).font = Font(bold=True)
        for i, v in enumerate(values):
            ws_val.cell(row=2 + i, column=col_idx, value=v)
        # Build Excel-compatible range reference
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        last_row = 1 + len(values)
        val_ranges[name] = f"'Validation Lists'!${col_letter}$2:${col_letter}${last_row}"
    ws_val.column_dimensions["A"].width = 18
    ws_val.column_dimensions["B"].width = 24
    ws_val.column_dimensions["C"].width = 16
    ws_val.column_dimensions["D"].width = 12
    ws_val.column_dimensions["E"].width = 14

    # ── Add real DataValidations to the Data sheet ──
    col = openpyxl.utils.get_column_letter

    def _add_list_dv(header_name: str, range_formula: str):
        """Add a list-type dropdown validation for a column."""
        c_idx = col_map.get(header_name)
        if not c_idx:
            return
        c_letter = col(c_idx)
        dv = DataValidation(
            type="list", formula1=range_formula,
            allow_blank=True,
            showDropDown=False,
        )
        dv.error = "Please select a value from the dropdown."
        dv.errorTitle = f"Invalid {header_name}"
        dv.add(f"{c_letter}2:{c_letter}{MAX_ROWS}")
        ws_data.add_data_validation(dv)

    # Column 4: platform dropdown
    _add_list_dv("platform", val_ranges["platform"])
    # Column 6: metric_name dropdown
    _add_list_dv("metric_name", val_ranges["metric_name"])
    # Column 11: currency dropdown
    _add_list_dv("currency", val_ranges["currency"])
    # Column 15: geography dropdown
    _add_list_dv("geography", val_ranges["geography"])
    # Column 17: data_type dropdown
    _add_list_dv("data_type", val_ranges["data_type"])

    # Column 20: confidence decimal 0-1
    c_conf = col_map.get("confidence")
    if c_conf:
        dv_conf = DataValidation(type="decimal", operator="between", formula1="0", formula2="1")
        dv_conf.error = "Confidence must be between 0 and 1"
        dv_conf.errorTitle = "Invalid confidence"
        dv_conf.add(f"{col(c_conf)}2:{col(c_conf)}{MAX_ROWS}")
        ws_data.add_data_validation(dv_conf)

    # Columns 12-14: dates (format hint, not strict validation)
    for hdr in ["period_start", "period_end", "as_of_date"]:
        c_date = col_map.get(hdr)
        if c_date:
            dv_date = DataValidation(type="date", operator="greaterThan", formula1="2000-01-01")
            dv_date.error = f"Enter a valid date (YYYY-MM-DD) for {hdr}"
            dv_date.errorTitle = f"Invalid date"
            dv_date.add(f"{col(c_date)}2:{col(c_date)}{MAX_ROWS}")
            ws_data.add_data_validation(dv_date)

    wb.save(output_path)
    return output_path


def _build_source_instructions(source: str, source_name: str) -> list[str]:
    """Build source-specific instructions for the template."""
    common = [
        "",
        "How to use:",
        "1. Fill data in the 'Data' sheet. Do NOT modify column headers.",
        "2. Row 2 is an example row (competitor_id='example_only=true') — it is skipped on import.",
        "3. Leave unknown fields empty — they will be stored as null. Never use 0, 'N/A', or 'unknown'.",
        "4. competitor_id should match the IDs from stage 4 filter output.",
        f"5. The 'source' field is auto-filled by the CLI --source parameter ('{source}').",
        "6. See 'Data Dictionary' sheet for field descriptions.",
        "7. Columns with dropdown arrows have validation. See 'Validation Lists' sheet.",
        "",
        "platform vs source (IMPORTANT):",
        "- platform = where the product RUNS (ios, android, web, mini_program, windows, macos, harmonyos)",
        "- source = where the DATA comes from (auto-set by CLI --source)",
        f"- This template is for source='{source}'. Do NOT put '{source}' in the platform column.",
        "- Values like qimai, manual, appgrowing, etc. are data sources, NOT product platforms.",
        "- Using a source value in the platform column will cause import validation to FAIL.",
        "",
        "Data type rules:",
        "- reported: data explicitly reported by enterprise, research org, or data platform",
        "- observed: data observed from public pages or public APIs",
        "- estimated: third-party estimated data",
        "- calculated: computed from other facts — MUST include formula in methodology",
        "- inferred: deduced from description/evidence — MUST include evidence in note",
        "- unknown: cannot determine data type",
        "",
        "Important:",
        "- download_count MUST include period_start, period_end, geography, platform, and unit.",
        "- Do NOT fabricate download_count, DAU, MAU, funding, or revenue data.",
        "- Missing data should be left blank (null), not filled with estimates.",
        "- Currency: use ISO 4217 codes only (CNY, USD, EUR, etc.). Leave empty if unknown.",
    ]

    source_specific = {
        "qimai": [
            "七麦数据 (qimai) — Import Template",
            f"Generated: {datetime.now().isoformat()}",
            "",
            "Source: 七麦数据 (Qimai Data)",
            "How to export: Use Qimai's export feature to download CSV/XLSX, then copy data into this template.",
            "Available fields: app_name, app_id, platform, developer, version, store_rank,",
            "  rating, rating_count, download_count (estimated), category.",
            "Unavailable: dau, mau, funding_status, funding_amount, revenue.",
            "Note: Qimai download counts are estimates, not official figures.",
            "  Set data_type='estimated' for download counts from Qimai.",
        ],
        "appgrowing": [
            "AppGrowing — Import Template",
            f"Generated: {datetime.now().isoformat()}",
            "",
            "Source: AppGrowing (appgrowing.cn)",
            "How to export: Export ad intelligence reports, then map columns to this template.",
            "Available fields: app_name, app_id, platform, developer, ad strategy insights.",
            "Unavailable: download_count, dau, mau, revenue, funding.",
            "Note: AppGrowing provides advertising strategy data, not user metrics.",
        ],
        "iresearch": [
            "艾瑞数据 (iResearch) — Import Template",
            f"Generated: {datetime.now().isoformat()}",
            "",
            "Source: 艾瑞数据 (iResearch)",
            "How to export: Export market reports, then manually populate this template.",
            "Available fields: market size estimates, user demographics, industry rankings.",
            "Unavailable: per-app download_count, dau, mau, funding details.",
            "Note: iResearch data is typically at industry/market level, not per-app.",
            "  Set geography and period fields for each observation.",
        ],
        "analysys": [
            "易观千帆 (Analysys Qianfan) — Import Template",
            f"Generated: {datetime.now().isoformat()}",
            "",
            "Source: 易观千帆 (Analysys Qianfan)",
            "How to export: Use Analysys export to download app performance data.",
            "Available fields: app_name, app_id, dau, mau, user profile, retention.",
            "Unavailable: funding_status, funding_amount, revenue.",
            "Note: Analysys provides user behavior and engagement metrics.",
            "  dau/mau are estimates based on Analysys panel data.",
        ],
        "baidu_index": [
            "百度指数 (Baidu Index) — Import Template",
            f"Generated: {datetime.now().isoformat()}",
            "",
            "Source: 百度指数 (Baidu Index)",
            "How to export: Manually export Baidu Index data and copy into this template.",
            "Available fields: baidu_index search trends.",
            "Key dimensions: keyword, index_type, geography, period_start, period_end.",
            "Unavailable: download_count, dau, mau, funding, revenue.",
            "Note: Baidu Index reflects search popularity, not app usage.",
            "  Each keyword should be a separate observation row.",
        ],
        "manual": [
            "Manual Data Entry — Import Template",
            f"Generated: {datetime.now().isoformat()}",
            "",
            "Source: Manual entry (hand-collected data)",
            "How to use: Fill in data manually from publicly available sources.",
            "  Always cite the source URL or document reference.",
            "Available: any metric you can find from public sources.",
            "Note: Even for manual entry, data_type must be correctly set.",
            "  Set confidence based on source reliability, not personal certainty.",
        ],
    }

    return source_specific.get(source, source_specific["manual"]) + common


def generate_all_templates(run_id: str, base_dir: str = "runs") -> dict[str, dict]:
    """Generate CSV and XLSX templates for all sources.

    Returns: {source: {"csv": path, "xlsx": path}}
    """
    templates_dir = os.path.join(base_dir, run_id, "05_templates")
    _ensure_dir(templates_dir)

    results = {}
    for source in TEMPLATE_SOURCES:
        csv_path = os.path.join(templates_dir, f"template_{source}.csv")
        xlsx_path = os.path.join(templates_dir, f"template_{source}.xlsx")
        generate_csv_template(source, csv_path)
        try:
            generate_xlsx_template(source, xlsx_path)
            results[source] = {"csv": csv_path, "xlsx": xlsx_path}
        except ImportError:
            results[source] = {"csv": csv_path, "xlsx": None}
    return results
