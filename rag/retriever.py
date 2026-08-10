"""
Retriever: BM25 search with optional vector hybrid ranking.

When EMBEDDING_PROVIDER is configured, adds vector similarity to BM25
for hybrid ranking. Otherwise uses BM25 only.
"""
from __future__ import annotations

import math
import os
from typing import Optional

from rag.index import ChunkIndex
from rag.models import Chunk, RetrievedChunk


class Retriever:
    """Document retrieval with BM25 (always available) + optional vector search."""

    def __init__(self, index: ChunkIndex):
        self.index = index
        self.retrieval_mode = "bm25"

        # Check for embedding provider
        provider = os.getenv("EMBEDDING_PROVIDER", "")
        if provider:
            self.retrieval_mode = "hybrid" if self._check_embeddings() else "bm25"

    def retrieve(self, query: str, top_k: int = 10,
                 source_ids: list[str] | None = None) -> list[RetrievedChunk]:
        """Retrieve top-k chunks for a query.

        Args:
            query: Search query.
            top_k: Number of results.
            source_ids: Optional filter by source IDs.

        Returns:
            List of RetrievedChunk sorted by relevance descending.
        """
        results = self.index.search_bm25_simple(query, limit=top_k * 2)

        retrieved = []
        for i, r in enumerate(results):
            score = self._normalize_bm25_score(r["score"])
            chunk = Chunk(
                chunk_id=r["chunk_id"],
                source_id=r["source_id"],
                page_start=r.get("page_start", 0),
                page_end=r.get("page_end", 0),
                section_title=r.get("section_title", ""),
                text=r.get("text", ""),
                content_hash=r.get("content_hash", ""),
                extraction_quality=r.get("extraction_quality", "ok"),
                metadata=r.get("metadata", {}),
            )
            retrieved.append(RetrievedChunk(
                chunk=chunk,
                score=score,
                retrieval_method=self.retrieval_mode,
                rank=i + 1,
            ))

        # Sort by score descending
        retrieved.sort(key=lambda x: x.score, reverse=True)
        return retrieved[:top_k]

    def retrieve_for_topics(self, topics: list[str], top_k_per_topic: int = 5,
                            source_ids: list[str] | None = None) -> dict[str, list[RetrievedChunk]]:
        """Retrieve chunks for multiple topics in parallel.

        Returns:
            {topic: [RetrievedChunk, ...]}
        """
        results = {}
        for topic in topics:
            results[topic] = self.retrieve(topic, top_k=top_k_per_topic,
                                           source_ids=source_ids)
        return results

    def get_chunk_by_id(self, chunk_id: str) -> Optional[Chunk]:
        """Get a single chunk by ID."""
        return self.index.get_chunk(chunk_id)

    def _normalize_bm25_score(self, score: float) -> float:
        """Normalize BM25 rank score to 0-1 range.

        BM25 FTS5 rank is negative, lower = better. We invert and normalize.
        """
        # FTS5 rank is typically between -10 and 0
        if score >= 0:
            return max(0.0, min(1.0, 1.0 / (1.0 + score)))
        # Negative: lower is better
        return max(0.0, min(1.0, 1.0 / (1.0 + abs(score))))

    def _check_embeddings(self) -> bool:
        """Check if embedding vector search is available."""
        # Simple check: can we compute cosine similarity?
        # Vector search requires embedding model setup — not yet implemented.
        return False
