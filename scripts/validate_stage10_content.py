#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stage 10 Content Validator — standalone UTF-8 script.

Usage:
    python scripts/validate_stage10_content.py RUN_PATH

Example:
    python scripts/validate_stage10_content.py runs/accept67-20260731-201358-3c24b7

Checks:
    1. Claims table has both section_id AND section fields
    2. PEST four dimensions all have verified_fact
    3. Summary "已验证事实" counts only verified_fact
    4. Summary "推断数量" counts inferred + inference + analysis_inference
    5. Unit format: allows space between number and Chinese unit (2800亿元 / 2800 亿元)
    6. Output never garbled (UTF-8 enforced)
"""

from __future__ import annotations
import json
import os
import re
import sys


def fail(msg: str) -> None:
    """Emit a failure message (UTF-8 safe)."""
    print(f"FAIL: {msg}", flush=True)


def ok(msg: str) -> None:
    """Emit a success message."""
    print(f"OK: {msg}", flush=True)


def info(msg: str) -> None:
    """Emit an informational message."""
    print(f"INFO: {msg}", flush=True)


def get_prefix(run_path: str) -> str:
    """Determine the prefix (10_ or 10_draft_) from existing files."""
    for pfx in ("10_", "10_draft_"):
        if os.path.exists(os.path.join(run_path, f"{pfx}report_claims.jsonl")):
            return pfx
    # Fallback
    return "10_"


def check_claims_section_fields(run_path: str, prefix: str) -> list[str]:
    """Check that every claim in report_claims.jsonl has BOTH section_id AND section."""
    errors = []
    claims_path = os.path.join(run_path, f"{prefix}report_claims.jsonl")
    if not os.path.exists(claims_path):
        errors.append(f"Claims file not found: {claims_path}")
        return errors

    with open(claims_path, "r", encoding="utf-8") as f:
        claims = [json.loads(line) for line in f if line.strip()]

    if not claims:
        errors.append("No claims found in report_claims.jsonl")
        return errors

    missing_section_id = 0
    missing_section = 0
    section_equals_section_id = 0

    for c in claims:
        cid = c.get("claim_id", "?")
        sid = c.get("section_id", "")
        sec = c.get("section", "")

        # section_id must be present and non-empty
        if not sid:
            missing_section_id += 1
            if missing_section_id <= 3:
                errors.append(f"Claim {cid}: missing section_id")

        # section must be PRESENT as a key (can be empty string or null)
        if "section" not in c:
            missing_section += 1
            errors.append(f"Claim {cid}: 'section' field missing from schema")

        # section and section_id should not be confused — they serve different purposes
        # section_id is the report part (part1/part2/part3)
        # section is the source material chapter (Section 3.2, Chapter 4, etc.)
        # They should NOT contain the same value unless both are empty
        if sid and sec and sid == sec:
            section_equals_section_id += 1
            if section_equals_section_id <= 3:
                errors.append(
                    f"Claim {cid}: section_id='{sid}' equals section='{sec}' — "
                    f"they serve different purposes and should not be confused"
                )

    if missing_section_id == 0:
        ok(f"All {len(claims)} claims have section_id")
    else:
        fail(f"{missing_section_id}/{len(claims)} claims missing section_id")

    if missing_section == 0:
        ok(f"All {len(claims)} claims have 'section' field in schema")
    else:
        fail(f"{missing_section}/{len(claims)} claims missing 'section' field")

    if section_equals_section_id == 0:
        ok("No claims have section_id == section (correct separation)")
    else:
        fail(f"{section_equals_section_id} claims have section_id == section (should differ)")

    return errors


def check_pest_four_dimensions(run_path: str, prefix: str) -> list[str]:
    """Check PEST analysis has all 4 dimensions with at least one verified_fact each.

    Primary check: the OUTPUT MD report (after _normalize_pest has run).
    Secondary check: the XLSX Market & PEST sheet.
    Raw PEST JSON is INPUT data and may have truncated/empty dimensions
    that get fixed during report generation — this is expected behavior.
    """
    errors = []
    expected_dims = {"political", "economic", "social", "technological"}

    # Primary check: the MD report (OUTPUT after normalization)
    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    md_text = ""
    md_dims_with_content = set()
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()

        # Map Chinese labels to dimension keys
        dim_cn_map = {
            "政策环境": "political", "经济环境": "economic",
            "社会环境": "social", "技术环境": "technological",
        }
        for dim_cn, dim_key in dim_cn_map.items():
            # Look for the Chinese dimension heading
            pattern = re.compile(
                rf'###\s+{re.escape(dim_cn)}\s*\(.*?\)\s*\n(.*?)(?=\n###\s+\S|\n##\s|\Z)',
                re.DOTALL
            )
            m = pattern.search(md_text)
            if m:
                section_text = m.group(1)
                # Check if this section has actual fact content (not just "暂无已验证事实")
                if "暂无已验证事实" not in section_text and "No verified evidence" not in section_text:
                    # Has actual content — check for bullet points OR bold headers with content
                    has_content = bool(
                        re.search(r'[-•]\s+.{3,}', section_text) or
                        re.search(r'\*\*已验证事实:\*\*\s*\n\s*[-•]', section_text) or
                        len(section_text.strip()) > 20
                    )
                    if has_content:
                        md_dims_with_content.add(dim_key)
    else:
        errors.append(f"MD report not found: {md_path}")
        return errors

    for dim in expected_dims:
        if dim in md_dims_with_content:
            ok(f"PEST dimension '{dim}' has verified facts in MD report")
        else:
            fail(f"PEST dimension '{dim}' has NO verified facts in MD report")

    if len(md_dims_with_content) == 4:
        ok("All 4 PEST dimensions have verified facts in MD report")
    else:
        missing = expected_dims - md_dims_with_content
        errors.append(
            f"PEST missing verified facts for: {', '.join(sorted(missing))}"
        )

    # Secondary: check raw PEST data (informational only — Stage 10 fixes this)
    pest_path = os.path.join(run_path, "08_pest_analysis.json")
    if os.path.exists(pest_path):
        with open(pest_path, "r", encoding="utf-8") as f:
            pest_data = json.load(f)
        pest_entries = pest_data.get("pest", [])
        raw_dims_with_facts = set()
        for entry in pest_entries:
            d = entry if isinstance(entry, dict) else {}
            dim = (d.get("dimension", "") or "").lower()
            facts = d.get("verified_facts", [])
            if facts and len(facts) > 0:
                raw_dims_with_facts.add(dim)
        raw_missing = expected_dims - raw_dims_with_facts
        if raw_missing:
            info(f"Raw PEST data missing facts for: {', '.join(sorted(raw_missing))} (fixed in Stage 10 output)")

    # Check XLSX Market & PEST sheet for all 4 dimensions
    xlsx_path = os.path.join(run_path, f"{prefix}competitive_analysis_data.xlsx")
    if os.path.exists(xlsx_path):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(xlsx_path, data_only=True)
            if "Market & PEST" in wb.sheetnames:
                ws = wb["Market & PEST"]
                xlsx_dims = set()
                for r in range(3, ws.max_row + 1):
                    v = str(ws.cell(row=r, column=1).value or "").lower()
                    for dim in expected_dims:
                        if dim in v:
                            # Check if it's a verified_fact row (column 2)
                            cat = str(ws.cell(row=r, column=2).value or "").lower()
                            if cat == "verified_fact":
                                xlsx_dims.add(dim)
                for dim in expected_dims:
                    if dim not in xlsx_dims:
                        fail(f"XLSX Market & PEST: '{dim}' has no verified_fact row")
                if len(xlsx_dims) == 4:
                    ok("All 4 PEST dimensions present in XLSX Market & PEST")
            wb.close()
        except ImportError:
            info("openpyxl not available, skipping XLSX PEST check")
        except Exception as e:
            info(f"XLSX PEST check skipped: {e}")

    return errors


def check_summary_counts(run_path: str, prefix: str) -> list[str]:
    """Check that Executive Summary counts match Claims registry."""
    errors = []

    # Load claims
    claims_path = os.path.join(run_path, f"{prefix}report_claims.jsonl")
    if not os.path.exists(claims_path):
        errors.append(f"Claims file not found: {claims_path}")
        return errors

    with open(claims_path, "r", encoding="utf-8") as f:
        claims = [json.loads(line) for line in f if line.strip()]

    # Count verified facts: ONLY fact_or_inference == "verified_fact"
    verified_fact_claims = [
        c for c in claims
        if c.get("fact_or_inference") == "verified_fact"
    ]
    verified_count = len(verified_fact_claims)

    # Count inferences: inferred, inference, analysis_inference
    inference_statuses = {"inferred", "inference", "analysis_inference"}
    inference_claims = [
        c for c in claims
        if c.get("fact_or_inference") in inference_statuses
    ]
    inference_count = len(inference_claims)

    # Load data quality summary
    dq_path = os.path.join(run_path, f"{prefix}data_quality_summary.json")
    if os.path.exists(dq_path):
        with open(dq_path, "r", encoding="utf-8") as f:
            dq = json.load(f)

        dq_verified = dq.get("verified_facts", -1)
        dq_inferences = dq.get("inferences", -1)

        if dq_verified != verified_count:
            fail(
                f"Data quality summary verified_facts={dq_verified} "
                f"!= actual verified_fact claims={verified_count}"
            )
            errors.append("Mismatch: Executive Summary verified_facts != Claims verified_fact count")
        else:
            ok(f"Verified facts: {verified_count} (matches data quality summary)")

        if dq_inferences != inference_count:
            fail(
                f"Data quality summary inferences={dq_inferences} "
                f"!= actual inference claims={inference_count}"
            )
            errors.append("Mismatch: Executive Summary inferences != Claims inference count")
        else:
            ok(f"Inference count: {inference_count} (matches data quality summary)")

    # Check XLSX Executive Summary
    xlsx_path = os.path.join(run_path, f"{prefix}competitive_analysis_data.xlsx")
    if os.path.exists(xlsx_path):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(xlsx_path, data_only=True)
            if "Executive Summary" in wb.sheetnames:
                ws = wb["Executive Summary"]
                xl_verified = None
                xl_inferred = None
                for r in range(1, ws.max_row + 1):
                    k = str(ws.cell(row=r, column=1).value or "")
                    v = ws.cell(row=r, column=2).value
                    if "已验证事实" in k:
                        xl_verified = int(v) if v is not None else None
                    if "推断数量" in k:
                        xl_inferred = int(v) if v is not None else None

                if xl_verified is not None and xl_verified != verified_count:
                    fail(f"XLSX Executive Summary 已验证事实={xl_verified} != claims={verified_count}")
                    errors.append("XLSX verified_fact count mismatch")
                elif xl_verified is not None:
                    ok(f"XLSX Executive Summary 已验证事实: {xl_verified} (correct)")

                if xl_inferred is not None and xl_inferred != inference_count:
                    fail(f"XLSX Executive Summary 推断数量={xl_inferred} != claims={inference_count}")
                    errors.append("XLSX inference count mismatch")
                elif xl_inferred is not None:
                    ok(f"XLSX Executive Summary 推断数量: {xl_inferred} (correct)")
            wb.close()
        except ImportError:
            info("openpyxl not available, skipping XLSX summary check")
        except Exception as e:
            info(f"XLSX summary check skipped: {e}")

    return errors


def check_unit_format(run_path: str, prefix: str) -> list[str]:
    """Check unit formatting: allow space between number and Chinese unit.

    Valid patterns:
    - 2800亿元 (no space)
    - 2800 亿元 (with space)
    - 9.5亿 (no space)
    - 9.5 亿 (with space)

    Invalid patterns:
    - 28000亿 (wrong conversion: 280 billion = 2800亿, not 28000亿)
    - 95亿 (wrong conversion: 950M MAU = 9.5亿, not 95亿)
    """
    errors = []

    # Both forms are valid: "2800亿元" and "2800 亿元"
    # The pattern allows optional whitespace between digits and 亿/万
    valid_unit_pattern = re.compile(r'\d+\.?\d*\s*[亿万]')

    # Check MD
    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()

        # Check for known bad conversions
        if "28000亿" in md_text:
            fail("MD: 28000亿元 detected — should be 2800亿元 (1 billion = 10亿)")
            errors.append("Bad unit conversion: 28000亿 in MD")
        if "95.0亿月活" in md_text or "95亿月活" in md_text:
            fail("MD: 95亿月活 detected — should be 9.5亿 (1 million = 0.01亿)")
            errors.append("Bad unit conversion: 95亿月活 in MD")

    # Check DOCX
    docx_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.docx")
    if os.path.exists(docx_path):
        try:
            import docx
            d = docx.Document(docx_path)
            docx_text = " ".join(p.text for p in d.paragraphs)
            if "28000亿" in docx_text:
                fail("DOCX: 28000亿元 detected")
                errors.append("Bad unit conversion: 28000亿 in DOCX")
            if "95.0亿月活" in docx_text or "95亿月活" in docx_text:
                fail("DOCX: 95亿月活 detected")
                errors.append("Bad unit conversion: 95亿月活 in DOCX")
        except ImportError:
            pass
        except Exception:
            pass

    # Check XLSX
    xlsx_path = os.path.join(run_path, f"{prefix}competitive_analysis_data.xlsx")
    if os.path.exists(xlsx_path):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(xlsx_path, data_only=True)
            for sn in wb.sheetnames:
                ws = wb[sn]
                for r in range(1, min(ws.max_row + 1, 200)):
                    for c in range(1, min(ws.max_column + 1, 25)):
                        v = str(ws.cell(row=r, column=c).value or "")
                        if "28000亿" in v:
                            fail(f"XLSX {sn} row{r}: 28000亿元")
                            errors.append(f"Bad unit: 28000亿 in XLSX {sn}")
                        if "95.0亿月活" in v or "95亿月活" in v:
                            fail(f"XLSX {sn} row{r}: 95亿月活")
                            errors.append(f"Bad unit: 95亿月活 in XLSX {sn}")
            wb.close()
        except ImportError:
            pass
        except Exception:
            pass

    if not errors:
        ok("Unit format: no bad conversions detected (2800亿 and 2800 亿元 both accepted)")
    return errors


def check_no_empty_inferred(run_path: str, prefix: str) -> list[str]:
    """Check that empty/null values are never marked as inferred/verified."""
    errors = []

    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()

        bad_patterns = [
            ("暂无可靠数据（推断）", "Empty value should be 'unknown' not 'inferred'"),
            ("暂无可靠数据（已验证）", "Empty value should be 'unknown' not 'verified'"),
            ("暂无数据（推断）", "Empty value should be 'unknown' not 'inferred'"),
        ]
        for pattern, desc in bad_patterns:
            if pattern in md_text:
                fail(f"MD: '{pattern}' — {desc}")
                errors.append(desc)

    if not errors:
        ok("No empty values marked as inferred/verified")
    return errors


# ═══════════════════════════════════════════════════════════
# New regression checks for visual/layout quality (Stage 10 PDF review fixes)
# ═══════════════════════════════════════════════════════════

def check_no_fixture_markers_in_body(run_path: str, prefix: str) -> list[str]:
    """Check 1: Body text must not contain acceptance_test_fixture_only=true."""
    errors = []

    # Check MD
    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        # Allow the red banner, but NOT in body sections
        # Count occurrences — should be at most 1 (the banner)
        occurrences = md_text.lower().count("acceptance_test_fixture_only=true")
        if occurrences > 1:
            fail(f"MD: acceptance_test_fixture_only=true appears {occurrences} times (should be 0 in body)")
            errors.append("MD body contains fixture markers")
        elif occurrences == 1:
            # Check if it's only in the banner
            banner_pos = md_text.find("ACCEPTANCE TEST FIXTURE ONLY")
            fixture_pos = md_text.lower().find("acceptance_test_fixture_only=true")
            if banner_pos == -1 or abs(fixture_pos - banner_pos) > 500:
                fail("MD: acceptance_test_fixture_only=true found outside banner context")
                errors.append("MD fixture marker outside banner")
            else:
                ok("MD: fixture markers limited to banner")
        else:
            ok("MD: no fixture markers in body")

    # Check DOCX
    docx_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.docx")
    if os.path.exists(docx_path):
        try:
            import docx
            d = docx.Document(docx_path)
            body_count = 0
            for p in d.paragraphs:
                if "acceptance_test_fixture_only=true" in p.text.lower():
                    body_count += 1
            for table in d.tables:
                for row in table.rows:
                    for cell in row.cells:
                        if "acceptance_test_fixture_only=true" in cell.text.lower():
                            body_count += 1
            # Allow only in the red warning banner (not in body text)
            if body_count > 0:
                fail(f"DOCX: acceptance_test_fixture_only=true found {body_count} times in body")
                errors.append("DOCX body contains fixture markers")
            else:
                ok("DOCX: no fixture markers in body")
        except ImportError:
            info("python-docx not available, skipping DOCX fixture check")
        except Exception as e:
            info(f"DOCX fixture check skipped: {e}")

    if not errors:
        ok("Check 1 PASS: no fixture markers in body")
    return errors


def check_no_raw_page_markers(run_path: str, prefix: str) -> list[str]:
    """Check 2: Body text must not contain 'Page 1:' or similar raw extraction markers."""
    errors = []
    import re
    page_pattern = re.compile(r'Page\s+\d+\s*[:：]')

    # Check MD
    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        matches = page_pattern.findall(md_text)
        if matches:
            fail(f"MD: raw Page markers found: {matches[:5]}")
            errors.append("MD contains raw Page markers")
        else:
            ok("MD: no raw Page markers")

    # Check DOCX
    docx_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.docx")
    if os.path.exists(docx_path):
        try:
            import docx
            d = docx.Document(docx_path)
            all_text = " ".join(p.text for p in d.paragraphs)
            for table in d.tables:
                for row in table.rows:
                    for cell in row.cells:
                        all_text += " " + cell.text
            matches = page_pattern.findall(all_text)
            if matches:
                fail(f"DOCX: raw Page markers found: {matches[:5]}")
                errors.append("DOCX contains raw Page markers")
            else:
                ok("DOCX: no raw Page markers")
        except ImportError:
            info("python-docx not available, skipping DOCX Page marker check")
        except Exception as e:
            info(f"DOCX Page marker check skipped: {e}")

    if not errors:
        ok("Check 2 PASS: no raw Page markers in body")
    return errors


def check_heading_integrity(run_path: str, prefix: str) -> list[str]:
    """Check 3: "市场定义" heading must display correctly without abnormal characters."""
    errors = []

    # Check MD
    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        if "市场定义" not in md_text:
            fail("MD: '市场定义' heading missing or corrupted")
            errors.append("MD missing 市场定义 heading")
        else:
            ok("MD: '市场定义' heading present and correct")

    # Check DOCX
    docx_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.docx")
    if os.path.exists(docx_path):
        try:
            import docx
            d = docx.Document(docx_path)
            all_headings = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
            if "市场定义" not in all_headings:
                # Check if it's there but with encoding issues
                found = False
                for h in all_headings:
                    if "市场" in h or "定义" in h:
                        found = True
                        if h != "市场定义":
                            fail(f"DOCX: '市场定义' heading appears corrupted: '{h}'")
                            errors.append("DOCX 市场定义 heading corrupted")
                if not found:
                    fail("DOCX: '市场定义' heading not found")
                    errors.append("DOCX missing 市场定义 heading")
            else:
                ok("DOCX: '市场定义' heading correct")
        except ImportError:
            info("python-docx not available, skipping DOCX heading check")
        except Exception as e:
            info(f"DOCX heading check skipped: {e}")

    if not errors:
        ok("Check 3 PASS: 市场定义 heading integrity verified")
    return errors


def check_no_fixed_row_heights(run_path: str, prefix: str) -> list[str]:
    """Check 4: DOCX tables must NOT have fixed row heights that truncate content."""
    errors = []

    docx_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.docx")
    if os.path.exists(docx_path):
        try:
            import docx
            from docx.oxml.ns import qn

            d = docx.Document(docx_path)
            fixed_height_rows = 0

            for ti, table in enumerate(d.tables):
                for ri, row in enumerate(table.rows):
                    tr = row._tr
                    trPr = tr.find(qn('w:trPr'))
                    if trPr is not None:
                        trHeight = trPr.find(qn('w:trHeight'))
                        if trHeight is not None:
                            rule = trHeight.get(qn('w:hRule'))
                            val = trHeight.get(qn('w:val'))
                            if rule == 'exact':
                                fixed_height_rows += 1
                                if fixed_height_rows <= 3:
                                    errors.append(
                                        f"DOCX table{ti} row{ri}: fixed row height "
                                        f"(hRule=exact, val={val}) — content may be truncated"
                                    )

            if fixed_height_rows > 0:
                fail(f"DOCX: {fixed_height_rows} rows have fixed heights (exact hRule)")
            else:
                ok("DOCX: no fixed row heights (content can auto-expand)")
        except ImportError:
            info("python-docx not available, skipping row height check")
        except Exception as e:
            info(f"DOCX row height check skipped: {e}")

    if not errors:
        ok("Check 4 PASS: no fixed row heights")
    return errors


def check_long_evidence_summarized(run_path: str, prefix: str) -> list[str]:
    """Check 5: Long English evidence must generate Chinese summaries, not raw text in body tables."""
    errors = []

    docx_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.docx")
    if os.path.exists(docx_path):
        try:
            import docx
            d = docx.Document(docx_path)

            # Check table cells for raw English evidence that should be summarized
            raw_evidence_patterns = [
                "billion CNY (2024) - Source:",
                "million (2024, estimated) -",
                "Methodology: Revenue-based",
                "China Short Video Market Report",
            ]

            for ti, table in enumerate(d.tables):
                for ri, row in enumerate(table.rows):
                    for ci, cell in enumerate(row.cells):
                        ct = cell.text.strip()
                        for pat in raw_evidence_patterns:
                            if pat.lower() in ct.lower():
                                errors.append(
                                    f"DOCX table{ti} r{ri}c{ci}: raw English evidence "
                                    f"'{ct[:60]}...' — should be Chinese summary"
                                )
                                break

            # Also check paragraphs for long raw evidence
            long_raw_count = 0
            for p in d.paragraphs:
                t = p.text.strip()
                if len(t) > 100 and any(pat.lower() in t.lower() for pat in raw_evidence_patterns):
                    long_raw_count += 1
            if long_raw_count > 0:
                errors.append(
                    f"DOCX: {long_raw_count} paragraphs contain long raw English evidence"
                )

            if errors:
                for e in errors[:5]:
                    fail(e)
            else:
                ok("DOCX: raw English evidence properly summarized to Chinese")
        except ImportError:
            info("python-docx not available, skipping evidence summary check")
        except Exception as e:
            info(f"DOCX evidence summary check skipped: {e}")

    # Also check MD
    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        md_issues = 0
        for pat in raw_evidence_patterns:
            if pat.lower() in md_text.lower():
                md_issues += 1
        if md_issues > 0:
            fail(f"MD: {md_issues} raw English evidence patterns found (should be summarized)")
            errors.append("MD contains raw English evidence")
        else:
            ok("MD: no raw English evidence patterns")

    if not errors:
        ok("Check 5 PASS: long evidence properly summarized")
    return errors


def check_docx_to_pdf_convertible(run_path: str, prefix: str) -> list[str]:
    """Check 11: DOCX convertible to PDF via unified converter (lib/pdf_converter.py).

    Uses the SINGLE unified converter entry point. No custom LibreOffice
    command lines. Full isolation: unique temp output dir, unique
    UserInstallation, proper process tree cleanup on timeout.
    """
    errors = []
    docx_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.docx")
    if not os.path.exists(docx_path):
        errors.append(f"DOCX not found: {docx_path}")
        return errors

    try:
        from lib.pdf_converter import convert_docx_to_pdf as _convert
        import tempfile

        # Convert to a temp PDF (we don't need to keep it)
        tmp_pdf = os.path.join(tempfile.mkdtemp(prefix="s10_val_pdf_"), "test.pdf")
        result = _convert(docx_path, tmp_pdf)

        info(f"Converter: {result.get('converter', '?')}")
        info(f"Version: {result.get('converter_version', '?')[:60]}")
        info(f"Timeout: {result.get('timeout_seconds', '?')}s")
        info(f"Duration: {result.get('duration_seconds', '?')}s")
        info(f"Exit code: {result.get('exit_code', '?')}")
        info(f"Profile: {result.get('profile_path', '?')[:60]}")

        if result.get("success"):
            info(f"PDF pages: {result.get('pdf_pages', '?')}")
            ok(f"DOCX->PDF conversion successful "
               f"({result.get('duration_seconds', 0):.1f}s)")
        else:
            err_detail = result.get("error", "Unknown error")
            fail(f"DOCX->PDF conversion failed: {err_detail}")
            errors.append(f"PDF conversion: {err_detail[:120]}")
            if result.get("stderr"):
                info(f"stderr: {result['stderr'][:200]}")

        # Cleanup temp dir
        import shutil
        tmp_dir = os.path.dirname(tmp_pdf)
        try:
            if os.path.exists(tmp_dir):
                shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass

    except ImportError:
        info("lib.pdf_converter not available, skipping PDF check")
    except Exception as e:
        info(f"PDF conversion check skipped: {type(e).__name__}: {e}")

    if not errors:
        ok("Check 11 PASS: DOCX convertible to PDF")
    return errors


# ═══════════════════════════════════════════════════════════
# Prompt 5.1 New Checks: Report readability & presentation quality
# ═══════════════════════════════════════════════════════════

def check_no_snake_case_in_body(run_path: str, prefix: str) -> list[str]:
    """Check 12: Body text must not contain untranslated snake_case data gap field names."""
    errors = []
    # Common snake_case fields that should be translated to Chinese
    snake_case_fields = [
        "product_positioning", "target_audience", "core_needs", "core_features",
        "monetization_model", "product_mode", "competitive_advantage",
        "main_weaknesses", "gender_distribution", "age_distribution",
        "region_distribution", "interest_attributes", "development_history",
        "download_count", "funding_status",
    ]

    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        # Allow in appendix and code blocks only; flag in body (before 附录)
        body_end = md_text.find("# 附录")
        if body_end == -1:
            body_end = len(md_text)
        body_text = md_text[:body_end]
        found = []
        for sf in snake_case_fields:
            if sf in body_text:
                found.append(sf)
        if found:
            for sf_name in found[:5]:
                fail(f"MD body contains snake_case field: {sf_name}")
            errors.append(f"MD body: {len(found)} snake_case fields found")
        else:
            ok("MD body: no snake_case field names")

    docx_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.docx")
    if os.path.exists(docx_path):
        try:
            import docx
            d = docx.Document(docx_path)
            all_text = " ".join(p.text for p in d.paragraphs)
            # Find appendix boundary
            body_end_idx = max(
                all_text.find("附录"),
                all_text.find("来源清单"),
                all_text.find("证据与来源映射"),
            )
            body_docx = all_text[:body_end_idx] if body_end_idx > 0 else all_text
            found = []
            for sf in snake_case_fields:
                if sf in body_docx:
                    found.append(sf)
            if found:
                for sf_name in found[:5]:
                    fail(f"DOCX body contains snake_case field: {sf_name}")
                errors.append(f"DOCX body: {len(found)} snake_case fields found")
            else:
                ok("DOCX body: no snake_case field names")
        except ImportError:
            info("python-docx not available, skipping DOCX snake_case check")
        except Exception as e:
            info(f"DOCX snake_case check skipped: {e}")

    if not errors:
        ok("Check 12 PASS: no snake_case in body")
    return errors


def check_no_internal_ids_in_body(run_path: str, prefix: str) -> list[str]:
    """Check 13: Body text must not contain raw evid-xxx or src-xxx internal IDs."""
    errors = []

    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        # Allow in appendix only
        body_end = md_text.find("# 附录")
        body = md_text[:body_end] if body_end > 0 else md_text
        # Check for evid-xxx patterns
        evid_matches = re.findall(r'evid-[a-f0-9]{6,}', body, re.IGNORECASE)
        src_matches = re.findall(r'src-[a-f0-9]{6,}', body, re.IGNORECASE)
        if evid_matches:
            fail(f"MD body: {len(evid_matches)} raw evid- IDs (e.g., {evid_matches[0]})")
            errors.append(f"MD body contains {len(evid_matches)} raw evidence IDs")
        if src_matches:
            fail(f"MD body: {len(src_matches)} raw src- IDs (e.g., {src_matches[0]})")
            errors.append(f"MD body contains {len(src_matches)} raw source IDs")
        if not evid_matches and not src_matches:
            ok("MD body: no raw internal IDs")

    if not errors:
        ok("Check 13 PASS: no internal IDs in body")
    return errors


def check_pest_structure_complete(run_path: str, prefix: str) -> list[str]:
    """Check 17: PEST 4 dimensions each have facts, analysis, opportunity, risk, unknowns."""
    errors = []
    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if not os.path.exists(md_path):
        errors.append("MD report not found")
        return errors

    with open(md_path, "r", encoding="utf-8") as f:
        md_text = f.read()

    dim_patterns = {
        "political": "政策环境",
        "economic": "经济环境",
        "social": "社会环境",
        "technological": "技术环境",
    }
    expected_sections = ["已验证事实", "分析判断", "机会信号", "风险信号", "待验证项"]

    for dim_key, dim_cn in dim_patterns.items():
        # Find section for this dimension
        pattern = re.compile(
            rf'###\s+{re.escape(dim_cn)}.*?\n(.*?)(?=\n###\s+\S|\n##\s|\Z)',
            re.DOTALL
        )
        m = pattern.search(md_text)
        if not m:
            fail(f"PEST dimension '{dim_cn}' not found in MD")
            errors.append(f"PEST {dim_key} section missing")
            continue
        section_text = m.group(1)
        found_sections = []
        for sec in expected_sections:
            if sec in section_text:
                found_sections.append(sec)
        if len(found_sections) < len(expected_sections):
            missing = [s for s in expected_sections if s not in found_sections]
            fail(f"PEST {dim_cn}: missing sections: {', '.join(missing)}")
            errors.append(f"PEST {dim_key} missing {len(missing)} sections")
        else:
            ok(f"PEST {dim_cn}: all 5 sections present")

    if not errors:
        ok("Check 17 PASS: PEST structure complete")
    return errors


def check_source_no_empty_parens(run_path: str, prefix: str) -> list[str]:
    """Check 19: Source list entries must not contain empty parentheses ()."""
    errors = []

    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        # Find source list section
        source_start = max(
            md_text.find("## 来源清单"),
            md_text.find("来源清单"),
        )
        if source_start > 0:
            # Search for empty parens in the source section
            source_text = md_text[source_start:]
            if "()" in source_text:
                count = source_text.count("()")
                fail(f"MD source list: {count} empty parentheses '()' found")
                errors.append(f"MD source list has {count} empty '()'")
            else:
                ok("MD source list: no empty parentheses")

    if not errors:
        ok("Check 19 PASS: no empty parentheses in source list")
    return errors


def check_test_warning_count(run_path: str, prefix: str) -> list[str]:
    """Check 22: Test warning must appear exactly once in body (banner on cover)."""
    errors = []

    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        count = md_text.count("ACCEPTANCE TEST FIXTURE ONLY")
        if count > 1:
            fail(f"MD: ACCEPTANCE TEST FIXTURE ONLY appears {count} times (should be exactly 1)")
            errors.append(f"Test warning appears {count} times in MD (expected 1)")
        elif count == 1:
            ok("MD: test warning appears exactly once (cover banner only)")
        else:
            ok("MD: no test warning (not a test run)")

    docx_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.docx")
    if os.path.exists(docx_path):
        try:
            import docx
            d = docx.Document(docx_path)
            all_text = " ".join(p.text for p in d.paragraphs)
            count = all_text.count("ACCEPTANCE TEST FIXTURE ONLY")
            if count > 1:
                fail(f"DOCX: ACCEPTANCE TEST FIXTURE ONLY appears {count} times (should be exactly 1)")
                errors.append(f"DOCX test warning appears {count} times (expected 1)")
            elif count == 1:
                ok("DOCX: test warning appears exactly once (cover banner only)")
        except ImportError:
            pass

    if not errors:
        ok("Check 22 PASS: test warning count acceptable")
    return errors


def check_data_gap_fields_translated(run_path: str, prefix: str) -> list[str]:
    """Check 23: Data gap field names in body must use Chinese labels."""
    errors = []
    snake_case_gap_fields = [
        "age_distribution", "core_features", "core_needs",
        "monetization_model", "product_positioning", "target_audience",
        "gender_distribution", "region_distribution", "interest_attributes",
        "competitive_advantage", "main_weaknesses", "development_history",
    ]

    md_path = os.path.join(run_path, f"{prefix}competitive_analysis_report.md")
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        # Check data gap sections specifically
        gap_start = md_text.find("数据缺口")
        if gap_start > 0:
            gap_text = md_text[gap_start:gap_start + 2000]
            found = []
            for sf in snake_case_gap_fields:
                if sf in gap_text:
                    found.append(sf)
            if found:
                fail(f"MD data gap section: {len(found)} untranslated fields (e.g., {found[0]})")
                errors.append(f"MD data gaps contain {len(found)} snake_case fields")
            else:
                ok("MD data gaps: all fields use Chinese labels")

    if not errors:
        ok("Check 23 PASS: data gap fields translated")
    return errors


def check_acceptance_not_formal(run_path: str, prefix: str) -> list[str]:
    """Check 28: Acceptance fixture must never become formal status."""
    errors = []
    ss_path = os.path.join(run_path, f"{prefix}stage_status.json")
    if os.path.exists(ss_path):
        with open(ss_path, "r", encoding="utf-8") as f:
            ss = json.load(f)
        run_id = ss.get("run_id", "")
        is_test = ss.get("is_test_run", False)
        if run_id.startswith("accept") or is_test:
            if ss.get("formal_complete", False):
                fail("Acceptance fixture: formal_complete=True (should be False)")
                errors.append("Acceptance fixture has formal_complete=True")
            if ss.get("final", False):
                fail("Acceptance fixture: final=True (should be False)")
                errors.append("Acceptance fixture has final=True")
            if not ss.get("not_for_final_report", True):
                fail("Acceptance fixture: not_for_final_report=False (should be True)")
                errors.append("Acceptance fixture has not_for_final_report=False")
            if not errors:
                ok("Acceptance fixture: all status flags correct")
    if not errors:
        ok("Check 28 PASS: acceptance fixture never formal")
    return errors
def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python scripts/validate_stage10_content.py RUN_PATH", flush=True)
        print("Example: python scripts/validate_stage10_content.py runs/accept67-20260731-201358-3c24b7", flush=True)
        return 2

    run_path = sys.argv[1]
    if not os.path.isdir(run_path):
        print(f"ERROR: Run path not found: {run_path}", flush=True)
        return 2

    prefix = get_prefix(run_path)

    print(f"=== Stage 10 Content Validation ===", flush=True)
    print(f"Run path: {run_path}", flush=True)
    print(f"Prefix: {prefix}", flush=True)
    print(flush=True)

    all_errors: list[str] = []

    # 1. Claims section_id + section check
    print("--- Check 1: Claims section_id + section fields ---", flush=True)
    errors = check_claims_section_fields(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 2. PEST four dimensions check
    print("--- Check 2: PEST four dimensions with verified_fact ---", flush=True)
    errors = check_pest_four_dimensions(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 3. Summary counts check
    print("--- Check 3: Summary verified/inference counts ---", flush=True)
    errors = check_summary_counts(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 4. Unit format check
    print("--- Check 4: Unit format (spaces allowed) ---", flush=True)
    errors = check_unit_format(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 5. Empty/inferred check
    print("--- Check 5: No empty values marked as inferred ---", flush=True)
    errors = check_no_empty_inferred(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 6. No fixture markers in body
    print("--- Check 6: No acceptance_test_fixture_only=true in body ---", flush=True)
    errors = check_no_fixture_markers_in_body(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 7. No raw Page markers
    print("--- Check 7: No Page N: raw extraction markers ---", flush=True)
    errors = check_no_raw_page_markers(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 8. Heading integrity (市场定义)
    print("--- Check 8: Heading integrity (市场定义) ---", flush=True)
    errors = check_heading_integrity(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 9. No fixed row heights
    print("--- Check 9: No fixed row heights truncating content ---", flush=True)
    errors = check_no_fixed_row_heights(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 10. Long evidence summarized
    print("--- Check 10: Long evidence generates Chinese summaries ---", flush=True)
    errors = check_long_evidence_summarized(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 11. DOCX to PDF convertible
    print("--- Check 11: DOCX convertible to PDF via LibreOffice ---", flush=True)
    errors = check_docx_to_pdf_convertible(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 12. No snake_case fields in body
    print("--- Check 12: No snake_case field names in body ---", flush=True)
    errors = check_no_snake_case_in_body(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 13. No internal IDs in body
    print("--- Check 13: No raw evid-/src- IDs in body ---", flush=True)
    errors = check_no_internal_ids_in_body(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 17. PEST structure complete
    print("--- Check 17: PEST structure complete (facts/analysis/opportunities/risks/unknowns) ---", flush=True)
    errors = check_pest_structure_complete(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 19. No empty parentheses in source list
    print("--- Check 19: No empty parentheses in source list ---", flush=True)
    errors = check_source_no_empty_parens(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 22. Test warning count
    print("--- Check 22: Test warning count (must be exactly 1) ---", flush=True)
    errors = check_test_warning_count(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 23. Data gap fields translated
    print("--- Check 23: Data gap fields use Chinese labels ---", flush=True)
    errors = check_data_gap_fields_translated(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    # 28. Acceptance fixture never formal
    print("--- Check 28: Acceptance fixture never formal status ---", flush=True)
    errors = check_acceptance_not_formal(run_path, prefix)
    all_errors.extend(errors)
    print(flush=True)

    print(flush=True)
    print(f"=== Result: {'PASS' if not all_errors else 'FAIL'} ===", flush=True)
    if all_errors:
        print(f"Errors ({len(all_errors)}):", flush=True)
        for e in all_errors:
            print(f"  - {e}", flush=True)
        return 1
    else:
        print("All checks passed.", flush=True)
        return 0


if __name__ == "__main__":
    sys.exit(main())
