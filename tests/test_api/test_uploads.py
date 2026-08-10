"""Upload security and validation tests."""

from pathlib import Path


def test_path_traversal_rejected_by_validate(api_client):
    """Path traversal in filename is rejected."""
    from api.services.upload_service import validate_filename
    from api.errors import ApiError
    try:
        validate_filename("../../../etc/passwd")
        assert False, "Should have raised"
    except ApiError as e:
        assert e.code == "PATH_TRAVERSAL_REJECTED"


def test_double_dot_rejected(api_client):
    """Double-dot in filename is rejected."""
    from api.services.upload_service import validate_filename
    from api.errors import ApiError
    try:
        validate_filename("..\\windows\\system32")
        assert False, "Should have raised"
    except ApiError as e:
        assert e.code == "PATH_TRAVERSAL_REJECTED"


def test_valid_filename_accepted(api_client):
    """Valid filename passes validation."""
    from api.services.upload_service import validate_filename
    result = validate_filename("04_competitor_review.xlsx")
    assert result == "04_competitor_review.xlsx"


def test_unsupported_extension_rejected(api_client):
    """Unsupported file extension is rejected."""
    from api.services.upload_service import validate_extension
    from api.errors import ApiError
    try:
        validate_extension("malware.exe", {".xlsx", ".csv"})
        assert False, "Should have raised"
    except ApiError as e:
        assert e.code == "UNSUPPORTED_FILE_TYPE"


def test_file_save_and_sha256(api_client, test_run_id):
    """Upload saves file and computes SHA256."""
    from api.services.upload_service import save_upload, compute_sha256

    content = b"ACCEPTANCE_TEST_FIXTURE_ONLY"
    meta = save_upload(test_run_id, "test_upload.csv", content, "manual")

    assert meta["original_filename"] == "test_upload.csv"
    assert meta["sha256"] == compute_sha256(content)
    assert meta["size"] == len(content)
    assert Path(meta["stored_path"]).exists()


def test_upload_does_not_overwrite_original(api_client, test_run_id):
    """Multiple uploads of same name don't overwrite."""
    from api.services.upload_service import save_upload

    content1 = b"first upload content"
    content2 = b"second upload content"

    meta1 = save_upload(test_run_id, "data.csv", content1, "test")
    meta2 = save_upload(test_run_id, "data.csv", content2, "test")

    # Different stored paths (timestamp-sha256 prefix)
    assert meta1["stored_path"] != meta2["stored_path"]

    # Both files exist
    assert Path(meta1["stored_path"]).exists()
    assert Path(meta2["stored_path"]).exists()

    # Content preserved
    assert Path(meta1["stored_path"]).read_bytes() == content1
    assert Path(meta2["stored_path"]).read_bytes() == content2
