"""
Stage 7: Core competitor recommendation + human confirmation.

Reads: stage 4 pools, stage 5 competitors + canonical facts + observations.
Writes: 07_core_recommendations.json, 07_scorecard.xlsx, 07_review.xlsx, etc.
"""
from __future__ import annotations

import hashlib, json, os
from datetime import datetime
from pathlib import Path

from lib.stage7_recommend import (
    DEFAULT_WEIGHTS, validate_weights, score_competitors, recommend_core,
    CoreRecommendation, NonSelected, VALID_COUNTS,
)

def _load(path: str) -> dict | None:
    if not os.path.exists(path): return None
    with open(path, "r", encoding="utf-8") as f: return json.load(f)

def _save(path: str, data) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def run(ctx, run_id: str = None, config_path: str = None, count: int = 3,
        allow_draft: bool = False, dry_run: bool = False) -> dict:
    if not run_id and hasattr(ctx, 'rid'): run_id = ctx.rid
    prefix = "07_draft_" if allow_draft else "07_"

    s5 = _load(f"runs/{run_id}/05_stage_status.json")
    if not s5 or not s5.get("stage5_complete"):
        if not allow_draft:
            ctx.log("ERROR: Stage 5 not formally complete.")
            return {"stage7_complete": False, "error": "gate_failed"}
        ctx.log("Draft mode (stage5 not complete).")

    if dry_run:
        ctx.log("DRY-RUN: no files written.")
        return {"stage7_complete": False, "dry_run": True, "files_written": 0}

    if count not in VALID_COUNTS:
        ctx.log(f"ERROR: count must be 3, 4, or 5, got {count}")
        return {"stage7_complete": False, "error": "invalid_count"}

    # Load config
    weights = dict(DEFAULT_WEIGHTS)
    if config_path and os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        weights = cfg.get("weights", weights)
    errs = validate_weights(weights)
    if errs:
        for e in errs: ctx.log(f"ERROR: {e}")
        return {"stage7_complete": False, "error": "invalid_weights"}

    s4 = _load(f"runs/{run_id}/04_filtered_competitors.json") or {}
    s5c = _load(f"runs/{run_id}/05_competitors.json") or {}
    s5d = _load(f"runs/{run_id}/05_draft_competitors.json") or {}
    s5can = _load(f"runs/{run_id}/05_canonical_facts.json") or {}
    obs = _load_obs(f"runs/{run_id}/05_observations.jsonl")

    comps = s5c.get("competitors", []) or s5d.get("competitors", [])
    ctx.log(f"Loaded {len(comps)} competitors for scoring...")

    # Load reference products from stage 1 brief
    s1 = _load(f"runs/{run_id}/01_product_brief.json") or {}
    ref_products = s1.get("reference_products", [])
    if isinstance(ref_products, dict):
        ref_products = ref_products.get("value", []) or []
    if isinstance(ref_products, str):
        ref_products = [ref_products]

    scored, non_sel, config_snap = score_competitors(
        comps, obs, s5can, s4, weights, reference_products=ref_products)
    recs, extra_non, status = recommend_core(scored, count=count)
    all_non = non_sel + [n.to_dict() if hasattr(n, 'to_dict') else n for n in extra_non]

    ctx.log(f"Recommended {len(recs)} core competitors (status={status.get('recommendation_status')})")

    _save(f"runs/{run_id}/{prefix}core_recommendations.json", {
        "recommendations": [r.to_dict() for r in recs],
        "non_selected": all_non,
        "status": status, "count": count,
        "config": config_snap, "generated_at": datetime.now().isoformat(),
    })
    _save(f"runs/{run_id}/{prefix}scoring_config_snapshot.json", config_snap)
    _save(f"runs/{run_id}/{prefix}non_selected_important.json", {
        "non_selected": all_non, "generated_at": datetime.now().isoformat(),
    })

    # Build eligible non-selected list from extra_non
    eligible_non_selected = []
    for n in (extra_non if hasattr(extra_non, '__iter__') else []):
        if hasattr(n, 'to_dict'):
            eligible_non_selected.append(n)
        elif isinstance(n, dict):
            eligible_non_selected.append(n)
    # Also extract from all_non if extra_non is empty
    if not eligible_non_selected:
        for n in all_non:
            if isinstance(n, dict) and n.get("exclusion_reason") != "Beyond top":
                pass  # Keep as non-selected
            eligible_non_selected.append(n) if isinstance(n, dict) else None

    # ── Excel generation ──
    xlsx_errors = []
    if not _save_scorecard_xlsx(f"runs/{run_id}/{prefix}core_scorecard.xlsx", recs, comps, all_non):
        xlsx_errors.append("core_scorecard.xlsx")
    if not _save_review_xlsx(f"runs/{run_id}/{prefix}core_review.xlsx", recs, scored):
        xlsx_errors.append("core_review.xlsx")

    recommendation_ok = status.get("recommendation_status") == "ok" and not xlsx_errors

    stage7_complete = False
    st = {
        "stage": 7, "run_id": run_id,
        "stage7_status": "awaiting_confirmation" if recommendation_ok else "error",
        "stage7_complete": False, "formal_complete": False,
        "draft": allow_draft, "final": False,
        "not_for_final_report": True,
        "recommendation_status": status.get("recommendation_status"),
        "recommended_count": len(recs), "requested_count": count,
        "generated_at": datetime.now().isoformat(),
    }
    _save(f"runs/{run_id}/{prefix}stage_status.json", st)
    ctx.log("Stage 7 recommendations generated (awaiting confirmation)")
    return st


def confirm_core(run_id: str, file_path: str) -> dict:
    """Read human confirmation file (XLSX or CSV), validate, finalize."""
    if not os.path.exists(file_path):
        return {"stage7_complete": False, "error": f"File not found: {file_path}"}

    rows = []
    ext = os.path.splitext(file_path)[1].lower()

    if ext == ".csv":
        import csv
        with open(file_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
    elif ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(file_path, data_only=True)
            # Find the Core Review sheet (not Instructions which is wb.active)
            ws = wb["Core Review"] if "Core Review" in wb.sheetnames else wb.active
            headers = [str(ws.cell(row=1, column=c).value or "") for c in range(1, ws.max_column + 1)]
            for r in range(2, ws.max_row + 1):
                row = {}
                for c, h in enumerate(headers):
                    if h:
                        row[h] = ws.cell(row=r, column=c + 1).value
                rows.append(row)
        except ImportError:
            return {"stage7_complete": False, "error": "openpyxl not installed"}
    else:
        return {"stage7_complete": False, "error": f"Unsupported format: {ext}"}

    # Load before state (original recommendations)
    before_recs = _load(f"runs/{run_id}/07_core_recommendations.json")
    before_ids = set()
    if before_recs:
        for r in before_recs.get("recommendations", []):
            before_ids.add(r.get("competitor_id", ""))

    confirmed = []
    ranks = set()
    errors = []
    human_reasons = []
    for i, row in enumerate(rows, 2):
        inc = str(row.get("human_include", "") or "").strip().lower()
        rnk_raw = row.get("human_rank")
        try: rnk = int(rnk_raw) if rnk_raw is not None else None
        except (ValueError, TypeError): rnk = None
        cid = str(row.get("competitor_id", "") or "")
        eligible = str(row.get("eligible_for_core", "") or "").strip().lower()
        reason = str(row.get("human_reason", "") or "").strip()

        if inc in ("yes", "true", "1"):
            if rnk is None:
                errors.append(f"Row {i} ({cid}): human_include=yes requires human_rank")
                continue
            if rnk < 1 or rnk > 5:
                errors.append(f"Row {i} ({cid}): human_rank must be 1-5, got {rnk}")
                continue
            if rnk in ranks:
                errors.append(f"Row {i} ({cid}): duplicate rank {rnk}")
                continue
            if eligible == "false":
                errors.append(f"Row {i} ({cid}): not eligible for core selection")
                continue
            ranks.add(rnk)
            if reason: human_reasons.append(reason)
            confirmed.append({**row, "human_rank": rnk})

    after_ids = {c.get("competitor_id", "") for c in confirmed}

    # Detect changes
    additions = after_ids - before_ids
    removals = before_ids - after_ids
    rank_changes = []
    for c in confirmed:
        cid = c.get("competitor_id", "")
        if cid in before_ids:
            before_rank = None
            if before_recs:
                for r in before_recs.get("recommendations", []):
                    if r.get("competitor_id") == cid:
                        before_rank = r.get("rank")
                        break
            if before_rank and before_rank != c.get("human_rank"):
                rank_changes.append({"competitor_id": cid, "before": before_rank, "after": c["human_rank"]})

    # If members changed, human_reason is required
    if (additions or removals) and not human_reasons:
        errors.append("Member changes (additions/removals) require human_reason for changed rows")

    if len(confirmed) not in VALID_COUNTS:
        errors.append(f"Must confirm 3-5 competitors, got {len(confirmed)}")

    if errors:
        return {"stage7_complete": False, "errors": errors, "not_for_final_report": True}

    confirmed.sort(key=lambda x: x["human_rank"])
    result = {
        "core_competitors": confirmed, "count": len(confirmed),
        "stage7_complete": True, "stage7_status": "complete",
        "formal_complete": True, "final": True, "not_for_final_report": False,
        "confirmed_at": datetime.now().isoformat(),
    }
    _save(f"runs/{run_id}/07_core_competitors.json", result)
    _save(f"runs/{run_id}/07_stage_status.json", {
        "stage": 7, "run_id": run_id, "stage7_status": "complete",
        "stage7_complete": True, "formal_complete": True, "final": True,
        "not_for_final_report": False, "core_competitor_count": len(confirmed),
        "generated_at": datetime.now().isoformat(),
    })

    # Audit log with full change tracking
    audit_entry = {
        "timestamp": datetime.now().isoformat(), "run_id": run_id,
        "action": "confirm_core", "confirmed_count": len(confirmed),
        "before": sorted(before_ids), "after": sorted(after_ids),
        "additions": sorted(additions), "removals": sorted(removals),
        "rank_changes": rank_changes,
        "human_reasons": human_reasons,
    }
    audit_path = f"runs/{run_id}/07_core_selection_audit.jsonl"
    with open(audit_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(audit_entry, ensure_ascii=False) + "\n")

    return result


def _save_scorecard_xlsx(path, recs, comps, non_sel):
    """Generate core scorecard XLSX with all scoring details."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill
    except ImportError: return False
    try:
        wb = openpyxl.Workbook()
        ws = wb.active; ws.title = "Scorecard"
        headers = ["competitor_id","app_name","total_score","product_relevance","user_scale",
                   "market_representativeness","growth","differentiation","data_completeness",
                   "recommended_rank","data_gaps","evidence"]
        hdr_f = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        for c,h in enumerate(headers,1):
            cl=ws.cell(row=1,column=c,value=h); cl.font=Font(bold=True,color="FFFFFF"); cl.fill=hdr_f
        row=2
        for i,r in enumerate(recs):
            ws.cell(row=row,column=1,value=r.competitor_id)
            ws.cell(row=row,column=2,value=r.app_name)
            ws.cell(row=row,column=3,value=r.total_score)
            for j,comp_name in enumerate(["product_relevance","user_or_market_scale",
                    "market_representativeness","growth","differentiation","data_completeness"]):
                c=r.component_scores.get(comp_name,{})
                if isinstance(c,dict): ws.cell(row=row,column=4+j,value=c.get("weighted_contribution",""))
            ws.cell(row=row,column=10,value=r.rank)
            ws.cell(row=row,column=11,value=", ".join(r.data_gaps[:3]))
            ws.cell(row=row,column=12,value=r.evidence[:200])
            row+=1
        wb.save(path); return True
    except: return False


def _save_review_xlsx(path, recs, scored):
    """Generate core review XLSX with recommended + eligible non-selected candidates."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.worksheet.datavalidation import DataValidation
    except ImportError: return False
    try:
        wb = openpyxl.Workbook()

        # Instructions
        ws_i = wb.active; ws_i.title = "Instructions"
        ws_i.cell(row=1,column=1,value="Core Competitor Review").font = Font(bold=True, size=14)
        for i,line in enumerate([
            "1. Select 3-5 core competitors by setting human_include=yes.",
            "2. For yes rows, fill human_rank (1-5, consecutive, no duplicates).",
            "3. You may remove a recommended product (set human_include=no).",
            "4. You may promote an eligible non-selected product (set human_include=yes + rank).",
            "5. If changing members or ranks from the recommendation, fill human_reason.",
            "6. candidate_status='recommended' = initially recommended by algorithm.",
            "7. candidate_status='important_not_selected' = eligible but outside top N.",
            "8. Save and close, then run: python cli.py confirm-core --run-id RUN_ID --file THIS_FILE",
        ],3): ws_i.cell(row=i,column=1,value=line)
        ws_i.column_dimensions["A"].width = 80

        # Validation Lists
        ws_v = wb.create_sheet("Validation Lists")
        ws_v.cell(row=1,column=1,value="human_include"); ws_v.cell(row=2,column=1,value="yes"); ws_v.cell(row=3,column=1,value="no")
        ws_v.cell(row=1,column=2,value="human_rank")
        for i,v in enumerate(["1","2","3","4","5"],2): ws_v.cell(row=i,column=2,value=v)

        # Build review rows: recommended first, then eligible non-selected
        rec_ids = {r.competitor_id for r in recs}
        review_rows = []
        for r in recs:
            review_rows.append({
                "competitor_id": r.competitor_id, "app_name": r.app_name,
                "candidate_status": "recommended", "eligible_for_core": "true",
                "non_selection_reason": "",
                "recommended_include": "yes", "recommended_rank": r.rank,
                "total_score": r.total_score,
                "selection_reason": r.selection_reason[:200],
                "represented_category": r.represented_category,
                "evidence": r.evidence[:200], "confidence": r.confidence,
                "data_gaps": ", ".join(r.data_gaps[:3]),
            })
        # Non-selected but eligible (from scored list after top N)
        for s in scored:
            if isinstance(s, dict):
                cid = s.get("competitor_id","")
                if cid not in rec_ids and s.get("is_direct",True):
                    review_rows.append({
                        "competitor_id": cid, "app_name": s.get("app_name",""),
                        "candidate_status": "important_not_selected", "eligible_for_core": "true",
                        "non_selection_reason": "Outside top N recommendations",
                        "recommended_include": "no", "recommended_rank": "",
                        "total_score": s.get("total_score",0),
                        "selection_reason": "", "represented_category": s.get("relation",""),
                        "evidence": "", "confidence": 0.5, "data_gaps": "",
                    })
            elif hasattr(s, 'competitor_id'):
                cid = s.competitor_id
                if cid not in rec_ids:
                    review_rows.append({
                        "competitor_id": cid, "app_name": getattr(s,'app_name',''),
                        "candidate_status": "important_not_selected", "eligible_for_core": "true",
                        "non_selection_reason": "Outside top N recommendations",
                        "recommended_include": "no", "recommended_rank": "",
                        "total_score": getattr(s,'total_score',0),
                        "selection_reason": "", "represented_category": "",
                        "evidence": "", "confidence": 0.5, "data_gaps": "",
                    })

        # Core Review sheet
        ws = wb.create_sheet("Core Review")
        headers = ["competitor_id","app_name","candidate_status","eligible_for_core",
                   "non_selection_reason","recommended_include","recommended_rank",
                   "total_score","selection_reason","represented_category",
                   "evidence","confidence","data_gaps",
                   "human_include","human_rank","human_reason","human_note"]
        hdr_f = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        for c,h in enumerate(headers,1):
            cl=ws.cell(row=1,column=c,value=h); cl.font=Font(bold=True,color="FFFFFF"); cl.fill=hdr_f
            ws.column_dimensions[openpyxl.utils.get_column_letter(c)].width = 16

        row=2
        for rr in review_rows:
            for c,key in enumerate(headers,1):
                ws.cell(row=row,column=c,value=rr.get(key,""))
            row+=1

        last_data_row = row - 1

        # Dropdowns
        dv_inc = DataValidation(type="list", formula1="'Validation Lists'!$A$2:$A$3", allow_blank=True)
        dv_inc.error = "Please select yes or no"
        dv_inc.add(f"N2:N{last_data_row+50}")
        ws.add_data_validation(dv_inc)

        dv_rank = DataValidation(type="list", formula1="'Validation Lists'!$B$2:$B$6", allow_blank=True)
        dv_rank.error = "Rank must be 1-5"
        dv_rank.add(f"O2:O{last_data_row+50}")
        ws.add_data_validation(dv_rank)

        ws.freeze_panes = "A2"
        wb.save(path); return True
    except: return False


def _load_obs(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    obs = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                obs.append(json.loads(line))
    return obs
