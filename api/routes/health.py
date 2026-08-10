"""Health check endpoint."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi import APIRouter

from api import __version__
from api.dependencies import get_orchestrator
from api.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/api/v1/health", response_model=HealthResponse)
async def health_check():
    """Check API and orchestrator availability."""
    try:
        orch = get_orchestrator()
        orch_ok = orch is not None
    except Exception:
        orch_ok = False

    runs_ok = Path("runs").is_dir()

    return HealthResponse(
        status="ok" if (orch_ok and runs_ok) else "degraded",
        application="competitive-analysis-api",
        version=__version__,
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        orchestrator_available=orch_ok,
        runs_directory_available=runs_ok,
    )
