"""
Competitor review service — shared between CLI and API.

Extracted from cli.py:_handle_apply_review to avoid API depending on CLI internals.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from lib.review_workbook import VALID_INCLUDE, VALID_RELATIONS, VALID_PRODUCT_TYPES


def parse_review_xlsx(xlsx_path: str) -> list[dict]:
    """Parse the 04_competitor_review.xlsx into a list of row dicts.

    Raises:
        FileNotFoundError: if the xlsx doesn't exist.
        ImportError: if openpyxl is not installed.
    """
    import openpyxl
    wb = openpyxl.load_workbook(xlsx_path)
    ws = wb.active
    headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
    rows = []
    for r in range(2, ws.max_row + 1):
        row = {}
        for c, h in enumerate(headers, 1):
            row[h] = ws.cell(row=r, column=c).value
        rows.append(row)
    return rows


def apply_competitor_review(
    rows: list[dict],
    run_id: str = "",
    runs_base: str = "runs",
) -> dict:
    """Apply competitor review decisions and generate final pools.

    Args:
        rows: Parsed rows from the review XLSX.
        run_id: Optional run ID for audit.
        runs_base: Base directory for runs.

    Returns:
        dict with keys: pools, stage4_complete, stage4_ready_for_stage5,
        stage4_status, total_candidates, human_reviewed_count, etc.
    """
    VALID_INCLUDE_SET = set(VALID_INCLUDE)
    VALID_RELATIONS_SET = set(VALID_RELATIONS)
    VALID_PT_SET = set(VALID_PRODUCT_TYPES)

    human_reviewed = []
    llm_auto_classified = []
    pending_human_review = []
    partial_invalid = []
    conflict_errors = []
    value_errors = []

    for i, row in enumerate(rows, 2):
        inc = str(row.get("human_include", "") or "").strip().lower()
        rel = str(row.get("human_relation", "") or "").strip().lower()
        pt = str(row.get("human_product_type", "") or "").strip().lower()
        app_name = str(row.get("app_name", "?"))
        review_status = str(row.get("review_status", "") or "").strip()

        all_blank = (not inc and not rel and not pt)
        some_filled = bool(inc or rel or pt)

        if some_filled:
            if inc in ("yes", "true", "1") and rel == "unrelated":
                conflict_errors.append(
                    f"Row {i}: {app_name} — human_include=yes conflicts with human_relation=unrelated"
                )
                partial_invalid.append(row)
                continue

            invalid = []
            if inc and inc not in VALID_INCLUDE_SET:
                invalid.append(f"invalid human_include: '{inc}'")
            if rel and rel not in VALID_RELATIONS_SET:
                invalid.append(f"invalid human_relation: '{rel}'")
            if pt and pt not in VALID_PT_SET:
                invalid.append(f"invalid human_product_type: '{pt}'")
            if invalid:
                value_errors.append(f"Row {i}: {app_name} — {'; '.join(invalid)}")
                partial_invalid.append(row)
                continue

            if inc in ("yes", "true", "1"):
                if not rel or not pt:
                    missing = []
                    if not rel: missing.append("human_relation")
                    if not pt: missing.append("human_product_type")
                    value_errors.append(
                        f"Row {i}: {app_name} — human_include=yes requires: {', '.join(missing)}"
                    )
                    partial_invalid.append(row)
                    continue

            if inc in ("no", "false", "0"):
                if not rel:
                    value_errors.append(
                        f"Row {i}: {app_name} — human_include=no requires human_relation"
                    )
                    partial_invalid.append(row)
                    continue

            if some_filled and not (inc and rel) and not inc:
                missing = []
                if not inc: missing.append("human_include")
                if not rel: missing.append("human_relation")
                value_errors.append(
                    f"Row {i}: {app_name} — partial review, missing: {', '.join(missing)}"
                )
                partial_invalid.append(row)
                continue

            if review_status == "llm_auto_classified":
                row["human_override"] = True
            human_reviewed.append(row)
            continue

        if all_blank:
            if review_status == "llm_auto_classified":
                llm_auto_classified.append(row)
            else:
                pending_human_review.append(row)

    hr = len(human_reviewed)
    ac = len(llm_auto_classified)
    ph = len(pending_human_review)
    pi = len(partial_invalid)
    total = len(rows)

    # Pool generation
    focus, watch, complement, auto_excluded, pending_pool = [], [], [], [], []
    human_overrides = []

    for row in human_reviewed:
        inc = str(row.get("human_include", "") or "").strip().lower()
        rel = str(row.get("human_relation", "") or "").strip().lower()
        pt = str(row.get("human_product_type", "") or "").strip().lower()
        app = {
            "app_id": row.get("app_id", ""), "platform": row.get("platform", ""),
            "app_name": row.get("app_name", ""), "developer": row.get("developer", ""),
            "human_relation": rel, "human_product_type": pt,
            "human_note": str(row.get("human_note", "") or ""),
            "provisional_score": row.get("provisional_score", 0),
            "decision_source": "human_reviewed",
        }
        if row.get("human_override"):
            human_overrides.append(app)
            app["llm_was"] = row.get("suggested_relation", "")
        if inc in ("yes", "true", "1"):
            if rel == "direct": focus.append(app)
            elif rel == "indirect": watch.append(app)
            elif rel == "complementary": complement.append(app)
            else: watch.append(app)
        elif inc in ("no", "false", "0"):
            auto_excluded.append({**app, "reject_reason": "human_review:excluded"})

    for row in llm_auto_classified:
        llm_rel = str(row.get("llm_relation", "") or row.get("suggested_relation", "") or "").strip().lower()
        llm_conf = row.get("llm_confidence", 0)
        app = {
            "app_id": row.get("app_id", ""), "platform": row.get("platform", ""),
            "app_name": row.get("app_name", ""), "developer": row.get("developer", ""),
            "llm_relation": llm_rel, "llm_product_type": str(row.get("llm_product_type", "") or ""),
            "provisional_score": row.get("provisional_score", 0),
            "decision_source": "llm_auto",
            "model": "claude_cli",
            "confidence": llm_conf,
            "evidence": str(row.get("llm_evidence", "") or row.get("evidence", "") or "")[:200],
            "timestamp": datetime.now().isoformat(),
            "override_available": True,
        }
        if llm_rel == "indirect":
            watch.append(app)
        elif llm_rel == "complementary":
            complement.append(app)
        elif llm_rel == "unrelated":
            auto_excluded.append({**app, "reject_reason": "llm_auto:unrelated"})
        else:
            pending_pool.append(app)

    for row in pending_human_review:
        pending_pool.append({
            "app_id": row.get("app_id", ""), "platform": row.get("platform", ""),
            "app_name": row.get("app_name", ""), "developer": row.get("developer", ""),
            "suggested_relation": str(row.get("suggested_relation", "") or ""),
            "review_status": str(row.get("review_status", "") or ""),
            "review_reason": str(row.get("review_reason", "") or ""),
            "provisional_score": row.get("provisional_score", 0),
            "decision_source": "pending_human_review",
        })

    pool_sum = len(focus) + len(watch) + len(complement) + len(auto_excluded) + len(pending_pool)
    assert total == (hr + ac + ph + pi), \
        f"total({total}) != human({hr}) + auto({ac}) + pending({ph}) + partial({pi})"
    assert pool_sum + pi == total, \
        f"pools({pool_sum}) + partial({pi}) != total({total})"

    stage4_full_review_complete = (ph == 0 and pi == 0)

    pending_key_candidates = sum(1 for p in pending_pool
        if p.get("suggested_relation") == "direct"
        or p.get("review_reason") in ("direct_requires_human_review", "reference_product")
        or "low_confidence" in str(p.get("review_reason", "")))
    pending_direct = sum(1 for p in pending_pool if p.get("suggested_relation") == "direct")
    pending_reference = sum(1 for p in pending_pool if p.get("review_reason") == "reference_product")
    focus_human_confirmed = all(p.get("decision_source") == "human_reviewed" for p in focus)
    has_references = any(
        p.get("decision_source") == "human_reviewed" and p.get("human_relation") == "direct"
        for p in focus)

    stage4_ready_for_stage5 = (
        pending_key_candidates == 0
        and pending_direct == 0
        and pending_reference == 0
        and pi == 0
        and len(focus) >= 3
        and focus_human_confirmed
        and has_references
    )

    stage4_status = "selection_ready_with_pending" if (
        stage4_ready_for_stage5 and not stage4_full_review_complete
    ) else ("complete" if stage4_full_review_complete else "awaiting_review")

    stage4_complete = stage4_ready_for_stage5

    final = {
        "generated_at": datetime.now().isoformat(), "run_id": run_id,
        "total_candidates": total,
        "human_reviewed_count": hr,
        "llm_auto_classified_count": ac,
        "pending_human_review_count": ph,
        "pending_long_tail": ph - pending_key_candidates,
        "pending_key_candidates": pending_key_candidates,
        "pending_direct": pending_direct,
        "pending_reference_products": pending_reference,
        "partial_invalid_count": pi,
        "human_overrides": len(human_overrides),
        "pools": {
            "focus": focus, "watch": watch, "complement": complement,
            "auto_excluded": auto_excluded, "pending": pending_pool,
        },
        "stage4_complete": stage4_complete,
        "stage4_full_review_complete": stage4_full_review_complete,
        "stage4_ready_for_stage5": stage4_ready_for_stage5,
        "stage4_status": stage4_status,
        "final": stage4_ready_for_stage5,
        "conflict_errors": conflict_errors,
        "value_errors": value_errors,
    }

    # Persist
    if run_id:
        out_path = Path(runs_base) / run_id / "04_filtered_competitors.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(final, f, ensure_ascii=False, indent=2)

    return final


def apply_review_and_persist(
    xlsx_path: str,
    run_id: str,
    runs_base: str = "runs",
) -> dict:
    """Read review XLSX, apply decisions, persist results, update session.

    This is the main entry point for both CLI and API.
    """
    from lib.session import SessionManager

    rows = parse_review_xlsx(xlsx_path)
    result = apply_competitor_review(rows, run_id=run_id, runs_base=runs_base)

    # Update session
    manager = SessionManager(runs_base)
    if result["stage4_ready_for_stage5"]:
        manager.mark_stage_complete(run_id, 4)
        manager.log_audit(run_id, "stage4_status=completed")
    else:
        manager.log_audit(run_id,
            f"stage4_status=awaiting_review "
            f"hr={result['human_reviewed_count']} "
            f"auto={result['llm_auto_classified_count']} "
            f"pending={result['pending_human_review_count']}")
        meta = manager._read_metadata(run_id)
        if meta:
            if 4 in meta.completed_stages:
                meta.completed_stages.remove(4)
            meta.current_stage = 4
            manager._write_metadata(run_id, meta)

    return result
