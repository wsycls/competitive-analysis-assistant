"""
Qimai file inspector — content-based identification of Qimai CSV/XLSX files.

Never relies on filename alone. Reads internal content to:
- Detect encoding (UTF-8, UTF-8 BOM, GBK, GB18030)
- Find true header row (not always row 1)
- Map column names to known Qimai field aliases
- Identify apps by App ID, Bundle ID, app name
- Split multi-app files into per-app data groups
- Merge multi-file same-app data with source tracking
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional


# ── Qimai field aliases (Chinese + English) ──
QIMAI_FIELD_ALIASES = {
    # App identity
    "app_name": ["应用名称", "App名称", "产品名称", "app_name", "name", "appName",
                  "trackName", "title", "软件名称", "应用名", "APP名称"],
    "app_id": ["App ID", "app_id", "appId", "trackId", "应用ID", "Apple ID",
               "ios_id", "android_id", "bundle_id", "Bundle ID", "bundleId",
               "包名", "应用包名", "package", "package_name"],
    "developer": ["开发商", "开发者", "developer", "dev", "seller", "artistName",
                  "开发公司", "所属公司", "company", "sellerName"],
    "platform": ["平台", "platform", "os", "系统", "操作系统"],

    # Metrics
    "downloads": ["下载量", "预估下载量", "downloads", "download", "installs",
                   "安装量", "累计下载", "total_downloads", "download_count"],
    "revenue": ["收入", "预估收入", "revenue", "预估流水", "流水",
                "iap_revenue", "内购收入"],
    "dau": ["DAU", "日活", "日活跃用户", "daily_active_users", "dau",
            "日活跃", "日均活跃"],
    "mau": ["MAU", "月活", "月活跃用户", "monthly_active_users", "mau",
            "月活跃", "月均活跃"],
    "rating": ["评分", "rating", "score", "应用评分", "averageUserRating",
               "用户评分", "star", "stars"],
    "rating_count": ["评论数", "rating_count", "review_count", "ratingCount",
                     "评价数", "评论量", "userRatingCount"],
    "rank": ["排名", "rank", "ranking", "榜单排名", "category_rank"],
    "category": ["分类", "category", "categories", "genres", "应用分类",
                 "primaryGenre", "类别"],

    # Time
    "date": ["日期", "date", "day", "时间", "统计日期", "period", "report_date",
             "数据日期", "dt"],
    "period": ["周期", "period", "time_range", "统计周期"],

    # Other
    "version": ["版本", "version", "应用版本", "currentVersion"],
    "keywords": ["关键词", "keyword", "keywords", "搜索词"],
    "store_url": ["链接", "url", "store_url", "应用链接", "trackViewUrl"],
}

# Apps that appear in multiple rows (time series) — group by these
APP_IDENTITY_FIELDS = ["app_id", "app_name", "developer"]

# Encoding detection order
ENCODINGS = ["utf-8-sig", "utf-8", "gbk", "gb18030", "latin-1"]


class QimaiFileInspector:
    """Inspect Qimai files and identify apps by content, not filename."""

    def __init__(self):
        self.results = []

    def inspect_file(self, filepath: str, original_filename: str = "") -> dict:
        """Inspect a single Qimai file and return structured results.

        Returns:
            {
                "filename": str,
                "sha256": str,
                "status": "parsed" | "failed",
                "detected_apps": [str],       # unique app names found
                "app_groups": [               # per-app data groups
                    {
                        "app_name": str,
                        "app_id": str or None,
                        "developer": str,
                        "platform": str,
                        "row_count": int,
                        "column_mapping": {canonical: actual},
                        "time_range": {"start": str, "end": str},
                        "warnings": [str],
                    }
                ],
                "row_count": int,
                "column_mapping": {canonical: actual},
                "warnings": [str],
                "error": str or None,
            }
        """
        ext = Path(filepath).suffix.lower()
        if not original_filename:
            original_filename = Path(filepath).name

        # Compute SHA256
        with open(filepath, "rb") as f:
            raw = f.read()
        sha = hashlib.sha256(raw).hexdigest()

        result = {
            "filename": original_filename,
            "filepath": str(filepath),
            "sha256": sha[:16],
            "status": "pending",
            "detected_apps": [],
            "app_groups": [],
            "row_count": 0,
            "column_mapping": {},
            "warnings": [],
            "error": None,
        }

        try:
            if ext in (".xlsx", ".xlsm"):
                rows, headers, sheet_name = self._parse_xlsx(filepath)
                result["sheet_name"] = sheet_name
            elif ext == ".csv":
                rows, headers = self._parse_csv(filepath)
            else:
                result["status"] = "failed"
                result["error"] = f"Unsupported format: {ext}"
                return result

            if not rows:
                result["status"] = "failed"
                result["error"] = "No data rows found"
                return result

            result["row_count"] = len(rows)
            result["headers_found"] = headers

            # Map columns
            col_map = self._map_columns(headers)
            result["column_mapping"] = {k: v for k, v in col_map.items() if v}

            # Check if we have enough identity fields
            has_name = bool(col_map.get("app_name"))
            has_id = bool(col_map.get("app_id"))
            if not has_name and not has_id:
                result["status"] = "unidentifiable"
                result["warnings"].append(
                    "Cannot identify apps: no app_name or app_id column found. "
                    f"Headers found: {headers[:20]}"
                )
                return result

            # Group rows by app
            app_groups = self._group_by_app(rows, col_map)
            result["app_groups"] = app_groups
            result["detected_apps"] = [g["app_name"] for g in app_groups if g.get("app_name")]

            if len(app_groups) > 1:
                result["warnings"].append(
                    f"File contains {len(app_groups)} apps: "
                    f"{', '.join(result['detected_apps'])}"
                )

            if not result["detected_apps"]:
                result["status"] = "unidentifiable"
                result["warnings"].append("No apps could be identified from content")
            else:
                result["status"] = "parsed"

        except Exception as e:
            result["status"] = "failed"
            result["error"] = f"{type(e).__name__}: {e}"

        return result

    def _parse_csv(self, filepath: str) -> tuple[list[dict], list[str]]:
        """Parse CSV with automatic encoding detection and header finding."""
        for enc in ENCODINGS:
            try:
                with open(filepath, "r", encoding=enc, errors="replace") as f:
                    content = f.read()
                break
            except (UnicodeDecodeError, UnicodeError):
                continue
        else:
            raise ValueError(f"Cannot decode CSV with any encoding: {ENCODINGS}")

        reader = csv.DictReader(io.StringIO(content))
        headers = reader.fieldnames or []
        rows = [row for row in reader if any(v and str(v).strip() for v in row.values())]
        return rows, list(headers)

    def _parse_xlsx(self, filepath: str) -> tuple[list[dict], list[str], str]:
        """Parse XLSX — iterate all sheets, find the one with data."""
        import openpyxl

        wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)

        best_rows = []
        best_headers = []
        best_sheet = ""

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_iter = list(ws.iter_rows(values_only=True))
            if not rows_iter:
                continue

            # Find header row — first row with >2 non-None values
            header_row_idx = 0
            for i, row in enumerate(rows_iter):
                non_none = sum(1 for c in row if c is not None)
                if non_none >= 2:
                    header_row_idx = i
                    break

            if header_row_idx >= len(rows_iter):
                continue

            headers = [str(c).strip() if c is not None else f"col_{i}"
                      for i, c in enumerate(rows_iter[header_row_idx])]

            # Parse data rows
            rows = []
            for row in rows_iter[header_row_idx + 1:]:
                r = {}
                for i, h in enumerate(headers):
                    if i < len(row):
                        r[h] = row[i]
                if any(v is not None and str(v).strip() for v in r.values()):
                    rows.append(r)

            if len(rows) > len(best_rows):
                best_rows = rows
                best_headers = headers
                best_sheet = sheet_name

        wb.close()
        return best_rows, best_headers, best_sheet

    def _map_columns(self, headers: list[str]) -> dict:
        """Map actual column headers to canonical field names."""
        mapping = {}
        headers_lower = {h.lower().strip(): h for h in headers}

        for canonical, aliases in QIMAI_FIELD_ALIASES.items():
            for alias in aliases:
                alias_lower = alias.lower().strip()
                if alias_lower in headers_lower:
                    mapping[canonical] = headers_lower[alias_lower]
                    break
                # Partial match
                for h_lower, h_orig in headers_lower.items():
                    if alias_lower in h_lower or h_lower in alias_lower:
                        mapping[canonical] = h_orig
                        break
                if canonical in mapping:
                    break

        return mapping

    def _group_by_app(self, rows: list[dict], col_map: dict) -> list[dict]:
        """Group rows by app identity."""
        app_name_col = col_map.get("app_name")
        app_id_col = col_map.get("app_id")

        groups = {}  # key -> rows

        for row in rows:
            # Determine identity key
            name = str(row.get(app_name_col, "")).strip() if app_name_col else ""
            aid = str(row.get(app_id_col, "")).strip() if app_id_col else ""

            if aid and aid not in ("None", "", "0"):
                key = f"id:{aid}"
            elif name:
                key = f"name:{name}"
            else:
                key = "__unknown__"

            if key not in groups:
                groups[key] = []
            groups[key].append(row)

        app_groups = []
        for key, group_rows in groups.items():
            name = ""
            aid = None
            if key.startswith("id:"):
                aid = key[3:]
                # Try to find name from rows
                if app_name_col:
                    names = {str(r.get(app_name_col, "")).strip()
                            for r in group_rows if r.get(app_name_col)}
                    names.discard("")
                    names.discard("None")
                    if names:
                        name = sorted(names, key=len, reverse=True)[0]
            elif key.startswith("name:"):
                name = key[5:]
                if app_id_col:
                    ids = {str(r.get(app_id_col, "")).strip()
                          for r in group_rows if r.get(app_id_col)}
                    ids.discard("")
                    ids.discard("None")
                    if ids:
                        aid = sorted(ids, key=len, reverse=True)[0]
            else:
                name = "(unknown)"

            if not name:
                name = aid or "(unknown)"

            # Time range
            date_col = col_map.get("date")
            dates = []
            if date_col:
                for r in group_rows:
                    d = str(r.get(date_col, "")).strip()
                    if d and d not in ("None", ""):
                        dates.append(d)

            warnings = []
            if key == "__unknown__":
                warnings.append("App identity not determined from content")

            developer = ""
            dev_col = col_map.get("developer")
            if dev_col:
                devs = {str(r.get(dev_col, "")).strip() for r in group_rows if r.get(dev_col)}
                devs.discard("")
                devs.discard("None")
                if devs:
                    developer = sorted(devs, key=len, reverse=True)[0]

            # Detect platform
            platform = "ios"  # default Qimai
            plat_col = col_map.get("platform")
            if plat_col:
                plats = {str(r.get(plat_col, "")).strip().lower() for r in group_rows if r.get(plat_col)}
                if "android" in plats or "google_play" in plats:
                    platform = "android"
            # Heuristic: if app_id is numeric (iOS trackId), it's iOS
            if aid and aid.isdigit() and len(aid) >= 9:
                platform = "ios"

            app_groups.append({
                "app_name": name,
                "app_id": aid,
                "developer": developer,
                "platform": platform,
                "row_count": len(group_rows),
                "time_range": {
                    "start": min(dates) if dates else None,
                    "end": max(dates) if dates else None,
                },
                "warnings": warnings,
            })

        return app_groups


def build_qimai_manifest(run_id: str, inspection_results: list[dict],
                          runs_base: str = "runs") -> dict:
    """Build qimai_manifest.json from inspection results.

    Merges same-app data across multiple files.
    """
    manifest = {
        "run_id": run_id,
        "generated_at": datetime.now().isoformat(),
        "files": [],
        "apps": {},  # app_name -> merged info
        "total_files": len(inspection_results),
        "total_apps": 0,
        "total_rows": 0,
    }

    all_apps = {}  # app_name -> merged entry

    for result in inspection_results:
        file_entry = {
            "filename": result["filename"],
            "sha256": result.get("sha256", ""),
            "status": result["status"],
            "row_count": result.get("row_count", 0),
            "column_mapping": result.get("column_mapping", {}),
            "detected_apps": result.get("detected_apps", []),
            "warnings": result.get("warnings", []),
            "error": result.get("error"),
        }
        manifest["files"].append(file_entry)

        manifest["total_rows"] += result.get("row_count", 0)

        # Merge apps
        for group in result.get("app_groups", []):
            app_name = group.get("app_name", "")
            if not app_name or app_name == "(unknown)":
                continue

            if app_name not in all_apps:
                all_apps[app_name] = {
                    "app_name": app_name,
                    "app_ids": [],
                    "developers": [],
                    "platforms": [],
                    "total_rows": 0,
                    "source_files": [],
                    "time_range": {"start": None, "end": None},
                }

            merged = all_apps[app_name]
            if group.get("app_id") and group["app_id"] not in merged["app_ids"]:
                merged["app_ids"].append(group["app_id"])
            dev = group.get("developer", "")
            if dev and dev not in merged["developers"]:
                merged["developers"].append(dev)
            plat = group.get("platform", "")
            if plat and plat not in merged["platforms"]:
                merged["platforms"].append(plat)
            merged["total_rows"] += group.get("row_count", 0)
            merged["source_files"].append({
                "filename": result["filename"],
                "sha256": result.get("sha256", ""),
                "row_count": group.get("row_count", 0),
            })

            # Merge time ranges
            tr = group.get("time_range", {})
            if tr.get("start") and (not merged["time_range"]["start"] or tr["start"] < merged["time_range"]["start"]):
                merged["time_range"]["start"] = tr["start"]
            if tr.get("end") and (not merged["time_range"]["end"] or tr["end"] > merged["time_range"]["end"]):
                merged["time_range"]["end"] = tr["end"]

    manifest["apps"] = {k: v for k, v in sorted(all_apps.items())}
    manifest["total_apps"] = len(all_apps)

    # Persist
    run_dir = Path(runs_base) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = run_dir / "qimai_manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    return manifest
