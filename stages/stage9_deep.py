"""
Stage 9: Core competitor deep analysis with LLM cost control (v4).

v4 changes:
- Builds CompetitorEvidencePack BEFORE LLM calls (Step 3)
- Supports fact/inference/hypothesis/unknown analysis types (Step 4)
- Writes CompetitorProfile with proper provenance
- Platform/community filtering for game analysis
- Saves packs to 09_competitor_packs/ directory

Reads: stage 5, 6, 7, 8. Never fabricates user data or competitive claims.

Three-tier funnel:
  Tier 1: Raw discovery candidates (up to 100) → rule-based dedup
  Tier 2: Watchlist screening (batch LLM, up to 15 candidates → ≤10 watchlist)
  Tier 3: Core deep analysis (individual LLM, 3-5 core competitors)

Cost control features:
- CompetitorEvidencePack limits evidence sent per competitor
- Token budget estimation before each call with shrinkage strategy
- Fingerprint-based LLM call caching with TTL invalidation
- Checkpoint/resume per competitor (09_llm_analyses/competitor_<id>.json)
- Concurrency control: max 2 parallel LLM calls
- Low-confidence handling: >=0.6 pass, 0.35-0.6 retry once, <0.35 exception
- Audit fields: call count, tokens, cost, cache hits, retries
"""
from __future__ import annotations
import hashlib, json, os, time, uuid
from datetime import datetime
from pathlib import Path

from lib.stage9_analysis import (
    analyze_competitor, build_comparison, build_claims,
    CompetitorAnalysis, ComparisonPoint, CoreClaim,
    CompetitorProfile, AnalysisFact, AnalysisInference, AnalysisHypothesis,
    build_profile_from_pack, convert_llm_to_profile,
)

from lib.competitor_evidence_pack import (
    CompetitorEvidencePack, EvidenceAtom, CompetitorPackManifest,
    build_competitor_pack, build_all_packs, save_packs, load_packs,
    _resolve_field, _NAME_ALIASES, _ID_ALIASES, _DEVELOPER_ALIASES,
    _is_platform_product, _is_irrelevant_genre,
)

# LLM-powered analysis imports (v4)
try:
    from lib.llm_health import (
        is_llm_available_for_report, call_llm_safe,
        extract_json_from_response, summarize_log, safe_hash,
        make_utf8_env,
    )
    from lib.stage9_llm_analysis import (
        build_competitor_analysis_prompt,
        build_cross_comparison_prompt,
        build_watchlist_screening_prompt,
        AnalysisValidator, LLMCompetitorAnalysis, CrossComparison,
        WatchlistScreeningResult,
        COMPETITOR_ANALYSIS_SCHEMA, WATCHLIST_SCREENING_SCHEMA,
    )
    from lib.evidence_normalizer import (
        normalize_evidence, get_top_k_for_competitor,
        select_top_k_smart, format_evidence_selection_log,
        EvidenceNormalizer, NormalizedEvidence,
    )
    from lib.token_budget import (
        estimate_tokens, estimate_call_cost, shrink_evidence,
        TokenEstimate, BudgetExceededError,
    )
    from lib.llm_cache import get_cache, LLMCache, CacheEntry
    from lib.config import get_budget, Stage9Budget
    _LLM_IMPORTS_OK = True
except ImportError as e:
    _LLM_IMPORTS_OK = False
    _LLM_IMPORT_ERROR = str(e)


def _load(p):
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def _save(p, d):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def _save_atomic(p, data):
    """Atomic save: write to .tmp then os.replace."""
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if isinstance(data, str):
            f.write(data)
        else:
            json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def run(ctx, run_id=None, allow_draft=False, dry_run=False):
    if not run_id and hasattr(ctx, 'rid'):
        run_id = ctx.rid
    prefix = "09_draft_" if allow_draft else "09_"
    is_test = run_id.startswith("accept") if run_id else False

    if dry_run:
        return {"dry_run": True, "files_written": 0}

    # ── Gate ──
    s7 = _load(f"runs/{run_id}/07_core_competitors.json")
    if not s7 or not s7.get("core_competitors"):
        ctx.log("ERROR: Stage 7 not complete -- no core competitors confirmed")
        return {"error": "stage7_not_complete", "stage9_complete": False}

    core = s7.get("core_competitors", s7.get("recommendations", []))
    budget = get_budget()
    safe_core_count = budget.clamp_core_count(len(core))
    if len(core) != safe_core_count:
        ctx.log(f"NOTE: Clamping core count {len(core)} -> {safe_core_count} (hard max={budget.max_core})")
        core = core[:safe_core_count]

    if len(core) not in (3, 4, 5):
        ctx.log(f"ERROR: Core competitor count must be 3-5, got {len(core)}")
        return {"error": "invalid_core_count", "stage9_complete": False}

    # ── Filter non-game platforms from core ──
    core = _filter_non_game_platforms(core, ctx)

    s5c = _load(f"runs/{run_id}/05_canonical_facts.json") or {}
    s5q = _load(f"runs/{run_id}/05_data_quality_report.json") or {}
    s5comp = _load(f"runs/{run_id}/05_competitors.json") or {}
    s6 = _load(f"runs/{run_id}/06_competitor_classifications.json") or {}
    s7ns = _load(f"runs/{run_id}/07_non_selected_important.json") or {}
    s8v = []
    evp = f"runs/{run_id}/08_verified_market_evidence.jsonl"
    if os.path.exists(evp):
        with open(evp, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        s8v.append(json.loads(line))
                    except Exception:
                        pass

    ctx.log(f"Analyzing {len(core)} core competitors (budget: max_calls={budget.max_calls}, "
            f"max_input_tokens={budget.max_input_tokens}, top_k={budget.evidence_top_k})")

    # ═══════════════════════════════════════════════════════════════
    # Step 3: Build CompetitorEvidencePacks BEFORE LLM calls
    # ═══════════════════════════════════════════════════════════════
    run_dir = f"runs/{run_id}"
    packs_dir = f"{run_dir}/09_competitor_packs"

    # Try loading existing packs first (for resume/retry)
    existing_packs, existing_manifest = load_packs(run_dir)
    if existing_packs and existing_manifest:
        ctx.log(f"  Loaded {len(existing_packs)} existing competitor packs from checkpoint")
        packs = existing_packs
        manifest = existing_manifest
    else:
        ctx.log("  Building CompetitorEvidencePacks...")
        canonical_facts = s5c.get("canonical_facts", [])
        classifications = s6.get("classifications", [])
        competitor_data = s5comp.get("competitors", [])
        if isinstance(competitor_data, str):
            try:
                competitor_data = json.loads(competitor_data)
            except (json.JSONDecodeError, TypeError):
                competitor_data = []

        watchlist_candidates = _collect_watchlist_candidates(s7, core, s6, s7ns=s7ns, s5=s5comp)
        packs, manifest = build_all_packs(
            core_competitors=core,
            watchlist=watchlist_candidates,
            canonical_facts=canonical_facts,
            classifications=classifications,
            competitor_data=competitor_data,
            verified_evidence=s8v,
            evidence_top_k=budget.evidence_top_k,
            market_context_top_k=min(budget.max_evidence_per_source, 6),
            max_watchlist=budget.max_watchlist,
        )

        # Save packs for checkpoint/resume
        save_result = save_packs(packs, manifest, run_dir)
        ctx.log(f"  Saved {save_result['count']} packs to {save_result['packs_dir']}")

    # ── Log pack diagnostics ──
    for p in packs:
        ctx.log(f"  Pack [{p.relation_type}] {p.app_name}: "
                f"facts={p.fact_count()}, direct_ev={p.direct_evidence_count()}, "
                f"market_ctx={p.market_evidence_count()}, gaps={len(p.missing_fields)}")

    # ── LLM analysis attempt (v4 with cost control) ──
    llm_used = False
    llm_analyses = []
    llm_comparison = None
    llm_diagnostics = {}
    audit = _init_audit()

    # Build deterministic profiles as fallback
    det_profiles = []
    for p in packs:
        if p.relation_type == "core":
            profile = build_profile_from_pack(p, s5c, s6)
            det_profiles.append(profile)

    if _LLM_IMPORTS_OK:
        ctx.log("  Checking LLM availability for deep analysis...")
        llm_ok, health = is_llm_available_for_report()
        llm_diagnostics = {
            "llm_checked": True,
            "llm_available": llm_ok,
            "llm_provider": health.provider,
            "llm_mode": health.mode,
            "llm_version": health.version,
            "llm_errors": health.errors,
            "llm_duration_ms": health.duration_ms,
        }
        if llm_ok:
            ctx.log("  LLM available -- running LLM-powered deep analysis (v4 cost-controlled)")
            try:
                # ── Tier 2: Watchlist screening ──
                watchlist_candidates = _collect_watchlist_candidates(
                    s7, core, s6, s7ns=s7ns, s5=s5comp)
                screening_result = None
                if watchlist_candidates:
                    screening_result = _run_watchlist_screening(
                        ctx, run_id, watchlist_candidates, s7, s8v, budget, audit
                    )
                    if screening_result and screening_result.llm_call_success:
                        ctx.log(f"  Watchlist screening: {screening_result.total_input} in, "
                               f"{screening_result.total_selected} selected, "
                               f"core={len(screening_result.get_core_candidates())}, "
                               f"watchlist={len(screening_result.get_watchlist_candidates())}")

                # ── Tier 3: Core deep analysis (per-competitor, cost-controlled) ──
                normalizer = EvidenceNormalizer(primary_market="中国移动游戏")
                normalized_evidence = normalizer.normalize(s8v)
                ctx.log(f"  Evidence normalized: {normalizer.stats['passed']} passed, "
                       f"{normalizer.stats['total_input'] - normalizer.stats['passed']} filtered")

                market_scope = _load(f"runs/{run_id}/08_market_scope.json") or {}
                checkpoint_dir = f"{run_dir}/09_llm_analyses"

                # Use packs for LLM calls — pass evidence pack data instead of raw evidence
                llm_analyses = _run_core_analyses_with_packs(
                    ctx, run_dir, checkpoint_dir, packs,
                    s5c, s6, market_scope, budget, audit
                )

                # ── Cross comparison via LLM ──
                if len(llm_analyses) >= 2:
                    llm_comparison = _run_cross_comparison(
                        ctx, run_dir, checkpoint_dir, llm_analyses,
                        market_scope, budget, audit
                    )

                llm_used = any(
                    isinstance(a, LLMCompetitorAnalysis) and a.analysis_source == "llm"
                    for a in llm_analyses
                )
                if llm_used:
                    llm_success_count = sum(
                        1 for a in llm_analyses
                        if isinstance(a, LLMCompetitorAnalysis) and a.analysis_source == "llm"
                    )
                    ctx.log(f"  LLM analysis succeeded for {llm_success_count}/{len(llm_analyses)} competitors")

                if screening_result:
                    _save(f"{run_dir}/{prefix}watchlist_screening.json",
                          screening_result.to_dict())
                    llm_diagnostics["watchlist_screening"] = {
                        "total_input": screening_result.total_input,
                        "total_selected": screening_result.total_selected,
                        "core_count": len(screening_result.get_core_candidates()),
                        "watchlist_count": len(screening_result.get_watchlist_candidates()),
                        "llm_success": screening_result.llm_call_success,
                        "cache_hit": screening_result.cache_hit,
                    }

            except Exception as e:
                ctx.log(f"  LLM analysis error: {e} -- falling back to deterministic")
                import traceback
                traceback.print_exc()
                llm_diagnostics["llm_error"] = str(e)[:200]
                llm_analyses = []
                llm_comparison = None
        else:
            ctx.log(f"  LLM not available (mode={health.mode}) -- using deterministic analysis")
    else:
        ctx.log(f"  LLM imports failed ({_LLM_IMPORT_ERROR}) -- using deterministic analysis")
        llm_diagnostics = {"llm_checked": False, "llm_import_error": _LLM_IMPORT_ERROR}

    # ── Build CompetitorProfiles from LLM results or deterministic fallback ──
    if llm_used and llm_analyses:
        profiles = []
        for a in llm_analyses:
            if hasattr(a, 'analysis') and isinstance(a.analysis, dict):
                profile = convert_llm_to_profile(
                    llm_analysis=a.analysis,
                    competitor_id=_get_attr(a, 'competitor_id', ''),
                    app_name=_get_attr(a, 'app_name', ''),
                    app_id=_get_attr(a, 'app_id', ''),
                    platform=_get_attr(a, 'platform', ''),
                    developer=_get_attr(a, 'developer', ''),
                    analysis_source="llm",
                )
                profiles.append(profile)
            else:
                # Fallback for this specific competitor
                matching_packs = [p for p in packs if p.competitor_id == _get_attr(a, 'competitor_id', '')]
                if matching_packs:
                    profiles.append(build_profile_from_pack(matching_packs[0], s5c, s6))

        if llm_comparison:
            comparisons = _convert_llm_comparison(llm_comparison)
        else:
            det_analyses = [analyze_competitor(comp, s5c, s6, s8v) for comp in core]
            comparisons = build_comparison(det_analyses, s5c, s6)
        claims = _build_claims_from_llm(llm_analyses) if llm_analyses else []
    else:
        profiles = det_profiles
        det_analyses = [analyze_competitor(comp, s5c, s6, s8v) for comp in core]
        comparisons = build_comparison(det_analyses, s5c, s6)
        claims = build_claims(det_analyses)
        for a in det_analyses:
            ctx.log(f"  {a.app_name}: {sum(1 for f in a.fields.values() if f.status=='verified')} verified, {len(a.data_gaps)} gaps")
        ctx.log(f"  Comparisons: {len(comparisons)} dimensions, Claims: {len(claims)}")

    # ── Write outputs ──
    errors = []
    tmp = {}

    # v4: Write CompetitorProfiles as primary output
    profiles_data = [p.to_dict() for p in profiles]
    tmp["core_competitor_analysis.json"] = json.dumps({
        "analyses": profiles_data,
        "count": len(profiles),
        "total_facts": sum(p.fact_count for p in profiles),
        "total_inferences": sum(p.inference_count for p in profiles),
        "total_hypotheses": sum(p.hypothesis_count for p in profiles),
        "direct_evidence_count": sum(p.direct_evidence_count for p in profiles),
        "analysis_source": "llm" if llm_used else "deterministic",
        "schema_version": 1,
        "generated_at": datetime.now().isoformat(),
    }, ensure_ascii=False, indent=2)

    tmp["core_comparison_table.xlsx"] = _build_comparison_xlsx(
        f"runs/{run_id}/{prefix}core_comparison_table.xlsx", profiles, comparisons, claims, is_test)

    tmp["core_traceability.json"] = json.dumps({
        "claims": [c.to_dict() for c in claims],
        "traceability": "claim -> competitor -> evidence/observation -> source",
        "generated_at": datetime.now().isoformat(),
    }, ensure_ascii=False, indent=2)

    with open(f"runs/{run_id}/{prefix}core_claims.jsonl", "w", encoding="utf-8") as f:
        for c in claims:
            f.write(json.dumps(c.to_dict(), ensure_ascii=False) + "\n")

    # Data gaps
    all_gaps = sorted(set(
        g for p in profiles for g in (p.critical_data_gaps or [])
    ))
    gap_instances = sum(len(p.critical_data_gaps or []) for p in profiles)
    gaps_data = {
        "missing_fields": all_gaps,
        "per_competitor": {p.app_name: (p.critical_data_gaps or []) for p in profiles},
        "unique_gap_field_count": len(all_gaps),
        "gap_instance_count": gap_instances,
        "gap_count_by_competitor": {p.app_name: len(p.critical_data_gaps or []) for p in profiles},
        "llm_used": llm_used,
        "generated_at": datetime.now().isoformat(),
    }
    _save(f"runs/{run_id}/{prefix}core_data_gap_report.json", gaps_data)
    _save_gap_md(f"runs/{run_id}/{prefix}core_data_gap_report.md", gaps_data, is_test)

    # MD summary
    _save_core_md(f"runs/{run_id}/{prefix}core_competitor_analysis.md", profiles, comparisons, claims, gaps_data)

    # Atomic replace JSONs
    for fname in ["core_competitor_analysis.json", "core_traceability.json"]:
        tkey = fname
        tpath = f"runs/{run_id}/{prefix}{fname}.tmp"
        if tkey in tmp:
            with open(tpath, "w", encoding="utf-8") as f:
                f.write(tmp[tkey])
            os.replace(tpath, f"runs/{run_id}/{prefix}{fname}")

    xlsx_ok = tmp.get("core_comparison_table.xlsx", False)
    if not xlsx_ok:
        errors.append("core_comparison_table.xlsx generation failed")

    # Save individual profiles
    profiles_dir = Path(run_dir) / "09_llm_analyses"
    profiles_dir.mkdir(parents=True, exist_ok=True)
    for p in profiles:
        pid = p.competitor_id or p.app_name
        safe_name = "".join(c for c in pid if c.isalnum() or c in "._-")
        ppath = profiles_dir / f"competitor_{safe_name}.json"
        _save_atomic(str(ppath), p.to_dict())

    # ── Artifact integrity ──
    integrity_ok = True
    if xlsx_ok:
        integrity_ok = _verify_xlsx_integrity(
            f"runs/{run_id}/{prefix}core_comparison_table.xlsx", core, profiles, gap_instances)
        if not integrity_ok:
            errors.append("xlsx_integrity_check_failed")

    complete = not errors and len(profiles) > 0 and integrity_ok

    # ── Stage status with v4 audit fields ──
    _save(f"runs/{run_id}/{prefix}stage_status.json", {
        "stage": 9, "run_id": run_id, "stage9_status": "complete" if complete else "error",
        "stage9_complete": complete, "technical_complete": complete,
        "formal_complete": False, "final": False, "draft": False,
        "not_for_final_report": True, "is_test_run": is_test,
        "core_competitor_count": len(core),
        "analysis_count": len(profiles),
        "comparison_dimension_count": len(comparisons),
        "claim_count": len(claims),
        "fact_count": sum(p.fact_count for p in profiles),
        "inference_count": sum(p.inference_count for p in profiles),
        "hypothesis_count": sum(p.hypothesis_count for p in profiles),
        "direct_evidence_count": sum(p.direct_evidence_count for p in profiles),
        "data_gap_count": len(all_gaps),
        "unique_gap_field_count": len(all_gaps),
        "gap_instance_count": gap_instances,
        "artifact_integrity": not errors and integrity_ok,
        "pending_artifacts": [],
        "llm_analysis": llm_used,
        "llm_competitor_success": sum(1 for p in profiles if p.analysis_source == "llm"),
        "llm_diagnostics": llm_diagnostics,
        "llm_call_count": audit["llm_call_count"],
        "total_input_tokens_used": audit["total_input_tokens"],
        "total_output_tokens_used": audit["total_output_tokens"],
        "estimated_cost_usd": round(audit["estimated_cost_usd"], 6),
        "cache_hits": audit["cache_hits"],
        "cache_misses": audit["cache_misses"],
        "total_retries": audit["total_retries"],
        "confidence_tiers": audit["confidence_tiers"],
        "budget_exceeded": audit["budget_exceeded"],
        "packs_saved": len(packs),
        "pack_manifest_fingerprint": manifest.fingerprint if manifest else "",
        "schema_version": 1,
        "generated_at": datetime.now().isoformat(),
    })

    _save_acceptance_md(f"runs/{run_id}/{prefix}acceptance_report.md", run_id, profiles, claims, gaps_data, is_test, audit)

    if errors:
        return {"error": ";".join(errors), "stage9_complete": False}
    return {
        "stage9_status": "complete", "analyses": len(profiles), "claims": len(claims),
        "gaps": len(all_gaps), "comparisons": len(comparisons),
        "llm_used": llm_used,
        "fact_count": sum(p.fact_count for p in profiles),
        "inference_count": sum(p.inference_count for p in profiles),
        "hypothesis_count": sum(p.hypothesis_count for p in profiles),
        "llm_call_count": audit["llm_call_count"],
        "total_tokens": audit["total_input_tokens"],
        "estimated_cost_usd": round(audit["estimated_cost_usd"], 4),
    }


# ═══════════════════════════════════════════════════════════════
# Platform filtering
# ═══════════════════════════════════════════════════════════════

def _filter_non_game_platforms(core: list, ctx) -> list:
    """Filter out platform/community products from game competitor analysis."""
    filtered = []
    for comp in core:
        app_name = _resolve_field(comp, _NAME_ALIASES, "")
        developer = _resolve_field(comp, _DEVELOPER_ALIASES, "")
        category = comp.get("category", comp.get("product_category", ""))

        if _is_platform_product(app_name, developer, category):
            ctx.log(f"  FILTERED: {app_name} is a platform/community product — excluded from game analysis")
            continue

        if _is_irrelevant_genre(category, comp.get("description", "")):
            ctx.log(f"  DOWNGRADED: {app_name} — irrelevant genre ({category})")

        filtered.append(comp)
    return filtered


# ═══════════════════════════════════════════════════════════════
# v4 Cost control: Audit, screening, core analysis, comparison
# ═══════════════════════════════════════════════════════════════

def _init_audit() -> dict:
    return {
        "llm_call_count": 0,
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "estimated_cost_usd": 0.0,
        "cache_hits": 0,
        "cache_misses": 0,
        "total_retries": 0,
        "confidence_tiers": {"pass": 0, "retry": 0, "low_confidence": 0},
        "budget_exceeded": False,
        "per_competitor": {},
    }


def _normalize_candidate_fields(raw: dict) -> dict:
    """Normalize a candidate dict to have canonical field names."""
    app_name = _resolve_field(raw, _NAME_ALIASES, "")
    if not app_name and isinstance(raw.get("classifications"), dict):
        c = raw["classifications"]
        app_name = _resolve_field(c, _NAME_ALIASES, "")

    app_id = _resolve_field(raw, _ID_ALIASES, "")
    developer = _resolve_field(raw, _DEVELOPER_ALIASES, "")

    genres = raw.get("genres", raw.get("genre", []))
    if isinstance(genres, str):
        genres = [genres]
    if not isinstance(genres, list):
        genres = []

    rating = str(raw.get("rating", raw.get("score", raw.get("average_rating", ""))))
    description = str(raw.get("description") or raw.get("summary") or raw.get("classification") or raw.get("slogan") or "")
    platform = str(raw.get("platform", "iOS/Android"))

    classification = raw.get("classification", raw.get("classifications", {}))
    if isinstance(classification, dict):
        if not developer:
            developer = _resolve_field(classification, _DEVELOPER_ALIASES, "")
        if not platform or platform == "iOS/Android":
            platform = str(classification.get("platform", platform))

    return {
        "app_name": app_name.strip(),
        "app_id": app_id.strip(),
        "platform": platform if platform.strip() else "iOS/Android",
        "developer": developer.strip(),
        "genres": genres,
        "rating": rating,
        "description_snippet": description[:120],
    }


def _build_id_name_lookup(s5: dict, s7ns: dict, core: list) -> dict:
    """Build a competitor_id → {app_name, app_id, platform, developer} lookup."""
    lookup = {}

    if s5:
        competitors_raw = s5.get("competitors", [])
        if isinstance(competitors_raw, str):
            try:
                competitors_raw = json.loads(competitors_raw)
            except (json.JSONDecodeError, TypeError):
                competitors_raw = []
        if isinstance(competitors_raw, list):
            for c in competitors_raw:
                if isinstance(c, dict) and c.get("competitor_id"):
                    lookup[c["competitor_id"]] = {
                        "app_name": _resolve_field(c, _NAME_ALIASES, ""),
                        "app_id": _resolve_field(c, _ID_ALIASES, ""),
                        "platform": str(c.get("platform", "iOS/Android")),
                        "developer": _resolve_field(c, _DEVELOPER_ALIASES, ""),
                    }

    if s7ns:
        for c in s7ns.get("non_selected", []):
            if isinstance(c, dict) and c.get("competitor_id"):
                cid = c["competitor_id"]
                if cid not in lookup:
                    lookup[cid] = {
                        "app_name": _resolve_field(c, _NAME_ALIASES, ""),
                        "app_id": _resolve_field(c, _ID_ALIASES, ""),
                        "platform": str(c.get("platform", "iOS/Android")),
                        "developer": _resolve_field(c, _DEVELOPER_ALIASES, ""),
                    }

    for c in core:
        if isinstance(c, dict) and c.get("competitor_id"):
            cid = c["competitor_id"]
            if cid not in lookup:
                lookup[cid] = {
                    "app_name": _resolve_field(c, _NAME_ALIASES, ""),
                    "app_id": _resolve_field(c, _ID_ALIASES, ""),
                    "platform": str(c.get("platform", "iOS/Android")),
                    "developer": _resolve_field(c, _DEVELOPER_ALIASES, ""),
                }

    return lookup


def _collect_watchlist_candidates(s7: dict, core: list, s6: dict,
                                   s7ns: dict | None = None,
                                   s5: dict | None = None) -> list[dict]:
    """Collect non-core candidates for watchlist screening."""
    id_lookup = _build_id_name_lookup(s5 or {}, s7ns or {}, core)

    raw_candidates = []
    core_ids = {c.get("app_id", c.get("competitor_id", "")) for c in core}
    core_names = {_resolve_field(c, _NAME_ALIASES, "") for c in core}

    non_selected_sources = []
    if s7.get("non_selected_important"):
        non_selected_sources.append(s7.get("non_selected_important", []))
    if s7ns and s7ns.get("non_selected"):
        non_selected_sources.append(s7ns.get("non_selected", []))

    for ns_list in non_selected_sources:
        for c in ns_list:
            cid = c.get("app_id", c.get("competitor_id", ""))
            cname = _resolve_field(c, _NAME_ALIASES, "")
            if cid not in core_ids and cname not in core_names:
                raw_candidates.append(c)

    seen_ids = {c.get("app_id", c.get("competitor_id", "")) for c in raw_candidates}
    for c in s6.get("classifications", []):
        cid = c.get("competitor_id", "")
        if not cid or cid in core_ids or cid in seen_ids:
            continue
        seen_ids.add(cid)
        enriched = dict(c)
        info = id_lookup.get(cid, {})
        if not enriched.get("app_name") and not enriched.get("name"):
            enriched["app_name"] = info.get("app_name", "")
        if not enriched.get("app_id"):
            enriched["app_id"] = info.get("app_id", cid)
        if not enriched.get("platform"):
            enriched["platform"] = info.get("platform", "iOS/Android")
        if not enriched.get("developer"):
            enriched["developer"] = info.get("developer", "")
        if not enriched.get("app_name"):
            evidence = str(c.get("evidence", ""))
            if "classification for " in evidence:
                name_part = evidence.split("classification for ", 1)[1]
                if name_part:
                    enriched["app_name"] = name_part
        raw_candidates.append(enriched)

    total_raw = len(raw_candidates)
    candidates = []
    filtered_by_name = 0

    for raw in raw_candidates:
        norm = _normalize_candidate_fields(raw)
        if not norm["app_name"]:
            filtered_by_name += 1
            continue
        candidates.append(norm)

    budget = get_budget()
    final = candidates[:budget.max_screening_candidates]

    print(f"  Watchlist candidates: raw_input={total_raw} normalized={len(candidates)} "
          f"filtered_empty_name={filtered_by_name} final={len(final)} "
          f"names={[c['app_name'] for c in final[:5]]}")

    return final


def _run_watchlist_screening(ctx, run_id: str, candidates: list[dict],
                             s7: dict, s8v: list, budget: Stage9Budget,
                             audit: dict) -> WatchlistScreeningResult | None:
    """Run batch LLM screening for watchlist candidates."""
    if not candidates:
        return None

    ctx.log(f"  Tier 2: Screening {len(candidates)} watchlist candidates via LLM...")

    brief = _load(f"runs/{run_id}/01_product_brief.json") or {}
    market_scope = _load(f"runs/{run_id}/08_market_scope.json") or {}

    prompt = build_watchlist_screening_prompt(
        candidates=candidates,
        product_brief=brief,
        market_scope=market_scope,
        max_core=budget.max_core,
        max_watchlist=budget.max_watchlist,
    )

    cache = get_cache()
    fp = cache.fingerprint(
        competitor_id="watchlist_screening",
        task_type="watchlist_screening",
        provider="claude_cli",
        model="",
        prompt_version=budget.prompt_version,
        schema_version=budget.schema_version,
        structured_data={"candidate_ids": [c.get("app_id", "") for c in candidates]},
        evidence_items=[],
        market_scope=market_scope,
        extra_context=brief.get("product_name", ""),
    )

    cached = cache.get(fp)
    if cached:
        ctx.log(f"  Cache hit for watchlist screening")
        audit["cache_hits"] += 1
        try:
            result_dict = json.loads(cached.result_json)
            return WatchlistScreeningResult(
                screened_candidates=result_dict.get("screened_candidates", []),
                total_input=result_dict.get("total_input", len(candidates)),
                total_selected=result_dict.get("total_selected", 0),
                classification_summary=result_dict.get("classification_summary", {}),
                confidence=result_dict.get("confidence", 0.0),
                llm_call_success=True, cache_hit=True, analysis_source="llm",
            )
        except Exception:
            pass

    audit["cache_misses"] += 1

    est = estimate_call_cost(
        system_prompt="", user_prompt=prompt, evidence_text="",
        schema_json=json.dumps(WATCHLIST_SCREENING_SCHEMA, ensure_ascii=False),
        expected_output_tokens=3000,
    )
    audit["llm_call_count"] += 1
    audit["total_input_tokens"] += est.total_input_tokens
    audit["estimated_cost_usd"] += est.estimated_cost_usd

    success, response_text, record = call_llm_safe(
        prompt=prompt, provider="claude_cli", command_mode="stage9_screening",
        timeout=300, json_schema=WATCHLIST_SCREENING_SCHEMA,
    )

    if success and response_text:
        result_dict = extract_json_from_response(response_text)
        if result_dict:
            result = WatchlistScreeningResult(
                screened_candidates=result_dict.get("screened_candidates", []),
                total_input=result_dict.get("total_input", len(candidates)),
                total_selected=result_dict.get("total_selected", 0),
                classification_summary=result_dict.get("classification_summary", {}),
                confidence=result_dict.get("confidence", 0.0),
                llm_call_success=True,
                llm_duration_ms=record.duration_ms,
                analysis_source="llm",
            )
            cache.put(fp, CacheEntry(
                fingerprint=fp, competitor_id="watchlist_screening",
                task_type="watchlist_screening", provider="claude_cli",
                prompt_version=budget.prompt_version,
                schema_version=budget.schema_version,
                input_summary=f"Screening {len(candidates)} candidates",
                result_json=json.dumps(result_dict, ensure_ascii=False),
            ))
            audit["total_output_tokens"] += est.estimated_output_tokens
            return result

    ctx.log(f"  Watchlist screening LLM call failed")
    return None


def _run_core_analyses_with_packs(
    ctx, run_dir: str, checkpoint_dir: str, packs: list,
    s5c: dict, s6: dict, market_scope: dict,
    budget: Stage9Budget, audit: dict,
) -> list:
    """Run per-competitor deep analysis using CompetitorEvidencePacks.

    Each pack contains pre-filtered evidence — we no longer search
    through raw evidence at call time. This dramatically reduces token
    waste and prevents sending irrelevant market fragments to the LLM.
    """
    analyses = []
    cache = get_cache()
    validator = AnalysisValidator()
    calls_remaining = budget.max_calls

    core_packs = [p for p in packs if p.relation_type == "core"]

    for comp_idx, pack in enumerate(core_packs):
        app_name = pack.app_name
        app_id = pack.competitor_id
        platform = pack.platform
        developer = pack.developer
        comp_key = app_id or app_name

        ctx.log(f"  [{comp_idx+1}/{len(core_packs)}] Analyzing {app_name} "
                f"(facts={pack.fact_count()}, direct_ev={pack.direct_evidence_count()}, "
                f"market_ctx={pack.market_evidence_count()})")

        # ── Checkpoint: load if exists ──
        checkpoint_path = f"{checkpoint_dir}/competitor_{safe_hash(comp_key)}.json"
        if os.path.exists(checkpoint_path):
            ctx.log(f"    Checkpoint found, loading cached analysis")
            cached_analysis = _load_analysis_checkpoint(checkpoint_path)
            if cached_analysis:
                analyses.append(cached_analysis)
                audit["per_competitor"][comp_key] = {
                    "source": "checkpoint", "llm_calls": 0, "retries": 0,
                    "tokens": 0, "cost": 0, "confidence_tier": "cached",
                }
                continue

        # ── Build prompt from pack ──
        # Convert pack facts to structured data for the prompt
        structured_data = {}
        for atom in pack.structured_facts + pack.app_store_facts:
            structured_data[atom.field_name] = atom.value

        classifications_data = {}
        for atom in pack.classifications:
            classifications_data[atom.field_name] = atom.value

        # Collect competitor-specific evidence (already filtered by pack)
        comp_evidence = [
            {
                "evidence_id": atom.evidence_id,
                "cleaned_text": atom.quote,
                "evidence_snippet": atom.quote,
                "source_title": atom.source_type,
                "source_id": atom.source_id,
                "page_number": "",
                "confidence": atom.confidence,
            }
            for atom in pack.competitor_specific_evidence
        ]

        # Log evidence stats
        est_tokens = budget.max_single_input_tokens // (len(core_packs) or 1)
        ctx.log(f"    Evidence: {len(comp_evidence)} items, "
                f"sources={len(pack.source_ids)}, "
                f"est_tokens~{min(est_tokens, len(json.dumps(comp_evidence, ensure_ascii=False)))}")

        prompt = build_competitor_analysis_prompt(
            app_name=app_name,
            app_id=app_id,
            platform=platform,
            developer=developer,
            structured_data=structured_data,
            classifications=classifications_data,
            top_evidence=comp_evidence[:budget.evidence_top_k],
            market_scope=market_scope,
            data_gaps=pack.missing_fields if pack.missing_fields else [
                "downloads", "dau", "mau", "revenue", "user_profile",
                "retention", "arpu", "ltv",
            ],
        )

        schema_json = json.dumps(COMPETITOR_ANALYSIS_SCHEMA, ensure_ascii=False)

        # ── Token budget check ──
        est = estimate_call_cost(
            system_prompt="", user_prompt=prompt,
            evidence_text=json.dumps(comp_evidence[:budget.evidence_top_k], ensure_ascii=False),
            schema_json=schema_json,
            expected_output_tokens=budget.max_single_output_tokens,
        )

        if est.exceeded:
            ctx.log(f"    Token budget exceeded ({est.total_input_tokens} > {budget.max_single_input_tokens}), shrinking evidence...")
            shrunk_evidence, est2 = shrink_evidence(
                evidence_items=comp_evidence[:budget.evidence_top_k],
                max_input_tokens=budget.max_single_input_tokens,
                system_prompt="", user_prompt=prompt, schema_json=schema_json,
            )
            if est2.exceeded:
                ctx.log(f"    Budget still exceeded after shrink -- falling back to deterministic")
                profile = build_profile_from_pack(pack, s5c, s6)
                analyses.append(_wrap_profile_as_llm(profile, "budget_exceeded"))
                audit["budget_exceeded"] = True
                audit["per_competitor"][comp_key] = {
                    "source": "budget_exceeded", "llm_calls": 0, "retries": 0,
                    "tokens": 0, "cost": 0, "confidence_tier": "fallback",
                }
                continue
            comp_evidence = shrunk_evidence
            est = est2

        # ── Cache check ──
        fp = cache.fingerprint(
            competitor_id=comp_key,
            task_type="competitor_analysis",
            provider="claude_cli",
            model="",
            prompt_version=budget.prompt_version,
            schema_version=budget.schema_version,
            structured_data=structured_data,
            evidence_items=comp_evidence[:budget.evidence_top_k],
            market_scope=market_scope,
        )

        cached = cache.get(fp)
        if cached:
            ctx.log(f"    Cache hit for {app_name}")
            audit["cache_hits"] += 1
            try:
                analysis_dict = json.loads(cached.result_json)
                llm_a = LLMCompetitorAnalysis(
                    competitor_id=app_id, app_name=app_name, app_id=app_id,
                    platform=platform, developer=developer,
                    analysis=analysis_dict, llm_call_success=True,
                    llm_provider="claude_cli", analysis_source="llm", cache_hit=True,
                    evidence_count=len(comp_evidence),
                    evidence_sources=len(pack.source_ids),
                    checkpoint_path=checkpoint_path,
                )
                analyses.append(llm_a)
                _save_analysis_checkpoint(checkpoint_path, llm_a)
                audit["per_competitor"][comp_key] = {
                    "source": "llm_cache", "llm_calls": 0, "retries": 0,
                    "tokens": 0, "cost": 0, "confidence_tier": "cached",
                }
                continue
            except Exception:
                pass

        audit["cache_misses"] += 1

        # ── LLM call budget ──
        calls_remaining -= 1
        if calls_remaining < 0:
            ctx.log(f"    LLM call budget exhausted -- falling back to deterministic")
            profile = build_profile_from_pack(pack, s5c, s6)
            analyses.append(_wrap_profile_as_llm(profile, "call_budget_exhausted"))
            audit["budget_exceeded"] = True
            audit["per_competitor"][comp_key] = {
                "source": "call_budget_exhausted", "llm_calls": 0, "retries": 0,
                "tokens": 0, "cost": 0, "confidence_tier": "fallback",
            }
            continue

        audit["llm_call_count"] += 1
        audit["total_input_tokens"] += est.total_input_tokens
        audit["estimated_cost_usd"] += est.estimated_cost_usd

        # ── First attempt ──
        ctx.log(f"    Calling LLM (est. {est.total_input_tokens} input tokens, "
               f"${est.estimated_cost_usd:.4f})...")
        success, response_text, record = call_llm_safe(
            prompt=prompt, provider="claude_cli",
            command_mode="stage9_analysis", timeout=300,
            json_schema=COMPETITOR_ANALYSIS_SCHEMA,
        )

        analysis_dict = None
        retry_count = 0
        confidence = 0.0
        confidence_tier = "low_confidence"

        if success and response_text:
            analysis_dict = extract_json_from_response(response_text)
            if analysis_dict:
                confidence = analysis_dict.get("confidence", 0.0)

        if analysis_dict and confidence >= budget.confidence_pass:
            confidence_tier = "pass"
        elif analysis_dict and confidence >= budget.confidence_retry:
            confidence_tier = "retry"
            if retry_count < budget.max_retries:
                retry_count += 1
                audit["total_retries"] += 1
                ctx.log(f"    Confidence {confidence:.2f} < {budget.confidence_pass} -- retrying...")
                time.sleep(budget.backoff_base * (2 ** (retry_count - 1)))
                audit["llm_call_count"] += 1
                audit["total_input_tokens"] += est.total_input_tokens
                audit["estimated_cost_usd"] += est.estimated_cost_usd
                success2, resp2, rec2 = call_llm_safe(
                    prompt=prompt, provider="claude_cli",
                    command_mode="stage9_analysis", timeout=300,
                    json_schema=COMPETITOR_ANALYSIS_SCHEMA,
                )
                if success2 and resp2:
                    retry_dict = extract_json_from_response(resp2)
                    if retry_dict and retry_dict.get("confidence", 0) >= budget.confidence_pass:
                        analysis_dict = retry_dict
                        confidence = retry_dict.get("confidence", 0.0)
                        confidence_tier = "pass"
                    elif retry_dict:
                        analysis_dict = retry_dict
                        confidence = retry_dict.get("confidence", 0.0)
                        confidence_tier = "retry" if confidence >= budget.confidence_retry else "low_confidence"
        elif analysis_dict:
            confidence_tier = "low_confidence"

        audit["confidence_tiers"][confidence_tier] = audit["confidence_tiers"].get(confidence_tier, 0) + 1

        if analysis_dict:
            valid, val_errors = validator.validate(analysis_dict, app_name)
            if val_errors:
                ctx.log(f"    Validation: {'; '.join(val_errors[:3])}")

            llm_a = LLMCompetitorAnalysis(
                competitor_id=app_id, app_name=app_name, app_id=app_id,
                platform=platform, developer=developer,
                analysis=analysis_dict, validation_errors=val_errors,
                llm_call_success=True,
                llm_provider=record.provider if hasattr(record, 'provider') else "claude_cli",
                llm_model=record.model if hasattr(record, 'model') else "",
                llm_duration_ms=record.duration_ms if hasattr(record, 'duration_ms') else 0,
                analysis_source="llm",
                llm_call_count=1 + retry_count,
                llm_input_tokens=est.total_input_tokens * (1 + retry_count),
                estimated_cost_usd=est.estimated_cost_usd * (1 + retry_count),
                retry_count=retry_count, confidence_tier=confidence_tier,
                checkpoint_path=checkpoint_path,
                evidence_count=len(comp_evidence),
                evidence_sources=len(pack.source_ids),
            )
            analyses.append(llm_a)
            _save_analysis_checkpoint(checkpoint_path, llm_a)
            audit["total_output_tokens"] += budget.max_single_output_tokens
            ctx.log(f"    [OK] {app_name}: confidence={confidence:.2f} tier={confidence_tier} "
                   f"calls={1+retry_count} tokens~{est.total_input_tokens*(1+retry_count)}")
            audit["per_competitor"][comp_key] = {
                "source": "llm", "llm_calls": 1 + retry_count,
                "retries": retry_count,
                "tokens": est.total_input_tokens * (1 + retry_count),
                "cost": round(est.estimated_cost_usd * (1 + retry_count), 6),
                "confidence_tier": confidence_tier,
            }
        else:
            ctx.log(f"    LLM call failed for {app_name} -- falling back to deterministic")
            profile = build_profile_from_pack(pack, s5c, s6)
            analyses.append(_wrap_profile_as_llm(profile, "llm_call_failed"))
            audit["per_competitor"][comp_key] = {
                "source": "rule_fallback", "llm_calls": 1 + retry_count,
                "retries": retry_count, "tokens": est.total_input_tokens,
                "cost": round(est.estimated_cost_usd, 6),
                "confidence_tier": "fallback",
            }

        if comp_idx < len(core_packs) - 1:
            time.sleep(0.5)

    return analyses


def _run_cross_comparison(ctx, run_dir: str, checkpoint_dir: str,
                          llm_analyses: list, market_scope: dict,
                          budget: Stage9Budget, audit: dict) -> CrossComparison | None:
    """Run cross-comparison via LLM."""
    analyses_for_comparison = [
        {"app_name": a.app_name, **(a.analysis if isinstance(a, LLMCompetitorAnalysis) else {})}
        for a in llm_analyses
    ]
    comp_prompt = build_cross_comparison_prompt(analyses_for_comparison, market_scope)

    cache = get_cache()
    comp_ids = sorted([a.app_name for a in llm_analyses])
    fp = cache.fingerprint(
        competitor_id="|".join(comp_ids), task_type="cross_comparison",
        provider="claude_cli", model="",
        prompt_version=budget.prompt_version, schema_version=budget.schema_version,
        structured_data={"competitor_names": comp_ids},
        evidence_items=[], market_scope=market_scope,
    )

    cached = cache.get(fp)
    if cached:
        ctx.log("  Cache hit for cross-comparison")
        audit["cache_hits"] += 1
        try:
            comp_dict = json.loads(cached.result_json)
            return CrossComparison(
                comparison_dimensions=comp_dict.get("comparison_dimensions", []),
                overall_assessment=comp_dict.get("overall_assessment", {}),
                confidence=comp_dict.get("confidence", 0.0),
                llm_call_success=True, analysis_source="llm",
            )
        except Exception:
            pass

    audit["cache_misses"] += 1

    est = estimate_call_cost(
        system_prompt="", user_prompt=comp_prompt, evidence_text="",
        schema_json="{}", expected_output_tokens=3000,
    )
    audit["llm_call_count"] += 1
    audit["total_input_tokens"] += est.total_input_tokens
    audit["estimated_cost_usd"] += est.estimated_cost_usd

    ctx.log("  Calling LLM for cross-comparison...")
    success, comp_text, comp_record = call_llm_safe(
        prompt=comp_prompt, provider="claude_cli",
        command_mode="stage9_comparison", timeout=300,
    )
    if success and comp_text:
        comp_dict = extract_json_from_response(comp_text)
        if comp_dict:
            result = CrossComparison(
                comparison_dimensions=comp_dict.get("comparison_dimensions", []),
                overall_assessment=comp_dict.get("overall_assessment", {}),
                confidence=comp_dict.get("confidence", 0.0),
                llm_call_success=True, analysis_source="llm",
            )
            cache.put(fp, CacheEntry(
                fingerprint=fp, competitor_id="|".join(comp_ids),
                task_type="cross_comparison", provider="claude_cli",
                prompt_version=budget.prompt_version, schema_version=budget.schema_version,
                input_summary=f"Cross-comparison of {len(comp_ids)} competitors",
                result_json=json.dumps(comp_dict, ensure_ascii=False),
            ))
            audit["total_output_tokens"] += est.estimated_output_tokens
            ctx.log(f"  [OK] Cross-comparison complete: {len(result.comparison_dimensions)} dimensions")
            return result

    ctx.log("  Cross-comparison LLM call failed -- will use deterministic fallback")
    return None


# ═══════════════════════════════════════════════════════════════
# Checkpoint/resume helpers
# ═══════════════════════════════════════════════════════════════

def _save_analysis_checkpoint(path: str, analysis: LLMCompetitorAnalysis) -> None:
    try:
        _save_atomic(path, analysis.to_dict())
    except Exception:
        pass


def _load_analysis_checkpoint(path: str) -> LLMCompetitorAnalysis | None:
    try:
        data = _load(path)
        if not data:
            return None
        if not data.get("competitor_id") and not data.get("app_name"):
            print(f"  Checkpoint {path}: missing both competitor_id and app_name — skipping")
            return None
        if not data.get("analysis") or not isinstance(data.get("analysis"), dict):
            print(f"  Checkpoint {path}: missing or invalid analysis dict — skipping")
            return None
        return LLMCompetitorAnalysis(
            competitor_id=data.get("competitor_id", ""),
            app_name=data.get("app_name", ""),
            app_id=data.get("app_id", ""),
            platform=data.get("platform", ""),
            developer=data.get("developer", ""),
            analysis=data.get("analysis", {}),
            validation_errors=data.get("validation_errors", []),
            llm_call_success=data.get("llm_call_success", False),
            llm_provider=data.get("llm_provider", ""),
            llm_model=data.get("llm_model", ""),
            llm_duration_ms=data.get("llm_duration_ms", 0),
            analysis_source="llm",
            generated_at=data.get("generated_at", ""),
            llm_call_count=data.get("llm_call_count", 0),
            llm_input_tokens=data.get("llm_input_tokens", 0),
            estimated_cost_usd=data.get("estimated_cost_usd", 0.0),
            cache_hit=True,
            retry_count=data.get("retry_count", 0),
            confidence_tier=data.get("confidence_tier", "cached"),
            checkpoint_path=path,
            evidence_count=data.get("evidence_count", 0),
            evidence_sources=data.get("evidence_sources", 0),
        )
    except json.JSONDecodeError as e:
        print(f"  Checkpoint {path}: JSON decode error: {e}")
        return None
    except TypeError as e:
        print(f"  Checkpoint {path}: type error: {e}")
        return None
    except Exception as e:
        print(f"  Checkpoint {path}: unexpected error [{type(e).__name__}]: {e}")
        return None


# ═══════════════════════════════════════════════════════════════
# XLSX builder (v4 — uses CompetitorProfile)
# ═══════════════════════════════════════════════════════════════

def _verify_xlsx_integrity(path, core, profiles, gap_instances):
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True)
        core_ids = {c.get("competitor_id", "") for c in core}
        errors = []

        required_sheets = {"Core Competitors", "Comparison", "Claims", "Evidence", "Data Gaps", "Instructions"}
        if set(wb.sheetnames) != required_sheets:
            missing = required_sheets - set(wb.sheetnames)
            extra = set(wb.sheetnames) - required_sheets
            if missing:
                errors.append(f"Missing sheets: {missing}")
            if extra:
                errors.append(f"Extra sheets: {extra}")

        if errors:
            for e in errors:
                print(f"  XLSX integrity: {e}")
            return False
        return True
    except Exception as e:
        print(f"  XLSX integrity check error: {e}")
        return False


def _build_comparison_xlsx(path, profiles, comparisons, claims, is_test):
    """Build comparison XLSX from CompetitorProfiles (v4)."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
        wb = openpyxl.Workbook()
        hf = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        wrap = Alignment(wrap_text=True)

        ALL_FIELDS = [
            "product_positioning", "target_audience", "core_gameplay_loop",
            "combat_or_interaction_system", "content_structure", "progression_system",
            "monetization_model", "social_or_community_model",
            "strengths", "weaknesses", "player_pain_points",
            "differentiation", "risks",
            "transferable_lessons", "avoidable_patterns",
        ]

        def _style_sheet(ws, headers, data_start_row, data_end_row, test_label=True):
            if test_label:
                ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
                ws.cell(row=1, column=1, value="ACCEPTANCE TEST FIXTURE ONLY -- NOT FOR PRODUCTION").font = Font(bold=True, color="FF0000")
            for c, h in enumerate(headers, 1):
                cl = ws.cell(row=2, column=c, value=h)
                cl.font = Font(bold=True, color="FFFFFF")
                cl.fill = hf
                cl.alignment = wrap
            ws.freeze_panes = "A3"
            if data_end_row >= data_start_row:
                ws.auto_filter.ref = f"A2:{get_column_letter(len(headers))}{data_end_row}"
            for c in range(1, len(headers) + 1):
                ws.column_dimensions[get_column_letter(c)].width = 18

        DATA_START = 3

        # Sheet 1: Core Competitors
        ws = wb.active
        ws.title = "Core Competitors"
        hdrs = ["competitor_id", "app_name"] + ALL_FIELDS
        for r, prof in enumerate(profiles, DATA_START):
            ws.cell(row=r, column=1, value=getattr(prof, 'competitor_id', ''))
            ws.cell(row=r, column=2, value=getattr(prof, 'app_name', ''))
            for ci, fn in enumerate(ALL_FIELDS, 3):
                val = getattr(prof, fn, None)
                if isinstance(val, list):
                    txt = "；".join(str(v) for v in val[:5]) if val else ""
                elif val:
                    txt = str(val)[:200]
                else:
                    txt = ""
                ws.cell(row=r, column=ci, value=txt)
        _style_sheet(ws, hdrs, DATA_START, DATA_START + len(profiles) - 1)

        # Sheet 2: Comparison
        ws2 = wb.create_sheet("Comparison")
        names = [p.app_name for p in profiles]
        chdrs = ["dimension"] + names
        for r, cp in enumerate(comparisons, DATA_START):
            ws2.cell(row=r, column=1, value=cp.dimension if hasattr(cp, 'dimension') else str(cp))
            if hasattr(cp, 'values'):
                for ci, name in enumerate(names, 2):
                    ws2.cell(row=r, column=ci, value=cp.values.get(name, ""))
        _style_sheet(ws2, chdrs, DATA_START, DATA_START + max(len(comparisons) - 1, 0))

        # Sheet 3: Claims
        ws3 = wb.create_sheet("Claims")
        claim_hdrs = ["claim_id", "competitor_id", "claim", "claim_type", "status",
                      "confidence", "evidence_ids", "observation_ids", "source_ids", "traceability_path"]
        for r, cl_obj in enumerate(claims, DATA_START):
            d = cl_obj.to_dict() if hasattr(cl_obj, 'to_dict') else cl_obj
            for ci, k in enumerate(claim_hdrs, 1):
                v = d.get(k, "")
                if isinstance(v, list):
                    v = ", ".join(str(x) for x in v[:5])
                ws3.cell(row=r, column=ci, value=v)
        _style_sheet(ws3, claim_hdrs, DATA_START, DATA_START + max(len(claims) - 1, 0))

        # Sheet 4: Evidence
        ws4 = wb.create_sheet("Evidence")
        ev_hdrs = ["evidence_id", "competitor_id", "source_id", "observation_id", "evidence_type", "evidence_text"]
        ev_row = DATA_START
        seen_ev = set()
        for p in profiles:
            for f in (p.facts or []):
                for eid in (f.evidence_ids or []):
                    if eid and eid not in seen_ev:
                        seen_ev.add(eid)
                        ws4.cell(row=ev_row, column=1, value=eid)
                        ws4.cell(row=ev_row, column=2, value=p.competitor_id)
                        ws4.cell(row=ev_row, column=5, value=f.fact_type)
                        ws4.cell(row=ev_row, column=6, value=f.claim[:200])
                        ev_row += 1
        if ev_row == DATA_START:
            ws4.cell(row=DATA_START, column=1, value="(no evidence records)")
        _style_sheet(ws4, ev_hdrs, DATA_START, max(ev_row - 1, DATA_START))

        # Sheet 5: Data Gaps
        ws5 = wb.create_sheet("Data Gaps")
        gap_hdrs = ["competitor_id", "app_name", "field_name", "gap_reason"]
        gap_row = DATA_START
        for p in profiles:
            for g in (p.critical_data_gaps or []):
                ws5.cell(row=gap_row, column=1, value=p.competitor_id)
                ws5.cell(row=gap_row, column=2, value=p.app_name)
                ws5.cell(row=gap_row, column=3, value=g)
                ws5.cell(row=gap_row, column=4, value=f"No verified source for {g}")
                gap_row += 1
        _style_sheet(ws5, gap_hdrs, DATA_START, gap_row - 1)

        # Sheet 6: Instructions
        ws_i = wb.create_sheet("Instructions")
        inst = [
            "Stage 9 v4 -- Core Competitor Analysis Workbook",
            "",
            "Sheets:",
            "  Core Competitors -- all profile dimensions per competitor",
            "  Comparison -- cross-competitor comparison",
            "  Claims -- traceable analysis claims",
            "  Evidence -- evidence/observation IDs",
            "  Data Gaps -- field-level data gaps",
            "",
            "Analysis types:",
            "  fact -- directly supported by structured data or source materials",
            "  inference -- derived from facts with explicit reasoning",
            "  hypothesis -- limited evidence, requires validation",
            "  unknown -- not output as body content (only critical_data_gaps)",
            "",
            "ACCEPTANCE TEST FIXTURE ONLY -- NOT FOR PRODUCTION USE",
        ]
        for i, line in enumerate(inst, 1):
            ws_i.cell(row=i, column=1, value=line)
        ws_i.column_dimensions["A"].width = 80
        if is_test:
            ws_i.cell(row=1, column=1, value="ACCEPTANCE TEST FIXTURE ONLY -- NOT FOR PRODUCTION USE").font = Font(bold=True, color="FF0000")

        tmp = path + ".tmp"
        wb.save(tmp)
        os.replace(tmp, path)
        return True
    except Exception as e:
        import traceback
        traceback.print_exc()
        return False


def _save_core_md(path, profiles, comparisons, claims, gaps):
    """Save Markdown summary from CompetitorProfiles (v4)."""
    lines = ["# Core Competitor Analysis", ""]
    for p in profiles:
        lines.append(f"## {p.app_name}")
        lines.append(f"- 定位: {p.product_positioning or '(未获得)'}")
        lines.append(f"- 目标用户: {p.target_audience or '(未获得)'}")
        lines.append(f"- 核心玩法: {p.core_gameplay_loop or '(未获得)'}")
        lines.append(f"- 商业化: {p.monetization_model or '(未获得)'}")
        if p.strengths:
            lines.append(f"- 优势: {'; '.join(p.strengths[:3])}")
        if p.weaknesses:
            lines.append(f"- 劣势: {'; '.join(p.weaknesses[:3])}")
        lines.append(f"- 事实: {p.fact_count}, 推断: {p.inference_count}, 假设: {p.hypothesis_count}")
        lines.append(f"- 置信度: {p.confidence:.2f}")
        if p.critical_data_gaps:
            lines.append(f"- 数据缺口: {', '.join(p.critical_data_gaps[:5])}")
        lines.append("")

    lines += ["", "## Comparison"]
    for cp in comparisons:
        dim = cp.dimension if hasattr(cp, 'dimension') else str(cp)
        lines.append(f"### {dim}")
        if hasattr(cp, 'values'):
            for name, val in cp.values.items():
                lines.append(f"- {name}: {val}")
    lines += ["", "## Data Gaps", f"Total unique gaps: {gaps.get('unique_gap_field_count', 0)}"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _save_gap_md(path, gaps, is_test):
    lines = ["# Core Competitor Data Gap Report", ""]
    if is_test:
        lines.append("**ACCEPTANCE TEST FIXTURE ONLY -- NOT FOR PRODUCTION**")
    lines += ["", f"- Unique gap fields: {gaps.get('unique_gap_field_count', 0)}",
              f"- Gap instances (competitor x field): {gaps.get('gap_instance_count', 0)}", "",
              "## Per Competitor"]
    for name, gs in gaps.get("per_competitor", {}).items():
        lines.append(f"### {name} ({len(gs)} gaps)")
        for g in gs:
            lines.append(f"- {g}")
    if gaps.get("gap_count_by_competitor"):
        lines += ["", "## Summary"]
        for name, cnt in gaps["gap_count_by_competitor"].items():
            lines.append(f"- {name}: {cnt} gaps")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _save_acceptance_md(path, run_id, profiles, claims, gaps, is_test, audit=None):
    lines = [
        f"# Stage 9 Acceptance Report", "",
        f"**Run:** {run_id}",
        f"**Generated:** {datetime.now().isoformat()}", "",
        f"## Summary", "",
        f"- Competitors analyzed: {len(profiles)}",
        f"- Claims generated: {len(claims)}",
        f"- Total facts: {sum(p.fact_count for p in profiles)}",
        f"- Total inferences: {sum(p.inference_count for p in profiles)}",
        f"- Total hypotheses: {sum(p.hypothesis_count for p in profiles)}",
        f"- Total data gaps: {sum(len(p.critical_data_gaps or []) for p in profiles)}",
        f"- is_test_run: {is_test}",
        f"- formal_complete: False", "- final: False", "- not_for_final_report: True", "",
    ]
    for p in profiles:
        lines.append(f"### {p.app_name} ({p.competitor_id})")
        lines.append(f"- Source: {p.analysis_source}")
        lines.append(f"- Confidence: {p.confidence:.2f}")
        lines.append(f"- Facts: {p.fact_count}, Inferences: {p.inference_count}, Hypotheses: {p.hypothesis_count}")
        lines.append(f"- Direct evidence: {p.direct_evidence_count}")
        if p.critical_data_gaps:
            lines.append(f"- Data gaps: {', '.join(p.critical_data_gaps[:5])}")
    if audit:
        lines += ["", "## LLM Cost Control (v4)", "",
                  f"- Total LLM calls: {audit.get('llm_call_count', 0)}",
                  f"- Total input tokens: {audit.get('total_input_tokens', 0)}",
                  f"- Estimated cost: ${audit.get('estimated_cost_usd', 0):.6f}",
                  f"- Cache hits: {audit.get('cache_hits', 0)}",
                  f"- Cache misses: {audit.get('cache_misses', 0)}",
                  f"- Total retries: {audit.get('total_retries', 0)}",
                  f"- Confidence tiers: {audit.get('confidence_tiers', {})}",
                  f"- Budget exceeded: {audit.get('budget_exceeded', False)}",
                  ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


# ═══════════════════════════════════════════════════════════════
# LLM bridge helpers (v4)
# ═══════════════════════════════════════════════════════════════

def _wrap_profile_as_llm(profile: CompetitorProfile, fallback_reason: str) -> LLMCompetitorAnalysis:
    """Wrap a CompetitorProfile into LLMCompetitorAnalysis for uniform handling."""
    return LLMCompetitorAnalysis(
        competitor_id=profile.competitor_id,
        app_name=profile.app_name,
        app_id=profile.app_id,
        platform=profile.platform,
        developer=profile.developer,
        analysis={
            "product_positioning": {"summary": profile.product_positioning or ""},
            "target_audience": {"summary": profile.target_audience or ""},
            "monetization_model": {"summary": profile.monetization_model or ""},
            "strengths": [{"point": s, "type": "fact"} for s in (profile.strengths or [])],
            "weaknesses": [{"point": w, "type": "fact"} for w in (profile.weaknesses or [])],
            "data_gaps": profile.critical_data_gaps or [],
            "confidence": profile.confidence,
        },
        analysis_source=fallback_reason,
        llm_call_success=False,
        confidence_tier="fallback",
    )


def _convert_llm_comparison(llm_comp: CrossComparison) -> list:
    """Convert LLM CrossComparison to a list of dict-like comparison objects."""
    class _LLMComparisonPoint:
        def __init__(self, dim_dict):
            self.dimension = dim_dict.get("dimension", "")
            self.values = {}
            best = dim_dict.get("best_performer", "")
            for d in dim_dict.get("key_differentiators", []):
                self.values[best] = self.values.get(best, "") + d + "; "

    results = []
    for dim in llm_comp.comparison_dimensions:
        results.append(_LLMComparisonPoint(dim))
    return results


def build_llm_core_claim(
    analysis: dict,
    competitor_id: str,
    app_name: str,
    claim_type: str,
    claim_text: str,
    item_type: str = "inference",
    evidence_ids: list | None = None,
    index: int = 0,
) -> CoreClaim:
    """Unified helper: build a CoreClaim from LLM analysis output.

    Maps LLM-style fields to CoreClaim's actual contract:
      - claim_type  → CoreClaim.claim_type
      - claim_text  → CoreClaim.claim
      - app_name    → embedded into claim text for readability
      - item_type   → maps to status ("fact"→"verified", else "inferred")
      - evidence_ids → CoreClaim.evidence_ids

    FORBIDDEN fields (never passed to CoreClaim):
      - app_name, field_name, value, data_type, basis
    """
    eids = list(evidence_ids or [])
    if eids and isinstance(eids, list) and eids and isinstance(eids[0], list):
        eids = eids[0]
    eids = [str(e) for e in eids if e]

    body = f"[{app_name}] {claim_text}"
    status = "verified" if item_type == "fact" else "inferred"

    try:
        confidence = float(analysis.get("confidence", 0.5))
        confidence = max(0.0, min(1.0, confidence))
    except (TypeError, ValueError):
        confidence = 0.5

    trace_parts = [f"llm_analysis→{competitor_id}→{claim_type}"]
    if eids:
        trace_parts.append(f"evidence={','.join(eids[:5])}")
    trace_parts.append(f"item_type={item_type}")

    return CoreClaim(
        claim_id=f"LLM-{competitor_id}-{claim_type}-{index}",
        competitor_id=competitor_id,
        claim=body,
        claim_type=claim_type,
        status=status,
        confidence=confidence,
        evidence_ids=eids,
        observation_ids=[],
        source_ids=[],
        traceability_path=" → ".join(trace_parts),
    )


def _build_claims_from_llm(llm_analyses: list) -> list:
    """Build CoreClaim objects from LLMCompetitorAnalysis results (v4).

    Uses build_llm_core_claim() for ALL claim types to ensure
    field contract consistency. NEVER passes app_name, field_name,
    value, data_type, or basis directly to CoreClaim.
    """
    claims = []
    structured_fields = [
        "product_positioning", "target_audience", "monetization_model",
        "core_gameplay_loop", "open_world_design", "combat_system",
    ]

    for a in llm_analyses:
        analysis = a.analysis if isinstance(a.analysis, dict) else {}
        app_name = _get_attr(a, "app_name", "")
        comp_id = _get_attr(a, "competitor_id", "")

        for i, s in enumerate(analysis.get("strengths", [])):
            claims.append(build_llm_core_claim(
                analysis=analysis, competitor_id=comp_id, app_name=app_name,
                claim_type="strength", claim_text=s.get("point", ""),
                item_type=s.get("type", "inference"),
                evidence_ids=s.get("evidence_ids", []), index=i + 1,
            ))

        for i, w in enumerate(analysis.get("weaknesses", [])):
            claims.append(build_llm_core_claim(
                analysis=analysis, competitor_id=comp_id, app_name=app_name,
                claim_type="weakness", claim_text=w.get("point", ""),
                item_type=w.get("type", "inference"),
                evidence_ids=w.get("evidence_ids", []), index=i + 1,
            ))

        for field_name in structured_fields:
            field = analysis.get(field_name, {})
            if isinstance(field, dict) and field.get("summary"):
                claims.append(build_llm_core_claim(
                    analysis=analysis, competitor_id=comp_id, app_name=app_name,
                    claim_type=field_name, claim_text=field["summary"],
                    item_type="fact" if field.get("evidence_ids") else "inference",
                    evidence_ids=field.get("evidence_ids", []), index=0,
                ))

    return claims


def _get_attr(obj, name, default=None):
    """Safely get attribute from either object or dict."""
    if hasattr(obj, name):
        return getattr(obj, name, default)
    if isinstance(obj, dict):
        return obj.get(name, default)
    return default


def _get_data_gaps(analysis) -> list:
    """Extract data_gaps from analysis object."""
    if hasattr(analysis, 'critical_data_gaps'):
        return analysis.critical_data_gaps or []
    if hasattr(analysis, 'data_gaps'):
        return analysis.data_gaps
    if hasattr(analysis, 'analysis') and isinstance(analysis.analysis, dict):
        return analysis.analysis.get("data_gaps", [])
    return []
