"""
Structured chunker: splits document text into chunks by headers, paragraphs, and tables.

Each chunk preserves source_id, page range, section title, and extraction quality.
Avoids arbitrary character-count truncation.
"""
from __future__ import annotations

import hashlib
import re
from typing import Optional

from rag.models import Chunk


# Section header patterns for Chinese and English documents
SECTION_PATTERNS = [
    re.compile(r"^#+\s+(.+)$", re.MULTILINE),           # Markdown headers
    re.compile(r"^第[一二三四五六七八九十\d]+章\s*(.*)$", re.MULTILINE),  # Chinese chapters
    re.compile(r"^第[一二三四五六七八九十\d]+节\s*(.*)$", re.MULTILINE),  # Chinese sections
    re.compile(r"^[一二三四五六七八九十]、\s*(.*)$", re.MULTILINE),       # Chinese numbered
    re.compile(r"^\d+[\.\)、]\s+(.+)$", re.MULTILINE),   # Numbered sections
    re.compile(r"^（[一二三四五六七八九十\d]）\s*(.*)$", re.MULTILINE),   # Parenthesized
    re.compile(r"^[A-Z][A-Za-z\s]+$", re.MULTILINE),     # ALL CAPS TITLES
]

# Known section titles for market reports (Chinese)
KNOWN_SECTIONS = [
    "市场规模", "市场概况", "市场现状", "市场趋势", "竞争格局",
    "用户规模", "用户画像", "用户行为", "用户分析",
    "增长率", "CAGR", "市场份额",
    "政策", "监管", "法规", "经济环境", "社会环境", "技术趋势",
    "商业模式", "盈利模式", "收入结构",
    "产品定位", "核心功能", "竞争优势", "风险分析",
    "行业", "产业", "发展", "展望", "总结",
]


def chunk_document(chunks: list[Chunk]) -> list[Chunk]:
    """Re-chunk document pages into smaller, structured chunks.

    Splits by section headers within pages, then by paragraph boundaries
    for sections that are too large.
    """
    result = []

    for chunk in chunks:
        if chunk.extraction_quality == "failed":
            result.append(chunk)
            continue

        # Try to split by sections
        sections = _split_by_sections(chunk)
        if len(sections) > 1:
            for i, sec in enumerate(sections):
                sec.chunk_id = f"{chunk.chunk_id}-s{i}"
                sec.source_id = chunk.source_id
                sec.page_start = chunk.page_start
                sec.page_end = chunk.page_end
                result.append(sec)
        else:
            # Split long chunks by paragraph boundaries
            if len(chunk.text) > 3000:
                paras = _split_by_paragraphs(chunk)
                result.extend(paras)
            else:
                result.append(chunk)

    return result


def _split_by_sections(chunk: Chunk) -> list[Chunk]:
    """Split a chunk by section headers."""
    text = chunk.text
    sections = []
    last_pos = 0
    current_title = ""

    # Find all section boundaries
    boundaries = []
    for pattern in SECTION_PATTERNS:
        for m in pattern.finditer(text):
            pos = m.start()
            if pos > 0:  # Don't split at position 0
                boundaries.append((pos, m.group(1).strip()))

    # Check for known section keywords
    for kw in KNOWN_SECTIONS:
        for m in re.finditer(re.escape(kw), text):
            # Check if it looks like a header (at line start or after newline)
            pos = m.start()
            if pos == 0 or text[pos - 1] == "\n":
                # Only if not already captured
                if not any(abs(b[0] - pos) < 5 for b in boundaries):
                    boundaries.append((pos, kw))

    boundaries.sort()

    for pos, title in boundaries:
        if pos > last_pos:
            section_text = text[last_pos:pos].strip()
            if section_text:
                sections.append(Chunk(
                    chunk_id="",
                    source_id=chunk.source_id,
                    page_start=chunk.page_start,
                    page_end=chunk.page_end,
                    section_title=current_title,
                    text=section_text,
                    extraction_quality=chunk.extraction_quality,
                ))
        last_pos = pos
        current_title = title

    # Last section
    if last_pos < len(text):
        section_text = text[last_pos:].strip()
        if section_text:
            sections.append(Chunk(
                chunk_id="",
                source_id=chunk.source_id,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section_title=current_title,
                text=section_text,
                extraction_quality=chunk.extraction_quality,
            ))

    if not sections:
        sections.append(chunk)
    return sections


def _split_by_paragraphs(chunk: Chunk, max_chars: int = 2000) -> list[Chunk]:
    """Split a long chunk at paragraph boundaries."""
    text = chunk.text
    paragraphs = re.split(r"\n\s*\n", text)

    result = []
    current_text = ""
    current_start = 0

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue

        if len(current_text) + len(para) > max_chars and current_text:
            result.append(Chunk(
                chunk_id=f"{chunk.chunk_id}-p{len(result)}",
                source_id=chunk.source_id,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section_title=chunk.section_title,
                text=current_text.strip(),
                extraction_quality=chunk.extraction_quality,
            ))
            current_text = para
        else:
            if current_text:
                current_text += "\n\n" + para
            else:
                current_text = para

    if current_text.strip():
        result.append(Chunk(
            chunk_id=f"{chunk.chunk_id}-p{len(result)}",
            source_id=chunk.source_id,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            section_title=chunk.section_title,
            text=current_text.strip(),
            extraction_quality=chunk.extraction_quality,
        ))

    return result or [chunk]
