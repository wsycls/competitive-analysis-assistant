"""
RAG data models: Document, Chunk, RetrievedChunk, ExtractedFact, VerifiedClaim.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class ParsedDocument:
    """A parsed market report document."""
    source_id: str
    original_filename: str
    stored_path: str
    file_type: str  # pdf, xlsx, csv, md, txt
    total_pages: int = 0
    total_rows: int = 0  # for xlsx/csv
    requires_ocr: bool = False
    extraction_quality: str = "ok"  # ok | partial | failed
    extraction_errors: list[str] = field(default_factory=list)
    imported_at: str = ""

    def __post_init__(self):
        if not self.imported_at:
            self.imported_at = datetime.now().isoformat()


@dataclass
class Chunk:
    """A structured text chunk from a document."""
    chunk_id: str
    source_id: str
    page_start: int
    page_end: int
    section_title: str = ""
    text: str = ""
    content_hash: str = ""
    extraction_quality: str = "ok"  # ok | partial | failed
    metadata: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.content_hash:
            self.content_hash = hashlib.sha256(
                self.text.encode("utf-8", errors="replace")
            ).hexdigest()[:16]

    def locator(self) -> str:
        """Human-readable locator for citations."""
        if self.page_start == self.page_end:
            return f"p{self.page_start}"
        return f"pp{self.page_start}-{self.page_end}"


@dataclass
class RetrievedChunk:
    """A chunk retrieved from the index with relevance score."""
    chunk: Chunk
    score: float
    retrieval_method: str = "bm25"  # bm25 | vector | hybrid
    rank: int = 0


@dataclass
class ExtractedFact:
    """A structured fact extracted from a retrieved chunk."""
    claim: str
    value: Optional[float] = None
    value_text: Optional[str] = None
    unit: str = ""
    currency: str = ""
    period: str = ""
    geography: str = ""
    source_id: str = ""
    chunk_id: str = ""
    page_number: int = 0
    exact_quote: str = ""
    confidence: float = 0.0
    fact_or_inference: str = "fact"  # fact | inference
    extraction_quality: str = "ok"

    def to_dict(self) -> dict:
        return {
            "claim": self.claim,
            "value": self.value,
            "value_text": self.value_text,
            "unit": self.unit,
            "currency": self.currency,
            "period": self.period,
            "geography": self.geography,
            "source_id": self.source_id,
            "chunk_id": self.chunk_id,
            "page_number": self.page_number,
            "exact_quote": self.exact_quote,
            "confidence": self.confidence,
            "fact_or_inference": self.fact_or_inference,
            "extraction_quality": self.extraction_quality,
        }

    @classmethod
    def unknown(cls, claim: str) -> "ExtractedFact":
        """Create a fact representing 'not found / unknown'."""
        return cls(
            claim=claim,
            value=None,
            value_text="unknown",
            confidence=0.0,
            fact_or_inference="unknown",
        )


@dataclass
class VerifiedClaim:
    """A claim that has been verified against source evidence."""
    fact: ExtractedFact
    verification_status: str = "unverified"  # unverified | verified | rejected
    quote_in_chunk: bool = False
    numeric_in_quote: bool = False
    unit_currency_match: bool = False
    quote_supports_claim: bool = False
    locator_valid: bool = False
    verification_score: float = 0.0
    verification_notes: list[str] = field(default_factory=list)

    def is_verified(self) -> bool:
        return self.verification_status == "verified"

    def to_dict(self) -> dict:
        return {
            "fact": self.fact.to_dict(),
            "verification_status": self.verification_status,
            "quote_in_chunk": self.quote_in_chunk,
            "numeric_in_quote": self.numeric_in_quote,
            "unit_currency_match": self.unit_currency_match,
            "quote_supports_claim": self.quote_supports_claim,
            "locator_valid": self.locator_valid,
            "verification_score": self.verification_score,
            "verification_notes": self.verification_notes,
        }
