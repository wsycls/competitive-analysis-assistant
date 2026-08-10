"""Health endpoint tests."""

import json


def test_health_returns_200(api_client):
    """GET /api/v1/health returns 200."""
    resp = api_client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "status" in data
    assert "application" in data
    assert "version" in data
    assert data["orchestrator_available"] is True
    assert data["runs_directory_available"] is True


def test_health_response_structure(api_client):
    """Health response has all required fields."""
    resp = api_client.get("/api/v1/health")
    data = resp.json()
    required = ["status", "application", "version", "python_version",
                "orchestrator_available", "runs_directory_available"]
    for field in required:
        assert field in data, f"Missing field: {field}"
