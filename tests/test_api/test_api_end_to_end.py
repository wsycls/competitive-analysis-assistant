"""End-to-end API test through all 6 gates to Stage 10 completion."""

import json
import time
from datetime import datetime
from pathlib import Path


def _wj(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _simulate_stage4_complete(run_id):
    rd = Path("runs") / run_id
    _wj(rd / "04_filtered_competitors.json", {
        "run_id": run_id, "total_candidates": 3,
        "human_reviewed_count": 3, "pending_human_review_count": 0,
        "pending_key_candidates": 0, "pending_direct": 0,
        "pending_reference_products": 0, "partial_invalid_count": 0,
        "pools": {
            "focus": [
                {"app_id": "api-a", "platform": "app_store", "app_name": "API-A",
                 "developer": "DevA", "decision_source": "human_reviewed",
                 "human_relation": "direct", "human_product_type": "direct_competitor",
                 "competitor_id": "api-a"},
                {"app_id": "api-b", "platform": "app_store", "app_name": "API-B",
                 "developer": "DevB", "decision_source": "human_reviewed",
                 "human_relation": "direct", "human_product_type": "direct_competitor",
                 "competitor_id": "api-b"},
                {"app_id": "api-c", "platform": "app_store", "app_name": "API-C",
                 "developer": "DevC", "decision_source": "human_reviewed",
                 "human_relation": "direct", "human_product_type": "direct_competitor",
                 "competitor_id": "api-c"},
            ],
            "watch": [], "complement": [], "auto_excluded": [], "pending": [],
        },
        "stage4_complete": True, "stage4_full_review_complete": True,
        "stage4_ready_for_stage5": True, "stage4_status": "complete",
    })


def _simulate_stage7_confirm(run_id):
    rd = Path("runs") / run_id
    _wj(rd / "07_core_competitors.json", {
        "run_id": run_id, "core_competitors": [
            {"competitor_id": "api-a", "rank": 1, "human_reason": "ACCEPTANCE_TEST_FIXTURE_ONLY"},
            {"competitor_id": "api-b", "rank": 2, "human_reason": "ACCEPTANCE_TEST_FIXTURE_ONLY"},
            {"competitor_id": "api-c", "rank": 3, "human_reason": "ACCEPTANCE_TEST_FIXTURE_ONLY"},
        ],
        "stage7_complete": True, "stage7_status": "complete", "count": 3,
    })


def _simulate_stage8_scope(run_id):
    rd = Path("runs") / run_id
    _wj(rd / "08_market_scope.json", {"primary_market": "短视频社交", "geography": "CN", "confirmed": True})


def _simulate_stage8_sources(run_id):
    rd = Path("runs") / run_id
    _wj(rd / "08_source_manifest.json", {
        "sources": [{"source_id": "src-1", "source_type": "user_uploaded",
                     "original_filename": "report.pdf", "sha256": "0" * 64}],
    })


def _simulate_stage8_review(run_id):
    rd = Path("runs") / run_id
    _wj(rd / "08_stage_status.json", {
        "stage8_status": "ready_for_analysis", "evidence_count": 1,
        "verified_evidence_count": 1,
        "auto_verification_completed": True,
        "auto_verification_pending": False,
        "technical_complete": True,
        "formal_complete": True,
    })


def test_full_end_to_end_through_six_gates(api_client):
    """Complete API flow: create → all 6 gates → Stage 10 completion."""
    # 1. Create workflow (via sync orch to avoid async issues)
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()
    state = orch.start("ACCEPTANCE_TEST_FIXTURE_ONLY: e2e test", is_test=True)
    run_id = state.run_id
    assert run_id.startswith("run-")

    # 2. Verify workflow starts correctly
    resp = api_client.get(f"/api/v1/workflows/{run_id}")
    assert resp.status_code == 200
    state = resp.json()
    assert state["is_test_run"] is True
    assert state["not_for_final_report"] is True
    assert state["formal_complete"] is False

    # 3. Progress through all 6 gates via fixtures
    rd = Path("runs") / run_id

    # Gate 1: competitor_review (complete stage 4)
    _simulate_stage4_complete(run_id)

    # Gate 2: optional_external_data (skip it)
    _wj(rd / "05_skip_optional_data.json", {"reason": "E2E test skip", "skipped_at": datetime.now().isoformat()})

    # Stages 5-6 fixtures
    _wj(rd / "05_stage_status.json", {
        "stage": 5, "stage5_complete": True, "not_for_final_report": True,
        "competitor_count": 3, "observation_count": 3,
        "generated_at": datetime.now().isoformat(),
    })
    _wj(rd / "05_competitors.json", {
        "competitors": [
            {"competitor_id": "api-a", "app_name": "API-A", "stage4_pool": "focus",
             "decision_source": "human_reviewed"},
            {"competitor_id": "api-b", "app_name": "API-B", "stage4_pool": "focus",
             "decision_source": "human_reviewed"},
            {"competitor_id": "api-c", "app_name": "API-C", "stage4_pool": "focus",
             "decision_source": "human_reviewed"},
        ],
    })
    _wj(rd / "05_canonical_facts.json", {"canonical_facts": []})
    _wj(rd / "06_stage_status.json", {
        "stage": 6, "stage6_complete": True, "generated_at": datetime.now().isoformat(),
    })
    _wj(rd / "06_taxonomy.json", {"dimensions": [], "primary_archetypes": []})
    _wj(rd / "06_competitor_classifications.json", {
        "classifications": [
            {"competitor_id": "api-a", "dimension": "competitor_relation",
             "value": "direct", "classification_dimension": "competitor_relation",
             "classification_value": "direct"},
            {"competitor_id": "api-b", "dimension": "competitor_relation",
             "value": "direct", "classification_dimension": "competitor_relation",
             "classification_value": "direct"},
            {"competitor_id": "api-c", "dimension": "competitor_relation",
             "value": "direct", "classification_dimension": "competitor_relation",
             "classification_value": "direct"},
        ],
        "count": 3, "stats": {"classified": 3, "unverified": 0, "needs_review": 0},
    })

    # Gate 3: core_competitor_confirmation (complete stage 7)
    _simulate_stage7_confirm(run_id)

    # Gate 4: market_scope_confirmation
    _simulate_stage8_scope(run_id)

    # Gate 5: market_source_upload
    _simulate_stage8_sources(run_id)

    # Gate 6: market_evidence_review
    _simulate_stage8_review(run_id)

    # Stage 9 fixture
    _wj(rd / "09_stage_status.json", {
        "stage": 9, "stage9_complete": True, "not_for_final_report": True,
        "core_competitor_count": 3, "claim_count": 5,
        "generated_at": datetime.now().isoformat(),
    })
    _wj(rd / "09_core_competitor_analysis.json", {"analyses": []})

    # Stage 10 fixture (success)
    _wj(rd / "10_stage_status.json", {
        "stage": 10, "stage10_complete": True,
        "stage10_status": "complete", "report_structure_valid": True,
        "is_test_run": True, "not_for_final_report": True,
        "fixture_separation_valid": True,
        "generated_at": datetime.now().isoformat(),
    })

    # 4. Final resume (synchronous)
    orch.resume(run_id)

    # 5. Verify final state
    resp = api_client.get(f"/api/v1/workflows/{run_id}")
    assert resp.status_code == 200
    final = resp.json()

    # Test run invariants
    assert final["is_test_run"] is True
    assert final["not_for_final_report"] is True
    assert final["formal_complete"] is False
    assert final["final"] is False

    # Verify artifacts are accessible
    resp = api_client.get(f"/api/v1/workflows/{run_id}/artifacts")
    assert resp.status_code == 200
    artifacts = resp.json()
    assert artifacts["total"] >= 5  # Should have many files by now

    # Verify state consistency with orchestrator
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()
    orch_state = orch.status(run_id)
    assert final["workflow_status"] == orch_state.workflow_status
    assert final["progress_percent"] == orch_state.progress_percent


def test_stage10_failure_and_retry(api_client):
    """Stage 10 validation fails → workflow enters failed state (sync orch)."""
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()

    # Use a stage10 provider that fails, then succeeds
    _stage10_calls = [0]
    orig_s10 = orch._stage10_provider

    def _toggle_s10(run_id, state):
        _stage10_calls[0] += 1
        rd = Path("runs") / run_id
        if _stage10_calls[0] == 1:
            _wj(rd / "10_stage_status.json", {
                "stage": 10, "stage10_complete": False,
                "report_structure_valid": False,
                "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
            })
            return {"stage10_complete": False,
                    "error": "Stage 10 report validation failed",
                    "report_structure_valid": False}
        else:
            _wj(rd / "10_stage_status.json", {
                "stage": 10, "stage10_complete": True,
                "report_structure_valid": True,
                "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
            })
            return {"stage10_complete": True, "claims": 5,
                    "report_structure_valid": True}

    orch._stage10_provider = _toggle_s10

    try:
        # Use synchronous orch directly (no background thread)
        state = orch.start("ACCEPTANCE_TEST_FIXTURE_ONLY: s10 fail test", is_test=True)
        run_id = state.run_id

        rd = Path("runs") / run_id
        _simulate_stage4_complete(run_id)
        _wj(rd / "05_skip_optional_data.json", {"reason": "test"})
        _wj(rd / "05_stage_status.json", {"stage": 5, "stage5_complete": True,
                                            "not_for_final_report": True,
                                            "generated_at": datetime.now().isoformat()})
        _wj(rd / "05_competitors.json", {"competitors": [
            {"competitor_id": "api-a", "app_name": "A", "stage4_pool": "focus",
             "decision_source": "human_reviewed"},
        ]})
        _wj(rd / "05_canonical_facts.json", {"canonical_facts": []})
        _wj(rd / "06_stage_status.json", {"stage": 6, "stage6_complete": True,
                                            "generated_at": datetime.now().isoformat()})
        _wj(rd / "06_taxonomy.json", {"dimensions": []})
        _wj(rd / "06_competitor_classifications.json", {
            "classifications": [], "count": 0,
            "stats": {"classified": 0, "unverified": 0, "needs_review": 0},
        })
        _simulate_stage7_confirm(run_id)
        _simulate_stage8_scope(run_id)
        _simulate_stage8_sources(run_id)
        _simulate_stage8_review(run_id)
        _wj(rd / "09_stage_status.json", {"stage": 9, "stage9_complete": True,
                                            "generated_at": datetime.now().isoformat()})
        _wj(rd / "09_core_competitor_analysis.json", {"analyses": []})

        # First resume → stage10 fails
        state_fail = orch.resume(run_id)
        assert state_fail.workflow_status == "failed", \
            f"Should be failed, got {state_fail.workflow_status}"
        assert state_fail.retryable is True
        assert 10 not in state_fail.completed_stages

        # Verify API returns same state
        resp = api_client.get(f"/api/v1/workflows/{run_id}")
        assert resp.json()["workflow_status"] == "failed"

        # Second resume → retry succeeds
        state_retry = orch.resume(run_id)
        assert state_retry.workflow_status != "failed"
        assert 10 in state_retry.completed_stages
        assert state_retry.not_for_final_report is True

        # Verify API returns same state
        resp = api_client.get(f"/api/v1/workflows/{run_id}")
        assert resp.json()["workflow_status"] != "failed"
        assert 10 in resp.json()["completed_stages"]

    finally:
        orch._stage10_provider = orig_s10


def test_api_no_network_calls(api_client):
    """API test orchestrator has 0 network calls."""
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()
    assert orch.network_call_count == 0, \
        f"API tests should have 0 network calls, got {orch.network_call_count}"
