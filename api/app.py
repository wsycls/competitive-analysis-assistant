r"""FastAPI application for competitive analysis workflow API.

Usage:
    .\.venv\Scripts\python.exe -m uvicorn api.app:app --host 127.0.0.1 --port 8001

Lifecycle:
  - Startup/shutdown: reset in-memory singletons only
  - Generated runs and artifacts persist until explicitly removed by the user
  - /api/v2/reset: reset in-memory state without deleting files
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
import sys
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from api import __version__
from api.errors import register_error_handlers
from api.routes import health, workflows, actions, artifacts, agent_runs, agent_runs_v2, keyword_suggestions


# ═══════════════════════════════════════════════════════════════
# Reset helpers (defined before app for lifespan use)
# ═══════════════════════════════════════════════════════════════


def _reset_all_singletons() -> None:
    """Reset all in-memory singletons so they are re-created on next access."""
    import api.dependencies as deps
    import api.dependencies_v2 as deps_v2
    import api.services.run_events as run_events
    import api.services.job_store as job_store

    # Reset orchestrators
    deps._orchestrator = None
    deps_v2._orchestrator_v2 = None

    # Reset event log
    run_events._events = None

    # Reset job store (don't mark stale — we're wiping the DB anyway)
    job_store._job_store = None


# ═══════════════════════════════════════════════════════════════
# Lifespan — cleanup on startup and shutdown
# ═══════════════════════════════════════════════════════════════


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: reset in-memory singletons only. NEVER delete runs/ on disk."""
    # ── Startup ──
    _reset_all_singletons()
    print("[startup] In-memory singletons reset — runs/ directory preserved")

    from api.dependencies import get_orchestrator
    get_orchestrator()  # Pre-warm the orchestrator

    yield  # ── App runs here ──

    # ── Shutdown ──
    _reset_all_singletons()
    print("[shutdown] In-memory singletons reset — runs/ directory preserved")


# ═══════════════════════════════════════════════════════════════
# App
# ═══════════════════════════════════════════════════════════════

app = FastAPI(
    title="Competitive Analysis API",
    description="Workflow orchestration API for competitive analysis (v1 10-stage + v2 7-step)",
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

def _find_templates_dir() -> Path:
    """Locate templates in a source checkout or an installed wheel."""
    candidates = [
        (Path(__file__).parent.parent / "templates").resolve(),
        (Path(sys.prefix) / "templates").resolve(),
    ]
    for candidate in candidates:
        if (candidate / "web_ui.html").is_file():
            return candidate
    return candidates[0]


_templates_dir = _find_templates_dir()
_server_instance_id = uuid.uuid4().hex

# CORS — configured via CORS_ALLOWED_ORIGINS env var
from lib.config import CORS_ALLOWED_ORIGINS
_allowed_origins = [o.strip() for o in CORS_ALLOWED_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# Register routes
app.include_router(health.router)
app.include_router(workflows.router)
app.include_router(actions.router)
app.include_router(artifacts.router)
app.include_router(agent_runs.router)
app.include_router(agent_runs_v2.router)
app.include_router(keyword_suggestions.router)

# Register error handlers
register_error_handlers(app)


# ═══════════════════════════════════════════════════════════════
# Routes
# ═══════════════════════════════════════════════════════════════


@app.get("/", response_class=HTMLResponse)
async def web_ui(request: Request):
    """Single-page Web UI for the competitive analysis agent."""
    template_path = _templates_dir / "web_ui.html"
    if not template_path.exists():
        return HTMLResponse("<h1>Web UI template not found</h1>", status_code=500)
    html_content = template_path.read_text(encoding="utf-8")
    html_content = html_content.replace(
        "</head>",
        f'<meta name="ccstudy-server-instance" content="{_server_instance_id}">\n</head>',
        1,
    )
    # Always serve the current frontend after a code/server restart.  Browsers
    # otherwise reuse an older HTML/JavaScript bundle on the same localhost
    # port, making fixed code look unchanged.
    return HTMLResponse(
        html_content,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.post("/api/v2/reset")
async def reset_everything():
    """Reset in-memory singletons only. Does NOT delete runs/ directory.

    Historical run data is preserved across sessions. Deletion requires an
    explicit, per-run operation (not implemented here).
    """
    _reset_all_singletons()
    return JSONResponse({
        "success": True,
        "message": "已重置：内存状态已清空。runs/ 目录保持不变。",
    })
