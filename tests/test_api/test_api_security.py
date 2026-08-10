"""Security tests for the API."""

import json
from pathlib import Path


def test_path_traversal_artifact_rejected(api_client, test_run_id):
    """Path traversal patterns in artifact filenames are rejected."""
    attempts = [
        "../../../etc/passwd",
        "..\\..\\..\\windows\\system32",
        "/etc/passwd",
        "C:\\Windows\\System32",
    ]
    for attempt in attempts:
        resp = api_client.get(
            f"/api/v1/workflows/{test_run_id}/artifacts/{attempt}"
        )
        assert resp.status_code in (400, 404), \
            f"Path traversal '{attempt}' should be rejected, got {resp.status_code}"


def test_nonexistent_run_artifacts_returns_404(api_client):
    """Artifact access for non-existent run returns 404."""
    resp = api_client.get("/api/v1/workflows/fake-run-12345/artifacts")
    assert resp.status_code == 404


def test_nonexistent_run_actions_returns_404(api_client):
    """Action on non-existent run returns 404."""
    resp = api_client.post(
        "/api/v1/workflows/fake-run-12345/actions/skip-optional-data",
        json={"reason": "test"},
    )
    assert resp.status_code == 404


def test_empty_description_rejected(api_client):
    """Empty description is rejected at schema level."""
    resp = api_client.post("/api/v1/workflows", json={
        "description": "",
        "is_test_run": True,
    })
    assert resp.status_code == 422


def test_large_payload_rejected(api_client):
    """Extremely large description is rejected."""
    resp = api_client.post("/api/v1/workflows", json={
        "description": "A" * 10000,
        "is_test_run": True,
    })
    assert resp.status_code == 422  # Exceeds max_length


def test_no_stack_traces_in_error(api_client):
    """API errors don't expose Python stack traces."""
    resp = api_client.get("/api/v1/workflows/nonexistent/artifacts")
    assert resp.status_code == 404
    data = resp.json()
    assert "error" in data
    assert "code" in data["error"]
    assert "Traceback" not in json.dumps(data)
    assert "File " not in json.dumps(data).split('"')[0:3]
