"""
LLM auto-detection: discovers available LLM providers at runtime.

Supports: claude_cli (auto-detect), anthropic, openai_compatible.
Caches results with TTL. Never logs API keys.
"""
from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class LLMCapability:
    provider: str = "none"
    available: bool = False
    model: str = "unknown"
    mode: str = "manual"  # llm | rule_fallback | manual
    message: str = ""
    detected_at: float = 0.0
    errors: list[str] = field(default_factory=list)


# Cache with TTL
_capability_cache: dict[str, LLMCapability] = {}
CACHE_TTL_SEC = 60  # Re-check every 60 seconds


def _make_utf8_env() -> dict:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["LANG"] = "en_US.UTF-8"
    env["LC_ALL"] = "en_US.UTF-8"
    env.pop("PYTHONUTF8", None)
    return env


def detect_claude_cli() -> LLMCapability:
    """Auto-detect Claude CLI availability.

    Checks:
    1. claude command exists in PATH
    2. claude --version works

    Authentication and model access are checked by the first real workflow
    request.  Detection must not spend an additional LLM call, and it must not
    reject a working CLI merely because a smoke-test prompt is blocked.
    """
    cache_key = "claude_cli"
    if cache_key in _capability_cache:
        cached = _capability_cache[cache_key]
        if time.time() - cached.detected_at < CACHE_TTL_SEC:
            return cached

    cap = LLMCapability(provider="claude_cli", detected_at=time.time())

    # Step 1: Check command exists
    try:
        r = subprocess.run(
            ["claude", "--version"],
            capture_output=True, timeout=10,
            env=_make_utf8_env(), shell=False,
        )
        if r.returncode != 0:
            cap.errors.append(f"claude --version returned {r.returncode}")
            cap.message = "Claude CLI not available"
            _capability_cache[cache_key] = cap
            return cap
        version_out = r.stdout.decode("utf-8-sig", errors="replace").strip()
        cap.model = version_out.split("\n")[0][:80] if version_out else "unknown"
    except FileNotFoundError:
        cap.errors.append("claude command not found in PATH")
        cap.message = "Claude CLI not installed"
        _capability_cache[cache_key] = cap
        return cap
    except subprocess.TimeoutExpired:
        cap.errors.append("claude --version timed out")
        cap.message = "Claude CLI unresponsive"
        _capability_cache[cache_key] = cap
        return cap

    cap.available = True
    cap.mode = "llm"
    cap.message = f"Claude CLI detected ({cap.model}); access is verified on first real call"

    _capability_cache[cache_key] = cap
    return cap


def detect_all_capabilities() -> dict:
    """Detect all capabilities for preflight check.

    Returns a dict suitable for the /api/v1/capabilities response.
    """
    # LLM detection
    claude = detect_claude_cli()

    llm_info = {
        "configured": True,
        "available": claude.available,
        "provider": claude.provider,
        "model": claude.model or "unknown",
        "mode": claude.mode,
        "message": claude.message,
    }

    # Fallback availability
    fallback_info = {
        "available": True,
        "mode": "rule_fallback",
        "message": "Rule-based classification available (no API required)",
    }

    # If LLM is available, we can use it
    if claude.available:
        llm_info["mode"] = "llm"
        llm_info["message"] = claude.message
    else:
        llm_info["mode"] = "rule_fallback" if fallback_info["available"] else "manual"
        llm_info["message"] = claude.message or "No LLM available; rule fallback active"

    # PDF parsing capability
    pdf_info = {"available": False, "providers": []}
    try:
        import fitz
        pdf_info["available"] = True
        pdf_info["providers"].append("pymupdf")
    except ImportError:
        pass
    try:
        import pdfplumber
        pdf_info["available"] = True
        pdf_info["providers"].append("pdfplumber")
    except ImportError:
        pass

    # Excel capability
    xlsx_info = {"available": False}
    try:
        import openpyxl
        xlsx_info["available"] = True
    except ImportError:
        pass

    # RAG capability
    rag_info = {"available": False, "retrieval_mode": "none"}
    try:
        from rag.index import ChunkIndex
        rag_info["available"] = True
        rag_info["retrieval_mode"] = "bm25"
    except ImportError:
        pass

    return {
        "llm": llm_info,
        "fallback": fallback_info,
        "pdf": pdf_info,
        "xlsx": xlsx_info,
        "rag": rag_info,
        "detected_at": time.time(),
    }


def get_best_llm_client(cache=None):
    """Get the best available LLM client with auto-detection.

    Priority:
    1. Explicitly configured provider
    2. Auto-detected Claude CLI
    3. NoOpLLMClient (rule fallback)
    """
    from lib.llm_client import (
        LLMConfig, ClaudeCLIClient, NoOpLLMClient, LLMCache,
    )

    provider = os.environ.get("LLM_PROVIDER", "auto").lower()

    # Explicitly disabled
    if provider == "none":
        return NoOpLLMClient("LLM_PROVIDER=none")

    # Auto-detect
    if provider == "auto":
        claude = detect_claude_cli()
        if claude.available:
            config = LLMConfig(
                provider="claude_cli",
                model=os.environ.get("LLM_MODEL", ""),
                timeout=int(os.environ.get("LLM_TIMEOUT", "120")),
                confidence_threshold=float(os.environ.get("LLM_CONFIDENCE_THRESHOLD", "0.6")),
                max_candidates=int(os.environ.get("LLM_MAX_CANDIDATES", "0")),
                enabled=True, available=True,
            )
            client = ClaudeCLIClient(config, cache or LLMCache())
            client._available = True
            client._checked = True
            return client
        return NoOpLLMClient(
            f"Auto-detection: Claude CLI not available. {claude.message}"
        )

    # Explicit provider
    if provider == "claude_cli":
        claude = detect_claude_cli()
        config = LLMConfig(
            provider="claude_cli",
            model=os.environ.get("LLM_MODEL", ""),
            timeout=int(os.environ.get("LLM_TIMEOUT", "120")),
            enabled=True, available=claude.available,
        )
        client = ClaudeCLIClient(config, cache or LLMCache())
        client._available = claude.available
        client._checked = True
        return client

    # Other providers need explicit API keys — fallback
    if provider in ("anthropic", "openai_compatible"):
        api_key = os.environ.get("LLM_API_KEY", "")
        if api_key:
            from lib.llm_client import AnthropicLLMClient, OpenAICompatibleLLMClient
            config = LLMConfig(provider=provider, api_key=api_key,
                              api_base=os.environ.get("LLM_API_BASE", ""),
                              model=os.environ.get("LLM_MODEL", ""),
                              enabled=True, available=True)
            if provider == "anthropic":
                return AnthropicLLMClient(config, cache or LLMCache())
            return OpenAICompatibleLLMClient(config, cache or LLMCache())
        return NoOpLLMClient(f"No API key for {provider}")

    return NoOpLLMClient(f"Unknown provider: {provider}")


def clear_detection_cache():
    """Clear the detection cache (for testing)."""
    _capability_cache.clear()
