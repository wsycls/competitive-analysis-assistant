"""Test fixtures for API tests — fully offline with isolated runs."""

from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import pytest


# ── Offline orchestrator factory ──

def _make_offline_orch():
    """Create an offline orchestrator for API testing."""
    from services.workflow_orchestrator import WorkflowOrchestrator

    def _disc_fixture(keywords, run_id):
        return [
            {"app_name": "API-Test-A", "app_id": "api-a", "platform": "app_store",
             "category": "Test", "developer": "DevA",
             "snippet": "ACCEPTANCE_TEST_FIXTURE_ONLY",
             "source_keyword": keywords[0].keyword if keywords else "test",
             "search_rank": 1, "source_url": "",
             "discovered_at": datetime.now().isoformat()},
            {"app_name": "API-Test-B", "app_id": "api-b", "platform": "app_store",
             "category": "Test", "developer": "DevB",
             "snippet": "ACCEPTANCE_TEST_FIXTURE_ONLY",
             "source_keyword": keywords[0].keyword if keywords else "test",
             "search_rank": 2, "source_url": "",
             "discovered_at": datetime.now().isoformat()},
            {"app_name": "API-Test-C", "app_id": "api-c", "platform": "app_store",
             "category": "Test", "developer": "DevC",
             "snippet": "ACCEPTANCE_TEST_FIXTURE_ONLY",
             "source_keyword": keywords[0].keyword if keywords else "test",
             "search_rank": 3, "source_url": "",
             "discovered_at": datetime.now().isoformat()},
        ]

    def _enrich_fixture(run_id, state):
        rd = Path("runs") / run_id
        rd.mkdir(parents=True, exist_ok=True)
        _wj(rd / "05_stage_status.json", {
            "stage": 5, "stage5_complete": True, "not_for_final_report": True,
            "competitor_count": 3, "observation_count": 3,
            "canonical_facts_count": 3, "conflict_count": 0,
            "generated_at": datetime.now().isoformat(),
            "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
        })
        _wj(rd / "05_competitors.json", {
            "competitors": [
                {"competitor_id": "api-a", "app_name": "API-Test-A",
                 "stage4_pool": "focus", "decision_source": "human_reviewed",
                 "ACCEPTANCE_TEST_FIXTURE_ONLY": True},
                {"competitor_id": "api-b", "app_name": "API-Test-B",
                 "stage4_pool": "focus", "decision_source": "human_reviewed",
                 "ACCEPTANCE_TEST_FIXTURE_ONLY": True},
                {"competitor_id": "api-c", "app_name": "API-Test-C",
                 "stage4_pool": "focus", "decision_source": "human_reviewed",
                 "ACCEPTANCE_TEST_FIXTURE_ONLY": True},
            ],
            "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
        })
        _wj(rd / "05_canonical_facts.json", {
            "canonical_facts": [], "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
        })
        return {"stage5_complete": True, "competitor_count": 3,
                "observation_count": 3, "completed": True, "final": True,
                "draft": False, "not_for_final_report": True,
                "ACCEPTANCE_TEST_FIXTURE_ONLY": True}

    def _stage10_fixture(run_id, state):
        rd = Path("runs") / run_id
        _wj(rd / "10_stage_status.json", {
            "stage": 10, "stage10_complete": True,
            "stage10_status": "complete", "report_structure_valid": True,
            "is_test_run": True, "not_for_final_report": True,
            "fixture_separation_valid": True,
            "ACCEPTANCE_TEST_FIXTURE_ONLY": True,
        })
        return {"stage10_complete": True, "claims": 5,
                "report_structure_valid": True}

    orch = WorkflowOrchestrator(
        discovery_provider=_disc_fixture,
        enrichment_provider=_enrich_fixture,
        stage10_provider=_stage10_fixture,
    )
    orch._network_strict = True
    return orch


def _wj(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ── Session-scoped orchestrator (avoids races between tests) ──

@pytest.fixture(scope="session")
def orch():
    """Session-scoped offline orchestrator."""
    return _make_offline_orch()


@pytest.fixture
def api_client(orch):
    """Create a FastAPI test client with session-scoped orchestrator."""
    import api.dependencies as deps
    deps._orchestrator = orch

    from api.app import app
    from fastapi.testclient import TestClient
    client = TestClient(app)
    yield client


@pytest.fixture
def test_run_id(api_client):
    """Create a test workflow and return its run_id. Synchronous — no background thread."""
    # Create workflow synchronously by calling orch directly
    import api.dependencies as deps
    orch = deps._orchestrator

    state = orch.start("ACCEPTANCE_TEST_FIXTURE_ONLY: API test", is_test=True)
    run_id = state.run_id
    assert run_id

    yield run_id


def _cleanup_runs():
    """Clean up all test runs."""
    for rd in Path("runs").glob("run-*"):
        try:
            lock = rd / ".lock"
            if lock.exists():
                lock.unlink()
            shutil.rmtree(str(rd))
        except Exception:
            pass


# ── Review XLSX fixtures (used across tests) ──

@pytest.fixture
def review_xlsx_content():
    """Minimal XLSX content for competitor review."""
    try:
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        headers = ["app_id", "app_name", "platform", "human_include",
                    "human_relation", "human_product_type", "human_note",
                    "review_batch", "review_status", "suggested_relation"]
        for c, h in enumerate(headers, 1):
            ws.cell(row=1, column=c, value=h)
        rows = [
            ["api-a", "API-Test-A", "app_store", "yes", "direct",
             "direct_competitor", "OK", 1, "pending_human_review", "direct"],
            ["api-b", "API-Test-B", "app_store", "yes", "direct",
             "direct_competitor", "OK", 1, "pending_human_review", "direct"],
            ["api-c", "API-Test-C", "app_store", "yes", "direct",
             "direct_competitor", "OK", 1, "pending_human_review", "direct"],
        ]
        for r, row in enumerate(rows, 2):
            for c, v in enumerate(row, 1):
                ws.cell(row=r, column=c, value=v)
        from io import BytesIO
        buf = BytesIO()
        wb.save(buf)
        return buf.getvalue()
    except ImportError:
        return b"ACCEPTANCE_TEST_FIXTURE_ONLY"


@pytest.fixture
def core_review_xlsx_content():
    """Minimal XLSX content for core competitor confirmation."""
    try:
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Core Review"
        headers = ["competitor_id", "app_name", "human_include", "human_rank",
                    "eligible_for_core", "human_reason"]
        for c, h in enumerate(headers, 1):
            ws.cell(row=1, column=c, value=h)
        rows = [
            ["api-a", "API-Test-A", "yes", 1, "true", "ACCEPTANCE_TEST_FIXTURE_ONLY"],
            ["api-b", "API-Test-B", "yes", 2, "true", "ACCEPTANCE_TEST_FIXTURE_ONLY"],
            ["api-c", "API-Test-C", "yes", 3, "true", "ACCEPTANCE_TEST_FIXTURE_ONLY"],
        ]
        for r, row in enumerate(rows, 2):
            for c, v in enumerate(row, 1):
                ws.cell(row=r, column=c, value=v)
        from io import BytesIO
        buf = BytesIO()
        wb.save(buf)
        return buf.getvalue()
    except ImportError:
        return b"ACCEPTANCE_TEST_FIXTURE_ONLY"


@pytest.fixture
def scope_review_xlsx_content():
    """Minimal XLSX content for market scope confirmation."""
    try:
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Scope Review"
        headers = ["scope_field", "proposed_value", "human_value",
                    "human_confirm", "human_note"]
        for c, h in enumerate(headers, 1):
            ws.cell(row=1, column=c, value=h)
        rows = [
            ["primary_market", "短视频社交", "短视频社交", "yes", ""],
            ["geography", "CN", "CN", "yes", ""],
        ]
        for r, row in enumerate(rows, 2):
            for c, v in enumerate(row, 1):
                ws.cell(row=r, column=c, value=v)
        from io import BytesIO
        buf = BytesIO()
        wb.save(buf)
        return buf.getvalue()
    except ImportError:
        return b"ACCEPTANCE_TEST_FIXTURE_ONLY"


@pytest.fixture
def evidence_review_xlsx_content():
    """Minimal XLSX content for market evidence review."""
    try:
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Evidence Review"
        headers = ["evidence_id", "human_include", "human_note"]
        for c, h in enumerate(headers, 1):
            ws.cell(row=1, column=c, value=h)
        from io import BytesIO
        buf = BytesIO()
        wb.save(buf)
        return buf.getvalue()
    except ImportError:
        return b"ACCEPTANCE_TEST_FIXTURE_ONLY"
