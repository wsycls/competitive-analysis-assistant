"""Artifact listing and download endpoints."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

from api.dependencies import check_run_exists
from api.errors import ApiError
from api.schemas import ArtifactListResponse, ArtifactItem
from api.services.artifact_service import list_artifacts, get_artifact_path

router = APIRouter(tags=["artifacts"])


@router.get("/api/v1/workflows/{run_id}/artifacts",
            response_model=ArtifactListResponse)
async def get_artifacts(run_id: str):
    """List all accessible artifacts for a workflow run."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    items = list_artifacts(run_id)
    return ArtifactListResponse(
        run_id=run_id,
        artifacts=[ArtifactItem(**item) for item in items],
        total=len(items),
    )


@router.get("/api/v1/workflows/{run_id}/artifacts/{filename}")
async def download_artifact(run_id: str, filename: str):
    """Download a specific artifact file."""
    if not check_run_exists(run_id):
        raise ApiError("RUN_NOT_FOUND", f"Run not found: {run_id}", run_id=run_id)

    file_path = get_artifact_path(run_id, filename)
    return FileResponse(
        path=str(file_path),
        filename=filename,
        media_type="application/octet-stream",
    )
