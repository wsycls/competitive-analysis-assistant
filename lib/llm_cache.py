"""
Persistent LLM call cache with stable input fingerprinting.

Caches successful LLM results keyed by a fingerprint of:
- provider, model, prompt_version, schema_version
- competitor_id, structured_data hash
- evidence_ids and evidence content hash
- market_scope hash, task description

Cache invalidation:
- Any input change → cache miss
- Manual cache clear via CacheManager.clear()
- Stale entries older than TTL (default 7 days) auto-pruned
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


# Default cache directory
DEFAULT_CACHE_DIR = Path(".cache/llm/stage9")


@dataclass
class CacheEntry:
    """A cached LLM result with metadata."""
    fingerprint: str = ""
    competitor_id: str = ""
    task_type: str = ""  # "competitor_analysis" | "cross_comparison" | "watchlist_screening"
    provider: str = ""
    model: str = ""
    prompt_version: int = 0
    schema_version: int = 0
    input_summary: str = ""  # Short human-readable summary (NOT the full prompt)
    result_json: str = ""    # Cached JSON result
    created_at: str = ""
    accessed_at: str = ""
    hit_count: int = 0

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now().isoformat()
        if not self.accessed_at:
            self.accessed_at = self.created_at

    def to_dict(self) -> dict:
        return {
            "fingerprint": self.fingerprint,
            "competitor_id": self.competitor_id,
            "task_type": self.task_type,
            "provider": self.provider,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "schema_version": self.schema_version,
            "input_summary": self.input_summary,
            "result_json": self.result_json,
            "created_at": self.created_at,
            "accessed_at": self.accessed_at,
            "hit_count": self.hit_count,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CacheEntry":
        return cls(**{k: d.get(k, "") for k in [
            "fingerprint", "competitor_id", "task_type", "provider", "model",
            "input_summary", "result_json", "created_at", "accessed_at",
        ]} | {"prompt_version": d.get("prompt_version", 0),
             "schema_version": d.get("schema_version", 0),
             "hit_count": d.get("hit_count", 0)})


class LLMCache:
    """Persistent fingerprint-based LLM call cache."""

    def __init__(self, cache_dir: Path | None = None, ttl_days: int = 7):
        self.cache_dir = Path(cache_dir or DEFAULT_CACHE_DIR)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = ttl_days * 86400
        self._entries: dict[str, CacheEntry] = {}
        self.stats = {"hits": 0, "misses": 0, "writes": 0}
        self._load()

    def fingerprint(self,
                    competitor_id: str,
                    task_type: str,
                    provider: str,
                    model: str,
                    prompt_version: int,
                    schema_version: int,
                    structured_data: dict,
                    evidence_items: list[dict],
                    market_scope: dict,
                    extra_context: str = "",
                    ) -> str:
        """Build a stable fingerprint from all input dimensions."""
        parts = [
            f"provider={provider}",
            f"model={model}",
            f"prompt_v={prompt_version}",
            f"schema_v={schema_version}",
            f"competitor={competitor_id}",
            f"task={task_type}",
        ]

        # Structured data hash
        struct_str = json.dumps(structured_data, ensure_ascii=False, sort_keys=True)
        parts.append(f"struct={_sha256(struct_str)}")

        # Evidence: hash each item's ID + content
        ev_hashes = []
        for ev in sorted(evidence_items, key=lambda e: str(e.get("evidence_id", ""))):
            eid = str(ev.get("evidence_id", ""))
            snippet = str(ev.get("evidence_snippet", ev.get("cleaned_text", "")))[:300]
            ev_hashes.append(f"{eid}:{_sha256(snippet)}")
        parts.append(f"evidence={_sha256('|'.join(ev_hashes))}")

        # Market scope
        scope_str = json.dumps(market_scope, ensure_ascii=False, sort_keys=True)
        parts.append(f"scope={_sha256(scope_str)}")

        # Extra context
        if extra_context:
            parts.append(f"extra={_sha256(extra_context)}")

        return _sha256("||".join(parts))

    def get(self, fingerprint: str) -> Optional[CacheEntry]:
        """Retrieve a cached result. Returns None on miss."""
        entry = self._entries.get(fingerprint)
        if entry is None:
            self.stats["misses"] += 1
            return None

        # Check TTL
        try:
            created = datetime.fromisoformat(entry.created_at)
            age = (datetime.now() - created).total_seconds()
        except Exception:
            age = self.ttl_seconds + 1

        if age > self.ttl_seconds:
            self.stats["misses"] += 1
            return None

        entry.hit_count += 1
        entry.accessed_at = datetime.now().isoformat()
        self.stats["hits"] += 1
        return entry

    def put(self, fingerprint: str, entry: CacheEntry) -> None:
        """Store a result in the cache."""
        entry.fingerprint = fingerprint
        self._entries[fingerprint] = entry
        self.stats["writes"] += 1

    def clear(self) -> None:
        """Clear all cache entries."""
        self._entries.clear()
        self.stats = {"hits": 0, "misses": 0, "writes": 0}
        self._persist()

    def invalidate_competitor(self, competitor_id: str) -> int:
        """Invalidate all entries for a specific competitor. Returns count removed."""
        to_remove = [fp for fp, e in self._entries.items() if e.competitor_id == competitor_id]
        for fp in to_remove:
            del self._entries[fp]
        return len(to_remove)

    def save(self) -> None:
        """Persist cache to disk (call after important writes)."""
        self._persist()

    def _load(self) -> None:
        """Load cache from disk."""
        cache_file = self.cache_dir / "stage9_llm_cache.json"
        if not cache_file.exists():
            return
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            for fp, entry_dict in data.get("entries", {}).items():
                self._entries[fp] = CacheEntry.from_dict(entry_dict)
            # Prune stale entries on load
            self._prune_stale()
        except Exception:
            pass

    def _persist(self) -> None:
        """Write cache to disk atomically."""
        cache_file = self.cache_dir / "stage9_llm_cache.json"
        tmp = cache_file.with_suffix(".json.tmp")
        data = {
            "entries": {fp: e.to_dict() for fp, e in self._entries.items()},
            "stats": self.stats,
            "saved_at": datetime.now().isoformat(),
        }
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, cache_file)
        except Exception:
            pass

    def _prune_stale(self) -> None:
        """Remove entries older than TTL."""
        now = datetime.now()
        stale = []
        for fp, entry in self._entries.items():
            try:
                created = datetime.fromisoformat(entry.created_at)
                if (now - created).total_seconds() > self.ttl_seconds:
                    stale.append(fp)
            except Exception:
                stale.append(fp)
        for fp in stale:
            del self._entries[fp]

    def to_dict(self) -> dict:
        return {
            "entries": len(self._entries),
            "stats": dict(self.stats),
            "cache_dir": str(self.cache_dir),
        }


def _sha256(text: str) -> str:
    """Short SHA-256 hash."""
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


# Global singleton
_cache: Optional[LLMCache] = None


def get_cache() -> LLMCache:
    """Get the singleton LLM cache."""
    global _cache
    if _cache is None:
        _cache = LLMCache()
    return _cache


def reset_cache() -> None:
    """Reset the cache singleton (for tests)."""
    global _cache
    if _cache:
        _cache.clear()
    _cache = None
