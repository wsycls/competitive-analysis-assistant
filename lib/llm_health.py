"""
LLM health check and diagnostics.

Checks Claude CLI availability non-interactively, logs full diagnostics,
and determines whether the LLM can be used for report writing.

Key requirements:
- Non-interactive calls only (no stdin wait)
- Proper subprocess handling: stdin, stdout, stderr, timeout, cleanup
- Logs: provider, model, command mode, duration, success/failure, stderr summary, prompt hash, response hash
- NEVER logs API keys, tokens, or full sensitive prompts
- Health check is independent of any specific workflow
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


# ============================================================================
# Data classes
# ============================================================================

@dataclass
class LLMHealthResult:
    """Result of an LLM health check."""
    provider: str = "unknown"
    model: str = "unknown"
    available: bool = False
    mode: str = "manual"  # llm | rule_fallback | manual
    command: str = ""
    duration_ms: int = 0
    success: bool = False
    timeout: bool = False
    stderr_summary: str = ""
    prompt_hash: str = ""
    response_hash: str = ""
    version: str = ""
    errors: list[str] = field(default_factory=list)
    checked_at: str = ""

    def __post_init__(self):
        if not self.checked_at:
            self.checked_at = datetime.now().isoformat()


@dataclass
class LLMCallRecord:
    """Record of a single LLM invocation for audit trail."""
    provider: str = ""
    model: str = ""
    command_mode: str = ""  # "classify" | "complete" | "health_check"
    duration_ms: int = 0
    success: bool = False
    timeout: bool = False
    stderr_summary: str = ""
    prompt_hash: str = ""
    response_hash: str = ""
    response_length: int = 0
    error: str = ""
    called_at: str = ""

    def __post_init__(self):
        if not self.called_at:
            self.called_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "provider": self.provider,
            "model": self.model,
            "command_mode": self.command_mode,
            "duration_ms": self.duration_ms,
            "success": self.success,
            "timeout": self.timeout,
            "stderr_summary": self.stderr_summary[:500],
            "prompt_hash": self.prompt_hash,
            "response_hash": self.response_hash,
            "response_length": self.response_length,
            "error": self.error[:500],
            "called_at": self.called_at,
        }


# ============================================================================
# Call log (in-memory, not persisted to disk — avoids logging sensitive data)
# ============================================================================

_call_log: list[LLMCallRecord] = []


def record_call(record: LLMCallRecord) -> None:
    """Add a call record to the audit log."""
    _call_log.append(record)


def get_call_log() -> list[LLMCallRecord]:
    """Get all call records."""
    return list(_call_log)


def clear_call_log() -> None:
    """Clear the call log (for testing)."""
    _call_log.clear()


def summarize_log() -> dict:
    """Summarize the call log."""
    total = len(_call_log)
    success = sum(1 for r in _call_log if r.success)
    failed = sum(1 for r in _call_log if not r.success)
    timeout = sum(1 for r in _call_log if r.timeout)
    return {
        "total_calls": total,
        "successful_calls": success,
        "failed_calls": failed,
        "timeouts": timeout,
        "providers_used": list(set(r.provider for r in _call_log)),
        "models_used": list(set(r.model for r in _call_log)),
    }


# ============================================================================
# Safe hashing for prompts (never logs full prompt text)
# ============================================================================

def safe_hash(text: str, length: int = 12) -> str:
    """SHA-256 hash of text, truncated. For prompt/response identification."""
    if not text:
        return "empty"
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:length]


def make_utf8_env() -> dict:
    """Return a copy of os.environ with UTF-8 encoding forced."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["LANG"] = "en_US.UTF-8"
    env["LC_ALL"] = "en_US.UTF-8"
    return env


# ============================================================================
# Claude CLI specific utilities
# ============================================================================

def check_claude_installed() -> tuple[bool, str]:
    """Check if the claude command exists in PATH and is executable."""
    import shutil
    claude_path = shutil.which("claude")
    if claude_path is None:
        return False, "claude command not found in PATH"
    if not os.access(claude_path, os.X_OK):
        return False, f"claude at {claude_path} is not executable"
    return True, claude_path


def check_claude_version() -> tuple[bool, str, str]:
    """Get Claude CLI version via --version. Returns (ok, version, error)."""
    try:
        r = subprocess.run(
            ["claude", "--version"],
            capture_output=True,
            timeout=15,
            env=make_utf8_env(),
            shell=False,
        )
        if r.returncode != 0:
            stderr = r.stderr.decode("utf-8", errors="replace")[:200]
            return False, "", f"exit {r.returncode}: {stderr}"
        version = r.stdout.decode("utf-8-sig", errors="replace").strip().split("\n")[0][:100]
        return True, version, ""
    except FileNotFoundError:
        return False, "", "claude not found in PATH"
    except subprocess.TimeoutExpired:
        return False, "", "claude --version timed out after 15s"
    except Exception as e:
        return False, "", str(e)[:200]


def check_claude_login() -> tuple[bool, str]:
    """Check if Claude CLI is logged in (non-interactive)."""
    try:
        r = subprocess.run(
            ["claude", "status"],
            capture_output=True,
            timeout=15,
            env=make_utf8_env(),
            shell=False,
        )
        stdout = r.stdout.decode("utf-8-sig", errors="replace")
        stderr = r.stderr.decode("utf-8", errors="replace")
        combined = (stdout + stderr).lower()
        if "logged in" in combined or "authenticated" in combined:
            return True, "Logged in"
        if r.returncode == 0:
            return True, f"status OK (returncode=0): {stdout[:100]}"
        return False, f"Not logged in (exit {r.returncode}): {stderr[:200]}"
    except Exception as e:
        return False, f"Status check failed: {str(e)[:200]}"


def smoke_test_claude(timeout: int = 45) -> LLMHealthResult:
    """Run a smoke test: send a trivial prompt and verify JSON response.

    This is the definitive check — it proves the CLI can be invoked
    non-interactively and produces valid output.

    Uses a simple Chinese prompt to avoid any translation issues.
    """
    result = LLMHealthResult(provider="claude_cli")

    # Step 1: Check installed
    installed, msg = check_claude_installed()
    if not installed:
        result.errors.append(f"Not installed: {msg}")
        result.stderr_summary = msg
        return result

    # Step 2: Check version
    ok, version, err = check_claude_version()
    if ok:
        result.version = version
    else:
        result.errors.append(f"Version check failed: {err}")

    # Step 3: Smoke test with real prompt
    test_prompt = '请只输出以下JSON，不要其他文字：{"status":"ok","timestamp":"2026-01-01T00:00:00Z"}'
    prompt_hash = safe_hash(test_prompt)
    result.prompt_hash = prompt_hash

    start = time.time()
    try:
        r = subprocess.run(
            ["claude", "-p", "--output-format", "json", test_prompt],
            capture_output=True,
            timeout=timeout,
            env=make_utf8_env(),
            shell=False,
        )
        elapsed_ms = int((time.time() - start) * 1000)
        result.duration_ms = elapsed_ms

        stdout = r.stdout.decode("utf-8-sig", errors="replace")
        stderr = r.stderr.decode("utf-8", errors="replace")
        result.stderr_summary = stderr[:300] if stderr else ""
        result.response_hash = safe_hash(stdout)

        if r.returncode != 0:
            result.errors.append(f"Smoke test exit {r.returncode}: {stderr[:200]}")
            result.mode = "rule_fallback"
            return result

        # Parse outer JSON
        try:
            outer = json.loads(stdout)
            text = ""
            if isinstance(outer, dict):
                text = outer.get("result", "") or outer.get("content", "") or str(outer)
                if not text and "messages" in outer:
                    msgs = outer.get("messages", [])
                    if msgs:
                        text = str(msgs[-1].get("content", ""))
            elif isinstance(outer, list) and outer:
                text = str(outer[0].get("content", "") or outer[0].get("text", ""))

            if "ok" in text.lower() or "status" in text.lower():
                result.available = True
                result.mode = "llm"
                result.success = True
            else:
                result.errors.append(f"Unexpected response: {text[:200]}")
                result.mode = "rule_fallback"
        except json.JSONDecodeError as e:
            result.errors.append(f"Response not JSON: {str(e)[:200]}")
            result.mode = "rule_fallback"

    except subprocess.TimeoutExpired:
        elapsed_ms = int((time.time() - start) * 1000)
        result.duration_ms = elapsed_ms
        result.timeout = True
        result.errors.append(f"Smoke test timed out after {timeout}s")
        result.mode = "rule_fallback"
    except Exception as e:
        elapsed_ms = int((time.time() - start) * 1000)
        result.duration_ms = elapsed_ms
        result.errors.append(f"Smoke test error: {type(e).__name__}: {str(e)[:200]}")
        result.mode = "rule_fallback"

    return result


def full_health_check(timeout: int = 45) -> LLMHealthResult:
    """Run a complete health check and return diagnostics.

    This is the main entry point for checking LLM readiness
    before report generation stages.
    """
    result = smoke_test_claude(timeout=timeout)

    # Record the call
    record_call(LLMCallRecord(
        provider=result.provider,
        model="claude_cli",
        command_mode="health_check",
        duration_ms=result.duration_ms,
        success=result.success,
        timeout=result.timeout,
        stderr_summary=result.stderr_summary,
        prompt_hash=result.prompt_hash,
        response_hash=result.response_hash,
        response_length=0,
        error="; ".join(result.errors) if result.errors else "",
    ))

    return result


def is_llm_available_for_report() -> tuple[bool, LLMHealthResult]:
    """Check if LLM is available and capable of report generation.

    Returns (available, health_result).
    """
    result = full_health_check(timeout=60)
    return (result.available and result.success), result


# ============================================================================
# LLM call wrapper (safe subprocess with full diagnostics)
# ============================================================================

def call_llm_safe(
    prompt: str,
    provider: str = "claude_cli",
    model: str = "",
    command_mode: str = "complete",
    timeout: int = 120,
    json_schema: dict | None = None,
) -> tuple[bool, str, LLMCallRecord]:
    """Call an LLM with safe subprocess handling and full diagnostics.

    NEVER logs the full prompt or response in the call record
    (only hashes are stored).

    Args:
        prompt: The prompt text to send.
        provider: Provider name.
        model: Model name (empty for default).
        command_mode: Label for audit trail.
        timeout: Timeout in seconds.
        json_schema: Optional JSON schema to enforce (appended to prompt if provided).

    Returns:
        (success, response_text, call_record)
    """
    record = LLMCallRecord(
        provider=provider,
        model=model or "default",
        command_mode=command_mode,
        prompt_hash=safe_hash(prompt),
    )

    # Build full prompt with schema if provided
    full_prompt = prompt
    if json_schema:
        schema_str = json.dumps(json_schema, ensure_ascii=False, indent=2)
        full_prompt = (
            f"{prompt}\n\n"
            f"你必须严格按照以下JSON Schema输出，不要添加任何额外文字：\n"
            f"```json\n{schema_str}\n```\n"
            f"只输出JSON对象，不要输出markdown代码块标记。"
        )

    # Build command
    cmd = ["claude", "-p", "--output-format", "json"]
    if model:
        cmd.extend(["--model", model])

    start = time.time()
    try:
        r = subprocess.run(
            cmd,
            input=full_prompt.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            env=make_utf8_env(),
            shell=False,
        )
        record.duration_ms = int((time.time() - start) * 1000)

        stdout = r.stdout.decode("utf-8-sig", errors="replace")
        stderr = r.stderr.decode("utf-8", errors="replace")
        record.stderr_summary = stderr[:300] if stderr else ""
        record.response_hash = safe_hash(stdout)
        record.response_length = len(stdout)

        if r.returncode != 0:
            record.success = False
            record.error = f"exit {r.returncode}: {stderr[:300]}"
            record_call(record)
            return False, "", record

        # Parse outer JSON
        try:
            outer = json.loads(stdout)
            text = ""
            if isinstance(outer, dict):
                text = outer.get("result", "") or outer.get("content", "") or outer.get("text", "")
                if not text and "messages" in outer:
                    msgs = outer.get("messages", [])
                    if msgs:
                        text = str(msgs[-1].get("content", ""))
            elif isinstance(outer, list) and outer:
                text = str(outer[0].get("content", "") or outer[0].get("text", ""))

            if not text:
                record.success = False
                record.error = "Empty response from LLM"
                record_call(record)
                return False, "", record

            record.success = True
            record_call(record)
            return True, text, record

        except json.JSONDecodeError as e:
            record.success = False
            record.error = f"JSON parse error: {str(e)[:200]}"
            record_call(record)
            return False, "", record

    except subprocess.TimeoutExpired:
        record.duration_ms = int((time.time() - start) * 1000)
        record.timeout = True
        record.success = False
        record.error = f"Timed out after {timeout}s"
        record_call(record)
        return False, "", record
    except Exception as e:
        record.duration_ms = int((time.time() - start) * 1000)
        record.success = False
        record.error = f"{type(e).__name__}: {str(e)[:300]}"
        record_call(record)
        return False, "", record


def extract_json_from_response(text: str) -> dict | None:
    """Extract JSON object from LLM response text.

    Handles: direct JSON, ```json blocks, bare { ... } blocks.
    """
    if not text:
        return None
    text = text.strip()

    # Try direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Try ```json ... ``` block
    import re
    m = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass

    # Try first { ... } block
    m = re.search(r'\{.*\}', text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass

    return None
