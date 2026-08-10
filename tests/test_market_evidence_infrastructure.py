import json
from pathlib import Path

import pytest


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def test_rag_reuses_stage8_extracted_pages(tmp_path):
    from rag.index import ChunkIndex
    from services.market_evidence_verifier import build_rag_index_for_run

    runs = tmp_path / "runs"
    run_id = "run-cache"
    run_dir = runs / run_id
    source_id = "src-one"
    raw = run_dir / "08_raw_sources" / source_id / "report.pdf"
    raw.parent.mkdir(parents=True)
    # The extracted page cache means the raw PDF does not need to be parsed a
    # second time.  It only needs to remain present for source traceability.
    raw.write_bytes(b"not reparsed")
    _write_json(run_dir / "08_source_manifest.json", {
        "sources": [{
            "source_id": source_id,
            "original_filename": "report.pdf",
            "stored_filename": f"runs\\{run_id}\\08_raw_sources\\{source_id}\\report.pdf",
        }]
    })
    (run_dir / "08_market_evidence.jsonl").write_text(
        json.dumps({
            "evidence_id": "ev-one",
            "source_id": source_id,
            "page_number": 7,
            "exact_quote": "2025 年移动游戏市场规模同比增长 7.9%。",
        }, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "rag.db"
    result = build_rag_index_for_run(run_id, str(runs), str(db_path))

    assert result["document_count"] == 1
    assert result["chunk_count"] == 1
    assert result["errors"] == []
    assert result["source_results"][0]["index_origin"] == "stage8_extracted_text"
    index = ChunkIndex(str(db_path))
    chunk = index.get_chunk(f"{source_id}-p7")
    index.close()
    assert chunk is not None
    assert "同比增长" in chunk.text
    assert chunk.page_start == 7


def test_rag_empty_parse_reports_diagnostics(tmp_path, monkeypatch):
    from rag.models import ParsedDocument
    from services import market_evidence_verifier as module

    runs = tmp_path / "runs"
    run_id = "run-empty"
    run_dir = runs / run_id
    raw = run_dir / "08_raw_sources" / "src-empty" / "empty.pdf"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"empty")
    _write_json(run_dir / "08_source_manifest.json", {
        "sources": [{
            "source_id": "src-empty",
            "original_filename": "empty.pdf",
            "stored_filename": str(raw),
        }]
    })

    def fake_parse(source_id, filepath, filename):
        return ParsedDocument(
            source_id=source_id,
            original_filename=filename,
            stored_path=filepath,
            file_type="pdf",
            extraction_quality="failed",
            extraction_errors=["pypdf: encrypted document"],
        ), []

    monkeypatch.setattr("rag.document_parser.parse_document", fake_parse)
    result = module.build_rag_index_for_run(run_id, str(runs), str(tmp_path / "rag.db"))

    assert result["document_count"] == 0
    assert result["infrastructure_ok"] is False
    assert result["failed_source_count"] == 1
    assert "encrypted document" in result["errors"][0]


def test_llm_batch_uses_raw_completion_api():
    from services.market_evidence_verifier import LLMBatchChecker

    class RawClient:
        def complete(self, prompt):
            assert "ev-1" in prompt
            return json.dumps({"items": [{
                "evidence_id": "ev-1",
                "is_relevant": True,
                "claim_category": "market_size",
                "fact_type": "reported",
                "verdict": "auto_verified",
                "reason": "clear sourced fact",
                "confidence": 0.9,
            }]})

    checker = LLMBatchChecker(max_retries=0)
    checker._llm_client = RawClient()
    result = checker.check_batch([{
        "evidence_id": "ev-1",
        "source_title": "report.pdf",
        "evidence_snippet": "市场规模 100 亿元",
        "claim_text": "市场规模 100 亿元",
        "extraction_quality": "good",
    }], {"primary_market": "移动游戏", "geography": "CN"}, [])

    assert checker.last_batch_success is True
    assert checker.get_stats()["success_count"] == 1
    assert result["ev-1"]["verdict"] == "auto_verified"


def test_zero_rag_is_retryable_technical_failure(tmp_path, monkeypatch):
    from services.market_evidence_verifier import MarketEvidenceVerifier

    runs = tmp_path / "runs"
    run_id = "run-zero-rag"
    run_dir = runs / run_id
    run_dir.mkdir(parents=True)
    _write_json(run_dir / "08_source_manifest.json", {
        "sources": [{"source_id": "src-1", "original_filename": "report.pdf"}]
    })
    _write_json(run_dir / "08_market_scope.json", {
        "primary_market": "移动游戏", "confirmed": True,
    })
    (run_dir / "08_market_evidence.jsonl").write_text(
        json.dumps({
            "evidence_id": "ev-1", "source_id": "src-1",
            "evidence_snippet": "2025 年市场规模增长", "claim_type": "growth",
            "extraction_quality": "good",
        }, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    _write_json(run_dir / "08_stage_status.json", {
        "stage": 8, "auto_verification_pending": True,
        "auto_verification_completed": False,
    })
    monkeypatch.setattr(
        "services.market_evidence_verifier.build_rag_index_for_run",
        lambda *args, **kwargs: {
            "document_count": 0, "chunk_count": 0,
            "errors": ["No parser produced text"], "source_results": [],
        },
    )

    verifier = MarketEvidenceVerifier(str(runs), str(tmp_path / "rag.db"))
    with pytest.raises(RuntimeError, match="RAG index build produced 0"):
        verifier.auto_verify(run_id, skip_llm=True)

    status = json.loads((run_dir / "08_stage_status.json").read_text(encoding="utf-8"))
    assert status["stage8_status"] == "auto_verification_failed"
    assert status["auto_verification_completed"] is False
    assert status["auto_verification_pending"] is True
    assert "No parser produced text" in status["last_verification_error"]

