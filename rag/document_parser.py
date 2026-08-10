"""
Document parser: extracts text from PDF, XLSX, CSV, MD, TXT files.

Preserves page numbers, section info, and table data.
Marks pages without extractable text as requires_ocr=true.
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from rag.models import ParsedDocument, Chunk


def parse_document(source_id: str, filepath: str,
                   original_filename: str = "") -> tuple[ParsedDocument, list[Chunk]]:
    """Parse a document and return structured chunks.

    Args:
        source_id: Unique source identifier.
        filepath: Path to the document file.
        original_filename: Original filename for metadata.

    Returns:
        (ParsedDocument, list[Chunk])
    """
    ext = Path(filepath).suffix.lower()
    if not original_filename:
        original_filename = Path(filepath).name

    if ext == ".pdf":
        return _parse_pdf(source_id, filepath, original_filename)
    elif ext in (".xlsx", ".xlsm"):
        return _parse_xlsx(source_id, filepath, original_filename)
    elif ext == ".csv":
        return _parse_csv(source_id, filepath, original_filename)
    elif ext in (".md", ".txt"):
        return _parse_text(source_id, filepath, original_filename, ext)
    else:
        doc = ParsedDocument(
            source_id=source_id,
            original_filename=original_filename,
            stored_path=filepath,
            file_type=ext,
            extraction_quality="failed",
        )
        return doc, []


# ── PDF Parsing (PyMuPDF primary, pdfplumber/pypdf fallback) ──

def _parse_pdf(source_id: str, filepath: str,
               filename: str) -> tuple[ParsedDocument, list[Chunk]]:
    """Parse PDF with the first available backend.

    Stage 8 already supports ``pypdf`` when extracting evidence.  The RAG
    parser used to support only PyMuPDF/pdfplumber and silently returned no
    chunks when those optional packages were absent.  That produced the
    misleading state "831 extracted, 0 RAG chunks".  Keep the backends
    independent and record every failed attempt so an empty parse can never
    look successful.
    """
    chunks = []
    total_pages = 0
    requires_ocr = False
    quality = "ok"
    errors: list[str] = []

    # Try PyMuPDF first
    try:
        import fitz
        with fitz.open(filepath) as pdf:
            total_pages = len(pdf)
            for page_num in range(total_pages):
                text = pdf[page_num].get_text("text").strip()
                if not text:
                    text = _try_pdfplumber_page(filepath, page_num)
                if not text:
                    requires_ocr = True
                    quality = "partial"
                    continue
                chunks.append(_page_chunk(source_id, page_num + 1, text))
    except Exception as exc:
        errors.append(f"PyMuPDF: {type(exc).__name__}: {exc}")

    # A backend can be installed but still fail on a particular document.
    # Continue to the next backend whenever it produced no usable chunks.
    if not chunks:
        try:
            import pdfplumber
            with pdfplumber.open(filepath) as pdf:
                total_pages = len(pdf.pages)
                for page_num, page in enumerate(pdf.pages):
                    text = (page.extract_text() or "").strip()
                    if not text:
                        requires_ocr = True
                        quality = "partial"
                        continue
                    chunks.append(_page_chunk(source_id, page_num + 1, text))
        except Exception as exc:
            errors.append(f"pdfplumber: {type(exc).__name__}: {exc}")

    if not chunks:
        try:
            from pypdf import PdfReader
            reader = PdfReader(filepath)
            total_pages = len(reader.pages)
            for page_num, page in enumerate(reader.pages):
                text = (page.extract_text() or "").strip()
                if not text:
                    requires_ocr = True
                    quality = "partial"
                    continue
                chunks.append(_page_chunk(source_id, page_num + 1, text))
        except Exception as exc:
            errors.append(f"pypdf: {type(exc).__name__}: {exc}")

    if not chunks:
        quality = "failed"
        if not errors:
            errors.append("No PDF parser produced extractable text")

    doc = ParsedDocument(
        source_id=source_id,
        original_filename=filename,
        stored_path=filepath,
        file_type="pdf",
        total_pages=total_pages,
        requires_ocr=requires_ocr,
        extraction_quality=quality,
        extraction_errors=errors,
    )

    return doc, chunks


def _page_chunk(source_id: str, page_number: int, text: str) -> Chunk:
    return Chunk(
        chunk_id=f"{source_id}-p{page_number}",
        source_id=source_id,
        page_start=page_number,
        page_end=page_number,
        text=text.strip(),
        extraction_quality="ok",
    )


def _try_pdfplumber_page(filepath: str, page_num: int) -> str:
    """Try pdfplumber for a single page. Returns text or empty string."""
    try:
        import pdfplumber
        with pdfplumber.open(filepath) as pdf:
            if page_num < len(pdf.pages):
                return pdf.pages[page_num].extract_text() or ""
    except Exception:
        pass
    return ""


# ── XLSX Parsing ──

def _parse_xlsx(source_id: str, filepath: str,
                filename: str) -> tuple[ParsedDocument, list[Chunk]]:
    """Parse XLSX into structured chunks, one per sheet."""
    chunks = []
    total_rows = 0
    quality = "ok"

    try:
        import openpyxl
        wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                continue

            total_rows += len(rows)
            # Build structured text from rows
            lines = [f"Sheet: {sheet_name}"]
            for i, row in enumerate(rows):
                row_text = " | ".join(str(c) if c is not None else "" for c in row)
                if row_text.strip():
                    lines.append(f"  [{i + 1}] {row_text}")

            text = "\n".join(lines)
            chunks.append(Chunk(
                chunk_id=f"{source_id}-xlsx-{sheet_name}",
                source_id=source_id,
                page_start=0,
                page_end=0,
                section_title=sheet_name,
                text=text,
                metadata={"sheet": sheet_name, "rows": len(rows)},
            ))
        wb.close()
    except Exception:
        quality = "failed"

    doc = ParsedDocument(
        source_id=source_id,
        original_filename=filename,
        stored_path=filepath,
        file_type="xlsx",
        total_rows=total_rows,
        extraction_quality=quality,
    )
    return doc, chunks


# ── CSV Parsing ──

def _parse_csv(source_id: str, filepath: str,
               filename: str) -> tuple[ParsedDocument, list[Chunk]]:
    """Parse CSV into a single chunk."""
    chunks = []
    total_rows = 0

    try:
        with open(filepath, "r", encoding="utf-8-sig", errors="replace") as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        total_rows = len(rows)
        if rows:
            lines = [f"CSV: {filename}"]
            for i, row in enumerate(rows):
                row_text = " | ".join(f"{k}: {v}" for k, v in row.items() if v)
                lines.append(f"  [{i + 1}] {row_text}")
            text = "\n".join(lines)
            chunks.append(Chunk(
                chunk_id=f"{source_id}-csv",
                source_id=source_id,
                page_start=0,
                page_end=0,
                text=text,
            ))
    except Exception:
        pass

    doc = ParsedDocument(
        source_id=source_id,
        original_filename=filename,
        stored_path=filepath,
        file_type="csv",
        total_rows=total_rows,
    )
    return doc, chunks


# ── Text/MD Parsing ──

def _parse_text(source_id: str, filepath: str, filename: str,
                ext: str) -> tuple[ParsedDocument, list[Chunk]]:
    """Parse MD/TXT into chunks by headers."""
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception:
        doc = ParsedDocument(
            source_id=source_id, original_filename=filename,
            stored_path=filepath, file_type=ext, extraction_quality="failed",
        )
        return doc, []

    chunks = [Chunk(
        chunk_id=f"{source_id}-text",
        source_id=source_id,
        page_start=0,
        page_end=0,
        text=text,
    )]

    doc = ParsedDocument(
        source_id=source_id,
        original_filename=filename,
        stored_path=filepath,
        file_type=ext,
    )
    return doc, chunks
