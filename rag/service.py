"""
RAG service: main facade for document ingestion, indexing, retrieval,
fact extraction, and claim verification.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from rag.document_parser import parse_document
from rag.chunker import chunk_document
from rag.index import ChunkIndex
from rag.retriever import Retriever
from rag.query_planner import plan_queries
from rag.fact_extractor import extract_facts_rule_based, build_extraction_prompt, parse_extraction_response
from rag.claim_verifier import ClaimVerifier
from rag.models import (
    ParsedDocument, Chunk, RetrievedChunk,
    ExtractedFact, VerifiedClaim,
)


class RAGService:
    """Main RAG service for market report analysis."""

    def __init__(self, db_path: str = "runs/rag_index.db",
                 runs_base: str = "runs"):
        self.db_path = Path(db_path)
        self.runs_base = Path(runs_base)
        self.index = ChunkIndex(str(db_path))
        self.retriever = Retriever(self.index)
        self.verifier = ClaimVerifier(self.index)
        self._llm_client = None

    def initialize(self) -> None:
        """Initialize the index and tables."""
        self.index.initialize()

    def ingest_document(self, source_id: str, filepath: str,
                        original_filename: str = "") -> tuple[ParsedDocument, int]:
        """Parse and index a single document.

        Returns:
            (ParsedDocument, chunk_count)
        """
        doc, chunks = parse_document(source_id, filepath, original_filename)

        if not chunks:
            return doc, 0

        # Structured chunking
        chunked = chunk_document(chunks)

        # Index
        count = self.index.index_chunks(chunked)

        return doc, count

    def ingest_from_manifest(self, run_id: str) -> dict:
        """Ingest all documents listed in the run's 08_source_manifest.json.

        Returns:
            {source_id: {"doc": ParsedDocument, "chunks": int}, ...}
        """
        manifest_path = self.runs_base / run_id / "08_source_manifest.json"
        if not manifest_path.exists():
            return {}

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        results = {}
        self.initialize()

        for src in manifest.get("sources", []):
            sid = src.get("source_id", "")
            fp = src.get("stored_filename", src.get("stored_path", ""))
            fn = src.get("original_filename", "")

            if not fp or not Path(fp).exists():
                # Try 08_raw_sources directory
                alt_path = self.runs_base / run_id / "08_raw_sources" / sid / fn
                if alt_path.exists():
                    fp = str(alt_path)
                else:
                    continue

            try:
                doc, count = self.ingest_document(sid, fp, fn)
                results[sid] = {"doc": doc, "chunks": count}
            except Exception as e:
                results[sid] = {"error": str(e)}

        return results

    def retrieve_for_market_analysis(
        self, primary_market: str = "",
        competitor_names: list[str] | None = None,
        top_k_per_topic: int = 5,
    ) -> dict:
        """Retrieve chunks for all standard market analysis topics.

        Returns:
            {topic_key: {"label": str, "results": [RetrievedChunk]}}
        """
        query_plan = plan_queries(primary_market, competitor_names)
        results = {}

        # Market topics
        for topic_key, info in query_plan["market_queries"].items():
            topic_results = []
            for query in info["queries"]:
                chunks = self.retriever.retrieve(query, top_k=top_k_per_topic)
                topic_results.extend(chunks)
            # Deduplicate by chunk_id
            seen = set()
            unique = []
            for rc in sorted(topic_results, key=lambda x: x.score, reverse=True):
                if rc.chunk.chunk_id not in seen:
                    seen.add(rc.chunk.chunk_id)
                    unique.append(rc)
            results[topic_key] = {
                "label": info["label"],
                "results": unique[:top_k_per_topic],
            }

        # Competitor topics
        for name, comp_queries in query_plan["competitor_queries"].items():
            for topic_key, queries in comp_queries.items():
                topic_results = []
                for query in queries:
                    chunks = self.retriever.retrieve(query, top_k=top_k_per_topic)
                    topic_results.extend(chunks)
                seen = set()
                unique = []
                for rc in sorted(topic_results, key=lambda x: x.score, reverse=True):
                    if rc.chunk.chunk_id not in seen:
                        seen.add(rc.chunk.chunk_id)
                        unique.append(rc)
                key = f"{name}_{topic_key}"
                results[key] = {
                    "label": f"{name} - {topic_key}",
                    "results": unique[:top_k_per_topic],
                }

        return results

    def extract_facts(self, retrieved: dict[str, dict],
                      use_llm: bool = False) -> list[ExtractedFact]:
        """Extract structured facts from retrieved chunks.

        Args:
            retrieved: Output of retrieve_for_market_analysis().
            use_llm: Whether to use LLM extraction (requires LLM client).

        Returns:
            List of ExtractedFact objects.
        """
        all_facts = []

        for topic_key, info in retrieved.items():
            chunks = info["results"]
            if not chunks:
                continue

            if use_llm and self._llm_client:
                prompt = build_extraction_prompt(chunks)
                try:
                    response = self._llm_client(prompt)
                    facts = parse_extraction_response(response, chunks)
                except Exception:
                    facts = extract_facts_rule_based(chunks)
            else:
                facts = extract_facts_rule_based(chunks)

            all_facts.extend(facts)

        return all_facts

    def verify_facts(self, facts: list[ExtractedFact]) -> list[VerifiedClaim]:
        """Verify extracted facts against source documents."""
        return self.verifier.verify_batch(facts)

    def set_llm_client(self, client) -> None:
        """Set the LLM client for fact extraction."""
        self._llm_client = client

    def get_stats(self) -> dict:
        """Get RAG index statistics."""
        return self.index.get_stats()

    def close(self) -> None:
        """Close the index connection."""
        self.index.close()
