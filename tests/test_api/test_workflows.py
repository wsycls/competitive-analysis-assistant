"""Workflow create, status, resume, and job tests — strict assertions."""

import hashlib
import json
import time
from pathlib import Path


def test_create_workflow_returns_202_with_nonempty_run_id(api_client):
    """POST /api/v1/workflows returns 202 with non-empty run_id and job_id."""
    resp = api_client.post("/api/v1/workflows", json={
        "description": "ACCEPTANCE_TEST_FIXTURE_ONLY: test product",
        "is_test_run": True,
    })
    assert resp.status_code == 202
    data = resp.json()
    # run_id must be non-empty and start with "run-" in the 202 response
    assert data["run_id"], "run_id must not be empty"
    assert data["run_id"].startswith("run-"), f"run_id={data['run_id']}"
    assert data["job_id"], "job_id must not be empty"
    assert data["job_id"].startswith("job-"), f"job_id={data['job_id']}"
    assert data["workflow_status"] == "queued"


def test_run_id_stable_across_job_completion(api_client):
    """create.run_id == job.run_id at all stages of job lifecycle."""
    resp = api_client.post("/api/v1/workflows", json={
        "description": "ACCEPTANCE_TEST_FIXTURE_ONLY: stable run_id test",
        "is_test_run": True,
    })
    assert resp.status_code == 202
    create_data = resp.json()
    run_id = create_data["run_id"]
    job_id = create_data["job_id"]

    # Poll job until completion
    for _ in range(60):
        jr = api_client.get(f"/api/v1/jobs/{job_id}")
        assert jr.status_code == 200
        js = jr.json()
        # job.run_id must ALWAYS match create.run_id
        assert js["run_id"] == run_id, \
            f"job.run_id={js['run_id']} != create.run_id={run_id}"
        if js["status"] == "succeeded":
            break
        if js["status"] == "failed":
            raise AssertionError(f"Job failed: {js.get('error')}")
        time.sleep(0.5)

    # Final check: job succeeded
    jr = api_client.get(f"/api/v1/jobs/{job_id}")
    assert jr.json()["status"] == "succeeded", \
        f"Expected succeeded, got {jr.json()['status']}: {jr.json().get('error')}"
    assert jr.json()["run_id"] == run_id


def test_only_one_run_directory_created(api_client):
    """Only one run directory is created per workflow creation."""
    before = set(Path("runs").glob("run-*"))

    resp = api_client.post("/api/v1/workflows", json={
        "description": "ACCEPTANCE_TEST_FIXTURE_ONLY: single run test",
        "is_test_run": True,
    })
    run_id = resp.json()["run_id"]

    after = set(Path("runs").glob("run-*"))
    new = after - before
    # Only one new run directory
    assert len(new) == 1, f"Expected 1 new run directory, got {len(new)}: {new}"
    assert str(new.pop().name) == run_id


def test_workflow_stops_at_competitor_review(api_client):
    """After job completes, workflow stops at competitor_review gate."""
    # Use synchronous orch for state verification (avoids thread race)
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()
    state = orch.start("ACCEPTANCE_TEST_FIXTURE_ONLY: gate test", is_test=True)
    run_id = state.run_id

    # Also verify API contract: create returns non-empty run_id
    resp = api_client.post("/api/v1/workflows", json={
        "description": "ACCEPTANCE_TEST_FIXTURE_ONLY: api contract",
        "is_test_run": True,
    })
    assert resp.json()["run_id"], "API create must return non-empty run_id"

    # GET via API
    resp = api_client.get(f"/api/v1/workflows/{run_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["run_id"] == run_id
    assert data["current_gate"] == "competitor_review", \
        f"Expected competitor_review, got {data['current_gate']}"
    assert data["workflow_status"] == "awaiting_human", \
        f"Expected awaiting_human, got {data['workflow_status']}"
    assert data["is_test_run"] is True
    assert data["not_for_final_report"] is True
    assert data["formal_complete"] is False
    assert data["final"] is False


def test_wrong_gate_action_returns_409(api_client):
    """Operating on wrong gate returns 409."""
    # Use synchronous orch to ensure workflow is at competitor_review
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()
    state = orch.start("ACCEPTANCE_TEST_FIXTURE_ONLY: 409 test", is_test=True)
    run_id = state.run_id

    # Try skip-optional-data at competitor_review gate → must be 409
    resp = api_client.post(
        f"/api/v1/workflows/{run_id}/actions/skip-optional-data",
        json={"reason": "test"},
    )
    assert resp.status_code == 409, \
        f"Expected 409 GATE_MISMATCH, got {resp.status_code}"
    assert resp.json()["error"]["code"] == "GATE_MISMATCH"


def test_status_does_not_modify_files(api_client):
    """Status queries do not modify workflow_state.json."""
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()
    state = orch.start("ACCEPTANCE_TEST_FIXTURE_ONLY: read-only test", is_test=True)
    run_id = state.run_id

    run_dir = Path("runs") / run_id
    wf_path = run_dir / "workflow_state.json"
    assert wf_path.exists(), f"workflow_state.json not found at {wf_path}"

    original_hash = hashlib.sha256(wf_path.read_bytes()).hexdigest()

    for _ in range(3):
        api_client.get(f"/api/v1/workflows/{run_id}")

    new_hash = hashlib.sha256(wf_path.read_bytes()).hexdigest()
    assert original_hash == new_hash, \
        f"workflow_state.json modified by GET (hash changed)"


def test_api_state_consistent_with_orchestrator(api_client):
    """API state matches orchestrator internal state field by field."""
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()
    orch_state = orch.start("ACCEPTANCE_TEST_FIXTURE_ONLY: consistency test", is_test=True)
    run_id = orch_state.run_id

    # API state
    api_resp = api_client.get(f"/api/v1/workflows/{run_id}")
    api_state = api_resp.json()

    # Compare all key fields
    fields = [
        ("run_id", orch_state.run_id),
        ("workflow_status", orch_state.workflow_status),
        ("current_stage", orch_state.current_stage),
        ("current_gate", orch_state.current_gate),
        ("completed_stages", orch_state.completed_stages),
        ("progress_percent", orch_state.progress_percent),
        ("is_test_run", orch_state.is_test_run),
        ("formal_complete", orch_state.formal_complete),
        ("final", orch_state.final),
        ("not_for_final_report", orch_state.not_for_final_report),
        ("last_error", orch_state.last_error),
        ("retryable", orch_state.retryable),
    ]
    for field_name, orch_value in fields:
        api_value = api_state.get(field_name)
        assert api_value == orch_value, \
            f"Field '{field_name}': API={api_value}, Orch={orch_value}"

    assert api_state["run_id"], "run_id must not be empty"
    assert api_state["workflow_status"], "workflow_status must not be empty"


def test_nonempty_artifact_list(api_client):
    """Artifact list returns 200 with non-empty artifacts array."""
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()
    state = orch.start("ACCEPTANCE_TEST_FIXTURE_ONLY: artifact test", is_test=True)
    run_id = state.run_id

    resp = api_client.get(f"/api/v1/workflows/{run_id}/artifacts")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data["artifacts"], list)
    assert data["total"] == len(data["artifacts"])
    assert data["total"] > 0, f"Artifact list is empty for {run_id}"
    assert data["run_id"] == run_id


def test_path_traversal_with_valid_run_id(api_client):
    """Path traversal rejected with a valid run_id."""
    from api.dependencies import get_orchestrator
    orch = get_orchestrator()
    state = orch.start("ACCEPTANCE_TEST_FIXTURE_ONLY: traversal test", is_test=True)
    run_id = state.run_id

    resp = api_client.get(
        f"/api/v1/workflows/{run_id}/artifacts/../../../etc/passwd"
    )
    assert resp.status_code in (400, 404), \
        f"Path traversal should be rejected, got {resp.status_code}"
