"""
Step 5: Qimai Data Input & Core Competitor Selection.

This step enters the AWAITING_CORE_SELECTION state — NOT an error state.
User manually fills in Qimai estimated downloads and selects at least 3 core competitors.

Handles:
  - Manual form input for estimated_weekly_downloads per product
  - CSV/XLSX batch upload with app_id matching
  - At-least-3 core competitor selection (checkbox)
  - Validation: <3 = cannot confirm; ≥3 = can confirm
  - Persistence across page refreshes
  - Can modify and re-confirm
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional


@dataclass
class QimaiDataEntry:
    """Manual Qimai data for one product."""
    app_id: str = ""
    app_name: str = ""
    estimated_weekly_downloads: Optional[int] = None
    note: str = ""
    source: str = "manual_input"  # manual_input | csv_import | xlsx_import


@dataclass
class CoreCompetitorSelection:
    """The user's core competitor choices."""
    app_id: str = ""
    app_name: str = ""
    selected_at: str = ""
    selected_by: str = ""
    selection_reason: str = ""
    rank: int = 0  # 1, 2, 3, ...


def run(ctx, classifications: list[dict] | None = None,
        shortlisted_products: list[dict] | None = None,
        previous_data: dict | None = None,
        task_description: str = "") -> dict:
    """
    Execute Step 5: Initialize the core competitor selection interface.

    This step PREPARES the data for manual selection. It does NOT auto-select.
    It returns the data needed for the UI to render the selection page.
    The actual selection happens via API calls (save_qimai_data, select_core_competitors).

    Args:
        ctx: OrchCtx context object
        classifications: Classification results from Step 4
        shortlisted_products: Shortlisted products from Step 3
        previous_data: Previous step output (for retry)
        task_description: Task description

    Returns:
        dict with keys: products_for_selection, existing_qimai_data, existing_selection
    """
    if shortlisted_products is None:
        shortlisted_products = []
    if isinstance(shortlisted_products, dict):
        shortlisted_products = shortlisted_products.get("shortlisted_products", [])

    if classifications is None:
        classifications = []
    if isinstance(classifications, dict):
        classifications = classifications.get("classifications", [])

    # Build classification lookup
    class_map = {}
    for c in classifications:
        cid = str(c.get("app_id", ""))
        if cid:
            class_map[cid] = c

    # Build products_for_selection from shortlisted products
    products_for_selection = []
    for p in shortlisted_products:
        pid = str(p.get("app_id", ""))
        if not pid:
            continue

        cl = class_map.get(pid, {})
        products_for_selection.append({
            "app_id": pid,
            "app_name": p.get("app_name", ""),
            "developer": p.get("developer", ""),
            "rating": p.get("rating", 0),
            "rating_count": p.get("rating_count", 0),
            "version": p.get("version", ""),
            "current_version_release_date": p.get("current_version_release_date", ""),
            "primary_genre": p.get("primary_genre", ""),
            # ── New fields (primary for new runs) ──
            "product_mode_4p": cl.get("product_mode_4p", {}),
            "monetization_models": cl.get("monetization_models", []),
            "monetization_sources": cl.get("monetization_sources", []),
            "customer_type": cl.get("customer_type", ""),
            # ── Old fields (kept for backward compatibility) ──
            "product_archetype": cl.get("product_archetype", ""),
            "product_mechanisms": cl.get("product_mechanisms", []),
            "product_modes": cl.get("product_modes", []),
            "target_audiences": cl.get("target_audiences", []),
            "estimated_weekly_downloads": None,
            "qimai_note": "",
            "is_selected": False,
        })

    ctx.log(f"Step 5: Prepared {len(products_for_selection)} products for core selection")
    ctx.log(f"  ⚠ Workflow enters AWAITING_CORE_SELECTION state — waiting for human input")

    return {
        "step": 5,
        "step_name": "核心竞品选择",
        "generated_at": datetime.now().isoformat(),
        "products_for_selection": products_for_selection,
        "selection_rule": {
            "min": 3,
            "max": None,
            "exact_count_required": False,
            "message": "至少选择3个核心竞品，不设上限（选择越多，分析成本越高）",
        },
        "qimai_data_fields": {
            "estimated_weekly_downloads": "七麦近一周下载量估算",
            "note": "数据备注",
        },
        "global_observed_at": "",  # 全局观察日期，所有产品同一天观察
        "status": "awaiting_core_selection",
    }


# ── Helper functions for the API layer ──

def match_qimai_csv_row(row: dict, products: list[dict]) -> Optional[str]:
    """Match a CSV/XLSX row to a product by app_id or normalized name.
    Returns the matched app_id or None.
    """
    app_id = str(row.get("app_id", "")).strip()
    app_name = str(row.get("app_name", "")).strip().lower()

    # 1. Exact app_id match
    if app_id:
        for p in products:
            if str(p.get("app_id", "")) == app_id:
                return app_id

    # 2. Normalized name match
    if app_name:
        import re
        norm = re.sub(r'\s+', '', app_name)
        for p in products:
            pname = re.sub(r'\s+', '', str(p.get("app_name", "")).lower())
            if pname == norm:
                return str(p.get("app_id", ""))

    return None


def parse_qimai_upload_file(file_path: str) -> list[dict]:
    """Parse a Qimai CSV or XLSX file. Returns list of row dicts."""
    import csv
    rows = []

    path = Path(file_path)
    if path.suffix.lower() == ".csv":
        with open(file_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows.append({
                    "app_id": str(row.get("app_id", row.get("App ID", ""))).strip(),
                    "app_name": str(row.get("app_name", row.get("App Name", row.get("app", "")))).strip(),
                    "estimated_weekly_downloads": _parse_int(row.get("estimated_weekly_downloads",
                                                        row.get("estimated_downloads_yesterday",
                                                        row.get("downloads", row.get("下载量", ""))))),
                    "note": str(row.get("note", row.get("备注", ""))).strip(),
                })
    elif path.suffix.lower() in (".xlsx", ".xlsm"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(file_path, read_only=True)
            ws = wb.active
            headers = [str(c.value or "") for c in next(ws.iter_rows(min_row=1, max_row=1))]
            header_map = {}
            for i, h in enumerate(headers):
                h_lower = h.lower().strip()
                header_map[h_lower] = i
                header_map[h] = i

            for row in ws.iter_rows(min_row=2):
                vals = [str(c.value or "") if c.value is not None else "" for c in row]
                app_id = ""
                for key in ["app_id", "app id", "appid"]:
                    if key in header_map:
                        app_id = vals[header_map[key]] if header_map[key] < len(vals) else ""
                        if app_id:
                            break

                app_name = ""
                for key in ["app_name", "app name", "name", "app"]:
                    if key in header_map:
                        app_name = vals[header_map[key]] if header_map[key] < len(vals) else ""
                        if app_name:
                            break

                downloads = None
                for key in ["estimated_weekly_downloads", "estimated_downloads_yesterday", "downloads", "下载量", "download"]:
                    if key in header_map:
                        downloads = _parse_int(vals[header_map[key]] if header_map[key] < len(vals) else "")
                        if downloads is not None:
                            break

                note = ""
                for key in ["note", "备注", "remark"]:
                    if key in header_map:
                        note = vals[header_map[key]] if header_map[key] < len(vals) else ""
                        if note:
                            break

                if app_id or app_name:
                    rows.append({
                        "app_id": app_id,
                        "app_name": app_name,
                        "estimated_weekly_downloads": downloads,
                        "note": note,
                    })
            wb.close()
        except ImportError:
            pass

    return rows


def _parse_int(val) -> Optional[int]:
    """Parse value to int, handling commas and strings."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return int(val)
    s = str(val).strip().replace(",", "").replace("，", "")
    if not s:
        return None
    try:
        return int(float(s))
    except (ValueError, TypeError):
        return None
