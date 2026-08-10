"""
Claim verifier: validates extracted facts against source chunks.

Checks:
1. exact_quote exists in chunk
2. Numeric value appears in quote
3. Unit, currency, period match
4. Claim is supported by quote
5. Source/page locator is valid
"""
from __future__ import annotations

import re
from typing import Optional

from rag.index import ChunkIndex
from rag.models import ExtractedFact, VerifiedClaim


class ClaimVerifier:
    """Verify extracted claims against source documents."""

    def __init__(self, index: ChunkIndex):
        self.index = index

    def verify(self, fact: ExtractedFact) -> VerifiedClaim:
        """Verify a single extracted fact.

        Returns VerifiedClaim with verification status and scores.
        """
        notes = []
        checks_passed = 0
        total_checks = 5

        # 1. Quote exists in chunk
        chunk = self.index.get_chunk(fact.chunk_id)
        quote_in_chunk = False
        if chunk and fact.exact_quote:
            # Fuzzy match: check if quote (or substantial part) is in chunk text
            quote_clean = fact.exact_quote.strip().replace("\n", " ")
            text_clean = chunk.text.replace("\n", " ")
            if len(quote_clean) > 10:
                # Check for exact substring
                if quote_clean in text_clean:
                    quote_in_chunk = True
                else:
                    # Check with 80% word overlap
                    quote_words = set(quote_clean.split())
                    text_words = set(text_clean.split())
                    if quote_words and len(quote_words & text_words) / len(quote_words) > 0.8:
                        quote_in_chunk = True
                        notes.append("Quote fuzzy-matched in chunk")
                    else:
                        notes.append("Quote not found in chunk text")
            else:
                notes.append("Quote too short to verify")
        else:
            if not chunk:
                notes.append(f"Chunk {fact.chunk_id} not found in index")
            if not fact.exact_quote:
                notes.append("No exact_quote provided")

        if quote_in_chunk:
            checks_passed += 1

        # 2. Numeric value in quote
        numeric_in_quote = False
        if fact.value is not None and fact.exact_quote:
            # Check if the numeric value appears in the quote
            val_str = str(fact.value)
            # Try various representations
            variants = {val_str}
            if fact.value == int(fact.value):
                variants.add(str(int(fact.value)))
            variants.add(f"{fact.value:.1f}")
            variants.add(f"{fact.value:.2f}")

            for v in variants:
                if v in fact.exact_quote:
                    numeric_in_quote = True
                    break
            if not numeric_in_quote:
                notes.append(f"Value {fact.value} not found in quote")
        elif fact.value is None:
            numeric_in_quote = True  # Not applicable
            notes.append("No numeric value to verify")

        if numeric_in_quote:
            checks_passed += 1

        # 3. Unit/currency match
        unit_currency_match = True
        if fact.unit and fact.exact_quote:
            if fact.unit not in fact.exact_quote and fact.unit not in ("%", "元", "万元"):
                unit_currency_match = False
                notes.append(f"Unit '{fact.unit}' not found in quote")

        if unit_currency_match:
            checks_passed += 1

        # 4. Claim supported by quote (basic check)
        quote_supports_claim = False
        if fact.exact_quote and chunk:
            # Check if claim keywords overlap with quote
            claim_words = set(fact.claim.split())
            quote_words = set(fact.exact_quote.split())
            if claim_words and quote_words:
                overlap = len(claim_words & quote_words) / len(claim_words)
                if overlap > 0.3:
                    quote_supports_claim = True
                else:
                    notes.append(f"Low claim-quote overlap: {overlap:.1%}")
            else:
                notes.append("Cannot assess claim-quote support")
        else:
            notes.append("Cannot assess claim-quote support")

        if quote_supports_claim:
            checks_passed += 1

        # 5. Locator valid
        locator_valid = bool(chunk and fact.page_number > 0)
        if not locator_valid:
            notes.append("Page locator missing or invalid")

        if locator_valid:
            checks_passed += 1

        # Compute verification score
        verification_score = checks_passed / total_checks

        # Determine status
        # MUST have: quote in chunk + numeric match (if value present)
        if verification_score >= 0.8 and quote_in_chunk and numeric_in_quote:
            status = "verified"
        elif verification_score >= 0.5 and quote_in_chunk:
            status = "unverified"
        else:
            status = "rejected"

        return VerifiedClaim(
            fact=fact,
            verification_status=status,
            quote_in_chunk=quote_in_chunk,
            numeric_in_quote=numeric_in_quote,
            unit_currency_match=unit_currency_match,
            quote_supports_claim=quote_supports_claim,
            locator_valid=locator_valid,
            verification_score=verification_score,
            verification_notes=notes,
        )

    def verify_batch(self, facts: list[ExtractedFact]) -> list[VerifiedClaim]:
        """Verify a batch of facts."""
        return [self.verify(f) for f in facts]

    def verification_summary(self, claims: list[VerifiedClaim]) -> dict:
        """Generate a summary of verification results."""
        total = len(claims)
        verified = sum(1 for c in claims if c.verification_status == "verified")
        unverified = sum(1 for c in claims if c.verification_status == "unverified")
        rejected = sum(1 for c in claims if c.verification_status == "rejected")

        return {
            "total_claims": total,
            "verified_count": verified,
            "unverified_count": unverified,
            "rejected_count": rejected,
            "verification_rate": verified / max(total, 1),
            "avg_score": sum(c.verification_score for c in claims) / max(total, 1),
        }
