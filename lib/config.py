"""
Central configuration for the competitive analysis system.

Reads from environment variables with sensible defaults.
All thresholds are in one place — no magic numbers scattered across stages.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


# ── Discovery mode ──

DISCOVERY_MODE = os.getenv("DISCOVERY_MODE", "app_store")
"""How to discover competitor candidates:
- qimai_import: from uploaded Qimai CSV/XLSX files (offline, for Web Agent)
- app_store: from App Store iTunes Search API (requires network, traditional mode)
- manual: from product description reference_products only
"""
"""How to discover competitor candidates:
- qimai_import: from uploaded Qimai CSV/XLSX files (default, offline)
- app_store: from App Store iTunes Search API (requires network)
- manual: from product description reference_products only
"""

# ── Review mode ──

REVIEW_MODE = os.getenv("REVIEW_MODE", "exception_only")
"""Default gate handling mode:
- human: always stop at every gate for manual review
- exception_only: auto-pass when confidence meets thresholds, pause on exceptions
- autonomous: never pause (only for fully automated batch runs)
"""

# ── Network ──

ALLOW_NETWORK = os.getenv("ALLOW_NETWORK", "false").lower() in ("true", "1", "yes")
"""Whether network calls are allowed. Default false for offline-safe operation."""

# ── LLM ──

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "claude_cli")
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_TIMEOUT_SEC = int(os.getenv("LLM_TIMEOUT_SEC", "120"))
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))


# ═══════════════════════════════════════════════════════════════
# Stage 9 LLM Budget & Tier Configuration (v2)
# ═══════════════════════════════════════════════════════════════

def _env_int(name: str, default: int, min_val: int, max_val: int) -> int:
    """Read an integer env var clamped to [min_val, max_val]."""
    val = int(os.getenv(name, str(default)))
    return max(min_val, min(val, max_val))


def _env_float(name: str, default: float, min_val: float, max_val: float) -> float:
    """Read a float env var clamped to [min_val, max_val]."""
    val = float(os.getenv(name, str(default)))
    return max(min_val, min(val, max_val))


# ── Three-tier funnel ──

MAX_DISCOVERY_CANDIDATES = _env_int("MAX_DISCOVERY_CANDIDATES", 100, 20, 500)
"""Raw candidate pool max size before LLM screening."""

MAX_LLM_SCREENING_CANDIDATES = _env_int("MAX_LLM_SCREENING_CANDIDATES", 15, 5, 30)
"""Max candidates sent to batch LLM screening call."""

MAX_WATCHLIST_COMPETITORS = _env_int("MAX_WATCHLIST_COMPETITORS", 10, 0, 20)
"""Max watchlist competitors (appear in appendix only)."""

DEFAULT_CORE_COMPETITORS = _env_int("DEFAULT_CORE_COMPETITORS", 3, 3, 5)
"""Default number of core competitors for deep analysis."""

MIN_CORE_COMPETITORS = 3
"""Hard minimum for core competitors — enforced regardless of config."""

MAX_CORE_COMPETITORS = 5
"""Hard maximum for core competitors — prevents runaway LLM costs."""

# ── Evidence Top-K ──

EVIDENCE_TOP_K_PER_COMPETITOR = _env_int("EVIDENCE_TOP_K_PER_COMPETITOR", 12, 6, 20)
"""Max evidence items per competitor sent to LLM."""

MAX_EVIDENCE_PER_SOURCE = _env_int("MAX_EVIDENCE_PER_SOURCE", 3, 1, 10)
"""Max evidence items from a single source per competitor."""

# ── LLM call budget ──

MAX_STAGE9_LLM_CALLS = _env_int("MAX_STAGE9_LLM_CALLS", 6, 2, 12)
"""Max total LLM calls in stage 9 (core analyses + comparison + screening)."""

MAX_STAGE9_INPUT_TOKENS = _env_int("MAX_STAGE9_INPUT_TOKENS", 60000, 10000, 200000)
"""Max total input tokens across all stage 9 LLM calls."""

MAX_SINGLE_CALL_INPUT_TOKENS = _env_int("MAX_SINGLE_CALL_INPUT_TOKENS", 18000, 4000, 50000)
"""Max input tokens for a single LLM call."""

MAX_SINGLE_CALL_OUTPUT_TOKENS = _env_int("MAX_SINGLE_CALL_OUTPUT_TOKENS", 5000, 1000, 16000)
"""Max expected output tokens for a single LLM call."""

MAX_CONCURRENT_LLM_CALLS = _env_int("MAX_CONCURRENT_LLM_CALLS", 2, 1, 4)
"""Max concurrent LLM calls. Claude CLI auto-downgrades to 1."""

# ── Confidence thresholds ──

LLM_CONFIDENCE_PASS_THRESHOLD = _env_float("LLM_CONFIDENCE_PASS_THRESHOLD", 0.60, 0.30, 0.95)
"""Minimum confidence for analysis to be accepted without retry."""

LLM_CONFIDENCE_RETRY_THRESHOLD = _env_float("LLM_CONFIDENCE_RETRY_THRESHOLD", 0.35, 0.15, 0.70)
"""Confidence below this triggers low_confidence exception after one retry."""

# ── Retry ──

MAX_LLM_RETRIES_PER_CALL = _env_int("MAX_LLM_RETRIES_PER_CALL", 2, 0, 5)
"""Max retries per individual LLM call (excludes the initial attempt)."""

LLM_RETRY_BACKOFF_BASE_SEC = _env_float("LLM_RETRY_BACKOFF_BASE_SEC", 2.0, 0.5, 30.0)
"""Base seconds for exponential backoff on rate-limit retries."""

# ── Token cost estimation (USD per 1M tokens, approximate) ──

TOKEN_COST_PER_1M_INPUT = _env_float("TOKEN_COST_PER_1M_INPUT", 3.0, 0.0, 50.0)
TOKEN_COST_PER_1M_OUTPUT = _env_float("TOKEN_COST_PER_1M_OUTPUT", 15.0, 0.0, 100.0)

# ── Prompt version (bump to invalidate all caches) ──

STAGE9_PROMPT_VERSION = int(os.getenv("STAGE9_PROMPT_VERSION", "2"))
STAGE9_SCHEMA_VERSION = int(os.getenv("STAGE9_SCHEMA_VERSION", "1"))


@dataclass
class Stage9Budget:
    """Unified budget for Stage 9 LLM operations.

    All values are read from the module-level constants above.
    Safe bounds are enforced — core competitors can never exceed MAX_CORE_COMPETITORS.
    """

    # Tier sizes
    max_discovery_candidates: int = MAX_DISCOVERY_CANDIDATES
    max_screening_candidates: int = MAX_LLM_SCREENING_CANDIDATES
    max_watchlist: int = MAX_WATCHLIST_COMPETITORS
    default_core: int = DEFAULT_CORE_COMPETITORS
    min_core: int = MIN_CORE_COMPETITORS
    max_core: int = MAX_CORE_COMPETITORS

    # Evidence
    evidence_top_k: int = EVIDENCE_TOP_K_PER_COMPETITOR
    max_evidence_per_source: int = MAX_EVIDENCE_PER_SOURCE

    # Token budget
    max_calls: int = MAX_STAGE9_LLM_CALLS
    max_input_tokens: int = MAX_STAGE9_INPUT_TOKENS
    max_single_input_tokens: int = MAX_SINGLE_CALL_INPUT_TOKENS
    max_single_output_tokens: int = MAX_SINGLE_CALL_OUTPUT_TOKENS
    max_concurrent: int = MAX_CONCURRENT_LLM_CALLS

    # Confidence
    confidence_pass: float = LLM_CONFIDENCE_PASS_THRESHOLD
    confidence_retry: float = LLM_CONFIDENCE_RETRY_THRESHOLD

    # Retry
    max_retries: int = MAX_LLM_RETRIES_PER_CALL
    backoff_base: float = LLM_RETRY_BACKOFF_BASE_SEC

    # Cost
    cost_per_1m_input: float = TOKEN_COST_PER_1M_INPUT
    cost_per_1m_output: float = TOKEN_COST_PER_1M_OUTPUT

    # Versioning
    prompt_version: int = STAGE9_PROMPT_VERSION
    schema_version: int = STAGE9_SCHEMA_VERSION

    def clamp_core_count(self, requested: int) -> int:
        """Clamp a requested core count to safe bounds."""
        return max(self.min_core, min(requested, self.max_core))

    def to_dict(self) -> dict:
        return {
            "max_discovery_candidates": self.max_discovery_candidates,
            "max_screening_candidates": self.max_screening_candidates,
            "max_watchlist": self.max_watchlist,
            "default_core": self.default_core,
            "min_core": self.min_core,
            "max_core": self.max_core,
            "evidence_top_k": self.evidence_top_k,
            "max_evidence_per_source": self.max_evidence_per_source,
            "max_calls": self.max_calls,
            "max_input_tokens": self.max_input_tokens,
            "max_single_input_tokens": self.max_single_input_tokens,
            "max_single_output_tokens": self.max_single_output_tokens,
            "max_concurrent": self.max_concurrent,
            "confidence_pass": self.confidence_pass,
            "confidence_retry": self.confidence_retry,
            "max_retries": self.max_retries,
            "prompt_version": self.prompt_version,
            "schema_version": self.schema_version,
        }


# Singleton budget instance
_budget: Optional[Stage9Budget] = None


def get_budget() -> Stage9Budget:
    """Get the singleton Stage9Budget."""
    global _budget
    if _budget is None:
        _budget = Stage9Budget()
    return _budget


def reset_budget() -> None:
    """Reset the budget singleton (for tests)."""
    global _budget
    _budget = None

# ── Embedding (for RAG vector search) ──

EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "")
"""If set (e.g., 'openai', 'anthropic'), enables vector search in RAG."""

# ── OCR ──

OCR_ENABLED = os.getenv("OCR_ENABLED", "false").lower() in ("true", "1", "yes")
"""If false, PDF pages without extractable text will create exceptions rather than being silently skipped."""

# ── Paths ──

RUNS_DIR = Path(os.getenv("RUNS_DIR", "runs"))
REPORTS_DIR = Path(os.getenv("REPORTS_DIR", "08_reports"))

# ── Web ──

WEB_HOST = os.getenv("WEB_HOST", "127.0.0.1")
WEB_PORT = int(os.getenv("WEB_PORT", "8000"))
CORS_ALLOWED_ORIGINS = os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000")


@dataclass
class AutoReviewPolicy:
    """Unified policy for automatic gate decisions.

    All thresholds live here — no magic numbers in stage code.
    """

    # ── Competitor review gate ──
    competitor_review_min_confidence: float = 0.60
    competitor_review_min_candidates: int = 3
    competitor_review_max_pending_direct: int = 0
    competitor_review_entity_match_min_score: float = 0.75

    # ── Optional external data gate ──
    optional_data_allow_skip: bool = True
    optional_data_min_observations: int = 1

    # ── Core competitor confirmation gate ──
    core_competitor_min_count: int = 3
    core_competitor_max_count: int = 5
    core_competitor_min_type_diversity: int = 2  # at least 2 product types
    core_competitor_close_rank_threshold: float = 0.05  # score diff for close ranks
    core_competitor_max_missing_key_fields: int = 2

    # ── Market scope confirmation gate ──
    market_scope_require_primary_market: bool = True
    market_scope_require_geography: bool = True
    market_scope_require_period: bool = True

    # ── Market source upload gate ──
    market_source_min_sources: int = 1

    # ── Market evidence review gate ──
    market_evidence_min_confidence: float = 0.60
    market_evidence_min_verified_count: int = 5  # minimum absolute verified evidence
    market_evidence_require_locator: bool = True
    market_evidence_require_quote: bool = True
    market_evidence_entailment_threshold: float = 0.50

    # ── Formal complete ──
    formal_complete_require_no_critical: bool = True
    formal_complete_require_all_claims_evidenced: bool = True

    # ── General ──
    llm_unavailable_is_critical: bool = True
    demo_mode_allow_fabrication: bool = False  # NEVER set to True for production

    def to_dict(self) -> dict:
        return {
            "competitor_review_min_confidence": self.competitor_review_min_confidence,
            "competitor_review_min_candidates": self.competitor_review_min_candidates,
            "core_competitor_min_count": self.core_competitor_min_count,
            "core_competitor_max_count": self.core_competitor_max_count,
            "core_competitor_min_type_diversity": self.core_competitor_min_type_diversity,
            "market_evidence_min_confidence": self.market_evidence_min_confidence,
            "market_evidence_require_locator": self.market_evidence_require_locator,
            "market_evidence_require_quote": self.market_evidence_require_quote,
            "market_evidence_entailment_threshold": self.market_evidence_entailment_threshold,
            "formal_complete_require_no_critical": self.formal_complete_require_no_critical,
            "llm_unavailable_is_critical": self.llm_unavailable_is_critical,
        }


# Singleton policy instance
_policy: Optional[AutoReviewPolicy] = None


def get_policy() -> AutoReviewPolicy:
    """Get the singleton AutoReviewPolicy, initializing from env if needed."""
    global _policy
    if _policy is None:
        _policy = AutoReviewPolicy()
        # Override from env vars if present
        for key in [
            "competitor_review_min_confidence",
            "competitor_review_min_candidates",
            "core_competitor_min_count",
            "market_evidence_min_confidence",
        ]:
            env_val = os.getenv(f"POLICY_{key.upper()}")
            if env_val is not None:
                try:
                    setattr(_policy, key, float(env_val))
                except (ValueError, TypeError):
                    pass
    return _policy


def reset_policy() -> None:
    """Reset the policy singleton (for tests)."""
    global _policy
    _policy = None
