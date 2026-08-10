"""
Stage 6: Dynamic competitor classification.

Reads: stage 1-5 outputs, builds taxonomy, classifies competitors.
Writes: 06_taxonomy.json, 06_classifications.json, 06_matrix.xlsx, 06_summary.md
"""
from __future__ import annotations

import hashlib, json, os
from datetime import datetime
from pathlib import Path

from lib.stage6_classify import (
    build_taxonomy, classify_competitors, Taxonomy, ClassificationResult,
)

def _load_json(path: str) -> dict | None:
    if not os.path.exists(path): return None
    with open(path, "r", encoding="utf-8") as f: return json.load(f)

def _save_json(path: str, data) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def run(ctx, run_id: str = None, allow_draft: bool = False, dry_run: bool = False,
        llm_client=None) -> dict:
    if not run_id and hasattr(ctx, 'rid'): run_id = ctx.rid
    prefix = "06_draft_" if allow_draft else "06_"

    s5 = _load_json(f"runs/{run_id}/05_stage_status.json")
    if not s5 or not s5.get("stage5_complete"):
        if not allow_draft:
            ctx.log("ERROR: Stage 5 not formally complete.")
            return {"stage6_complete": False, "error": "gate_failed"}
        ctx.log("Draft mode (stage5 not complete).")

    if dry_run:
        ctx.log("DRY-RUN: no files written.")
        return {"stage6_complete": False, "dry_run": True, "files_written": 0}

    s1 = _load_json(f"runs/{run_id}/01_product_brief.json") or {}
    s4 = _load_json(f"runs/{run_id}/04_filtered_competitors.json") or {}
    s5c = _load_json(f"runs/{run_id}/05_competitors.json") or {}
    s5d = _load_json(f"runs/{run_id}/05_draft_competitors.json") or {}
    s5can = _load_json(f"runs/{run_id}/05_canonical_facts.json") or {}

    comps = s5c.get("competitors", []) or s5d.get("competitors", [])
    brief = s1  # the full product brief dict
    ctx.log(f"Loaded {len(comps)} competitors, building taxonomy...")

    taxonomy = build_taxonomy(brief, comps)
    taxonomy.generated_at = datetime.now().isoformat()
    ctx.log(f"Taxonomy: {len(taxonomy.dimensions)} dims, {len(taxonomy.primary_archetypes)} archetypes")

    results, stats = classify_competitors(taxonomy, comps, s4, s5can, llm_client)
    ctx.log(f"Classified: {stats['classified']} + {stats['unverified']} unverified")

    _save_json(f"runs/{run_id}/{prefix}taxonomy.json", taxonomy.to_dict())
    _save_json(f"runs/{run_id}/{prefix}competitor_classifications.json", {
        "classifications": [r.to_dict() for r in results], "count": len(results),
        "stats": stats, "generated_at": datetime.now().isoformat(),
    })

    status = {
        "stage": 6, "run_id": run_id,
        "stage6_complete": not allow_draft, "formal_complete": not allow_draft,
        "draft": allow_draft, "final": not allow_draft,
        "not_for_final_report": allow_draft,
        "classified_count": stats["classified"], "unverified_count": stats["unverified"],
        "critical_needs_review_count": stats["needs_review"],
        "optional_unverified_count": stats.get("optional_unverified", 0),
        "generated_at": datetime.now().isoformat(),
    }
    _save_json(f"runs/{run_id}/{prefix}stage_status.json", status)

    # ── Excel: classification matrix ──
    xlsx_ok = _save_classification_matrix(
        f"runs/{run_id}/{prefix}classification_matrix.xlsx",
        results, comps, taxonomy)

    if not xlsx_ok:
        ctx.log("WARNING: Excel generation failed — stage6_complete set to false")
        status["stage6_complete"] = False
        status["formal_complete"] = False
        status["final"] = False
        _save_json(f"runs/{run_id}/{prefix}stage_status.json", status)
        return status

    # Summary MD
    lines = ["# Stage 6 — Classification", "",
             f"Dimensions: {len(taxonomy.dimensions)} | Classified: {stats['classified']} | "
             f"Unverified: {stats['unverified']} | Review: {stats['needs_review']}", ""]
    for d in taxonomy.dimensions:
        lines.append(f"- **{d.name}**: {', '.join(d.values[:5])}")
    with open(f"runs/{run_id}/{prefix}classification_summary.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    return status


def _save_classification_matrix(path, results, competitors, taxonomy):
    """Generate classification matrix XLSX."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill
    except ImportError:
        return False
    try:
        wb = openpyxl.Workbook()
        ws_i = wb.active; ws_i.title = "Instructions"
        ws_i.cell(row=1, column=1, value="Classification Matrix").font = Font(bold=True, size=14)
        ws_i.cell(row=3, column=1, value=f"Dimensions: {', '.join(d.name for d in taxonomy.dimensions)}")
        ws_i.cell(row=4, column=1, value=f"Competitors: {len(competitors)}")
        ws_i.column_dimensions["A"].width = 60

        ws = wb.create_sheet("Classification Matrix")
        headers = ["competitor_id", "app_name", "competitor_relation", "primary_archetype",
                   "product_mode", "monetization_model", "target_audience", "core_need",
                   "usage_scenario", "evidence", "evidence_fact_ids", "confidence",
                   "classification_method", "needs_review"]
        hdr_f = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        for c, h in enumerate(headers, 1):
            cl = ws.cell(row=1, column=c, value=h)
            cl.font = Font(bold=True, color="FFFFFF"); cl.fill = hdr_f

        by_cid = {}
        for r in results: by_cid.setdefault(r.competitor_id, {})[r.dimension] = r
        comp_map = {c.get("competitor_id", ""): c for c in competitors}
        row = 2
        for cid, dims in sorted(by_cid.items()):
            comp = comp_map.get(cid, {})
            rel = dims.get("competitor_relation")
            ws.cell(row=row, column=1, value=cid)
            ws.cell(row=row, column=2, value=comp.get("app_name", ""))
            ws.cell(row=row, column=3, value=rel.value if rel else "")
            archetypes = [d.value for d in dims.values() if d.dimension != "competitor_relation"
                         and d.value not in ("unknown", "unverified")]
            ws.cell(row=row, column=4, value=", ".join(archetypes[:3]) if archetypes else "")
            for dn, col in [("product_mode",5),("monetization_model",6),("target_audience",7),
                           ("core_need",8),("usage_scenario",9)]:
                d = dims.get(dn); ws.cell(row=row, column=col, value=d.value if d else "")
            first = next((d for k,d in dims.items() if k != "competitor_relation"), None)
            ws.cell(row=row, column=10, value=(first.evidence or "")[:200] if first else "")
            ws.cell(row=row, column=11, value=", ".join(first.evidence_fact_ids[:3]) if (first and first.evidence_fact_ids) else "")
            ws.cell(row=row, column=12, value=first.confidence if first else 0)
            ws.cell(row=row, column=13, value=first.method if first else "")
            ws.cell(row=row, column=14, value="yes" if (rel and rel.value == "unverified") else "no")
            row += 1
        ws.freeze_panes = "A2"
        wb.save(path)
        return True
    except Exception:
        return False
