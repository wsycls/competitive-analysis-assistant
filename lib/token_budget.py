"""
Token estimation and budget control for Stage 9 LLM calls.

Estimates token counts before each call, enforces budget limits,
and applies shrinkage strategies when over budget.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from lib.config import get_budget, MAX_SINGLE_CALL_INPUT_TOKENS


# Rough token estimation: ~1.3 tokens per Chinese character, ~0.75 per English word
_CHINESE_CHAR_RATIO = 1.3
_ENGLISH_WORD_RATIO = 0.75
_JSON_OVERHEAD_RATIO = 1.15  # JSON structure adds ~15% overhead


@dataclass
class TokenEstimate:
    """Estimated token counts for an LLM call."""
    system_prompt_tokens: int = 0
    user_prompt_tokens: int = 0
    evidence_tokens: int = 0
    schema_tokens: int = 0
    total_input_tokens: int = 0
    estimated_output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    exceeded: bool = False
    shrinkage_applied: list[str] = field(default_factory=list)


def estimate_tokens(text: str) -> int:
    """Rough token estimation for Chinese + English mixed text.

    Not exact (no tiktoken dependency), but accurate enough for budgeting.
    """
    if not text:
        return 0
    chinese_chars = len(re.findall(r'[一-鿿㐀-䶿]', text))
    english_words = len(re.findall(r'[a-zA-Z]+', text))
    other_chars = len(text) - chinese_chars - english_words
    return int(chinese_chars * _CHINESE_CHAR_RATIO + english_words * _ENGLISH_WORD_RATIO + other_chars * 0.3)


def estimate_call_cost(
    system_prompt: str,
    user_prompt: str,
    evidence_text: str,
    schema_json: str,
    expected_output_tokens: int = 2000,
) -> TokenEstimate:
    """Estimate token usage and cost for an LLM call.

    Returns TokenEstimate with exceeded=True if over budget.
    """
    budget = get_budget()
    sys_tokens = estimate_tokens(system_prompt)
    user_tokens = estimate_tokens(user_prompt)
    ev_tokens = int(estimate_tokens(evidence_text) * _JSON_OVERHEAD_RATIO)
    schema_tokens = estimate_tokens(schema_json)
    total = sys_tokens + user_tokens + ev_tokens + schema_tokens

    input_cost = (total / 1_000_000) * budget.cost_per_1m_input
    output_cost = (expected_output_tokens / 1_000_000) * budget.cost_per_1m_output

    return TokenEstimate(
        system_prompt_tokens=sys_tokens,
        user_prompt_tokens=user_tokens,
        evidence_tokens=ev_tokens,
        schema_tokens=schema_tokens,
        total_input_tokens=total,
        estimated_output_tokens=expected_output_tokens,
        estimated_cost_usd=round(input_cost + output_cost, 6),
        exceeded=total > budget.max_single_input_tokens,
    )


def shrink_evidence(
    evidence_items: list[dict],
    max_input_tokens: int,
    system_prompt: str,
    user_prompt: str,
    schema_json: str,
) -> tuple[list[dict], TokenEstimate]:
    """Shrink evidence list until it fits within token budget.

    Shrinkage order (least destructive first):
    1. Remove duplicate facts (same metric+value)
    2. Remove low-relevance items
    3. Truncate evidence snippets (keep source refs)
    4. Reduce k (number of items)
    5. Raise budget_exceeded if still over
    """
    budget = get_budget()
    base_tokens = estimate_tokens(system_prompt) + estimate_tokens(user_prompt) + estimate_tokens(schema_json)
    available = max_input_tokens - base_tokens
    shrinkage = []

    if available <= 0:
        return [], TokenEstimate(
            total_input_tokens=base_tokens,
            exceeded=True,
            shrinkage_applied=["base_prompt_exceeds_budget"],
        )

    working = list(evidence_items)

    # 1. Dedup: keep only highest-quality item per (metric, value) pair
    seen_facts = {}
    deduped = []
    for ev in working:
        metric = str(ev.get("metric_name", ev.get("claim_type", "")))
        value = str(ev.get("value_text", ev.get("evidence_snippet", "")))[:80]
        key = f"{metric}|{value}"
        score = ev.get("relevance_score", 0)
        if key in seen_facts:
            if score > seen_facts[key][0]:
                seen_facts[key] = (score, ev)
        else:
            seen_facts[key] = (score, ev)
    deduped = [ev for _, ev in sorted(seen_facts.values(), key=lambda x: x[0], reverse=True)]
    if len(deduped) < len(working):
        shrinkage.append(f"dedup:{len(working) - len(deduped)}")
    working = deduped

    # 2. Sort by relevance and remove low-relevance
    working.sort(key=lambda e: e.get("relevance_score", 0), reverse=True)

    # 3. Try with current evidence
    for k in range(len(working), 0, -1):
        subset = working[:k]
        ev_text = _evidence_to_text(subset, full_snippets=True)
        ev_tokens = int(estimate_tokens(ev_text) * _JSON_OVERHEAD_RATIO)
        if base_tokens + ev_tokens <= max_input_tokens:
            return subset, TokenEstimate(
                total_input_tokens=base_tokens + ev_tokens,
                evidence_tokens=ev_tokens,
                exceeded=False,
                shrinkage_applied=shrinkage if k == len(evidence_items) else shrinkage + [f"trimmed_k:{len(evidence_items)}>{k}"],
            )

    # 4. Try with truncated snippets
    for k in range(len(working), 0, -1):
        subset = working[:k]
        ev_text = _evidence_to_text(subset, full_snippets=False, max_chars=100)
        ev_tokens = int(estimate_tokens(ev_text) * _JSON_OVERHEAD_RATIO)
        if base_tokens + ev_tokens <= max_input_tokens:
            shrinkage.append(f"truncated_snippets_to_100chars")
            return subset, TokenEstimate(
                total_input_tokens=base_tokens + ev_tokens,
                evidence_tokens=ev_tokens,
                exceeded=False,
                shrinkage_applied=shrinkage,
            )

    # 5. Budget exceeded
    return [], TokenEstimate(
        total_input_tokens=base_tokens + int(estimate_tokens(_evidence_to_text(working[:3], False, 80)) * _JSON_OVERHEAD_RATIO),
        exceeded=True,
        shrinkage_applied=shrinkage + ["budget_exceeded"],
    )


def _evidence_to_text(items: list[dict], full_snippets: bool = True, max_chars: int = 200) -> str:
    """Convert evidence items to prompt text."""
    parts = []
    for i, ev in enumerate(items):
        eid = ev.get("evidence_id", str(i))
        snippet = str(ev.get("cleaned_text", ev.get("evidence_snippet", "")))
        if not full_snippets:
            snippet = snippet[:max_chars]
        source = str(ev.get("source_title", ""))[:40]
        parts.append(f"[证据{i+1} ID:{eid} src:{source}] {snippet}")
    return "\n".join(parts)


class BudgetExceededError(Exception):
    """Raised when LLM call budget is exceeded after all shrinkage attempts."""

    def __init__(self, stage: str, competitor: str, estimated_tokens: int,
                 configured_limit: int, suggested_action: str):
        self.stage = stage
        self.competitor = competitor
        self.estimated_tokens = estimated_tokens
        self.configured_limit = configured_limit
        self.suggested_action = suggested_action
        super().__init__(
            f"llm_budget_exceeded: stage={stage} competitor={competitor} "
            f"estimated_tokens={estimated_tokens} limit={configured_limit} "
            f"action={suggested_action}"
        )

    def to_dict(self) -> dict:
        return {
            "exception_type": "llm_budget_exceeded",
            "stage": self.stage,
            "competitor": self.competitor,
            "estimated_tokens": self.estimated_tokens,
            "configured_limit": self.configured_limit,
            "suggested_action": self.suggested_action,
        }
