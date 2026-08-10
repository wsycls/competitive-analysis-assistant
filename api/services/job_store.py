"""
SQLite-backed job persistence for workflow operations.

Survives service restarts. Handles stale running jobs on startup.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional


DB_PATH = Path("runs/jobs.db")


class JobRecord:
    """A persistent job record."""

    def __init__(self, job_id: str = "", run_id: str = "", action: str = "",
                 status: str = "queued", started_at: str = "",
                 finished_at: str = "", error: str = "",
                 review_mode: str = "exception_only"):
        self.job_id = job_id
        self.run_id = run_id
        self.action = action
        self.status = status  # queued | running | succeeded | failed
        self.started_at = started_at
        self.finished_at = finished_at
        self.error = error
        self.review_mode = review_mode

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "run_id": self.run_id,
            "action": self.action,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "review_mode": self.review_mode,
        }

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "JobRecord":
        return cls(
            job_id=row["job_id"],
            run_id=row["run_id"],
            action=row["action"],
            status=row["status"],
            started_at=row["started_at"] or "",
            finished_at=row["finished_at"] or "",
            error=row["error"] or "",
            review_mode=row["review_mode"] or "exception_only",
        )


class JobStore:
    """SQLite-backed job persistence."""

    def __init__(self, db_path: str = None):
        self._db_path = db_path or str(DB_PATH)
        self._lock = threading.Lock()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._get_conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    action TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'queued',
                    started_at TEXT DEFAULT '',
                    finished_at TEXT DEFAULT '',
                    error TEXT DEFAULT '',
                    review_mode TEXT DEFAULT 'exception_only'
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_jobs_run_id ON jobs(run_id)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status)
            """)
            conn.commit()

    def insert(self, job: JobRecord) -> None:
        with self._lock:
            with self._get_conn() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO jobs
                    (job_id, run_id, action, status, started_at, finished_at, error, review_mode)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (job.job_id, job.run_id, job.action, job.status,
                      job.started_at, job.finished_at, job.error, job.review_mode))
                conn.commit()

    def update(self, job: JobRecord) -> None:
        self.insert(job)

    def get(self, job_id: str) -> Optional[JobRecord]:
        with self._lock:
            with self._get_conn() as conn:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE job_id = ?", [job_id]
                ).fetchone()
                return JobRecord.from_row(row) if row else None

    def get_by_run(self, run_id: str) -> list[JobRecord]:
        with self._lock:
            with self._get_conn() as conn:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE run_id = ? ORDER BY started_at DESC",
                    [run_id]
                ).fetchall()
                return [JobRecord.from_row(r) for r in rows]

    def list_all(self, limit: int = 50) -> list[JobRecord]:
        with self._lock:
            with self._get_conn() as conn:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY started_at DESC LIMIT ?",
                    [limit]
                ).fetchall()
                return [JobRecord.from_row(r) for r in rows]

    def mark_stale_running(self) -> int:
        """Mark any 'running' jobs as failed (stale after restart)."""
        with self._lock:
            with self._get_conn() as conn:
                now = datetime.now().isoformat()
                cur = conn.execute("""
                    UPDATE jobs SET status = 'failed',
                    error = 'Service restarted — job was stale',
                    finished_at = ?
                    WHERE status = 'running'
                """, [now])
                conn.commit()
                return cur.rowcount


# Singleton
_job_store: Optional[JobStore] = None


def get_job_store() -> JobStore:
    global _job_store
    if _job_store is None:
        _job_store = JobStore()
        _job_store.mark_stale_running()
    return _job_store
