"""
Run event log — persistent, append-only event stream for observability.

Each event has a stable sequence number for incremental polling.
Supports heartbeats, stage transitions, step progress, and error logging.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Optional


class RunEventLog:
    """Append-only event log for a workflow run.

    Stored at runs/{run_id}/events.jsonl — one JSON object per line.
    Each event has a monotonic `seq` number for dedup.
    """

    MAX_EVENTS = 300  # Keep only the last N events

    def __init__(self, runs_base: str = "runs"):
        self.runs_base = Path(runs_base)

    def _path(self, run_id: str) -> Path:
        return self.runs_base / run_id / "events.jsonl"

    def _seq_path(self, run_id: str) -> Path:
        return self.runs_base / run_id / "event_seq.txt"

    def _heartbeat_path(self, run_id: str) -> Path:
        return self.runs_base / run_id / "heartbeat.json"

    def _next_seq(self, run_id: str) -> int:
        """Get and increment the sequence counter."""
        sp = self._seq_path(run_id)
        sp.parent.mkdir(parents=True, exist_ok=True)
        seq = 0
        if sp.exists():
            try:
                seq = int(sp.read_text().strip() or "0")
            except Exception:
                pass
        seq += 1
        sp.write_text(str(seq))
        return seq

    def append(self, run_id: str, event_type: str,
               message: str = "", data: dict | None = None) -> dict:
        """Append an event to the run log, with stable sequence number."""
        path = self._path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)

        seq = self._next_seq(run_id)
        event = {
            "seq": seq,
            "timestamp": datetime.now().isoformat(),
            "unix": time.time(),
            "event": event_type,
            "message": message,
            "data": data or {},
        }

        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

        # Trim old events
        self._trim(run_id)

        return event

    def _trim(self, run_id: str) -> None:
        """Keep only the last MAX_EVENTS events."""
        path = self._path(run_id)
        if not path.exists():
            return
        lines = []
        with open(path, "r", encoding="utf-8") as f:
            lines = [line for line in f if line.strip()]
        if len(lines) > self.MAX_EVENTS:
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(lines[-self.MAX_EVENTS:])

    def heartbeat(self, run_id: str, stage: int = 0,
                  step: str = "", progress: float = 0.0,
                  processed: int = 0, total: int = 0,
                  message: str = "", error: str = "") -> dict:
        """Update heartbeat for liveness detection."""
        path = self._heartbeat_path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)

        hb = {
            "run_id": run_id,
            "timestamp": datetime.now().isoformat(),
            "unix": time.time(),
            "current_stage": stage,
            "current_step": step,
            "progress": progress,
            "processed_items": processed,
            "total_items": total,
            "latest_message": message,
            "last_error": error,
        }

        with open(path, "w", encoding="utf-8") as f:
            json.dump(hb, f, ensure_ascii=False, indent=2)

        return hb

    def get_heartbeat(self, run_id: str) -> dict | None:
        """Get the latest heartbeat."""
        path = self._heartbeat_path(run_id)
        if not path.exists():
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, FileNotFoundError):
            return None

    def get_events(self, run_id: str, after_seq: int = 0,
                   after_unix: float = 0.0,
                   limit: int = 200) -> list[dict]:
        """Get events for a run. Supports both seq-based and time-based filtering."""
        path = self._path(run_id)
        if not path.exists():
            return []

        events = []
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        evt = json.loads(line)
                        # Filter: after_seq is the primary dedup mechanism
                        if after_seq > 0 and evt.get("seq", 0) <= after_seq:
                            continue
                        if after_unix > 0 and evt.get("unix", 0) < after_unix:
                            continue
                        events.append(evt)
                    except json.JSONDecodeError:
                        continue
        except FileNotFoundError:
            pass

        return events[-limit:]

    def get_max_seq(self, run_id: str) -> int:
        """Get the maximum sequence number for this run."""
        path = self._path(run_id)
        if not path.exists():
            return 0
        max_seq = 0
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        seq = json.loads(line).get("seq", 0)
                        if seq > max_seq:
                            max_seq = seq
                    except json.JSONDecodeError:
                        pass
        except FileNotFoundError:
            pass
        return max_seq

    def is_stale(self, run_id: str, max_age_sec: float = 30.0) -> bool:
        """Check if the run heartbeat is stale.

        Only reports stale if the workflow is actually running (not at gate).
        """
        hb = self.get_heartbeat(run_id)
        if not hb:
            return True

        # If workflow is at a gate (not running), don't report as stale
        step = hb.get("current_step", "")
        if "awaiting" in str(step).lower():
            return False

        return (time.time() - hb.get("unix", 0)) > max_age_sec


# Singleton
_events: Optional[RunEventLog] = None


def get_event_log() -> RunEventLog:
    global _events
    if _events is None:
        _events = RunEventLog()
    return _events

