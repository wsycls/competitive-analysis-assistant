"""
Resume run-20260805-200755-b4d8b7 after fixing stage 4 rule classification.

Steps:
1. Read existing 03_discoveries.json and 01_product_brief.json
2. Re-run rule classifier with improved normalization/dedup/feature detection
3. Write updated 04_provisional_competitors.json
4. Re-run AutoReviewer
5. If auto-pass: generate 04_filtered_competitors.json and mark stage 4 complete
6. If exception: create workflow_exceptions.json with proper exception
7. Fix timing data in workflow_state.json
8. Resume into stage 5 if possible
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).parent.parent))

from lib.rule_classifier import classify_competitors_rule_based
from lib.exceptions import ExceptionManager, create_exception
from lib.normalize import normalize_app_name


RUN_ID = "run-20260805-200755-b4d8b7"
BASE_DIR = Path("runs")


def main():
    print(f"\n{'='*60}")
    print(f"Resuming run: {RUN_ID}")
    print(f"{'='*60}\n")

    run_dir = BASE_DIR / RUN_ID

    # ── Step 1: Read existing data ──
    print("[1/8] Reading existing data...")
    disc_path = run_dir / "03_discoveries.json"
    brief_path = run_dir / "01_product_brief.json"

    if not disc_path.exists():
        print(f"ERROR: {disc_path} not found!")
        return 1
    if not brief_path.exists():
        print(f"ERROR: {brief_path} not found!")
        return 1

    with open(disc_path, "r", encoding="utf-8") as f:
        discoveries = json.load(f)

    with open(brief_path, "r", encoding="utf-8") as f:
        brief = json.load(f)

    # Extract concept data
    cat = brief.get("category", {})
    concept_category = str(cat.get("value", "")) if isinstance(cat, dict) else str(cat or "")
    feats = brief.get("core_features", {})
    concept_features = feats.get("value", []) if isinstance(feats, dict) else (feats if isinstance(feats, list) else [])
    refs = brief.get("reference_products", [])

    # Clean reference products (they come dirty from brief parser)
    import re
    clean_refs = []
    for r in refs:
        if not r:
            continue
        r = r.strip()
        r = re.sub(r"^(的?(产品|竞品|游戏|软件|应用)[有是]?)", "", r)
        r = re.sub(r"(等等|等|之类|这些|那些)$", "", r)
        r = r.strip()
        if r and len(r) >= 2:
            clean_refs.append(r)

    print(f"  Discoveries: {len(discoveries)} records")
    print(f"  Category: {concept_category}")
    print(f"  Features: {concept_features}")
    print(f"  Reference products (raw): {refs}")
    print(f"  Reference products (cleaned): {clean_refs}")

    # ── Step 2: Build candidate list ──
    print("\n[2/8] Building candidate list...")
    candidates = []
    for d in discoveries:
        if isinstance(d, dict):
            candidates.append({
                "app_name": str(d.get("app_name", d.get("name", ""))).strip(),
                "app_id": str(d.get("app_id", d.get("id", ""))).strip(),
                "platform": str(d.get("platform", "app_store")).strip(),
                "developer": str(d.get("developer", "")).strip(),
                "category": str(d.get("category", d.get("app_store_category", ""))).strip(),
                "snippet": str(d.get("snippet", d.get("description", ""))).strip(),
            })
    print(f"  Total raw candidates: {len(candidates)}")

    # ── Step 3: Rule-based classification ──
    print("\n[3/8] Running improved rule classifier...")
    result = classify_competitors_rule_based(
        candidates=candidates,
        concept_category=concept_category,
        concept_features=concept_features,
        reference_products=clean_refs,
    )

    stats = result["stats"]
    print(f"  Deduped: {stats['total_raw']} → {stats['total_deduped']} unique products")
    print(f"  Direct: {stats['direct']}")
    print(f"  Indirect: {stats['indirect']}")
    print(f"  Complementary: {stats['complementary']}")
    print(f"  Unrelated: {stats['unrelated']}")
    print(f"  Unverified: {stats['unverified']}")

    # Show direct/indirect candidates
    print("\n  Direct candidates:")
    for d in result["direct"][:10]:
        print(f"    - {d['app_name']} ({d['normalized_name']}) "
              f"[conf={d['confidence']:.2f}] {d['evidence']}")

    print("\n  Indirect candidates:")
    for d in result["indirect"][:10]:
        print(f"    - {d['app_name']} ({d['normalized_name']}) "
              f"[conf={d['confidence']:.2f}] {d['evidence']}")

    # ── Step 4: Write updated provisional JSON ──
    print("\n[4/8] Writing updated provisional competitors...")
    prov_path = run_dir / "04_provisional_competitors.json"

    # Load old prov for fallback diagnostics
    old_prov = {}
    if prov_path.exists():
        with open(prov_path, "r", encoding="utf-8") as f:
            old_prov = json.load(f)

    # Build new provisional data
    new_prov = {
        "raw_total": stats["total_raw"],
        "unique_apps": stats["total_deduped"],
        "valid_candidates": stats["total_deduped"],
        "llm_direct_candidates": result["direct"],
        "llm_indirect_candidates": result["indirect"],
        "llm_complementary_candidates": result["complementary"],
        "llm_unrelated_candidates": result["unrelated"],
        "unverified_pending": result["unverified"],
        "hard_rejected": [],
        "families": {},
        "semantic_mode": "rule_fallback",
        "needs_human_review": stats["unverified"] > 0,
        "rule_fallback_applied": True,
        "fallback_reason": "llm_smoke_test_timeout",
        "fallback_used": True,
        "decision_source": "rule_fallback",
        "relation_counts": {
            "direct": stats["direct"],
            "indirect": stats["indirect"],
            "complementary": stats["complementary"],
            "unrelated": stats["unrelated"],
            "unverified": stats["unverified"],
        },
        "data_integrity": result["data_integrity"],
        "stats": stats,
        "llm_stats": {
            "successful_calls": 0,
            "failed_calls": 0,
            "llm_coverage": 0.0,
            "fallback_used": True,
        },
        "llm_errors": old_prov.get("llm_errors", [
            {
                "attempted": True,
                "success": False,
                "duration_seconds": 20.0,
                "provider": "claude_cli",
                "model": "",
                "error_type": "TimeoutExpired",
                "error_message": "Claude CLI smoke test timed out after 20s",
                "timed_out": True,
            }
        ]),
        "llm_client_info": old_prov.get("llm_client_info", {}),
    }

    with open(prov_path, "w", encoding="utf-8") as f:
        json.dump(new_prov, f, ensure_ascii=False, indent=2)
    print(f"  Written to {prov_path}")

    # ── Step 5: Generate review Excel from rule results ──
    print("\n[5/8] Generating review Excel...")
    review_rows = []
    for relation_type in ["direct", "indirect", "complementary", "unrelated", "unverified"]:
        for entry in result.get(relation_type, []):
            if isinstance(entry, dict):
                review_rows.append({
                    "app_name": entry.get("app_name", ""),
                    "app_id": entry.get("app_id", ""),
                    "platform": entry.get("platform", "unknown"),
                    "developer": entry.get("developer", ""),
                    "competitor_relation": entry.get("competitor_relation", relation_type),
                    "product_type": entry.get("product_type", "other"),
                    "relevance_score": entry.get("relevance_score", 0.0),
                    "confidence": entry.get("confidence", 0.3),
                    "decision_source": "rule_fallback",
                    "evidence": entry.get("evidence", ""),
                    "needs_human_review": entry.get("needs_human_review", False),
                    "human_include": "", "human_relation": "",
                    "human_product_type": "",
                    "review_status": "rule_fallback",
                    "llm_called": False, "llm_status": "not_called",
                    "normalized_name": entry.get("normalized_name", ""),
                    "product_family": entry.get("product_family", ""),
                    "is_cloud_variant": entry.get("is_cloud_variant", False),
                })

    if review_rows:
        try:
            from lib.review_workbook import generate_review_workbook
            wb = generate_review_workbook(review_rows, run_id=RUN_ID)
            xlsx_path = run_dir / "04_competitor_review.xlsx"
            wb.save(str(xlsx_path))
            print(f"  Review Excel written to {xlsx_path} ({len(review_rows)} rows)")
        except ImportError:
            print("  WARNING: openpyxl not available, review Excel not generated")

    # ── Step 6: Run AutoReviewer ──
    print("\n[6/8] Running AutoReviewer...")
    from services.auto_review import AutoReviewer
    from services.workflow_orchestrator import WorkflowOrchestrator

    orch = WorkflowOrchestrator(base_dir="runs")
    stage4_like = orch._build_stage4_like_from_provisional(RUN_ID, new_prov)

    reviewer = AutoReviewer(runs_base="runs")
    decision = reviewer.review_competitor_review(RUN_ID, stage4_like)

    print(f"  Decision: {decision.decision}")
    print(f"  Confidence: {decision.confidence:.4f}")
    print(f"  Reasons: {decision.reasons}")

    # ── Step 7: Update workflow state ──
    print("\n[7/8] Updating workflow state...")
    state = orch._load_state(RUN_ID)

    if state is None:
        print("ERROR: No workflow state found!")
        return 1

    # Fix timing
    now_ts = datetime.now().isoformat()
    if not state.timing:
        state.timing = {}

    if not state.timing.get("execution_started_at"):
        state.timing["execution_started_at"] = state.created_at or now_ts

    if decision.is_pass():
        # Auto-pass — generate filtered JSON and proceed
        print("  [AUTO-PASS] Generating filtered competitors and proceeding...")

        filtered = orch._build_filtered_from_provisional(RUN_ID, new_prov)
        if filtered:
            filtered["quality_warning"] = (
                "本阶段因LLM不可用采用改进规则分类，"
                "已通过自动审核门禁。")
            filtered["fallback_used"] = True
            filtered["rule_fallback_applied"] = True
            filtered["decision_source"] = "rule_fallback_auto_passed"

            filtered_path = run_dir / "04_filtered_competitors.json"
            with open(filtered_path, "w", encoding="utf-8") as f:
                json.dump(filtered, f, ensure_ascii=False, indent=2)
            print(f"  Written to {filtered_path}")

        if 4 not in state.completed_stages:
            state.completed_stages.append(4)
        state.stage_statuses["4"] = "completed"
        state.workflow_status = "running"
        state.current_gate = None
        state.progress_percent = 40
        state.timing["execution_stopped_at"] = None
        state.timing["waiting_started_at"] = None

        print("  Stage 4 COMPLETED. Ready for stage 5.")
        print("  Will auto-resume into stage 5...")

        orch._save_state(state)

        # Resume
        new_state = orch.resume(RUN_ID)
        print(f"  Resume result: {new_state.workflow_status}")
        if new_state.current_gate:
            print(f"  Current gate: {new_state.current_gate}")
        print(f"  Current stage: {new_state.current_stage}")

    else:
        # Exception — create real exception and set waiting
        print("  [EXCEPTION] Confidence insufficient, creating exception...")

        # The AutoReviewer already created the exception in its path
        # But let's verify and create if missing
        exc_mgr = ExceptionManager("runs")
        exceptions = exc_mgr.load(RUN_ID)
        open_excs = [e for e in exceptions if e.status == "open"]

        print(f"  Open exceptions: {len(open_excs)}")
        for e in open_excs:
            print(f"    - [{e.severity}] {e.code}: {e.title}")

        state.workflow_status = "awaiting_human"
        state.current_gate = "competitor_review"
        state.progress_percent = 38
        state.next_action = (
            f"自动审核未通过（confidence={decision.confidence:.2f}）。"
            f"{'; '.join(decision.reasons[:3])}")
        state.next_command = f"python cli.py apply-review --run-id {RUN_ID}"
        state.required_artifacts = [
            f"runs/{RUN_ID}/04_competitor_review.xlsx"
        ]
        state.allowed_actions = [
            "apply-review", "retry-stage", "workflow-status",
            "accept-rule-results",
        ]
        state.timing["execution_stopped_at"] = now_ts
        state.timing["waiting_started_at"] = now_ts

        orch._save_state(state)
        print(f"  Workflow state: {state.workflow_status}")
        print(f"  Gate: {state.current_gate}")

    # ── Step 8: Summary ──
    print(f"\n{'='*60}")
    print("SUMMARY")
    print(f"{'='*60}")

    # Compute gate confidence metrics
    from services.auto_review import AutoReviewer
    reviewer2 = AutoReviewer(runs_base="runs")
    gate_conf = reviewer2._compute_stage4_confidence(new_prov)

    # Ensure exc_mgr exists
    from lib.exceptions import ExceptionManager as EM2
    exc_mgr = EM2("runs")

    # Reference recall
    direct_names = [d.get("normalized_name", d["app_name"]) for d in result["direct"]]
    ref_norm_set = {normalize_app_name(r) for r in clean_refs if r}
    found_refs = set()
    for dn in direct_names:
        dn_norm = normalize_app_name(dn).lower()
        for rn in ref_norm_set:
            if rn.lower() in dn_norm or dn_norm in rn.lower():
                found_refs.add(rn)
                break
    reference_recall = len(found_refs) / max(len(ref_norm_set), 1)

    # Selected confidence
    all_selected_confs = []
    for d in result["direct"] + result["indirect"]:
        conf = d.get("confidence", 0)
        if conf > 0:
            all_selected_confs.append(conf)
    selected_confidence = (
        sum(all_selected_confs) / len(all_selected_confs)
        if all_selected_confs else 0.0
    )

    print(f"\nBEFORE (old rule classifier):")
    old_stats = old_prov.get("fallback_stats", old_prov.get("stats", {}))
    print(f"  Direct: {old_stats.get('direct', '?')}")
    print(f"  Indirect: {old_stats.get('indirect', '?')}")
    print(f"  Complementary: {old_stats.get('complementary', '?')}")
    print(f"  Unrelated: {old_stats.get('unrelated', '?')}")
    old_conf = old_prov.get("llm_stats", {}).get("confidence", 0.22)
    print(f"  Gate confidence: {old_conf}")

    print(f"\nAFTER (improved rule classifier):")
    print(f"  Raw total: {stats['total_raw']}")
    print(f"  Deduped unique products: {stats['total_deduped']}")
    print(f"  Duplicates removed: {stats['duplicates_removed']}")
    print(f"  Direct: {stats['direct']}")
    print(f"  Indirect: {stats['indirect']}")
    print(f"  Complementary: {stats['complementary']}")
    print(f"  Unrelated: {stats['unrelated']}")
    print(f"  Unverified: {stats['unverified']}")
    print(f"  Reference recall: {reference_recall:.4f}")
    print(f"  Selected confidence: {selected_confidence:.4f}")
    print(f"  Gate confidence: {gate_conf:.4f}")
    print(f"  Exception file exists: {(run_dir / 'workflow_exceptions.json').exists()}")
    print(f"  Exception open count: {exc_mgr.count_open(RUN_ID)}")
    print(f"  Decision: {decision.decision}")
    print(f"  Stage 5 ready: {decision.is_pass()}")

    # Claude CLI diagnostics
    print(f"\nClaude CLI timeout diagnostics:")
    llm_errors = new_prov.get("llm_errors", [])
    if llm_errors:
        e = llm_errors[0] if isinstance(llm_errors[0], dict) else {}
        print(f"  Provider: claude_cli")
        print(f"  Timed out: {e.get('timed_out', True)}")
        print(f"  Duration: {e.get('duration_seconds', 20)}s")
        print(f"  Capability status: Claude CLI 超时，已使用规则降级")
        print(f"  Fallback reason: llm_smoke_test_timeout")

    print(f"\nDone!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
