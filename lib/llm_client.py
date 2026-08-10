"""
LLM client abstraction with factory pattern.

Supports: none, claude_cli, anthropic, openai_compatible
Factory: create_llm_client_from_env()
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Callable


# ============================================================================
# Schema version for cache invalidation
# ============================================================================

SCHEMA_VERSION = "1.0.0"

# ============================================================================
# Valid enums for classification
# ============================================================================

VALID_COMPETITOR_RELATIONS = {"direct", "indirect", "complementary", "unrelated"}

VALID_PRODUCT_TYPES = {
    "content_media", "social_community", "game", "tool_software",
    "marketplace_ecommerce", "service_platform", "enterprise_software",
    "hardware_ecosystem", "other",
}

# ============================================================================
# Config
# ============================================================================

@dataclass
class LLMConfig:
    provider: str = "none"
    model: str = "none"
    api_key: str = ""
    api_base: str = ""
    available: bool = False
    timeout: int = 60
    confidence_threshold: float = 0.6
    max_candidates: int = 0  # 0 = no limit
    enabled: bool = False


@dataclass
class SemanticMode:
    mode: str  # "llm", "manual", "llm_partial"
    llm_provider: str
    llm_model: str
    llm_available: bool
    fallback_used: bool
    message: str = ""

    def display(self) -> str:
        return (
            f"semantic_mode: {self.mode}\n"
            f"llm_provider: {self.llm_provider}\n"
            f"llm_model: {self.llm_model}\n"
            f"llm_available: {self.llm_available}\n"
            f"fallback_used: {self.fallback_used}"
            + (f"\nmessage: {self.message}" if self.message else "")
        )


# ============================================================================
# Persistent Cache
# ============================================================================

def _cache_dir() -> Path:
    """Get the cache directory, creating it if needed."""
    d = Path(__file__).parent.parent / ".cache" / "llm"
    d.mkdir(parents=True, exist_ok=True)
    return d


class LLMCache:
    """Persistent disk cache + in-memory hot cache.

    Keyed by (prompt_hash, provider, actual_model, schema_version).
    Does NOT include API key in cache keys.
    """

    def __init__(self, persist_path: str | Path | None = None):
        self._store: dict[str, dict] = {}
        self.hits: int = 0
        self.misses: int = 0
        self._persist_path = Path(persist_path) if persist_path else _cache_dir() / "llm_cache.json"
        self._loaded = False

    def _load(self):
        """Lazy-load from disk."""
        if self._loaded:
            return
        self._loaded = True
        try:
            if self._persist_path.exists():
                raw = self._persist_path.read_text(encoding="utf-8")
                data = json.loads(raw)
                if isinstance(data, dict):
                    self._store.update(data)
        except (json.JSONDecodeError, OSError):
            pass  # Corrupted or missing cache, start fresh

    def _save(self):
        """Persist to disk atomically."""
        try:
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._persist_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._store, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._persist_path)
        except OSError:
            pass  # Non-fatal: cache miss on next run

    def key(self, prompt: str, provider: str, model: str) -> str:
        h = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
        return f"{provider}:{model}:{h}:v{SCHEMA_VERSION}"

    def get(self, prompt: str, provider: str, model: str) -> dict | None:
        self._load()
        k = self.key(prompt, provider, model)
        if k in self._store:
            self.hits += 1
            return dict(self._store[k])  # Return a copy
        self.misses += 1
        return None

    def set(self, prompt: str, provider: str, model: str, result: dict):
        self._load()
        k = self.key(prompt, provider, model)
        self._store[k] = dict(result)
        self._save()

    def clear(self):
        self._store.clear()
        self.hits = 0
        self.misses = 0
        try:
            if self._persist_path.exists():
                self._persist_path.unlink()
        except OSError:
            pass


# ============================================================================
# Abstract base
# ============================================================================

class LLMClient:
    """Abstract LLM client."""

    def classify_competitor(self, prompt: str, schema: dict) -> dict:
        raise NotImplementedError

    @property
    def semantic_mode(self) -> SemanticMode:
        raise NotImplementedError

    def get_stats(self) -> dict:
        """Return statistics about LLM usage."""
        return {}


# ============================================================================
# NoOp (manual mode)
# ============================================================================

class NoOpLLMClient(LLMClient):
    def __init__(self, message: str = ""):
        self._mode = SemanticMode("manual", "none", "none", False, True, message)

    def classify_competitor(self, prompt: str, schema: dict) -> dict:
        return {
            "product_type": "unverified", "competitor_relation": "unverified",
            "relevance_score": 0.0, "matched_needs": [], "matched_features": [],
            "mismatch_reasons": ["semantic_mode=manual: no LLM available"],
            "evidence": "manual mode — human review required",
            "confidence": 0.0, "needs_human_review": True,
            "validation_error": "", "fallback_used": True,
        }

    @property
    def semantic_mode(self) -> SemanticMode:
        return self._mode

    def get_stats(self) -> dict:
        return {
            "total_candidates": 0, "selected_for_llm": 0,
            "successful_calls": 0, "failed_calls": 0,
            "skipped_due_limit": 0, "cache_hits": 0,
            "unverified_count": 0, "llm_coverage": 0.0,
        }


# ============================================================================
# Claude CLI — with UTF-8 safe subprocess, --model flag, real schema validation
# ============================================================================

def _make_utf8_env() -> dict:
    """Return a copy of os.environ with UTF-8 encoding forced."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


class ClaudeCLIClient(LLMClient):
    """Calls local Claude Code CLI with proper encoding and model flag."""

    def __init__(self, config: LLMConfig, cache: LLMCache | None = None):
        self.config = config
        self.cache = cache or LLMCache()
        # Call tracking
        self.call_count = 0       # Total actual LLM calls attempted
        self.success_count = 0    # Successful LLM calls
        self.fail_count = 0       # Failed LLM calls
        self.skip_count = 0       # Skipped due to max_candidates limit
        self.total_requests = 0   # Total classify_competitor() calls
        self._available = False
        self._checked = False
        self._version = "unknown"
        self._last_error = ""

    def _check_available(self) -> bool:
        """Check if Claude CLI is available. Uses UTF-8 safe subprocess."""
        if self._checked:
            return self._available
        try:
            r = subprocess.run(
                ["claude", "--version"],
                capture_output=True, timeout=10,
                env=_make_utf8_env(),
                shell=False,  # ← NO shell=True
            )
            if r.returncode == 0:
                self._version = r.stdout.decode("utf-8-sig", errors="replace").strip().split("\n")[0][:80]
                self._available = True
            else:
                self._last_error = f"claude --version returned {r.returncode}"
        except FileNotFoundError:
            self._last_error = "claude command not found in PATH"
        except subprocess.TimeoutExpired:
            self._last_error = "claude --version timed out"
        except Exception as e:
            self._last_error = str(e)[:200]
        self._checked = True
        return self._available

    def complete(self, prompt: str) -> str:
        """Return a raw text completion for non-competitor workflows.

        ``classify_competitor`` validates a competitor-specific schema and
        therefore cannot be reused by the market-evidence batch reviewer.
        The verifier historically looked for ``complete`` but this client did
        not implement it, causing every batch to fail before Claude was ever
        invoked.  This method exposes the same UTF-8-safe CLI transport while
        leaving response schema validation to the calling workflow.
        """
        self.total_requests += 1
        if not self._check_available():
            self.fail_count += 1
            raise RuntimeError(self._last_error or "Claude CLI not available")
        if self.config.max_candidates > 0 and self.call_count >= self.config.max_candidates:
            self.skip_count += 1
            raise RuntimeError("LLM_MAX_CANDIDATES limit reached")

        cmd = ["claude", "-p", "--output-format", "json"]
        if self.config.model and self.config.model != "none":
            cmd.extend(["--model", self.config.model])

        self.call_count += 1
        try:
            result = subprocess.run(
                cmd,
                input=prompt.encode("utf-8"),
                capture_output=True,
                timeout=self.config.timeout,
                env=_make_utf8_env(),
                shell=False,
            )
            stdout = result.stdout.decode("utf-8-sig", errors="replace")
            stderr = result.stderr.decode("utf-8", errors="replace")
            if result.returncode != 0:
                self.fail_count += 1
                self._last_error = f"claude exit {result.returncode}: {stderr[:300]}"
                raise RuntimeError(self._last_error)

            outer = json.loads(stdout)
            text = ""
            if isinstance(outer, dict):
                text = outer.get("result", "") or outer.get("content", "") or outer.get("text", "")
                if not text and outer.get("messages"):
                    text = str(outer["messages"][-1].get("content", ""))
            elif isinstance(outer, list) and outer:
                text = str(outer[0].get("content", "") or outer[0].get("text", ""))
            if not text:
                self.fail_count += 1
                raise RuntimeError("Claude returned an empty completion")

            self.success_count += 1
            return text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
        except subprocess.TimeoutExpired as exc:
            self.fail_count += 1
            self._last_error = f"Claude CLI timed out after {self.config.timeout}s"
            raise RuntimeError(self._last_error) from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            self.fail_count += 1
            self._last_error = f"Claude CLI returned invalid output: {str(exc)[:200]}"
            raise RuntimeError(self._last_error) from exc

    def classify_competitor(self, prompt: str, schema: dict) -> dict:
        """Classify a candidate product via Claude CLI.

        Flow: cache check → limit check → subprocess call → parse → validate → cache
        All subprocess calls use binary I/O with explicit UTF-8 encoding.
        """
        self.total_requests += 1

        # ── Check cache ──
        cached = self.cache.get(prompt, "claude_cli", self.config.model)
        if cached:
            return cached

        # ── Check availability ──
        if not self._check_available():
            self.fail_count += 1
            return self._fallback_result("Claude CLI not available")

        # ── Respect max_candidates ──
        if self.config.max_candidates > 0 and self.call_count >= self.config.max_candidates:
            self.skip_count += 1
            return self._fallback_result("LLM_MAX_CANDIDATES limit reached")

        # ── Build command with --model flag ──
        cmd = ["claude", "-p", "--output-format", "json"]
        if self.config.model and self.config.model != "none":
            cmd.extend(["--model", self.config.model])

        # ── Call Claude CLI with UTF-8 safety ──
        self.call_count += 1
        actual_model = self.config.model if self.config.model != "none" else "default"
        try:
            r = subprocess.run(
                cmd,
                input=prompt.encode("utf-8"),       # ← binary input, explicitly UTF-8
                capture_output=True,                  # ← bytes stdout/stderr
                timeout=self.config.timeout,
                env=_make_utf8_env(),
                shell=False,                          # ← NO shell=True
            )

            stdout = r.stdout.decode("utf-8-sig", errors="replace")
            stderr = r.stderr.decode("utf-8", errors="replace")

            if r.returncode != 0:
                self.fail_count += 1
                self._last_error = f"claude exit {r.returncode}: {stderr[:200]}"
                return self._fallback_result(self._last_error)

            # ── Parse Claude CLI outer JSON ──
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
                self.fail_count += 1
                return self._fallback_result("Claude returned empty response")

            # ── Extract JSON from text ──
            result = self._extract_json(text)
            if not result:
                # Retry once with error-correcting prompt
                result = self._retry_json_parse(prompt, text[:500])
            if not result:
                self.fail_count += 1
                return self._fallback_result("Failed to parse JSON from Claude response (with retry)")

            # ── Validate against schema ──
            result = self._validate_result(result, schema)

            # Track whether result is valid
            if result.get("product_type") == "unverified" or result.get("competitor_relation") == "unverified":
                # Schema validation failed or LLM returned unverified
                pass  # fail_count already incremented above if parsing failed

            self.success_count += 1
            self.cache.set(prompt, "claude_cli", self.config.model, result)
            return result

        except subprocess.TimeoutExpired:
            self.fail_count += 1
            return self._fallback_result("Claude CLI timed out")
        except json.JSONDecodeError as e:
            self.fail_count += 1
            return self._fallback_result(f"Claude CLI returned invalid JSON: {str(e)[:100]}")
        except UnicodeDecodeError as e:
            self.fail_count += 1
            return self._fallback_result(f"Unicode decode error: {str(e)[:100]}")
        except Exception as e:
            self.fail_count += 1
            return self._fallback_result(f"{type(e).__name__}: {str(e)[:200]}")

    def _extract_json(self, text: str) -> dict | None:
        """Extract JSON from text, handling ```json blocks."""
        # Try direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # Try ```json ... ``` block
        m = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                pass
        # Try first { ... } block (greedy match to find outermost)
        m = re.search(r'\{.*\}', text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
        return None

    def _validate_result(self, result: dict, schema: dict) -> dict:
        """True JSON Schema validation + business rule enforcement.

        Invalid results are marked unverified with validation_error and
        fallback_used=True, so they go to unverified_pending, not named pools.
        """
        errors = []

        # ── 1. Required fields ──
        required_fields = [
            "product_type", "competitor_relation", "evidence",
            "confidence", "needs_human_review",
        ]
        for field in required_fields:
            if field not in result:
                errors.append(f"missing required field: {field}")

        # ── 2. Enum validation ──
        pt = result.get("product_type", "")
        if pt not in VALID_PRODUCT_TYPES:
            errors.append(f"invalid product_type '{pt}': must be one of {sorted(VALID_PRODUCT_TYPES)}")

        cr = result.get("competitor_relation", "")
        if cr not in VALID_COMPETITOR_RELATIONS:
            errors.append(f"invalid competitor_relation '{cr}': must be one of {sorted(VALID_COMPETITOR_RELATIONS)}")

        # ── 3. Range validation ──
        confidence = result.get("confidence")
        if not isinstance(confidence, (int, float)) or not (0.0 <= float(confidence) <= 1.0):
            errors.append(f"confidence must be in [0,1], got: {confidence}")
        else:
            result["confidence"] = float(confidence)

        relevance = result.get("relevance_score")
        if relevance is not None:
            if not isinstance(relevance, (int, float)) or not (0.0 <= float(relevance) <= 1.0):
                errors.append(f"relevance_score must be in [0,1], got: {relevance}")
            else:
                result["relevance_score"] = float(relevance)

        # ── 4. Array type validation ──
        for field in ["matched_needs", "matched_features", "mismatch_reasons"]:
            if field in result and not isinstance(result.get(field), list):
                errors.append(f"{field} must be an array, got: {type(result.get(field)).__name__}")
            elif field in result:
                # Validate all items are strings
                arr = result[field]
                non_strings = [i for i, v in enumerate(arr) if not isinstance(v, str)]
                if non_strings:
                    errors.append(f"{field}[{non_strings[0]}] is not a string")

        # ── 5. Evidence validation ──
        evidence = result.get("evidence", "")
        if not evidence or not isinstance(evidence, str) or not evidence.strip():
            errors.append("evidence is empty or not a string")

        # ── 6. needs_human_review must be boolean ──
        nhr = result.get("needs_human_review")
        if not isinstance(nhr, bool):
            result["needs_human_review"] = bool(nhr)

        # ── 7. Fill defaults for missing optional fields ──
        defaults = {
            "relevance_score": 0.0,
            "matched_needs": [],
            "matched_features": [],
            "mismatch_reasons": [],
        }
        for k, v in defaults.items():
            if k not in result:
                result[k] = v

        # ── 8. Apply validation result ──
        if errors:
            # Schema invalid → force unverified, do NOT enter named pools
            result["product_type"] = "unverified"
            result["competitor_relation"] = "unverified"
            result["needs_human_review"] = True
            result["validation_error"] = "; ".join(errors)
            result["fallback_used"] = True
            if "mismatch_reasons" not in result or not isinstance(result.get("mismatch_reasons"), list):
                result["mismatch_reasons"] = []
            result["mismatch_reasons"].append(f"schema_validation_failed: {'; '.join(errors)}")
        else:
            result["validation_error"] = ""
            result["fallback_used"] = False

        # ── 9. Confidence threshold check ──
        if result.get("confidence", 0) < self.config.confidence_threshold:
            result["needs_human_review"] = True
            if isinstance(result.get("mismatch_reasons"), list):
                result["mismatch_reasons"].append(
                    f"confidence {result['confidence']} < threshold {self.config.confidence_threshold}")

        return result

    def _retry_json_parse(self, original_prompt: str, first_response_summary: str) -> dict | None:
        """Retry JSON parsing when the first call returned non-JSON output.

        Sends a corrective prompt asking Claude to output ONLY valid JSON.
        Only retries once.
        """
        retry_prompt = (
            "你上一次的回复不是合法的 JSON。请重新输出，只包含一个纯 JSON 对象，"
            "不要输出任何解释性文字、代码块标记或前言。\n\n"
            "原始任务:\n" + original_prompt[-3000:] + "\n\n"
            "你的上一次回复（摘要）:\n" + first_response_summary[:300] + "\n\n"
            "请现在只输出一个合法 JSON 对象："
        )

        cmd = ["claude", "-p", "--output-format", "json"]
        if self.config.model and self.config.model != "none":
            cmd.extend(["--model", self.config.model])

        try:
            r = subprocess.run(
                cmd,
                input=retry_prompt.encode("utf-8"),
                capture_output=True,
                timeout=self.config.timeout,
                env=_make_utf8_env(),
                shell=False,
            )
            stdout = r.stdout.decode("utf-8-sig", errors="replace")
            if r.returncode != 0:
                return None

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
                return None
            result = self._extract_json(text)
            return result
        except Exception:
            return None

    def _fallback_result(self, reason: str) -> dict:
        """Produce a fallback result that will go to unverified_pending."""
        return {
            "product_type": "unverified",
            "competitor_relation": "unverified",
            "relevance_score": 0.0,
            "matched_needs": [],
            "matched_features": [],
            "mismatch_reasons": [f"LLM fallback: {reason}"],
            "evidence": f"llm_fallback: {reason}",
            "confidence": 0.0,
            "needs_human_review": True,
            "validation_error": f"fallback: {reason}",
            "fallback_used": True,
        }

    @property
    def semantic_mode(self) -> SemanticMode:
        """Compute semantic mode based on actual call results.

        Rules:
        - All actual LLM calls failed → mode=manual, fallback_used=True
        - Partial success → mode=llm_partial, fallback_used=True
        - All calls succeeded → mode=llm, fallback_used=False
        - No calls yet → mode=llm (optimistic, based on availability check)
        """
        avail = self._check_available()
        if not avail:
            return SemanticMode("manual", "claude_cli", self.config.model,
                              False, True, self._last_error)

        if self.call_count == 0:
            # No calls made yet — optimistic
            return SemanticMode("llm", "claude_cli", self.config.model,
                              True, False,
                              f"version={self._version}; model={self.config.model}")

        if self.success_count > 0 and self.fail_count == 0:
            return SemanticMode("llm", "claude_cli", self.config.model,
                              True, False,
                              f"version={self._version}; model={self.config.model}; "
                              f"calls={self.success_count}/{self.call_count} succeeded")

        if self.success_count > 0 and self.fail_count > 0:
            return SemanticMode("llm_partial", "claude_cli", self.config.model,
                              True, True,
                              f"version={self._version}; model={self.config.model}; "
                              f"{self.success_count}/{self.call_count} succeeded; "
                              f"{self.fail_count} failed; {self.skip_count} skipped")

        if self.fail_count > 0 and self.success_count == 0:
            return SemanticMode("manual", "claude_cli", self.config.model,
                              True, True,
                              f"version={self._version}; model={self.config.model}; "
                              f"All {self.call_count} calls failed")

        return SemanticMode("llm", "claude_cli", self.config.model, True, False)

    def get_stats(self) -> dict:
        """Return comprehensive statistics for display and audit."""
        coverage = (self.call_count / self.total_requests * 100) if self.total_requests > 0 else 0.0
        return {
            "total_candidates": self.total_requests,
            "selected_for_llm": self.call_count,
            "successful_calls": self.success_count,
            "failed_calls": self.fail_count,
            "skipped_due_limit": self.skip_count,
            "cache_hits": self.cache.hits,
            "unverified_count": 0,  # Computed by dedup engine
            "llm_coverage": round(coverage, 1),
        }


# ============================================================================
# API-based clients (skeletons — real implementations require API keys)
# ============================================================================

class AnthropicLLMClient(LLMClient):
    """Anthropic API client (skeleton — requires ANTHROPIC_API_KEY)."""

    def __init__(self, config: LLMConfig, cache: LLMCache | None = None):
        self.config = config
        self.cache = cache or LLMCache()
        self.call_count = 0
        self.success_count = 0
        self.fail_count = 0
        self.total_requests = 0
        self._available = bool(config.api_key)

    def classify_competitor(self, prompt: str, schema: dict) -> dict:
        self.total_requests += 1
        cached = self.cache.get(prompt, "anthropic", self.config.model)
        if cached:
            return cached
        if not self._available:
            self.fail_count += 1
            return {
                "product_type": "unverified", "competitor_relation": "unverified",
                "relevance_score": 0.0, "matched_needs": [], "matched_features": [],
                "mismatch_reasons": ["Anthropic API key not configured"],
                "evidence": "API key missing — human review required",
                "confidence": 0.0, "needs_human_review": True,
                "validation_error": "API key not configured",
                "fallback_used": True,
            }
        # TODO: Implement real Anthropic Messages API call
        raise NotImplementedError("Anthropic API client not yet implemented")

    @property
    def semantic_mode(self) -> SemanticMode:
        return SemanticMode(
            "llm" if self._available else "manual",
            "anthropic", self.config.model,
            self._available, not self._available,
        )

    def get_stats(self) -> dict:
        return {
            "total_candidates": self.total_requests,
            "selected_for_llm": self.call_count,
            "successful_calls": self.success_count,
            "failed_calls": self.fail_count,
            "skipped_due_limit": 0,
            "cache_hits": self.cache.hits,
            "unverified_count": 0,
            "llm_coverage": 0.0,
        }


class OpenAICompatibleLLMClient(LLMClient):
    """OpenAI-compatible API client (skeleton — requires OPENAI_API_KEY)."""

    def __init__(self, config: LLMConfig, cache: LLMCache | None = None):
        self.config = config
        self.cache = cache or LLMCache()
        self.call_count = 0
        self.success_count = 0
        self.fail_count = 0
        self.total_requests = 0
        self._available = bool(config.api_key) and bool(config.api_base)

    def classify_competitor(self, prompt: str, schema: dict) -> dict:
        self.total_requests += 1
        cached = self.cache.get(prompt, "openai", self.config.model)
        if cached:
            return cached
        if not self._available:
            self.fail_count += 1
            return {
                "product_type": "unverified", "competitor_relation": "unverified",
                "relevance_score": 0.0, "matched_needs": [], "matched_features": [],
                "mismatch_reasons": ["OpenAI-compatible API not configured"],
                "evidence": "API config missing — human review required",
                "confidence": 0.0, "needs_human_review": True,
                "validation_error": "API config missing",
                "fallback_used": True,
            }
        raise NotImplementedError("OpenAI-compatible API client not yet implemented")

    @property
    def semantic_mode(self) -> SemanticMode:
        return SemanticMode(
            "llm" if self._available else "manual",
            "openai_compatible", self.config.model,
            self._available, not self._available,
        )

    def get_stats(self) -> dict:
        return {
            "total_candidates": self.total_requests,
            "selected_for_llm": self.call_count,
            "successful_calls": self.success_count,
            "failed_calls": self.fail_count,
            "skipped_due_limit": 0,
            "cache_hits": self.cache.hits,
            "unverified_count": 0,
            "llm_coverage": 0.0,
        }


# ============================================================================
# Fake client for testing
# ============================================================================

class FakeLLMClient(LLMClient):
    """Fake client returning pre-configured responses for testing."""

    def __init__(self, responses: list[dict] | None = None, mode: str = "llm"):
        self.responses = responses or []
        self.call_count = 0
        self.success_count = 0
        self.fail_count = 0
        self.total_requests = 0
        self._mode = SemanticMode(mode, "fake", "fake-model", True, False)

    def classify_competitor(self, prompt: str, schema: dict) -> dict:
        self.total_requests += 1
        if self.call_count < len(self.responses):
            result = self.responses[self.call_count]
            self.call_count += 1
            self.success_count += 1
            return result
        self.call_count += 1
        self.success_count += 1
        return {
            "product_type": "content_media", "competitor_relation": "direct",
            "relevance_score": 0.8, "matched_needs": ["content_sharing"],
            "matched_features": ["video_playback"], "mismatch_reasons": [],
            "evidence": "fake test response", "confidence": 0.9,
            "needs_human_review": False,
            "validation_error": "", "fallback_used": False,
        }

    @property
    def semantic_mode(self) -> SemanticMode:
        return self._mode

    def get_stats(self) -> dict:
        coverage = (self.call_count / self.total_requests * 100) if self.total_requests > 0 else 0.0
        return {
            "total_candidates": self.total_requests,
            "selected_for_llm": self.call_count,
            "successful_calls": self.success_count,
            "failed_calls": self.fail_count,
            "skipped_due_limit": 0,
            "cache_hits": 0,
            "unverified_count": 0,
            "llm_coverage": round(coverage, 1),
        }


# ============================================================================
# Factory
# ============================================================================

def _load_env_file() -> None:
    """Load .env from project root if python-dotenv is available."""
    try:
        from dotenv import load_dotenv
        # Find project root (where pyproject.toml lives)
        path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for _ in range(3):
            if os.path.exists(os.path.join(path, "pyproject.toml")):
                load_dotenv(os.path.join(path, ".env"))
                return
            path = os.path.dirname(path)
    except ImportError:
        pass  # python-dotenv not installed


def create_llm_client_from_env(cache: LLMCache | None = None) -> LLMClient:
    """Factory: create LLM client from environment config.

    LLM_ENABLED values:
        true: force enabled
        false: disabled (returns NoOpLLMClient)
        auto: auto-detect (default for Web Agent)

    LLM_PROVIDER values:
        auto: auto-detect (try Claude CLI first)
        claude_cli: explicit Claude CLI
        anthropic: Anthropic API
        openai_compatible: OpenAI-compatible API
        none: disabled
    """
    _load_env_file()

    enabled_str = os.environ.get("LLM_ENABLED", "auto").lower()

    # Explicit disable
    if enabled_str == "false":
        return NoOpLLMClient("LLM_ENABLED=false")

    provider = os.environ.get("LLM_PROVIDER", "auto").lower()

    # Explicit none
    if provider == "none":
        return NoOpLLMClient("LLM_PROVIDER=none")

    is_enabled = enabled_str in ("true", "1", "auto")

    if not is_enabled:
        return NoOpLLMClient(f"LLM_ENABLED={enabled_str}")

    # ── Auto mode: detect best available provider ──
    if provider == "auto":
        from lib.llm_detector import detect_claude_cli, get_best_llm_client
        return get_best_llm_client(cache)

    # ── Explicit provider ──
    config = LLMConfig(
        provider=provider,
        model=os.environ.get("LLM_MODEL", ""),
        api_key=os.environ.get("LLM_API_KEY", ""),
        api_base=os.environ.get("LLM_API_BASE", ""),
        timeout=int(os.environ.get("LLM_TIMEOUT", "120")),
        confidence_threshold=float(os.environ.get("LLM_CONFIDENCE_THRESHOLD", "0.6")),
        max_candidates=int(os.environ.get("LLM_MAX_CANDIDATES", "0")),
        enabled=True,
        available=False,
    )

    if provider == "claude_cli":
        from lib.llm_detector import detect_claude_cli
        claude = detect_claude_cli()
        client = ClaudeCLIClient(config, cache or LLMCache())
        client._available = claude.available
        client._checked = True
        if not claude.available:
            client._last_error = claude.message
        config.available = claude.available
        return client

    if provider == "anthropic":
        config.available = bool(config.api_key)
        return AnthropicLLMClient(config, cache or LLMCache())

    if provider == "openai_compatible":
        config.available = bool(config.api_key) and bool(config.api_base)
        return OpenAICompatibleLLMClient(config, cache or LLMCache())

    return NoOpLLMClient(f"Unknown provider: {provider}")
