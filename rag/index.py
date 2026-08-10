"""
SQLite FTS5 index for RAG document retrieval.

Supports BM25 ranking via FTS5, with optional vector search when
an embedding provider is configured.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Optional

from rag.models import Chunk


class ChunkIndex:
    """FTS5-based document chunk index with optional vector search."""

    def __init__(self, db_path: str = "runs/rag_index.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: Optional[sqlite3.Connection] = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        return self._conn

    def initialize(self) -> None:
        """Create tables and FTS5 index if not exist."""
        c = self.conn

        # Chunks table
        c.execute("""
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                source_id TEXT NOT NULL,
                page_start INTEGER DEFAULT 0,
                page_end INTEGER DEFAULT 0,
                section_title TEXT DEFAULT '',
                text TEXT NOT NULL,
                content_hash TEXT DEFAULT '',
                extraction_quality TEXT DEFAULT 'ok',
                metadata_json TEXT DEFAULT '{}'
            )
        """)

        # FTS5 virtual table for BM25
        c.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                chunk_id UNINDEXED,
                source_id UNINDEXED,
                text,
                section_title,
                content='chunks',
                content_rowid='rowid'
            )
        """)

        # Triggers to keep FTS in sync
        c.executescript("""
            CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
                INSERT INTO chunks_fts(rowid, chunk_id, source_id, text, section_title)
                VALUES (new.rowid, new.chunk_id, new.source_id, new.text, new.section_title);
            END;

            CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
                INSERT INTO chunks_fts(chunks_fts, rowid, chunk_id, source_id, text, section_title)
                VALUES ('delete', old.rowid, old.chunk_id, old.source_id, old.text, old.section_title);
            END;

            CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
                INSERT INTO chunks_fts(chunks_fts, rowid, chunk_id, source_id, text, section_title)
                VALUES ('delete', old.rowid, old.chunk_id, old.source_id, old.text, old.section_title);
                INSERT INTO chunks_fts(rowid, chunk_id, source_id, text, section_title)
                VALUES (new.rowid, new.chunk_id, new.source_id, new.text, new.section_title);
            END;
        """)

        # Vector table (optional)
        c.execute("""
            CREATE TABLE IF NOT EXISTS chunk_vectors (
                chunk_id TEXT PRIMARY KEY,
                embedding BLOB,
                model TEXT DEFAULT '',
                dimensions INTEGER DEFAULT 0,
                FOREIGN KEY (chunk_id) REFERENCES chunks(chunk_id)
            )
        """)

        # Document-level stats
        c.execute("""
            CREATE TABLE IF NOT EXISTS doc_stats (
                source_id TEXT PRIMARY KEY,
                chunk_count INTEGER DEFAULT 0,
                total_chars INTEGER DEFAULT 0,
                indexed_at TEXT DEFAULT ''
            )
        """)

        c.commit()

    def index_chunks(self, chunks: list[Chunk]) -> int:
        """Insert or replace chunks, updating FTS index.

        Returns count of indexed chunks.
        """
        c = self.conn
        count = 0

        for chunk in chunks:
            c.execute("""
                INSERT OR REPLACE INTO chunks
                (chunk_id, source_id, page_start, page_end, section_title, text, content_hash, extraction_quality, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                chunk.chunk_id,
                chunk.source_id,
                chunk.page_start,
                chunk.page_end,
                chunk.section_title,
                chunk.text,
                chunk.content_hash,
                chunk.extraction_quality,
                json.dumps(chunk.metadata, ensure_ascii=False),
            ))
            count += 1

        c.commit()
        return count

    def remove_source(self, source_id: str) -> None:
        """Remove all chunks for a source."""
        c = self.conn
        c.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,))
        c.commit()

    def search_bm25(self, query: str, limit: int = 10,
                    source_ids: list[str] | None = None) -> list[dict]:
        """BM25 search via FTS5."""
        c = self.conn

        # Escape special characters for FTS5
        safe_query = query.replace('"', '""')
        fts_query = f'"{safe_query}"'

        if source_ids:
            placeholders = ",".join("?" for _ in source_ids)
            rows = c.execute(f"""
                SELECT c.chunk_id, c.source_id, c.page_start, c.page_end,
                       c.section_title, c.text, c.content_hash, c.extraction_quality,
                       c.metadata_json,
                       rank as score
                FROM chunks_fts f
                JOIN chunks c ON c.rowid = f.rowid
                WHERE chunks_fts MATCH ?
                  AND c.source_id IN ({placeholders})
                ORDER BY rank
                LIMIT ?
            """, [fts_query] + source_ids + [limit]).fetchall()
        else:
            rows = c.execute("""
                SELECT c.chunk_id, c.source_id, c.page_start, c.page_end,
                       c.section_title, c.text, c.content_hash, c.extraction_quality,
                       c.metadata_json,
                       rank as score
                FROM chunks_fts f
                JOIN chunks c ON c.rowid = f.rowid
                WHERE chunks_fts MATCH ?
                ORDER BY rank
                LIMIT ?
            """, [fts_query, limit]).fetchall()

        return [_row_to_dict(r) for r in rows]

    def search_bm25_simple(self, query: str, limit: int = 10) -> list[dict]:
        """Simple BM25 search without source_id filter.

        Uses LIKE fallback if FTS returns no results.
        """
        # Try FTS first
        results = self.search_bm25(query, limit)
        if results:
            return results

        # Fallback to LIKE
        c = self.conn
        rows = c.execute("""
            SELECT chunk_id, source_id, page_start, page_end,
                   section_title, text, content_hash, extraction_quality,
                   metadata_json,
                   0.1 as score
            FROM chunks
            WHERE text LIKE ?
            LIMIT ?
        """, [f"%{query}%", limit]).fetchall()

        return [_row_to_dict(r) for r in rows]

    def get_chunk(self, chunk_id: str) -> Optional[Chunk]:
        """Get a single chunk by ID."""
        c = self.conn
        row = c.execute(
            "SELECT * FROM chunks WHERE chunk_id = ?", [chunk_id]
        ).fetchone()
        if not row:
            return None
        return Chunk(
            chunk_id=row["chunk_id"],
            source_id=row["source_id"],
            page_start=row["page_start"],
            page_end=row["page_end"],
            section_title=row["section_title"] or "",
            text=row["text"],
            content_hash=row["content_hash"] or "",
            extraction_quality=row["extraction_quality"] or "ok",
            metadata=json.loads(row["metadata_json"] or "{}"),
        )

    def get_stats(self) -> dict:
        """Get index statistics."""
        c = self.conn
        chunk_count = c.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        source_count = c.execute(
            "SELECT COUNT(DISTINCT source_id) FROM chunks"
        ).fetchone()[0]
        return {
            "chunk_count": chunk_count,
            "source_count": source_count,
            "db_path": str(self.db_path),
        }

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None


def _row_to_dict(row) -> dict:
    return {
        "chunk_id": row["chunk_id"],
        "source_id": row["source_id"],
        "page_start": row["page_start"],
        "page_end": row["page_end"],
        "section_title": row["section_title"] or "",
        "text": row["text"],
        "content_hash": row["content_hash"] or "",
        "extraction_quality": row["extraction_quality"] or "ok",
        "metadata": json.loads(row["metadata_json"] or "{}"),
        "score": row["score"],
    }
