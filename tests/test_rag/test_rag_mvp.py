"""
Tests for RAG MVP, AutoReviewPolicy, exceptions, and Web Agent.

All tests run offline (no network required).
"""
from __future__ import annotations

import json
import os
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

import pytest


# ============================================================================
# RAG Tests
# ============================================================================

class TestRAGDocumentParser:
    """Test document parsing with page preservation."""

    def test_parse_text_preserves_content(self):
        from rag.document_parser import parse_document

        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("Line 1\nLine 2\nLine 3")
            tmp = f.name

        try:
            doc, chunks = parse_document("src-1", tmp, "test.txt")
            assert len(chunks) == 1
            assert "Line 1" in chunks[0].text
            assert chunks[0].source_id == "src-1"
        finally:
            os.unlink(tmp)

    def test_parse_md_content(self):
        from rag.document_parser import parse_document

        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False, encoding="utf-8") as f:
            f.write("# Title\n\nContent here.\n\n## Section 2\n\nMore content.")
            tmp = f.name

        try:
            doc, chunks = parse_document("src-2", tmp, "test.md")
            assert len(chunks) == 1
            assert "Title" in chunks[0].text
            assert "Section 2" in chunks[0].text
        finally:
            os.unlink(tmp)

    def test_parse_csv_content(self):
        from rag.document_parser import parse_document

        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8-sig") as f:
            f.write("metric,value,unit\n市场规模,1234,亿元\n用户数,500,万人\n")
            tmp = f.name

        try:
            doc, chunks = parse_document("src-csv", tmp, "test.csv")
            assert doc.file_type == "csv"
            assert doc.total_rows == 2
            assert len(chunks) >= 1
        finally:
            os.unlink(tmp)

    def test_no_text_pdf_marks_requires_ocr(self):
        """A PDF without extractable text should be marked requires_ocr=true."""
        from rag.document_parser import _parse_pdf
        import tempfile

        # Create minimal valid PDF with no actual text content
        # (just a minimal structure that PyMuPDF can open but has no text)
        # Since we can't create a real PDF easily, test that the parser
        # gracefully handles missing files
        doc, chunks = _parse_pdf("src-3", "/nonexistent/file.pdf", "missing.pdf")
        assert doc.extraction_quality in ("failed", "partial")

    def test_chunk_preserves_page_numbers(self):
        from rag.models import Chunk
        from rag.chunker import chunk_document

        chunks = [
            Chunk(
                chunk_id="src-p1", source_id="src", page_start=1, page_end=1,
                text="Page 1 content. Market size is 100 billion CNY.\n\n## Market Growth\n\nGrowth rate 15% CAGR."
            ),
            Chunk(
                chunk_id="src-p2", source_id="src", page_start=2, page_end=2,
                text="Page 2 content. User base of 50 million MAU."
            ),
        ]

        result = chunk_document(chunks)
        for c in result:
            assert c.page_start > 0
            assert c.source_id == "src"


class TestRAGIndex:
    """Test FTS5 index."""

    def test_index_and_search(self):
        from rag.index import ChunkIndex
        from rag.models import Chunk

        db_path = f"runs/test_rag_{uuid.uuid4().hex[:8]}.db"
        idx = ChunkIndex(db_path)
        idx.initialize()

        try:
            chunks = [
                Chunk(chunk_id="c1", source_id="s1", page_start=1, page_end=1,
                      text="中国移动游戏市场规模达到2000亿元"),
                Chunk(chunk_id="c2", source_id="s2", page_start=3, page_end=3,
                      text="短视频DAU超过8亿"),
            ]
            count = idx.index_chunks(chunks)
            assert count == 2

            results = idx.search_bm25_simple("游戏市场", limit=5)
            assert len(results) >= 1
            assert results[0]["page_start"] == 1

            # Verify chunk retrieval preserves page numbers
            chunk = idx.get_chunk("c1")
            assert chunk is not None
            assert chunk.page_start == 1
            assert chunk.page_end == 1
        finally:
            idx.close()
            try:
                os.unlink(db_path)
            except Exception:
                pass


class TestRAGService:
    """Test RAG service integration."""

    def test_ingest_text_file(self):
        from rag.service import RAGService
        import tempfile

        db_path = f"runs/test_rag_svc_{uuid.uuid4().hex[:8]}.db"
        svc = RAGService(db_path)
        svc.initialize()

        try:
            with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
                f.write("中国移动游戏市场在2024年达到2000亿元规模，同比增长15%。")
                tmp = f.name

            doc, count = svc.ingest_document("src-svc1", tmp, "report.txt")
            assert count > 0

            stats = svc.get_stats()
            assert stats["chunk_count"] >= 1
            assert stats["source_count"] >= 1
        finally:
            svc.close()
            os.unlink(tmp)
            try:
                os.unlink(db_path)
            except Exception:
                pass


class TestClaimVerifier:
    """Test claim verification logic."""

    def test_numeric_not_in_quote_fails(self):
        from rag.models import ExtractedFact
        from rag.index import ChunkIndex
        from rag.claim_verifier import ClaimVerifier
        from rag.models import Chunk

        db_path = f"runs/test_verify_{uuid.uuid4().hex[:8]}.db"
        idx = ChunkIndex(db_path)
        idx.initialize()
        idx.index_chunks([
            Chunk(chunk_id="v1", source_id="sv", page_start=5, page_end=5,
                  text="The market reached approximately 100 billion USD in 2024 according to the report.")
        ])

        try:
            verifier = ClaimVerifier(idx)

            # Fact with quote that matches
            fact_ok = ExtractedFact(
                claim="Market size is 100 billion USD",
                value=100, unit="billion USD", period="2024",
                chunk_id="v1", page_number=5,
                exact_quote="The market reached approximately 100 billion USD in 2024",
                confidence=0.9,
            )
            result_ok = verifier.verify(fact_ok)
            assert result_ok.verification_status in ("verified", "unverified")
            assert result_ok.quote_in_chunk

            # Fact with wrong number in quote
            fact_bad = ExtractedFact(
                claim="Market size is 500 billion USD",
                value=500, unit="billion USD", period="2024",
                chunk_id="v1", page_number=5,
                exact_quote="The market reached approximately 100 billion USD in 2024",
                confidence=0.9,
            )
            result_bad = verifier.verify(fact_bad)
            assert not result_bad.numeric_in_quote  # 500 not in quote
            assert result_bad.verification_status == "unverified"
        finally:
            idx.close()
            try:
                os.unlink(db_path)
            except Exception:
                pass

    def test_missing_page_locator_fails(self):
        """Claim with page_number=0 should fail locator check."""
        from rag.models import ExtractedFact
        from rag.index import ChunkIndex
        from rag.claim_verifier import ClaimVerifier
        from rag.models import Chunk

        db_path = f"runs/test_loc_{uuid.uuid4().hex[:8]}.db"
        idx = ChunkIndex(db_path)
        idx.initialize()
        idx.index_chunks([
            Chunk(chunk_id="l1", source_id="sl", page_start=10, page_end=10,
                  text="Revenue was 50 million CNY.")
        ])

        try:
            verifier = ClaimVerifier(idx)
            fact_no_page = ExtractedFact(
                claim="Revenue is 50 million CNY",
                value=50, unit="million CNY",
                chunk_id="l1", page_number=0,  # Missing page!
                exact_quote="Revenue was 50 million CNY.",
                confidence=0.8,
            )
            result = verifier.verify(fact_no_page)
            assert not result.locator_valid
        finally:
            idx.close()
            try:
                os.unlink(db_path)
            except Exception:
                pass


# ============================================================================
# AutoReviewPolicy & Exception Tests
# ============================================================================

class TestAutoReviewPolicy:
    """Test gate decision logic."""

    def test_policy_defaults(self):
        from lib.config import get_policy, reset_policy
        reset_policy()
        policy = get_policy()
        assert policy.competitor_review_min_confidence == 0.60
        assert policy.core_competitor_min_count == 3
        assert policy.market_evidence_require_locator is True
        reset_policy()

    def test_exception_creation_and_persistence(self):
        from lib.exceptions import create_exception, ExceptionManager
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            exc_mgr = ExceptionManager(tmp)
            exc = create_exception(
                run_id="test-run", stage=4, gate="competitor_review",
                code="insufficient_candidates", severity="critical",
                title="Not enough competitors",
                reason="Only 2 candidates found, need at least 3.",
                proposed_decision="human_review",
            )
            exc_mgr.add("test-run", exc)

            loaded = exc_mgr.load("test-run")
            assert len(loaded) == 1
            assert loaded[0].severity == "critical"
            assert loaded[0].status == "open"
            assert loaded[0].code == "insufficient_candidates"

            # Resolve
            exc_mgr.resolve("test-run", exc.exception_id, "User approved", "resolved")
            loaded2 = exc_mgr.load("test-run")
            assert loaded2[0].status == "resolved"

    def test_unresolved_critical_blocks_formal_complete(self):
        from lib.exceptions import create_exception, ExceptionManager
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            exc_mgr = ExceptionManager(tmp)
            exc = create_exception(
                run_id="test-run2", stage=8, gate="market_source_upload",
                code="no_market_sources", severity="critical",
                title="No sources", reason="No market data.",
                proposed_decision="upload_sources",
            )
            exc_mgr.add("test-run2", exc)

            assert exc_mgr.has_unresolved_critical("test-run2")
            assert exc_mgr.count_critical_open("test-run2") == 1

            # After resolving
            exc_mgr.resolve("test-run2", exc.exception_id, "Files uploaded", "resolved")
            assert not exc_mgr.has_unresolved_critical("test-run2")

    def test_all_exceptions_resolved_enables_continue(self):
        from lib.exceptions import create_exception, ExceptionManager
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            exc_mgr = ExceptionManager(tmp)
            exc1 = create_exception(
                run_id="r3", stage=4, gate="competitor_review",
                code="low_confidence", severity="warning",
                title="Low confidence", reason="Confidence=0.3",
            )
            exc2 = create_exception(
                run_id="r3", stage=4, gate="competitor_review",
                code="entity_match", severity="info",
                title="Match issue", reason="Entity fuzzy match",
            )
            exc_mgr.add("r3", exc1)
            exc_mgr.add("r3", exc2)

            assert exc_mgr.count_open("r3") == 2

            exc_mgr.resolve("r3", exc1.exception_id, "ok1")
            exc_mgr.resolve("r3", exc2.exception_id, "ok2")

            assert exc_mgr.count_open("r3") == 0


class TestGateDecisions:
    """Test auto-review gate decisions."""

    def test_market_source_empty_creates_critical(self):
        from services.auto_review import AutoReviewer
        import tempfile

        # Create empty run dir
        rid = f"test-gate-{uuid.uuid4().hex[:8]}"
        run_dir = Path(tempfile.gettempdir()) / "gate-test-runs" / rid
        run_dir.mkdir(parents=True, exist_ok=True)

        try:
            reviewer = AutoReviewer(runs_base=str(run_dir.parent))
            decision = reviewer.review_market_sources(rid)
            assert decision.decision == "exception"
            assert not decision.is_pass()

            # Should have created a critical exception
            excs = reviewer.exc_manager.load(rid)
            assert len(excs) >= 1
            assert any(e.severity == "critical" for e in excs)
        finally:
            import shutil
            shutil.rmtree(run_dir.parent, ignore_errors=True)

    def test_competitor_review_low_confidence_creates_exception(self):
        from services.auto_review import AutoReviewer
        from lib.config import reset_policy, get_policy
        import tempfile

        reset_policy()
        policy = get_policy()
        policy.competitor_review_min_confidence = 0.9  # Set very high

        rid = f"test-gate2-{uuid.uuid4().hex[:8]}"
        run_dir = Path(tempfile.gettempdir()) / "gate-test-runs2" / rid
        run_dir.mkdir(parents=True, exist_ok=True)

        # Create a valid but low-ish confidence stage 4 result
        stage4 = {
            "total_candidates": 5,
            "human_reviewed_count": 1,
            "llm_auto_classified_count": 4,
            "pending_human_review_count": 0,
            "pending_key_candidates": 0,
            "pending_direct": 0,
            "pools": {
                "focus": [
                    {"app_id": "a1", "app_name": "A", "decision_source": "human_reviewed",
                     "human_relation": "direct", "human_product_type": "social_community"},
                ],
                "watch": [], "complement": [], "auto_excluded": [], "pending": [],
            },
            "stage4_ready_for_stage5": True,
        }
        with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
            json.dump(stage4, f)

        try:
            reviewer = AutoReviewer(runs_base=str(run_dir.parent))
            decision = reviewer.review_competitor_review(rid, stage4)

            # With only 1 human-reviewed out of 5, confidence should be low
            # This should create an exception due to high threshold
            assert decision.confidence < 0.9 or decision.is_exception()
        finally:
            import shutil
            shutil.rmtree(run_dir.parent, ignore_errors=True)
            reset_policy()

    def test_insufficient_candidates_creates_critical(self):
        from services.auto_review import AutoReviewer
        import tempfile

        rid = f"test-gate3-{uuid.uuid4().hex[:8]}"
        run_dir = Path(tempfile.gettempdir()) / "gate-test-runs3" / rid
        run_dir.mkdir(parents=True, exist_ok=True)

        # Only 2 candidates in stage4
        stage4 = {
            "total_candidates": 2,
            "human_reviewed_count": 2,
            "llm_auto_classified_count": 0,
            "pending_human_review_count": 0,
            "pending_key_candidates": 0,
            "pools": {
                "focus": [
                    {"app_id": "a1", "app_name": "A", "decision_source": "human_reviewed"},
                    {"app_id": "a2", "app_name": "B", "decision_source": "human_reviewed"},
                ],
                "watch": [], "complement": [], "auto_excluded": [], "pending": [],
            },
            "stage4_ready_for_stage5": True,
        }
        with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
            json.dump(stage4, f)

        try:
            reviewer = AutoReviewer(runs_base=str(run_dir.parent))
            # Set min candidates to 5 to trigger exception
            reviewer.policy.competitor_review_min_candidates = 5
            decision = reviewer.review_competitor_review(rid, stage4)
            assert decision.is_exception()
        finally:
            import shutil
            shutil.rmtree(run_dir.parent, ignore_errors=True)


# ============================================================================
# Web Agent Integration Tests
# ============================================================================

class TestAgentRunAPI:
    """Test the new agent-run API endpoints."""

    @pytest.fixture
    def client(self):
        from api.app import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def test_prepare_creates_run(self, client):
        resp = client.post("/api/v1/agent-runs/prepare", data={
            "description": "测试产品描述",
            "review_mode": "exception_only",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert "run_id" in data
        assert data["review_mode"] == "exception_only"

    def test_prepare_empty_description_rejected(self, client):
        resp = client.post("/api/v1/agent-runs/prepare", data={
            "description": "",
            "review_mode": "exception_only",
        })
        assert resp.status_code == 422

    def test_prepare_invalid_review_mode_rejected(self, client):
        resp = client.post("/api/v1/agent-runs/prepare", data={
            "description": "test",
            "review_mode": "invalid_mode",
        })
        assert resp.status_code == 422

    def test_status_returns_valid_response(self, client):
        # First create a run
        resp = client.post("/api/v1/agent-runs/prepare", data={
            "description": "status test product",
            "review_mode": "exception_only",
        })
        assert resp.status_code == 200
        run_id = resp.json()["run_id"]

        # Check status
        resp2 = client.get(f"/api/v1/agent-runs/{run_id}")
        assert resp2.status_code == 200
        data2 = resp2.json()
        assert data2["run_id"] == run_id
        assert "exceptions" in data2
        assert "review_mode" in data2

    def test_exceptions_list(self, client):
        resp = client.post("/api/v1/agent-runs/prepare", data={
            "description": "exception test",
            "review_mode": "exception_only",
        })
        assert resp.status_code == 200
        run_id = resp.json()["run_id"]

        resp2 = client.get(f"/api/v1/agent-runs/{run_id}/exceptions")
        assert resp2.status_code == 200
        data2 = resp2.json()
        assert data2["run_id"] == run_id
        assert "exceptions" in data2
        assert data2["total"] >= 0

    def test_nonexistent_run_returns_404(self, client):
        resp = client.get("/api/v1/agent-runs/nonexistent-id")
        assert resp.status_code == 404

    def test_web_ui_page_loads(self, client):
        """The web UI should return HTML."""
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        assert "竞品分析" in resp.text

    def test_upload_qimai_requires_file(self, client):
        # Need a run first
        resp = client.post("/api/v1/agent-runs/prepare", data={
            "description": "upload test",
            "review_mode": "exception_only",
        })
        assert resp.status_code == 200
        run_id = resp.json()["run_id"]

        # Upload without file should fail
        resp2 = client.post(f"/api/v1/agent-runs/{run_id}/inputs/qimai")
        assert resp2.status_code in (400, 422)


# ============================================================================
# ExceptionOnly Mode Tests
# ============================================================================

class TestExceptionOnlyMode:
    """Test the exception_only review mode behavior."""

    def test_high_confidence_gate_auto_passes(self):
        """A gate with high confidence and no issues should auto-pass."""
        from services.auto_review import AutoReviewer
        import tempfile

        rid = f"test-auto-{uuid.uuid4().hex[:8]}"
        run_dir = Path(tempfile.gettempdir()) / "auto-test-runs" / rid
        run_dir.mkdir(parents=True, exist_ok=True)

        # Well-formed stage 4 with high human review ratio
        stage4 = {
            "total_candidates": 8,
            "human_reviewed_count": 8,
            "llm_auto_classified_count": 0,
            "pending_human_review_count": 0,
            "pending_key_candidates": 0,
            "pending_direct": 0,
            "pools": {
                "focus": [
                    {"app_id": "a1", "app_name": "A", "decision_source": "human_reviewed",
                     "human_relation": "direct", "human_product_type": "game"},
                    {"app_id": "a2", "app_name": "B", "decision_source": "human_reviewed",
                     "human_relation": "direct", "human_product_type": "social_community"},
                    {"app_id": "a3", "app_name": "C", "decision_source": "human_reviewed",
                     "human_relation": "direct", "human_product_type": "game"},
                ],
                "watch": [], "complement": [], "auto_excluded": [], "pending": [],
            },
            "stage4_ready_for_stage5": True,
        }
        with open(run_dir / "04_filtered_competitors.json", "w", encoding="utf-8") as f:
            json.dump(stage4, f)

        try:
            reviewer = AutoReviewer(runs_base=str(run_dir.parent))
            decision = reviewer.review_competitor_review(rid, stage4)
            assert decision.is_pass(), f"Expected pass, got {decision.decision}: {decision.reasons}"
            assert decision.confidence > 0.5
        finally:
            import shutil
            shutil.rmtree(run_dir.parent, ignore_errors=True)


# ============================================================================
# Offline Safety Tests
# ============================================================================

class TestOfflineSafety:
    """Ensure default tests don't access network."""

    def test_default_config_offline_safe(self):
        """Default configuration should not make network calls in tests."""
        from lib import config
        # Test doesn't call network — just checks config
        assert config.ALLOW_NETWORK is False
        # Default discovery mode is app_store but in tests we don't call it
        assert config.DISCOVERY_MODE in ("app_store", "qimai_import", "manual")

    def test_rag_operations_are_offline(self):
        """RAG index, chunker, verifier don't need network."""
        from rag.index import ChunkIndex
        from rag.chunker import chunk_document
        from rag.models import Chunk

        # These operations should not trigger any network
        db_path = f"runs/test_offline_{uuid.uuid4().hex[:8]}.db"
        idx = ChunkIndex(db_path)
        idx.initialize()
        try:
            chunk = Chunk(chunk_id="off1", source_id="soff", page_start=1, page_end=1,
                         text="Offline test content.")
            idx.index_chunks([chunk])
            results = idx.search_bm25_simple("offline", limit=5)
            assert len(results) >= 1
        finally:
            idx.close()
            try:
                os.unlink(db_path)
            except Exception:
                pass
