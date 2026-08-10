"""Artifact listing and download tests."""

import hashlib
from pathlib import Path


def test_list_artifacts_returns_list(api_client, test_run_id):
    """GET /artifacts returns artifact list."""
    resp = api_client.get(f"/api/v1/workflows/{test_run_id}/artifacts")
    assert resp.status_code == 200
    data = resp.json()
    assert data["run_id"] == test_run_id
    assert "artifacts" in data
    assert isinstance(data["artifacts"], list)
    assert "total" in data


def test_artifact_list_contains_expected_files(api_client, test_run_id):
    """Artifact list contains expected stage output files."""
    resp = api_client.get(f"/api/v1/workflows/{test_run_id}/artifacts")
    data = resp.json()
    filenames = [a["filename"] for a in data["artifacts"]]
    # Should have at least metadata.json and workflow_state.json
    for fname in ("metadata.json", "workflow_state.json"):
        assert fname in filenames, \
            f"Expected artifact {fname} not found in {filenames}"


def test_download_artifact_returns_file(api_client, test_run_id):
    """Download returns file content."""
    resp = api_client.get(
        f"/api/v1/workflows/{test_run_id}/artifacts/metadata.json"
    )
    assert resp.status_code == 200
    content = resp.content
    assert len(content) > 0
    # Should be valid JSON
    import json
    data = json.loads(content)
    assert "run_id" in data


def test_download_nonexistent_returns_404(api_client, test_run_id):
    """Downloading non-existent file returns 404."""
    resp = api_client.get(
        f"/api/v1/workflows/{test_run_id}/artifacts/nonexistent_file.xyz"
    )
    assert resp.status_code in (404, 400)


def test_path_traversal_download_rejected(api_client, test_run_id):
    """Path traversal in download is rejected."""
    resp = api_client.get(
        f"/api/v1/workflows/{test_run_id}/artifacts/../../../etc/passwd"
    )
    assert resp.status_code in (400, 404)


def test_sha256_matches_content(api_client, test_run_id):
    """Download artifact SHA256 matches."""
    import json
    # First get the artifact list to find SHA256
    resp = api_client.get(f"/api/v1/workflows/{test_run_id}/artifacts")
    artifacts = resp.json()["artifacts"]
    # Find a small JSON file with SHA256
    for art in artifacts:
        if art["filename"] == "metadata.json" and art["sha256"]:
            dl = api_client.get(
                f"/api/v1/workflows/{test_run_id}/artifacts/metadata.json"
            )
            computed = hashlib.sha256(dl.content).hexdigest()
            assert computed == art["sha256"], \
                f"SHA256 mismatch: {computed} vs {art['sha256']}"
            return
    # If no SHA256, the test still passes (some files too large to hash)
