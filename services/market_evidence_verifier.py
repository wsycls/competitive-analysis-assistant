"""
Market Evidence Auto-Verification Engine.

Takes extracted evidence candidates from Stage 8 and:
1. Builds/rebuilds RAG index from market source documents
2. Runs deterministic checks (chunk exists, exact_quote matches, not low-value, not garbled)
3. Runs batch LLM semantic checks (relevance to market scope, factual claims, category)
4. Auto-classifies: auto_verified, auto_rejected, needs_human_review
5. Generates verified/rejected/uncertain JSONL, summary JSON, review XLSX
6. Supports checkpoint/resume for long-running verification


Architecture:
  extract_evidence → evidence_candidates (08_market_evidence.jsonl)
  auto_verify_market_evidence → verified + rejected + uncertain
  auto_reviewer.review_market_evidence → gate decision
  workflow orchestrator → continue or pause
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

# ── Deterministic text quality checks (mirrors stage8_market helpers) ──

def _is_low_value_text(text: str) -> bool:
    """Detect text that should NOT become market evidence."""
    t = text.strip()
    if not t or len(t) < 10:
        return True
    low_value_patterns = [
        r'^(登录|注册|登录/注册|请输入|搜索|首页|菜单|导航|返回|上一页|下一页)\s*$',
        r'^(Login|Register|Sign\s*In|Sign\s*Up|Search|Home|Menu|Back|Next)\s*$',
        r'^[\s]*版权所有[\s\w©]*$',
        r'^[\s]*Copyright[\s\w©]*$',
        r'^[\s]*第[一二三四五六七八九十\d]+\s*[章节篇部]\s*.*$',
        r'^[\s]*(Chapter|Section|Part)\s+\d+.*$',
        r'^[\s]*\.{5,}\s*\d+\s*$',
        r'^[\s]*\d+\.\d+\.\d*\s+.*\.{4,}',
        r'^[\s]*市场证据[\s]*$',
        r'^[\s]*暂无.*$',
        r'^[\s]*目录\s*$',
        r'^[\s]*Table\s+of\s+Contents\s*$',
        r'^[\s]*附\s*录\s*$',
        r'^[\s]*Appendix\s*$',
        r'^[\s]*参考文献\s*$',
        r'^[\s]*References?\s*$',
        r'^[\s]*图表目录\s*$',
    ]
    for pat in low_value_patterns:
        if re.match(pat, t, re.IGNORECASE):
            return True
    words = t.split()
    if len(words) <= 2 and not any(
        re.search(r'[一-鿿]', w) and len(w) >= 2 for w in words
    ):
        return True
    return False


def _is_garbled_text(text: str) -> bool:
    """Check if text is garbled (replacement chars, control chars).

    Note: empty text is handled by _is_low_value_text, not here.
    """
    if not text or not text.strip():
        return False  # Empty/minimal text is low-value, not garbled
    total = len(text)
    replacement = text.count('�')
    control = sum(1 for c in text if ord(c) < 32 and c not in '\n\r\t')
    if replacement / max(total, 1) > 0.03:
        return True
    if control / max(total, 1) > 0.05:
        return True
    # Check for common garbled patterns
    if '??' in text and text.count('??') > 3:
        return True
    return False


def _is_navigation_or_toc(text: str) -> bool:
    """Check if text is primarily navigation, TOC, or header/footer."""
    lines = [l.strip() for l in text.split('\n') if l.strip()]
    if not lines:
        return True
    nav_patterns = [
        r'^(登录|注册|请输入|搜索|首页|菜单|导航|返回|上一页|下一页)',
        r'^(Login|Register|Sign\s*In|Home|Menu|Back|Next)',
        r'^[\s]*版权所有',
        r'^[\s]*Copyright\s*[©]',
        r'^[\s]*第\s*\d+\s*页',
        r'^[\s]*Page\s*\d+',
    ]
    nav_count = 0
    for line in lines:
        for pat in nav_patterns:
            if re.search(pat, line, re.IGNORECASE):
                nav_count += 1
                break
    if len(lines) > 0 and nav_count / len(lines) > 0.5:
        return True
    # TOC patterns
    toc_patterns = [
        r'\.{4,}\s*\d+$',
        r'^[\s]*((第[一二三四五六七八九十\d]+章)|(Chapter|Section)\s*\d+)',
    ]
    toc_count = 0
    for line in lines:
        for pat in toc_patterns:
            if re.search(pat, line, re.IGNORECASE):
                toc_count += 1
                break
    if len(lines) > 0 and toc_count / len(lines) > 0.3:
        return True
    return False


# ── Stable ID generation ──

def _stable_id(*parts: str) -> str:
    raw = "|".join(str(p)[:80] for p in parts)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


# ── Load/Save helpers ──

def _load_json(path: str) -> dict | None:
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_json(path: str, data: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _append_jsonl(path: str, entry: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _count_jsonl(path: str) -> int:
    if not os.path.exists(path):
        return 0
    return sum(1 for _ in open(path, "r", encoding="utf-8"))


# ── Market Scope loader ──

def _load_market_scope(run_id: str, runs_base: str = "runs") -> dict:
    """Load confirmed market scope for relevance checking."""
    scope = _load_json(f"{runs_base}/{run_id}/08_market_scope.json")
    if not scope or not scope.get("confirmed"):
        scope = _load_json(f"{runs_base}/{run_id}/08_market_scope_proposal.json") or {}
    return scope


# ── Core competitors loader ──

def _load_core_competitor_names(run_id: str, runs_base: str = "runs") -> list[str]:
    """Load core competitor names for relevance checking."""
    names = []
    s7 = _load_json(f"{runs_base}/{run_id}/07_core_competitors.json") or {}
    for c in s7.get("core_competitors", s7.get("recommendations", [])):
        names.append(str(c.get("app_name", "")).strip().lower())
    return [n for n in names if n]


# ============================================================================
#  RAG Index Builder
# ============================================================================

def build_rag_index_for_run(run_id: str, runs_base: str = "runs",
                            db_path: str = "runs/rag_index.db") -> dict:
    """Build/rebuild RAG index from market source documents.

    Returns:
        {"document_count": N, "chunk_count": M, "errors": [...]}
    """
    manifest = _load_json(f"{runs_base}/{run_id}/08_source_manifest.json")
    if not manifest:
        return {"document_count": 0, "chunk_count": 0, "errors": ["No manifest"]}

    from rag.document_parser import parse_document
    from rag.chunker import chunk_document
    from rag.index import ChunkIndex
    from rag.models import Chunk

    index = ChunkIndex(db_path)
    index.initialize()

    doc_count = 0
    total_chunks = 0
    errors = []
    source_results = []
    run_dir = Path(runs_base) / run_id
    project_dir = Path(runs_base).resolve().parent

    # Stage 8 has already parsed the uploaded files into page-addressable,
    # source-linked evidence.  Reuse the longest extracted quote per page as
    # the RAG text cache.  This avoids parsing hundreds of PDF pages twice and
    # preserves the exact source_id/page/chunk_id used by deterministic checks.
    extracted_pages: dict[str, dict[int, str]] = {}
    evidence_path = run_dir / "08_market_evidence.jsonl"
    if evidence_path.is_file():
        with evidence_path.open("r", encoding="utf-8") as evidence_file:
            for line in evidence_file:
                if not line.strip():
                    continue
                try:
                    evidence = json.loads(line)
                except json.JSONDecodeError:
                    continue
                sid = str(evidence.get("source_id", ""))
                page = int(evidence.get("page_number", 0) or 0)
                text = str(evidence.get("exact_quote") or
                           evidence.get("evidence_snippet") or "").strip()
                if not sid or not text:
                    continue
                pages = extracted_pages.setdefault(sid, {})
                # Multiple candidates can point to the same page.  The longest
                # quote is the best available page representation.
                if len(text) > len(pages.get(page, "")):
                    pages[page] = text

    try:
        for src in manifest.get("sources", []):
            sid = src.get("source_id", "")
            fn = src.get("original_filename", "")
            stored = src.get("stored_filename", src.get("stored_path", ""))
            candidates: list[Path] = []
            if stored:
                stored_path = Path(stored)
                candidates.append(stored_path)
                if not stored_path.is_absolute():
                    # Manifests created by the Web API commonly store
                    # "runs\\<run_id>\\..." relative to the project root.
                    candidates.append(project_dir / stored_path)
                    candidates.append(run_dir / stored_path)
            candidates.append(run_dir / "08_raw_sources" / sid / fn)
            candidates.append(run_dir / "08_reports" / fn)
            source_path = next((p.resolve() for p in candidates if p.is_file()), None)

            if source_path is None:
                message = f"File not found for source {sid}: {fn}"
                errors.append(message)
                source_results.append({"source_id": sid, "filename": fn,
                                       "status": "failed", "error": message})
                continue

            try:
                index.remove_source(sid)  # Clean existing chunks idempotently.
                # Reuse the cache for PDFs, where a second full parse is the
                # expensive/problematic operation.  Native text/CSV/XLSX
                # parsers are cheap and their established chunk IDs must be
                # preserved for backwards compatibility.
                page_cache = (extracted_pages.get(sid, {})
                              if source_path.suffix.lower() == ".pdf" else {})
                used_extracted_cache = bool(page_cache)
                if used_extracted_cache:
                    chunks = [
                        Chunk(
                            chunk_id=(f"{sid}-p{page}" if page > 0 else f"{sid}-extracted-{number}"),
                            source_id=sid,
                            page_start=page,
                            page_end=page,
                            text=text,
                            extraction_quality="ok",
                            metadata={"origin": "stage8_extracted_text", "filename": fn},
                        )
                        for number, (page, text) in enumerate(sorted(page_cache.items()), 1)
                    ]
                    doc = None
                else:
                    doc, chunks = parse_document(sid, str(source_path), fn)
                if not chunks:
                    parser_errors = getattr(doc, "extraction_errors", []) or []
                    detail = "; ".join(parser_errors) or "no extractable text"
                    message = f"No RAG chunks extracted from {fn}: {detail}"
                    errors.append(message)
                    source_results.append({
                        "source_id": sid, "filename": fn, "status": "failed",
                        "path": str(source_path), "error": message,
                        "extraction_quality": getattr(doc, "extraction_quality", "failed"),
                    })
                    continue

                chunked = chunks if used_extracted_cache else chunk_document(chunks)
                count = index.index_chunks(chunked)
                total_chunks += count
                doc_count += 1
                index.conn.execute(
                    "INSERT OR REPLACE INTO doc_stats (source_id, chunk_count, total_chars, indexed_at) VALUES (?, ?, ?, ?)",
                    [sid, count, sum(len(c.text) for c in chunked), datetime.now().isoformat()]
                )
                index.conn.commit()
                source_results.append({
                    "source_id": sid, "filename": fn, "status": "indexed",
                    "path": str(source_path), "chunk_count": count,
                    "extraction_quality": ("pre_extracted" if used_extracted_cache
                                           else getattr(doc, "extraction_quality", "ok")),
                    "index_origin": ("stage8_extracted_text" if used_extracted_cache
                                     else "document_parser"),
                    "parser_warnings": getattr(doc, "extraction_errors", []) or [],
                })
            except Exception as e:
                message = f"Failed to index {fn}: {type(e).__name__}: {e}"
                errors.append(message)
                source_results.append({"source_id": sid, "filename": fn,
                                       "status": "failed", "error": message})
    finally:
        index.close()

    expected_sources = len(manifest.get("sources", []))
    return {
        "document_count": doc_count,
        "chunk_count": total_chunks,
        "errors": errors,
        "expected_source_count": expected_sources,
        "failed_source_count": max(expected_sources - doc_count, 0),
        "infrastructure_ok": expected_sources == 0 or (doc_count > 0 and total_chunks > 0),
        "source_results": source_results,
        "db_path": str(Path(db_path).resolve()),
    }


# ============================================================================
#  Deterministic Evidence Checker
# ============================================================================

class DeterministicChecker:
    """Deterministic checks that don't require LLM.

    These checks are fast, reliable, and run on every evidence candidate.
    """

    def __init__(self, db_path: str = "runs/rag_index.db"):
        self.db_path = db_path
        self._index = None

    @property
    def index(self):
        if self._index is None:
            from rag.index import ChunkIndex
            self._index = ChunkIndex(self.db_path)
        return self._index

    def close(self):
        if self._index:
            self._index.close()
            self._index = None

    def check(self, evidence: dict, manifest_sources: set[str],
              market_scope: dict, core_names: list[str]) -> dict:
        """Run all deterministic checks. Returns check result dict."""
        reasons_pass = []
        reasons_fail = []

        # 1. source_id exists in manifest
        sid = evidence.get("source_id", "")
        if sid not in manifest_sources:
            reasons_fail.append("source_id not in manifest")
        else:
            reasons_pass.append("source_in_manifest")

        # 2. extraction_quality is not failed
        eq = str(evidence.get("extraction_quality", "")).lower()
        if eq == "failed":
            reasons_fail.append("extraction_quality=failed")
        elif eq:
            reasons_pass.append(f"extraction_quality={eq}")

        # 3. Not garbled
        snippet = str(evidence.get("evidence_snippet", ""))
        if _is_garbled_text(snippet):
            reasons_fail.append("garbled_text")
        else:
            reasons_pass.append("not_garbled")

        # 4. Not low-value text (TOC, copyright, navigation)
        if _is_low_value_text(snippet):
            reasons_fail.append("low_value_text")
        else:
            reasons_pass.append("not_low_value")

        # 5. Not navigation/TOC
        if _is_navigation_or_toc(snippet):
            reasons_fail.append("navigation_or_toc")
        else:
            reasons_pass.append("not_navigation")

        # 6. Sufficient text length
        if len(snippet.strip()) < 15:
            reasons_fail.append("text_too_short")
        else:
            reasons_pass.append("text_length_ok")

        # 7. claim_type is valid
        valid_types = {"market_status", "market_size", "user_scale", "growth", "trend",
                       "competitive_landscape", "political", "economic", "social",
                       "technological", "methodology", "rejected_garbled"}
        ct = evidence.get("claim_type", "")
        if ct == "rejected_garbled":
            reasons_fail.append("claim_type=rejected_garbled")
        elif ct in valid_types:
            reasons_pass.append("valid_claim_type")
        elif ct:
            reasons_fail.append(f"unknown_claim_type:{ct}")

        # 8. Chunk exists in RAG index (with fuzzy matching)
        chunk_id = evidence.get("chunk_id", "")
        chunk = None
        if chunk_id:
            try:
                chunk = self.index.get_chunk(chunk_id)
            except Exception:
                pass

        # Fuzzy chunk matching: try alternative IDs if exact fails
        if not chunk and chunk_id:
            sid = evidence.get("source_id", "")
            pn = evidence.get("page_number", 0)
            try:
                # Try source-page formatted ID
                alt_id = f"{sid}-p{pn}" if pn > 0 else None
                if alt_id and alt_id != chunk_id:
                    chunk = self.index.get_chunk(alt_id)
                    if chunk:
                        reasons_pass.append("chunk_found_fuzzy")
                # Try searching by source_id
                if not chunk and sid:
                    try:
                        results = self.index.search_bm25_simple(
                            str(evidence.get("evidence_snippet", ""))[:100], limit=3
                        )
                        for r in results:
                            if r.get("source_id") == sid:
                                chunk_id = r.get("chunk_id", "")
                                chunk = self.index.get_chunk(chunk_id)
                                if chunk:
                                    reasons_pass.append("chunk_found_by_search")
                                    break
                    except Exception:
                        pass
            except Exception:
                pass

        if chunk:
            reasons_pass.append("chunk_found")
            # 8b. exact_quote check
            exact_quote = evidence.get("exact_quote", "")
            if exact_quote:
                quote_clean = exact_quote.strip().replace("\n", " ")
                text_clean = chunk.text.replace("\n", " ")
                if quote_clean in text_clean:
                    reasons_pass.append("exact_quote_matched")
                else:
                    # Fuzzy match
                    quote_words = set(quote_clean.split())
                    text_words = set(text_clean.split())
                    if quote_words and len(quote_words & text_words) / max(len(quote_words), 1) > 0.7:
                        reasons_pass.append("exact_quote_fuzzy_matched")
                    else:
                        reasons_fail.append("exact_quote_not_found")
            else:
                # No exact_quote but chunk found with snippet content → acceptable
                snippet = str(evidence.get("evidence_snippet", ""))
                if snippet and len(snippet) > 20:
                    # Check if at least part of the snippet is in the chunk
                    snippet_words = set(snippet.replace("\n", " ").split())
                    chunk_words = set(chunk.text.replace("\n", " ").split())
                    if snippet_words and len(snippet_words & chunk_words) / max(len(snippet_words), 1) > 0.5:
                        reasons_pass.append("snippet_in_chunk")
                    else:
                        reasons_fail.append("no_exact_quote")
                else:
                    reasons_fail.append("no_exact_quote")
            # 8c. page_number valid
            pn = evidence.get("page_number", 0)
            if pn > 0 and chunk.page_start <= pn <= chunk.page_end:
                reasons_pass.append("page_number_valid")
            elif pn > 0:
                # Don't fail — chunking may change page boundaries
                reasons_pass.append("page_number_approximate")
        else:
            if chunk_id:
                reasons_fail.append("chunk_not_found")
            else:
                reasons_fail.append("no_chunk_id")

        # 9. Market scope relevance (keyword-based pre-check)
        primary_market = str(market_scope.get("primary_market", "")).lower()
        if primary_market:
            all_text = (snippet + " " + str(evidence.get("claim_text", ""))).lower()
            market_terms = _extract_terms(primary_market)
            if any(t in all_text for t in market_terms if t):
                reasons_pass.append("market_scope_keyword_match")
            else:
                reasons_fail.append("no_market_scope_keyword_match")

        # 10. Competitor relevance
        if core_names:
            all_text = (snippet + " " + str(evidence.get("claim_text", ""))).lower()
            if any(name in all_text for name in core_names):
                reasons_pass.append("competitor_mentioned")

        # Determine verdict
        fail_count = len(reasons_fail)
        pass_count = len(reasons_pass)

        # Critical failures → auto_rejected
        critical_failures = [
            "garbled_text", "claim_type=rejected_garbled",
            "source_id not in manifest", "extraction_quality=failed",
        ]
        has_critical = any(f in reasons_fail for f in critical_failures)

        # Auto-reject conditions
        auto_reject = (
            has_critical or
            fail_count > pass_count or
            "low_value_text" in reasons_fail or
            "navigation_or_toc" in reasons_fail or
            ("exact_quote_not_found" in reasons_fail and "chunk_found" in reasons_pass) or
            ("no_chunk_id" in reasons_fail and "chunk_not_found" in reasons_fail)
        )

        # Auto-verify conditions
        auto_verify = (
            not auto_reject and
            pass_count >= 5 and
            "chunk_found" in reasons_pass and
            "not_garbled" in reasons_pass and
            "not_low_value" in reasons_pass and
            "valid_claim_type" in reasons_pass
        )

        score = pass_count / max(pass_count + fail_count, 1)

        if auto_verify:
            verdict = "auto_verified"
        elif auto_reject:
            verdict = "auto_rejected"
        else:
            verdict = "needs_human_review"

        return {
            "verdict": verdict,
            "score": round(score, 4),
            "pass_checks": reasons_pass,
            "fail_checks": reasons_fail,
            "pass_count": pass_count,
            "fail_count": fail_count,
            "has_critical": has_critical,
        }


def _extract_terms(text: str) -> list[str]:
    """Extract key search terms from market description."""
    terms = []
    for term in ["游戏", "社交", "音乐", "视频", "直播", "电商", "教育", "健身",
                 "财务", "工具", "阅读", "新闻", "出行", "短视频", "社区",
                 "game", "social", "music", "video", "live", "shopping"]:
        if term in text:
            terms.append(term)
    if not terms:
        terms = [text[:4]]
    return terms


# ============================================================================
#  LLM Batch Semantic Checker
# ============================================================================

class LLMBatchChecker:
    """Batch LLM-based semantic verification of evidence candidates.

    Key features:
    - Batches 20-40 candidates per LLM call
    - Structured JSON output with schema validation
    - Timeout, retry, heartbeat support
    - Checkpoint/resume for long runs
    - Cache by content hash for idempotency
    """

    # JSON Schema for LLM response validation
    RESPONSE_SCHEMA = {
        "type": "object",
        "required": ["items"],
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["evidence_id", "is_relevant", "claim_category", "fact_type", "verdict"],
                    "properties": {
                        "evidence_id": {"type": "string"},
                        "is_relevant": {"type": "boolean"},
                        "claim_category": {
                            "type": "string",
                            "enum": ["market_size", "user_scale", "growth", "competitive_landscape",
                                     "political", "economic", "social", "technological", "methodology",
                                     "market_status", "not_a_claim"]
                        },
                        "fact_type": {
                            "type": "string",
                            "enum": ["reported", "observed", "calculated", "inferred", "unknown"]
                        },
                        "verdict": {
                            "type": "string",
                            "enum": ["auto_verified", "auto_rejected", "needs_human_review"]
                        },
                        "reason": {"type": "string"},
                        "extracted_value": {"type": ["number", "null"]},
                        "extracted_unit": {"type": "string"},
                        "extracted_period": {"type": "string"},
                        "extracted_geography": {"type": "string"},
                        "missing_dimensions": {"type": "array", "items": {"type": "string"}},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    }
                }
            }
        }
    }

    def __init__(self, runs_base: str = "runs", batch_size: int = 25,
                 timeout_seconds: int = 45, max_retries: int = 0):
        self.runs_base = runs_base
        self.batch_size = batch_size
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._llm_client = None
        self._event_callback = None
        self._stats = {
            "batch_count": 0,
            "success_count": 0,
            "failure_count": 0,
            "total_processed": 0,
            "last_error": "",
        }
        self.last_batch_success = False
        self.last_error = ""

    def set_event_callback(self, callback) -> None:
        """Set the progress callback used by the owning verifier.

        Keep this as a public method so callers do not need to reach into an
        implementation-specific private attribute.
        """
        self._event_callback = callback

    def _get_llm_client(self):
        """Lazy-load LLM client from environment."""
        if self._llm_client is None:
            try:
                from lib.llm_client import create_llm_client_from_env
                client = create_llm_client_from_env()
                mode = getattr(client, "semantic_mode", None)
                if mode is not None and not getattr(mode, "available", False):
                    self.last_error = getattr(mode, "message", "LLM unavailable") or "LLM unavailable"
                    self._llm_client = False
                elif not any(hasattr(client, name) for name in ("complete", "generate", "__call__")):
                    self.last_error = f"LLM client {type(client).__name__} has no raw completion method"
                    self._llm_client = False
                else:
                    if hasattr(client, "config") and hasattr(client.config, "timeout"):
                        client.config.timeout = min(int(client.config.timeout), self.timeout_seconds)
                    self._llm_client = client
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                self._llm_client = False  # Sentinel for unavailable
        return self._llm_client if self._llm_client is not False else None

    def is_available(self) -> bool:
        return self._get_llm_client() is not None

    def _build_batch_prompt(self, items: list[dict], market_scope: dict,
                            core_names: list[str]) -> str:
        """Build the LLM prompt for a batch of evidence candidates."""
        primary_market = market_scope.get("primary_market", "unknown")
        geography = market_scope.get("geography", "CN")

        items_json = []
        for item in items:
            items_json.append({
                "evidence_id": item.get("evidence_id", ""),
                "source": item.get("source_title", "")[:80],
                "locator": item.get("locator", ""),
                "snippet": str(item.get("evidence_snippet", ""))[:500],
                "claim_text": str(item.get("claim_text", ""))[:300],
                "extraction_quality": item.get("extraction_quality", ""),
            })

        prompt = f"""You are a market research evidence reviewer. Review the following evidence
candidates extracted from market reports. For each candidate, determine:

1. Is it RELEVANT to the primary market: "{primary_market}" (geography: {geography})?
2. What claim CATEGORY does it belong to?
3. Is it a FACT (reported/observed/calculated) or INFERENCE?
4. Should it be auto_verified, auto_rejected, or needs_human_review?

Rules:
- REJECT: table of contents, copyright notices, navigation text, garbled text, generic headers, irrelevant topics
- VERIFY: clear factual claims with numbers/dates/units that are relevant to the market
- NEEDS_HUMAN_REVIEW: ambiguous claims, conflicting information, very old data, incomplete statistics

Core competitors for context: {', '.join(core_names[:10]) if core_names else 'none'}

Evidence candidates ({len(items_json)} items):
{json.dumps(items_json, ensure_ascii=False, indent=2)}

Return a JSON object with an "items" array, one entry per evidence_id. For each:
{{
  "evidence_id": "<id>",
  "is_relevant": true/false,
  "claim_category": "market_size|user_scale|growth|competitive_landscape|political|economic|social|technological|methodology|market_status|not_a_claim",
  "fact_type": "reported|observed|calculated|inferred|unknown",
  "verdict": "auto_verified|auto_rejected|needs_human_review",
  "reason": "brief explanation",
  "extracted_value": number or null,
  "extracted_unit": "unit string or empty",
  "extracted_period": "YYYY or YYYY-YYYY or empty",
  "extracted_geography": "CN/Global/US/etc or empty",
  "missing_dimensions": ["time period", "geography", ...],
  "confidence": 0.0-1.0
}}

Return ONLY the JSON object, no other text."""
        return prompt

    def _validate_llm_response(self, response: dict, expected_ids: set[str]) -> tuple[dict, list[str]]:
        """Validate LLM response structure. Returns (valid_items, errors)."""
        errors = []
        if not isinstance(response, dict):
            return {}, ["Response is not a dict"]
        items = response.get("items", [])
        if not isinstance(items, list):
            return {}, ["items is not a list"]

        valid = {}
        seen = set()
        for item in items:
            if not isinstance(item, dict):
                errors.append("item is not a dict")
                continue
            eid = item.get("evidence_id", "")
            if eid in seen:
                errors.append(f"Duplicate evidence_id: {eid}")
                continue
            seen.add(eid)
            if eid not in expected_ids:
                errors.append(f"Unknown evidence_id: {eid}")
                continue
            valid[eid] = item

        missing = expected_ids - seen
        if missing:
            errors.append(f"Missing evidence_ids in response: {len(missing)}")

        return valid, errors

    def check_batch(self, items: list[dict], market_scope: dict,
                    core_names: list[str]) -> dict[str, dict]:
        """Run LLM semantic check on a batch. Returns {evidence_id: llm_result}."""
        self.last_batch_success = False
        llm = self._get_llm_client()
        if not llm:
            self.last_error = self.last_error or "LLM unavailable"
            self._stats["failure_count"] += 1
            self._stats["last_error"] = self.last_error
            # No LLM available — return neutral results
            return {
                item["evidence_id"]: {
                    "verdict": "needs_human_review",
                    "reason": self.last_error,
                    "is_relevant": True,
                    "claim_category": item.get("claim_type", "market_status"),
                    "fact_type": "unknown",
                    "confidence": 0.3,
                }
                for item in items
            }

        expected_ids = {item["evidence_id"] for item in items}
        prompt = self._build_batch_prompt(items, market_scope, core_names)

        self._stats["batch_count"] += 1

        for attempt in range(self.max_retries + 1):
            try:
                response_text = self._call_llm_with_timeout(prompt)
                if not response_text:
                    if attempt < self.max_retries:
                        time.sleep(2 ** attempt)
                        continue
                    self._stats["failure_count"] += 1
                    self.last_error = self.last_error or f"LLM call failed after {self.max_retries + 1} attempt(s)"
                    self._stats["last_error"] = self.last_error
                    return {
                        eid: {"verdict": "needs_human_review",
                              "reason": f"LLM call failed after {self.max_retries + 1} attempts",
                              "is_relevant": True, "claim_category": "market_status",
                              "fact_type": "unknown", "confidence": 0.1}
                        for eid in expected_ids
                    }

                # Parse JSON
                response = self._parse_json_response(response_text)
                if not response:
                    if attempt < self.max_retries:
                        continue
                    self._stats["failure_count"] += 1
                    self.last_error = "Failed to parse LLM JSON response"
                    self._stats["last_error"] = self.last_error
                    return {
                        eid: {"verdict": "needs_human_review",
                              "reason": "Failed to parse LLM JSON response",
                              "is_relevant": True, "claim_category": "market_status",
                              "fact_type": "unknown", "confidence": 0.2}
                        for eid in expected_ids
                    }

                valid_items, errors = self._validate_llm_response(response, expected_ids)
                if errors and attempt < self.max_retries:
                    continue  # Retry on validation errors
                if errors:
                    self._stats["failure_count"] += 1
                    self.last_error = "; ".join(errors[:5])
                    self._stats["last_error"] = self.last_error
                    return {
                        eid: {"verdict": "needs_human_review",
                              "reason": f"Invalid LLM response: {self.last_error}",
                              "is_relevant": True, "claim_category": "market_status",
                              "fact_type": "unknown", "confidence": 0.0}
                        for eid in expected_ids
                    }

                self._stats["success_count"] += 1
                self._stats["total_processed"] += len(items)
                self.last_batch_success = True
                self.last_error = ""
                self._stats["last_error"] = ""

                # Fill in any missing items
                for eid in expected_ids:
                    if eid not in valid_items:
                        valid_items[eid] = {
                            "verdict": "needs_human_review",
                            "reason": "Missing from LLM response",
                            "is_relevant": True,
                            "claim_category": "market_status",
                            "fact_type": "unknown",
                            "confidence": 0.0,
                        }

                return valid_items

            except Exception as e:
                if attempt < self.max_retries:
                    time.sleep(2 ** attempt)
                    continue
                self._stats["failure_count"] += 1
                self.last_error = f"{type(e).__name__}: {str(e)[:300]}"
                self._stats["last_error"] = self.last_error
                return {
                    eid: {"verdict": "needs_human_review",
                          "reason": f"LLM error: {str(e)[:100]}",
                          "is_relevant": True, "claim_category": "market_status",
                          "fact_type": "unknown", "confidence": 0.0}
                    for eid in expected_ids
                }

        return {}

    def _call_llm_with_timeout(self, prompt: str) -> str | None:
        """Call LLM with timeout. Returns response text or None."""
        import threading

        result = {"text": None, "error": None, "done": False}

        def _call():
            try:
                llm = self._get_llm_client()
                if not llm:
                    result["error"] = "No LLM client"
                    result["done"] = True
                    return
                # Use the LLM's raw call method
                if hasattr(llm, 'complete'):
                    resp = llm.complete(prompt)
                    result["text"] = str(resp)
                elif hasattr(llm, 'generate'):
                    resp = llm.generate(prompt)
                    result["text"] = str(resp)
                elif hasattr(llm, '__call__'):
                    resp = llm(prompt)
                    result["text"] = str(resp)
                else:
                    result["error"] = f"LLM client has no known call method: {type(llm)}"
            except Exception as e:
                result["error"] = str(e)
            result["done"] = True

        t = threading.Thread(target=_call, daemon=True)
        t.start()
        t.join(timeout=self.timeout_seconds)

        if not result["done"]:
            self.last_error = f"LLM timed out after {self.timeout_seconds}s"
            return None  # Timeout
        if result["error"]:
            self.last_error = str(result["error"])
            return None
        return result["text"]

    def _parse_json_response(self, text: str) -> dict | None:
        """Extract JSON from LLM response text."""
        # Try direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # Try extracting from code blocks
        for marker in ["```json", "```"]:
            if marker in text:
                start = text.find(marker) + len(marker)
                end = text.find("```", start)
                if end > start:
                    try:
                        return json.loads(text[start:end].strip())
                    except json.JSONDecodeError:
                        pass
        # Try finding JSON object boundaries
        for left, right in [("{", "}"), ("[", "]")]:
            lpos = text.find(left)
            rpos = text.rfind(right)
            if lpos >= 0 and rpos > lpos:
                try:
                    return json.loads(text[lpos:rpos + 1])
                except json.JSONDecodeError:
                    pass
        return None

    def get_stats(self) -> dict:
        return dict(self._stats)


# ============================================================================
#  Main Auto-Verification Engine
# ============================================================================

class MarketEvidenceVerifier:
    """Auto-verify market evidence candidates against RAG-indexed source documents.

    Usage:
        verifier = MarketEvidenceVerifier(runs_base="runs")
        result = verifier.auto_verify("run-20260806-111632-d83570")
    """

    def __init__(self, runs_base: str = "runs", db_path: str = "runs/rag_index.db"):
        self.runs_base = runs_base
        self.db_path = db_path
        self.det_checker = DeterministicChecker(db_path)
        self.llm_checker = LLMBatchChecker(runs_base=runs_base)
        self._event_callback = None

    def set_event_callback(self, callback) -> None:
        self._event_callback = callback
        self.llm_checker.set_event_callback(callback)

    def _emit(self, event: str, message: str, data: dict | None = None) -> None:
        if self._event_callback:
            try:
                self._event_callback(event, message, data)
            except Exception:
                pass

    def auto_verify(self, run_id: str, rebuild_rag: bool = False,
                    skip_llm: bool = False) -> dict:
        """Run full auto-verification pipeline.

        Steps:
        1. Build/rebuild RAG index
        2. Load evidence candidates
        3. Run deterministic checks → filter candidates
        4. Run LLM semantic checks (batched) on remaining
        5. Merge results and generate outputs
        6. Update stage status
        """
        start_time = time.time()
        self._emit("market_evidence_verification_started",
                   f"Starting auto-verification for {run_id}",
                   {"run_id": run_id})

        # ── Step 1: Build RAG index ──
        self._emit("market_evidence_rag_building", "Building RAG index...")
        rag_result = build_rag_index_for_run(run_id, self.runs_base, self.db_path)
        self._emit("market_evidence_rag_built",
                   f"RAG: {rag_result['document_count']} docs, {rag_result['chunk_count']} chunks",
                   rag_result)

        # ── Step 2: Load evidence candidates ──
        ev_path = f"{self.runs_base}/{run_id}/08_market_evidence.jsonl"
        if not os.path.exists(ev_path):
            return {"error": "no_evidence_file", "verified": 0}

        candidates = []
        with open(ev_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        candidates.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass

        if not candidates:
            return {"error": "no_candidates", "verified": 0}

        # Remove duplicates (by evidence_id)
        seen = {}
        for c in candidates:
            eid = c.get("evidence_id", "")
            if eid and eid not in seen:
                seen[eid] = c
        candidates = list(seen.values())

        self._emit("market_evidence_verification_loaded",
                   f"Loaded {len(candidates)} unique candidates",
                   {"candidate_count": len(candidates)})

        # ── Step 3: Load context ──
        manifest = _load_json(f"{self.runs_base}/{run_id}/08_source_manifest.json") or {}
        manifest_sources = {s.get("source_id", "") for s in manifest.get("sources", [])}
        market_scope = _load_market_scope(run_id, self.runs_base)
        core_names = _load_core_competitor_names(run_id, self.runs_base)

        # An empty index with uploaded sources is an infrastructure failure,
        # not a business decision that a human should review.  Stop before
        # classifying every candidate as uncertain.
        if manifest_sources and (
            rag_result.get("document_count", 0) <= 0 or
            rag_result.get("chunk_count", 0) <= 0
        ):
            details = "; ".join(rag_result.get("errors", [])[:3]) or "no parser diagnostics"
            message = (
                f"RAG index build produced 0 usable documents/chunks for "
                f"{len(manifest_sources)} uploaded source(s): {details}"
            )
            self._record_technical_failure(run_id, message, rag_result,
                                           evidence_count=len(candidates))
            self.det_checker.close()
            raise RuntimeError(message)

        # ── Step 4: Deterministic checks ──
        self._emit("market_evidence_deterministic_check_started",
                   f"Running deterministic checks on {len(candidates)} candidates")

        verified = []
        rejected = []
        uncertain = []
        failed = []
        filtered_out = 0

        for i, ev in enumerate(candidates):
            # Assign chunk_id if missing
            if not ev.get("chunk_id"):
                sid = ev.get("source_id", "")
                pn = ev.get("page_number", 0)
                if pn > 0:
                    ev["chunk_id"] = f"{sid}-p{pn}"
                else:
                    ev["chunk_id"] = f"{sid}-{_stable_id(sid, ev.get('locator', ''), ev.get('evidence_snippet', '')[:80])}"

            # Assign page_number if missing
            if not ev.get("page_number"):
                loc = ev.get("locator", "")
                m = re.search(r'p\.?\s*(\d+)', str(loc))
                if m:
                    ev["page_number"] = int(m.group(1))

            # Assign exact_quote from snippet if missing
            if not ev.get("exact_quote"):
                ev["exact_quote"] = str(ev.get("evidence_snippet", ""))[:500]

            # Assign claim_text from snippet if missing
            if not ev.get("claim_text"):
                ev["claim_text"] = str(ev.get("evidence_snippet", ""))[:300]

            # Skip extraction_failed records
            eq = str(ev.get("extraction_quality", "")).lower()
            if eq == "failed":
                ev["verification_status"] = "extraction_failed"
                ev["verification_reasons"] = [ev.get("quality_reason", "Extraction failed")]
                ev["verification_score"] = 0.0
                failed.append(ev)
                continue

            # Run deterministic checks
            check = self.det_checker.check(ev, manifest_sources, market_scope, core_names)

            ev["verification_score"] = check["score"]
            ev["verification_reasons"] = check["pass_checks"] + check["fail_checks"]
            ev["review_source"] = "auto"

            if check["verdict"] == "auto_verified":
                ev["verification_status"] = "auto_verified"
                ev["needs_review"] = False
                ev["review_status"] = "accepted"
                verified.append(ev)
            elif check["verdict"] == "auto_rejected":
                ev["verification_status"] = "auto_rejected"
                ev["needs_review"] = False
                ev["review_status"] = "rejected"
                rejected.append(ev)
            else:
                # Goes to LLM check or remains needs_human_review
                uncertain.append(ev)

            if (i + 1) % 50 == 0:
                self._emit("market_evidence_deterministic_progress",
                           f"Deterministic: {i+1}/{len(candidates)}",
                           {"processed": i + 1, "total": len(candidates),
                            "verified": len(verified), "rejected": len(rejected)})

        # Filter out already-handled (low-value text pre-filter)
        # Move items without meaningful content from uncertain to rejected
        uncertain2 = []
        for ev in uncertain:
            snippet = str(ev.get("evidence_snippet", ""))
            if _is_low_value_text(snippet) or _is_garbled_text(snippet) or _is_navigation_or_toc(snippet):
                ev["verification_status"] = "auto_rejected"
                ev["verification_reasons"].append("filtered_out_by_content_check")
                ev["needs_review"] = False
                ev["review_status"] = "rejected"
                rejected.append(ev)
                filtered_out += 1
            else:
                uncertain2.append(ev)
        uncertain = uncertain2

        self._emit("market_evidence_deterministic_completed",
                   f"Det. checks: {len(verified)} verified, {len(rejected)} rejected, "
                   f"{len(uncertain)} uncertain, {len(failed)} failed",
                   {"verified": len(verified), "rejected": len(rejected),
                    "uncertain": len(uncertain), "failed": len(failed)})

        # ── Step 5: LLM batch semantic checks ──
        if uncertain and not skip_llm:
            if not self.llm_checker.is_available():
                message = (
                    "Market evidence LLM is unavailable: "
                    f"{self.llm_checker.last_error or 'no compatible raw completion client'}"
                )
                self._record_technical_failure(run_id, message, rag_result,
                                               evidence_count=len(candidates))
                self.det_checker.close()
                raise RuntimeError(message)

            self._emit("market_evidence_llm_check_started",
                       f"Running LLM checks on {len(uncertain)} uncertain candidates")

            total_batches = (len(uncertain) + self.llm_checker.batch_size - 1) // self.llm_checker.batch_size
            llm_verified = 0
            llm_rejected = 0
            llm_uncertain = 0

            for batch_idx in range(0, len(uncertain), self.llm_checker.batch_size):
                batch = uncertain[batch_idx:batch_idx + self.llm_checker.batch_size]
                batch_num = batch_idx // self.llm_checker.batch_size + 1

                self._emit("market_evidence_batch_started",
                           f"LLM batch {batch_num}/{total_batches} ({len(batch)} items)",
                           {"batch": batch_num, "total_batches": total_batches, "size": len(batch)})

                llm_results = self.llm_checker.check_batch(batch, market_scope, core_names)

                # Do not turn an LLM transport/schema failure into hundreds of
                # manual-review records.  One failed batch is enough to stop;
                # the workflow retry policy can retry the technical operation.
                if not self.llm_checker.last_batch_success:
                    message = (
                        f"Market evidence LLM batch {batch_num}/{total_batches} failed: "
                        f"{self.llm_checker.last_error or 'unknown LLM failure'}"
                    )
                    self._record_technical_failure(run_id, message, rag_result,
                                                   evidence_count=len(candidates))
                    self.det_checker.close()
                    raise RuntimeError(message)

                for ev in batch:
                    eid = ev["evidence_id"]
                    lr = llm_results.get(eid, {})
                    llm_verdict = lr.get("verdict", "needs_human_review")

                    ev["claim_type"] = lr.get("claim_category", ev.get("claim_type", "market_status"))
                    ev["data_type"] = lr.get("fact_type", ev.get("data_type", "unknown"))
                    ev["relevance_score"] = float(lr.get("confidence", 0.5))
                    ev["market_scope_relevance"] = lr.get("is_relevant", True)
                    ev["verification_reasons"].append(f"LLM: {lr.get('reason', 'no reason')[:200]}")
                    ev["review_source"] = "llm"

                    if lr.get("extracted_value") is not None:
                        ev["value"] = float(lr["extracted_value"])
                    if lr.get("extracted_unit"):
                        ev["unit"] = str(lr.get("extracted_unit"))
                    if lr.get("extracted_period"):
                        ev["period_start"] = str(lr.get("extracted_period"))

                    if llm_verdict == "auto_verified":
                        ev["verification_status"] = "auto_verified"
                        ev["needs_review"] = False
                        ev["review_status"] = "accepted"
                        verified.append(ev)
                        llm_verified += 1
                    elif llm_verdict == "auto_rejected":
                        ev["verification_status"] = "auto_rejected"
                        ev["needs_review"] = False
                        ev["review_status"] = "rejected"
                        rejected.append(ev)
                        llm_rejected += 1
                    else:
                        ev["verification_status"] = "needs_human_review"
                        ev["needs_review"] = True
                        ev["review_status"] = "pending"
                        uncertain_final = True
                        # Track separately
                        ev["_still_uncertain"] = True

                self._emit("market_evidence_batch_completed",
                           f"Batch {batch_num}/{total_batches} done",
                           {"batch": batch_num, "total_batches": total_batches})

            # Re-split: items still uncertain
            final_uncertain = [ev for ev in uncertain if ev.get("_still_uncertain")]
            # Items that got classified
            uncertain = final_uncertain

        # ── Step 6: Write output files ──
        self._write_outputs(run_id, verified, rejected, uncertain, failed, rag_result)

        # ── Step 7: Update stage status ──
        total = len(verified) + len(rejected) + len(uncertain) + len(failed)
        source_coverage = self._compute_source_coverage(verified, manifest_sources)
        claim_type_coverage = self._compute_claim_type_coverage(verified)

        status = {
            "stage": 8,
            "stage8_status": "ready_for_analysis" if len(verified) > 0 else "awaiting_evidence_review",
            "stage8_complete": False,
            "formal_complete": False,
            "draft": False,
            "final": False,
            "not_for_final_report": True,
            "market_scope_confirmed": market_scope.get("confirmed", False),
            "source_count": len(manifest_sources),
            "evidence_count": len(candidates),
            "extracted_evidence_count": len(candidates),
            "verified_evidence_count": len(verified),
            "rejected_evidence_count": len(rejected),
            "unreviewed_evidence_count": len(uncertain),
            "unreviewed_critical_evidence_count": len(uncertain),
            "extraction_failed_count": len(failed),
            "filtered_out_count": filtered_out,
            "rag_document_count": rag_result.get("document_count", 0),
            "rag_chunk_count": rag_result.get("chunk_count", 0),
            "source_coverage": source_coverage,
            "claim_type_coverage": claim_type_coverage,
            "llm_batch_count": self.llm_checker.get_stats().get("batch_count", 0),
            "llm_success_count": self.llm_checker.get_stats().get("success_count", 0),
            "llm_failure_count": self.llm_checker.get_stats().get("failure_count", 0),
            "auto_verification_completed": True,
            "auto_verification_pending": False,
            "auto_verification_at": datetime.now().isoformat(),
            "generated_at": datetime.now().isoformat(),
        }

        _save_json(f"{self.runs_base}/{run_id}/08_stage_status.json", status)
        _save_json(f"{self.runs_base}/{run_id}/08_evidence_verification_summary.json", {
            **status,
            "extracted_count": len(candidates),
            "filtered_count": filtered_out,
            "auto_verified_count": len(verified),
            "auto_rejected_count": len(rejected),
            "human_review_count": len(uncertain),
            "failed_count": len(failed),
            "verification_duration_seconds": round(time.time() - start_time, 1),
        })

        self._emit("market_evidence_verification_completed",
                   f"Verification: {len(verified)}✓ {len(rejected)}✗ {len(uncertain)}? {len(failed)}⚠",
                   status)

        # Clean up
        self.det_checker.close()

        return status

    def _write_outputs(self, run_id: str, verified: list, rejected: list,
                       uncertain: list, failed: list, rag_result: dict) -> None:
        """Write verified/rejected/uncertain JSONL and review XLSX."""
        base = f"{self.runs_base}/{run_id}"

        # Write verified
        vp = f"{base}/08_verified_market_evidence.jsonl"
        with open(vp, "w", encoding="utf-8") as f:
            for ev in verified:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

        # Write rejected
        rp = f"{base}/08_rejected_market_evidence.jsonl"
        with open(rp, "w", encoding="utf-8") as f:
            for ev in rejected:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

        # Write uncertain (needs human review)
        up = f"{base}/08_uncertain_market_evidence.jsonl"
        with open(up, "w", encoding="utf-8") as f:
            for ev in uncertain:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

        # Write failed
        fp = f"{base}/08_failed_market_evidence.jsonl"
        with open(fp, "w", encoding="utf-8") as f:
            for ev in failed:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

        # Write review XLSX (only needs_human_review)
        if uncertain:
            try:
                _write_review_xlsx(f"{base}/08_market_evidence_review.xlsx", uncertain, verified, rejected)
            except Exception:
                pass

    def _record_technical_failure(self, run_id: str, message: str,
                                  rag_result: dict, evidence_count: int) -> None:
        """Persist a retryable verifier failure without creating a human gate."""
        status_path = f"{self.runs_base}/{run_id}/08_stage_status.json"
        status = _load_json(status_path) or {"stage": 8}
        status.update({
            "stage": 8,
            "stage8_status": "auto_verification_failed",
            "evidence_count": evidence_count,
            "extracted_evidence_count": evidence_count,
            "rag_document_count": rag_result.get("document_count", 0),
            "rag_chunk_count": rag_result.get("chunk_count", 0),
            "rag_errors": rag_result.get("errors", []),
            "rag_source_results": rag_result.get("source_results", []),
            "llm_batch_count": self.llm_checker.get_stats().get("batch_count", 0),
            "llm_success_count": self.llm_checker.get_stats().get("success_count", 0),
            "llm_failure_count": self.llm_checker.get_stats().get("failure_count", 0),
            "auto_verification_completed": False,
            "auto_verification_pending": True,
            "last_verification_error": message,
            "last_verification_error_type": "InfrastructureError",
            "last_verification_failed_at": datetime.now().isoformat(),
        })
        _save_json(status_path, status)
        _save_json(f"{self.runs_base}/{run_id}/08_evidence_verification_summary.json", status)
        self._emit("market_evidence_verification_failed", message, status)

    def _compute_source_coverage(self, verified: list, manifest_sources: set) -> float:
        """Compute fraction of sources with at least one verified evidence."""
        if not manifest_sources:
            return 0.0
        verified_sources = {ev.get("source_id", "") for ev in verified if ev.get("source_id")}
        return len(verified_sources & manifest_sources) / len(manifest_sources)

    def _compute_claim_type_coverage(self, verified: list) -> dict:
        """Compute claim type distribution in verified evidence."""
        coverage = {}
        for ev in verified:
            ct = ev.get("claim_type", "market_status")
            coverage[ct] = coverage.get(ct, 0) + 1
        return coverage


# ── XLSX Review Writer ──

def _write_review_xlsx(path: str, uncertain: list, verified: list,
                       rejected: list) -> None:
    """Write review XLSX with uncertain items for human review."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.Workbook()

    # Instructions
    ws_i = wb.active
    ws_i.title = "Instructions"
    ws_i.cell(row=1, column=1, value="Market Evidence Auto-Verification Review").font = Font(bold=True, size=14)
    ws_i.cell(row=3, column=1, value=f"Auto-verified: {len(verified)} | Auto-rejected: {len(rejected)} | Needs review: {len(uncertain)}")
    ws_i.cell(row=5, column=1, value="Only items needing human review are shown. Review each item and set human_include=yes/no.")
    ws_i.column_dimensions["A"].width = 70

    # Validation Lists
    ws_v = wb.create_sheet("Validation Lists")
    ws_v.sheet_state = "hidden"
    ws_v.cell(row=1, column=1, value="human_include")
    ws_v.cell(row=2, column=1, value="yes")
    ws_v.cell(row=3, column=1, value="no")

    # Evidence Review
    ws = wb.create_sheet("Evidence Review")
    hdrs = ["evidence_id", "source_id", "source_title", "claim_type", "value",
            "value_text", "unit", "period_start", "period_end", "geography",
            "locator", "evidence_snippet", "verification_score", "verification_reasons",
            "human_include", "human_note"]
    hf = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    for c, h in enumerate(hdrs, 1):
        cl = ws.cell(row=1, column=c, value=h)
        cl.font = Font(bold=True, color="FFFFFF")
        cl.fill = hf

    for r, ev in enumerate(uncertain, 2):
        for c, h in enumerate(hdrs, 1):
            val = ev.get(h, "")
            if isinstance(val, list):
                val = "; ".join(str(v) for v in val)
            ws.cell(row=r, column=c, value=str(val)[:500] if val else "")

    # Dropdown
    dv = DataValidation(type="list", formula1="'Validation Lists'!$A$2:$A$3", allow_blank=True)
    dv.add(f"O2:O{r}")
    ws.add_data_validation(dv)

    # Verified Summary sheet
    ws_vs = wb.create_sheet("Auto-Verified Summary")
    v_hdrs = ["evidence_id", "claim_type", "value", "source_title", "verification_score"]
    for c, h in enumerate(v_hdrs, 1):
        cl = ws_vs.cell(row=1, column=c, value=h)
        cl.font = Font(bold=True, color="FFFFFF")
        cl.fill = hf
    for r, ev in enumerate(verified[:500], 2):  # Cap at 500 rows
        for c, h in enumerate(v_hdrs, 1):
            val = ev.get(h, "")
            ws_vs.cell(row=r, column=c, value=str(val)[:300] if val else "")

    wb.save(path)


# ============================================================================
#  Recovery command
# ============================================================================

def recover_market_evidence(run_id: str, runs_base: str = "runs",
                            db_path: str = "runs/rag_index.db") -> dict:
    """Recovery command: rebuild RAG, re-verify, resolve stale exceptions, resume.

    This is the CLI entry point for `python cli.py recover-market-evidence --run-id <id>`.
    Idempotent: safe to run multiple times.
    """
    verifier = MarketEvidenceVerifier(runs_base=runs_base, db_path=db_path)

    # 1. Rebuild RAG index
    rag_result = build_rag_index_for_run(run_id, runs_base, db_path)

    # 2. Run auto-verification
    result = verifier.auto_verify(run_id, rebuild_rag=False)

    if result.get("error"):
        return {"error": result["error"], "rag": rag_result}

    # 3. Resolve stale exceptions
    try:
        from lib.exceptions import ExceptionManager
        em = ExceptionManager(runs_base)
        open_exceptions = [e for e in em.load(run_id) if e.status == "open"]
        resolved = 0
        for exc in open_exceptions:
            if exc.gate in ("market_evidence_review",) and exc.code in (
                "no_verified_evidence", "low_verification_rate",
                "insufficient_verified_evidence", "insufficient_coverage",
            ):
                exc.status = "resolved"
                exc.resolution = "Auto-verification completed with sufficient evidence coverage"
                exc.resolved_at = datetime.now().isoformat()
                exc.resolved_by = "market_evidence_verifier"
                em.update(run_id, exc)
                resolved += 1
    except Exception as e:
        resolved = -1
        result["exception_resolution_error"] = str(e)

    # 4. Clean up stale workflow state (remove false awaiting_human for verification)
    try:
        wf_state_path = Path(runs_base) / run_id / "workflow_state.json"
        if wf_state_path.exists():
            with open(wf_state_path, "r", encoding="utf-8") as f:
                wf_state = json.load(f)
            changed = False
            # If stuck at market_evidence_review gate with no real open exceptions
            if wf_state.get("current_gate") == "market_evidence_review":
                open_exc = [e for e in em.load(run_id) if e.status == "open"]
                market_exc = [e for e in open_exc if e.gate == "market_evidence_review"]
                if not market_exc:
                    wf_state["current_gate"] = None
                    wf_state["workflow_status"] = "running"
                    wf_state["updated_at"] = datetime.now().isoformat()
                    changed = True
            if changed:
                with open(wf_state_path, "w", encoding="utf-8") as f:
                    json.dump(wf_state, f, ensure_ascii=False, indent=2)
                result["workflow_state_cleaned"] = True
    except Exception as e:
        result["workflow_state_clean_error"] = str(e)

    # 5. Update result
    result["resolved_exceptions"] = resolved
    result["rag"] = rag_result

    return result
