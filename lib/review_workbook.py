"""
Unified review workbook generator for stage4 manual review.

Generates 04_competitor_review.xlsx with:
- Main review sheet with dropdowns, formatting, freeze, filters
- Validation Lists hidden sheet for dropdown values
- Instructions sheet
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    import openpyxl

# Valid values for dropdowns
VALID_INCLUDE = ["yes", "no"]
VALID_RELATIONS = ["direct", "indirect", "complementary", "unrelated"]
VALID_PRODUCT_TYPES = [
    "content_media", "social_community", "game", "tool_software",
    "marketplace_ecommerce", "service_platform", "enterprise_software",
    "hardware_ecosystem", "other",
]

# Column definitions for review sheet
REVIEW_HEADERS = [
    ("review_batch", 8),
    ("app_id", 15),
    ("platform", 12),
    ("app_name", 30),
    ("developer", 25),
    ("app_store_category", 18),
    ("description_summary", 40),
    ("source_keywords", 30),
    ("provisional_score", 14),
    ("provisional_bucket", 16),
    ("review_status", 18),
    ("review_reason", 24),
    # LLM call info
    ("llm_called", 10),
    ("llm_status", 16),
    ("llm_product_type", 20),
    ("llm_relation", 16),
    ("llm_confidence", 14),
    ("llm_evidence", 40),
    ("pending_reason", 30),
    # Decision metadata
    ("decision_source", 16),
    ("decision_model", 12),
    ("decision_confidence", 14),
    ("decision_timestamp", 20),
    ("override_available", 16),
    # Suggestions
    ("suggested_product_type", 22),
    ("suggested_relation", 18),
    ("evidence", 40),
    ("confidence", 10),
    # Human review
    ("human_product_type", 20),
    ("human_relation", 16),
    ("human_include", 14),
    ("human_note", 30),
]

# Human-editable columns (colored yellow)
EDITABLE_HEADERS = {"human_product_type", "human_relation", "human_include"}

# Headers with dropdown validation
DROPDOWN_MAP = {
    "human_include": VALID_INCLUDE,
    "human_relation": VALID_RELATIONS,
    "human_product_type": VALID_PRODUCT_TYPES,
}

RELATION_DESCRIPTIONS = {
    "direct": "direct: target users, core needs, and solution highly similar; can directly substitute",
    "indirect": "indirect: similar needs but different solution or product form",
    "complementary": "complementary: cannot substitute but is upstream/downstream or supporting tool",
    "unrelated": "unrelated: no valid competitive relationship with target product",
}

PRODUCT_TYPE_LABELS = {
    "content_media": "content_media: content/media platform",
    "social_community": "social_community: social/community product",
    "game": "game: game product",
    "tool_software": "tool_software: tool/efficiency software",
    "marketplace_ecommerce": "marketplace_ecommerce: transaction/marketplace/ecommerce",
    "service_platform": "service_platform: platform providing specific user services",
    "enterprise_software": "enterprise_software: enterprise software/SaaS",
    "hardware_ecosystem": "hardware_ecosystem: hardware or software-hardware ecosystem",
    "other": "other: other product type",
}


def _col_letter(col_idx: int) -> str:
    """Convert 1-based column index to Excel column letter(s)."""
    result = ""
    while col_idx > 0:
        col_idx, rem = divmod(col_idx - 1, 26)
        result = chr(65 + rem) + result
    return result


def _find_col(headers: list, name: str) -> int:
    """Find 1-based column index by header name. Returns -1 if not found."""
    for i, h in enumerate(headers):
        if h == name:
            return i + 1
    return -1


def generate_review_workbook(
    rows: list[dict],
    run_id: str = "",
) -> "openpyxl.Workbook":
    """Generate formatted review workbook with dropdowns and instructions."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.Workbook()

    # ── Validation Lists sheet (hidden) ──
    ws_val = wb.active
    ws_val.title = "Validation Lists"
    ws_val.sheet_state = "hidden"
    val_lists = {
        "human_include": VALID_INCLUDE,
        "human_relation": VALID_RELATIONS,
        "human_product_type": VALID_PRODUCT_TYPES,
    }
    val_ranges = {}
    col = 1
    for name, values in val_lists.items():
        ws_val.cell(row=1, column=col, value=name)
        for i, v in enumerate(values):
            ws_val.cell(row=2 + i, column=col, value=v)
        val_ranges[name] = f"'Validation Lists'!${_col_letter(col)}$2:${_col_letter(col)}${1+len(values)}"
        col += 1

    # ── Main Review sheet ──
    ws = wb.create_sheet("Competitor Review")
    header_names = [h[0] for h in REVIEW_HEADERS]
    header_widths = {h[0]: h[1] for h in REVIEW_HEADERS}

    # Header style
    hdr_font = Font(bold=True, size=11)
    hdr_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    hdr_font_white = Font(bold=True, size=11, color="FFFFFF")
    thin_border = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin"),
    )
    yellow_fill = PatternFill(start_color="FFFFCC", end_color="FFFFCC", fill_type="solid")

    # Write headers
    for c, name in enumerate(header_names, 1):
        cell = ws.cell(row=1, column=c, value=name)
        cell.font = hdr_font_white
        cell.fill = hdr_fill
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
        cell.border = thin_border
        ws.column_dimensions[_col_letter(c)].width = header_widths.get(name, 15)

    # Write data rows
    for r, row in enumerate(rows, 2):
        for c, name in enumerate(header_names, 1):
            value = row.get(name, "")
            cell = ws.cell(row=r, column=c, value=value)
            cell.border = thin_border
            if name in EDITABLE_HEADERS:
                cell.fill = yellow_fill

    max_row = len(rows) + 1

    # Freeze top row
    ws.freeze_panes = "A2"

    # Auto-filter
    ws.auto_filter.ref = f"A1:{_col_letter(len(header_names))}{max_row}"

    # ── Dropdown validations ──
    for dropdown_header, values_list in DROPDOWN_MAP.items():
        col_idx = _find_col(header_names, dropdown_header)
        if col_idx <= 0:
            continue
        col_letter = _col_letter(col_idx)
        cell_range = f"{col_letter}2:{col_letter}{max_row}"
        range_name = val_ranges.get(dropdown_header, "")
        if not range_name:
            continue

        dv = DataValidation(
            type="list",
            formula1=range_name,
            allow_blank=True,
            showErrorMessage=True,
            errorStyle="stop",
            errorTitle="Invalid value",
            error=f"Please select a value from the dropdown for {dropdown_header}.",
            showInputMessage=True,
            promptTitle=dropdown_header,
            prompt=f"Select {dropdown_header} from the dropdown list.",
        )
        dv.add(cell_range)
        ws.add_data_validation(dv)

    # ── Instructions sheet ──
    ws_inst = wb.create_sheet("Instructions")
    inst_lines = [
        ["Competitor Review Instructions"],
        [""],
        ["1. Review priority: start with batch 1 (provisional_high), then batch 2, then batch 3."],
        ["2. Required fields (for reviewed candidates):"],
        ["   - human_include: yes or no"],
        ["   - human_relation: direct, indirect, complementary, or unrelated"],
        ["   - human_product_type: select from dropdown (required when human_include=yes)"],
        [""],
        ["3. When human_include=no:"],
        ["   - human_relation is required (typically 'unrelated')"],
        ["   - human_product_type is optional"],
        [""],
        ["4. human_note is optional."],
        [""],
        ["5. After completing the review, save and close this Excel file, then run:"],
        ["   python cli.py apply-review --run-id " + (run_id or "RUN_ID")],
        [""],
        ["6. Relation types:"],
    ]
    for rel, desc in RELATION_DESCRIPTIONS.items():
        inst_lines.append([f"   {desc}"])
    inst_lines.append([""])
    inst_lines.append(["7. Product types:"])
    for pt, label in PRODUCT_TYPE_LABELS.items():
        inst_lines.append([f"   {label}"])
    inst_lines.append([""])
    inst_lines.append(["8. All yellow columns have dropdown validation. Do not type values outside the dropdown."])

    for r, line in enumerate(inst_lines, 1):
        cell = ws_inst.cell(row=r, column=1, value=line[0] if line else "")
        if r == 1:
            cell.font = Font(bold=True, size=14)
    ws_inst.column_dimensions["A"].width = 100

    # Move Review sheet to first position
    wb.move_sheet("Competitor Review", offset=-1)

    return wb
