"""
Stage 5: Data enrichment — competitor data collection, import, standardization,
         entity matching, source merging, and quality checks.

WARNING: Never calls 七麦、AppGrowing、艾瑞、易观 non-public APIs.
Only uses: App Store public data, user-uploaded files, manual entry.

Architecture:
    Entity table (competitors) + Observation long table (observations)
    → Canonical wide view with full provenance

Never: fabricate data, merge different dimensions, silently overwrite.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from lib.stage5_models import (
    Competitor, Observation, CanonicalFact, ImportBatch, DataQualityReport,
    VALID_METRICS,
)
from lib.stage5_import import load_manifest, save_manifest
from lib.stage5_entity_match import match_entity, generate_entity_mapping_rows
from lib.stage5_conflict import detect_conflicts, select_canonical
from lib.stage5_quality import compute_quality_report, save_quality_report


def _ensure_dir(path: str) -> None:
    Path(path).mkdir(parents=True, exist_ok=True)


def _load_json(path: str) -> dict | None:
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_json(path: str, data) -> None:
    _ensure_dir(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ============================================================================
# Stage 4 input parsing
# ============================================================================

def load_stage4_competitors(run_id: str, base_dir: str = "runs", allow_draft: bool = False) -> tuple[list[dict], bool]:
    """Load competitors from stage 4 output.

    Formal mode: requires stage4_ready_for_stage5=true.
    Only loads focus, watch, complement pools.
    pending_long_tail, hard_rejected, excluded, unverified are NEVER loaded.

    Returns: (competitors, is_draft)
    """
    stage4_path = os.path.join(base_dir, run_id, "04_filtered_competitors.json")
    data = _load_json(stage4_path)
    if not data:
        raise FileNotFoundError(f"Stage 4 output not found: {stage4_path}")

    is_draft = False
    s4_ready = data.get("stage4_ready_for_stage5", data.get("stage4_complete", data.get("final", False)))
    if not s4_ready:
        if not allow_draft:
            raise RuntimeError(
                f"Stage 4 not ready for stage 5 for {run_id}. "
                f"Complete key candidate review first, or use --allow-draft.")
        is_draft = True

    competitors = []
    pools = data.get("pools", data.get("reviewed_pools", {}))
    # Formal: only load confirmed pools (focus, watch, complement)
    for pool_name in ["focus", "watch", "complement"]:
        for entry in pools.get(pool_name, []):
            competitors.append(_entry_to_competitor(entry, pool_name))

    # Assign competitor_ids if missing
    for comp in competitors:
        if not comp.get("competitor_id"):
            comp["competitor_id"] = Competitor.make_id(
                comp.get("app_id", ""), comp.get("platform", ""))

    return competitors, is_draft


def _entry_to_competitor(entry: dict, pool: str) -> dict:
    return {
        "competitor_id": entry.get("competitor_id", ""),
        "app_name": entry.get("app_name", ""),
        "app_id": entry.get("app_id", ""),
        "platform": entry.get("platform", ""),
        "developer": entry.get("developer", ""),
        "storefront": "",
        "country_or_region": "CN",
        "stage4_pool": pool,
        "decision_source": entry.get("decision_source", ""),
        "identity_confidence": entry.get("confidence", 1.0),
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
    }


# ============================================================================
# App Store public adapter
# ============================================================================

def enrich_app_store(competitors: list[dict], run_id: str) -> list[Observation]:
    """Query App Store public API for basic metadata. Never fabricates download counts."""
    observations = []
    for comp in competitors:
        if comp.get("platform") != "app_store" or not comp.get("app_id"):
            continue
        try:
            obs = _query_app_store(comp)
            observations.extend(obs)
        except Exception as e:
            # Record error, don't halt pipeline
            observations.append(Observation(
                observation_id=f"obs-err-{uuid.uuid4().hex[:8]}",
                competitor_id=comp["competitor_id"],
                metric_name="app_name",
                source_name="app_store",
                source_type="api",
                data_type="unknown",
                confidence=0.0,
                confidence_reason=f"App Store query failed: {type(e).__name__}: {str(e)[:100]}",
                note=f"error: {str(e)[:200]}",
            ))
    return observations


def _query_app_store(comp: dict) -> list[Observation]:
    """Query a single app from the App Store public API (iTunes Search)."""
    import urllib.request
    import urllib.error

    app_id = comp["app_id"]
    # iTunes Search API (public, no auth required)
    url = f"https://itunes.apple.com/lookup?id={app_id}&country=cn"
    collected_at = datetime.now().isoformat()

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ccstudy/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} for app_id={app_id}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error for app_id={app_id}: {e.reason}")

    results = data.get("results", [])
    if not results:
        raise RuntimeError(f"No results for app_id={app_id}")

    info = results[0]
    cid = comp["competitor_id"]
    observations = []

    # Map App Store fields to observations
    field_map = {
        "app_name": ("trackName", "text"),
        "developer": ("artistName", "text"),
        "version": ("version", "text"),
        "current_version_release_date": ("currentVersionReleaseDate", "text"),
        "first_release_date": ("releaseDate", "text"),
        "rating": ("averageUserRating", "numeric"),
        "rating_count": ("userRatingCount", "numeric"),
    }

    for metric, (field, vtype) in field_map.items():
        value = info.get(field)
        if value is None:
            continue
        obs = Observation(
            observation_id=f"obs-as-{uuid.uuid4().hex[:12]}",
            competitor_id=cid,
            metric_name=metric,
            source_name="app_store",
            source_type="api",
            source_url=url,
            collected_at=collected_at,
            as_of_date=collected_at[:10],
            data_type="observed",
            confidence=0.9,
            confidence_reason="public iTunes Search API",
            data_definition=f"App Store {field}",
            platform="app_store",
            geography="CN",
        )
        if vtype == "numeric":
            try:
                obs.value_numeric = float(value)
            except (ValueError, TypeError):
                obs.value_text = str(value)
            obs.value_raw = str(value)
        else:
            obs.value_text = str(value)
            obs.value_raw = str(value)
        observations.append(obs)

    return observations


# ============================================================================
# Main enrich pipeline
# ============================================================================

def run(ctx, filtered=None, run_id: str = None, allow_draft: bool = False,
        dry_run: bool = False) -> dict:
    """Main Stage 5 pipeline.

    Steps:
    1. Load stage 4 competitors
    2. App Store enrichment
    3. Load imported observations from manifest
    4. Entity matching
    5. Conflict detection
    6. Canonical facts
    7. Quality report
    8. Generate output files

    If dry_run=True: only print the plan, write nothing, return empty status.
    If allow_draft=True: output files get draft_ prefix, stage5_complete=false.
    """
    if not run_id and hasattr(ctx, 'rid'):
        run_id = ctx.rid
    if not run_id:
        raise ValueError("run_id is required")

    # ── Dry-run: return plan without doing anything ──
    if dry_run:
        return {
            "stage": 5, "run_id": run_id, "completed": False,
            "draft": True, "not_for_final_report": True,
            "final": False, "stage5_complete": False,
            "dry_run": True, "files_written": 0,
            "stage_status_unchanged": True,
            "competitor_count": 0,
            "observation_count": 0,
            "canonical_facts_count": 0,
            "conflict_count": 0,
            "unmatched_entity_count": 0,
            "sources": {},
            "generated_at": datetime.now().isoformat(),
        }

    ctx.log("Stage 5: Data Enrichment starting")

    # ── Step 1: Load competitors from stage 4 ──
    competitors, is_draft = load_stage4_competitors(run_id, allow_draft=allow_draft)
    ctx.log(f"Loaded {len(competitors)} competitors from stage 4 (draft={is_draft})")

    # Determine file prefix
    prefix = "05_draft_" if is_draft else "05_"

    all_observations: list[Observation] = []
    competitor_ids = [c["competitor_id"] for c in competitors]

    # ── Scope audit (for draft mode) ──
    if is_draft:
        stage4_path = os.path.join("runs", run_id, "04_filtered_competitors.json")
        s4 = _load_json(stage4_path) or {}
        pools = s4.get("pools", {})
        s4_total = (len(pools.get("focus", [])) + len(pools.get("watch", [])) +
                    len(pools.get("complement", [])) + len(pools.get("auto_excluded", [])) +
                    s4.get("pending_human_review_count", 0))
        ctx.log(f"  Stage4 total: {s4_total}, loaded: {len(competitors)}, "
                f"skipped: {s4_total - len(competitors)}, "
                f"coverage: {round(len(competitors)/s4_total*100,1) if s4_total else 0}%")

    # ── Step 2: App Store enrichment ──
    ctx.log("Enriching via App Store public API (read-only)...")
    try:
        as_obs = enrich_app_store(competitors, run_id)
        all_observations.extend(as_obs)
        ctx.log(f"  App Store: {len(as_obs)} observations")
    except Exception as e:
        ctx.error(f"App Store enrichment failed: {e}")

    # ── Step 3: Load imported observations ──
    manifest = load_manifest(run_id)
    import_obs_count = 0
    for batch in manifest.get("batches", []):
        batch_id = batch.get("import_batch_id", "")
        obs_path = os.path.join("runs", run_id, "05_raw_imports", batch_id, "observations.jsonl")
        if os.path.exists(obs_path):
            with open(obs_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        obs = Observation.from_dict(json.loads(line))
                        all_observations.append(obs)
                        import_obs_count += 1
    ctx.log(f"  Imported: {import_obs_count} observations from {len(manifest.get('batches', []))} batches")

    # ── Save observations ──
    obs_path = os.path.join("runs", run_id, f"{prefix}observations.jsonl")
    _ensure_dir(os.path.dirname(obs_path))
    with open(obs_path, "w", encoding="utf-8") as f:
        for obs in all_observations:
            f.write(json.dumps(obs.to_dict(), ensure_ascii=False) + "\n")

    # ── Step 4: Entity matching ──
    ctx.log("Entity matching...")
    mapping_rows = generate_entity_mapping_rows(all_observations, competitors)
    _save_entity_mapping_xlsx(mapping_rows, run_id, prefix=prefix)
    unmatched = sum(1 for r in mapping_rows if r.get("needs_human_confirm") == "yes")
    ctx.log(f"  Entity mapping: {len(mapping_rows)} rows, {unmatched} need human review")

    # ── Step 5: Conflict detection ──
    ctx.log("Conflict detection...")
    conflicts = detect_conflicts(all_observations)
    ctx.log(f"  Conflicts: {len(conflicts)} groups")

    # ── Step 6: Canonical facts ──
    ctx.log("Generating canonical facts...")
    canonicals = []
    for cid in competitor_ids:
        for metric in VALID_METRICS:
            cf = select_canonical(all_observations, cid, metric)
            if cf:
                canonicals.append(cf)
    ctx.log(f"  Canonical facts: {len(canonicals)}")

    # ── Step 7: Quality report ──
    ctx.log("Computing quality report...")
    report = compute_quality_report(all_observations, competitor_ids, competitors)
    report.conflict_count = len(conflicts)
    report.duplicate_import_count = sum(
        1 for b in manifest.get("batches", []) if b.get("status") == "duplicate")
    report.unmatched_entity_count = unmatched
    save_quality_report(report, run_id, prefix=prefix)

    # ── Step 8: Save outputs with draft prefix ──
    _save_json(os.path.join("runs", run_id, f"{prefix}competitors.json"),
               {"competitors": competitors, "draft": is_draft,
                "not_for_final_report": is_draft})

    _save_json(os.path.join("runs", run_id, f"{prefix}canonical_facts.json"),
               {"canonical_facts": canonicals, "count": len(canonicals)})

    _save_json(os.path.join("runs", run_id, f"{prefix}conflicts.json"),
               {"conflict_groups": [c.to_dict() for c in conflicts],
                "count": len(conflicts)})

    # Stage status
    status = {
        "stage": 5, "run_id": run_id,
        "completed": not is_draft,
        "stage5_complete": not is_draft,
        "draft": is_draft,
        "not_for_final_report": is_draft,
        "final": not is_draft,
        "dry_run": False,
        "competitor_count": len(competitors),
        "observation_count": len(all_observations),
        "canonical_facts_count": len(canonicals),
        "conflict_count": len(conflicts),
        "unmatched_entity_count": unmatched,
        "sources": report.sources,
        "generated_at": datetime.now().isoformat(),
    }
    _save_json(os.path.join("runs", run_id, f"{prefix}stage_status.json"), status)

    # ── Generate Excel with draft prefix ──
    try:
        _generate_competitor_data_xlsx(
            competitors, all_observations, canonicals, conflicts,
            mapping_rows, manifest, report, run_id, prefix=prefix)
    except ImportError:
        ctx.log("  (openpyxl not installed, skipping Excel)")

    ctx.log(f"Stage 5 {'draft' if is_draft else 'complete'}: {len(competitors)} competitors, "
            f"{len(all_observations)} observations, {len(conflicts)} conflicts")
    return status


# ============================================================================
# Excel generation
# ============================================================================

def _generate_competitor_data_xlsx(
    competitors, observations, canonicals, conflicts,
    mapping_rows, manifest, report, run_id, prefix="05_",
):
    """Generate 05_competitor_data.xlsx with multiple sheets."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()

    # ── Competitor Overview ──
    ws = wb.active
    ws.title = "Competitor Overview"
    headers = ["competitor_id", "app_name", "app_id", "platform", "developer",
               "stage4_pool", "decision_source", "observation_count"]
    for c, h in enumerate(headers, 1):
        ws.cell(row=1, column=c, value=h).font = Font(bold=True)
    for r, comp in enumerate(competitors, 2):
        cid = comp["competitor_id"]
        obs_count = sum(1 for o in observations
                       if getattr(o, 'competitor_id', '') == cid)
        ws.cell(row=r, column=1, value=cid)
        ws.cell(row=r, column=2, value=comp.get("app_name", ""))
        ws.cell(row=r, column=3, value=comp.get("app_id", ""))
        ws.cell(row=r, column=4, value=comp.get("platform", ""))
        ws.cell(row=r, column=5, value=comp.get("developer", ""))
        ws.cell(row=r, column=6, value=comp.get("stage4_pool", ""))
        ws.cell(row=r, column=7, value=comp.get("decision_source", ""))
        ws.cell(row=r, column=8, value=obs_count)

    # ── Observations ──
    ws2 = wb.create_sheet("Observations")
    obs_headers = ["observation_id", "competitor_id", "metric_name", "value_raw",
                   "value_numeric", "unit", "period_start", "period_end",
                   "geography", "source_name", "data_type", "confidence"]
    for c, h in enumerate(obs_headers, 1):
        ws2.cell(row=1, column=c, value=h).font = Font(bold=True)
    for r, obs in enumerate(observations[:1000], 2):  # limit rows
        for c, key in enumerate(obs_headers, 1):
            val = getattr(obs, key, "") if hasattr(obs, key) else obs.to_dict().get(key, "")
            ws2.cell(row=r, column=c, value=val)

    # ── Data Dictionary ──
    ws_dict = wb.create_sheet("Data Dictionary")
    ws_dict.cell(row=1, column=1, value="Field").font = Font(bold=True)
    ws_dict.cell(row=1, column=2, value="Description").font = Font(bold=True)
    dict_entries = [
        ("competitor_id", "unique competitor identifier"),
        ("observation_id", "unique observation record identifier"),
        ("metric_name", "standardized metric name"),
        ("value_raw", "raw value as shown in source"),
        ("value_numeric", "numeric value for computation"),
        ("data_type", "reported|observed|estimated|calculated|inferred|unknown"),
    ]
    for r, (k, v) in enumerate(dict_entries, 2):
        ws_dict.cell(row=r, column=1, value=k)
        ws_dict.cell(row=r, column=2, value=v)
    ws_dict.column_dimensions["A"].width = 22
    ws_dict.column_dimensions["B"].width = 60

    # ── Instructions ──
    ws_inst = wb.create_sheet("Instructions")
    instructions = [
        "Stage 5 Data Workbook",
        "",
        "Sheets:",
        "- Competitor Overview: one row per competitor",
        "- Observations: long-format observation table",
        "- Wide View: NOT AVAILABLE — use canonical_facts.json",
        "- Conflicts: observation groups with conflicting values",
        "- Data Dictionary: field descriptions",
        "- Import Manifest: file import history",
        "",
        "Important: Observations is the authoritative data store.",
        "Never use this workbook as the sole data source.",
    ]
    for r, line in enumerate(instructions, 1):
        ws_inst.cell(row=r, column=1, value=line)
    ws_inst.column_dimensions["A"].width = 70

    wb.save(f"runs/{run_id}/{prefix}competitor_data.xlsx")


def _save_entity_mapping_xlsx(rows: list[dict], run_id: str, prefix: str = "05_"):
    """Save entity mapping review XLSX."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Entity Mapping Review"
        headers = ["observation_id", "source_name", "source_app_id", "source_app_name",
                   "candidate_competitor_id", "candidate_app_name",
                   "match_score", "match_reason", "needs_human_confirm",
                   "human_confirm", "human_note"]
        for c, h in enumerate(headers, 1):
            ws.cell(row=1, column=c, value=h).font = Font(bold=True, color="FFFFFF")
            ws.cell(row=1, column=c).fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        for r, row in enumerate(rows, 2):
            for c, key in enumerate(headers, 1):
                ws.cell(row=r, column=c, value=row.get(key, ""))

        wb.save(f"runs/{run_id}/{prefix}entity_mapping_review.xlsx")
    except ImportError:
        pass  # openpyxl not available
