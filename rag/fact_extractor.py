"""
Fact extractor: extracts structured facts from retrieved chunks.

LLM-based extraction with strict "do not fabricate" rules.
Every fact must reference an exact quote from the source chunk.
"""
from __future__ import annotations

import json
from typing import Optional

from rag.models import RetrievedChunk, ExtractedFact

# Prompt template for fact extraction
EXTRACTION_SYSTEM_PROMPT = """You are a market research data extractor. Your task is to extract structured facts from document chunks.

CRITICAL RULES:
1. ONLY extract facts that are explicitly stated in the provided text.
2. NEVER guess, infer, or fabricate data.
3. If a value is not explicitly present, set it to null and fact_or_inference to "unknown".
4. Every fact MUST include an exact_quote — the exact text from which the claim is derived.
5. Include the page number if available.
6. For numbers: extract exact values. Include units and currency if stated.
7. For period: extract year, quarter, or date range if stated.

Output a JSON array of facts. Each fact:
{
    "claim": "brief factual statement",
    "value": 123.45 or null,
    "value_text": "123.45" or null,
    "unit": "%" or "万人" or "亿元" or "",
    "currency": "CNY" or "USD" or "",
    "period": "2024" or "2024Q1" or "2023-2024" or "",
    "geography": "CN" or "全球" or "",
    "source_id": "from context",
    "chunk_id": "from context",
    "page_number": 0,
    "exact_quote": "exact text from the document",
    "confidence": 0.0 to 1.0,
    "fact_or_inference": "fact" or "inference" or "unknown"
}

If you cannot find any facts, return an empty array []."""


def build_extraction_prompt(chunks: list[RetrievedChunk]) -> str:
    """Build the extraction prompt with chunk context."""
    parts = []
    for i, rc in enumerate(chunks):
        c = rc.chunk
        parts.append(
            f"--- Chunk {i + 1} ---\n"
            f"Source: {c.source_id}\n"
            f"Chunk ID: {c.chunk_id}\n"
            f"Page: {c.page_start}-{c.page_end}\n"
            f"Section: {c.section_title}\n"
            f"Text:\n{c.text[:3000]}\n"
        )
    return "\n\n".join(parts)


def parse_extraction_response(response: str, chunks: list[RetrievedChunk]) -> list[ExtractedFact]:
    """Parse LLM extraction response into ExtractedFact objects."""
    try:
        data = json.loads(response)
        if isinstance(data, dict) and "facts" in data:
            data = data["facts"]
        if not isinstance(data, list):
            return []
    except json.JSONDecodeError:
        # Try to extract JSON array from response
        import re
        match = re.search(r'\[.*\]', response, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
            except json.JSONDecodeError:
                return []
        else:
            return []

    # Build chunk lookup
    chunk_map = {c.chunk.chunk_id: c.chunk for c in chunks}

    facts = []
    for item in data:
        if not isinstance(item, dict):
            continue
        claim = item.get("claim", "")
        if not claim:
            continue

        chunk_id = item.get("chunk_id", "")
        chunk = chunk_map.get(chunk_id)
        page = item.get("page_number", 0) or (chunk.page_start if chunk else 0)

        facts.append(ExtractedFact(
            claim=claim,
            value=item.get("value"),
            value_text=item.get("value_text"),
            unit=str(item.get("unit", "")),
            currency=str(item.get("currency", "")),
            period=str(item.get("period", "")),
            geography=str(item.get("geography", "")),
            source_id=item.get("source_id", ""),
            chunk_id=chunk_id,
            page_number=page,
            exact_quote=str(item.get("exact_quote", "")),
            confidence=float(item.get("confidence", 0.0)),
            fact_or_inference=str(item.get("fact_or_inference", "fact")),
        ))

    return facts


def extract_facts_rule_based(chunks: list[RetrievedChunk]) -> list[ExtractedFact]:
    """Rule-based fallback: extract numeric patterns from chunks.

    Used when LLM is unavailable. Less accurate but never fabricates.
    """
    import re

    # Patterns for common market data
    patterns = [
        # Chinese: XX亿/万 元/美元
        (re.compile(r'(\d+(?:\.\d+)?)\s*(亿|万|千)?\s*(元|美元|人民币|美金|USD|CNY)'), "market_value"),
        # Percentage: XX%
        (re.compile(r'(\d+(?:\.\d+)?)\s*%\s*的?\s*(增长|增长率|增速|CAGR)'), "growth_rate"),
        # User scale: XX亿/万 用户/人/月活
        (re.compile(r'(\d+(?:\.\d+)?)\s*(亿|万)?\s*(用户|月活|日活|MAU|DAU|注册)'), "user_scale"),
        # Market share: XX%
        (re.compile(r'(?:占比|份额|市占率).*?(\d+(?:\.\d+)?)\s*%'), "market_share"),
    ]

    facts = []
    for rc in chunks:
        c = rc.chunk
        for pattern, fact_type in patterns:
            for m in pattern.finditer(c.text):
                value_str = m.group(1)
                try:
                    value = float(value_str)
                except ValueError:
                    continue

                # Get context (50 chars before and after)
                start = max(0, m.start() - 50)
                end = min(len(c.text), m.end() + 50)
                context = c.text[start:end].replace("\n", " ")

                facts.append(ExtractedFact(
                    claim=f"{fact_type}: {m.group(0)}",
                    value=value,
                    value_text=m.group(0),
                    source_id=c.source_id,
                    chunk_id=c.chunk_id,
                    page_number=c.page_start,
                    exact_quote=context.strip(),
                    confidence=0.3,  # Rule-based = lower confidence
                    fact_or_inference="inference",
                ))

    return facts
