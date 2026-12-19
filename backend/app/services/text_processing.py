"""Извлечение текста из PDF/DOCX/TXT и разбиение на чанки для индексации."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from docx import Document as DocxDocument
from docx.document import Document as DocxDocumentType
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader


@dataclass(slots=True)
class TextSection:
    text: str
    page_number: int | None = None
    section_title: str | None = None


@dataclass(slots=True)
class ChunkDraft:
    content: str
    page_number: int | None = None
    section_title: str | None = None


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
_MULTI_NEWLINE = re.compile(r"\n{3,}")
_TRAILING_SPACES = re.compile(r"[ \t]+\n")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _clean_inline(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def normalize_text(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    text = _TRAILING_SPACES.sub("\n", text)
    text = _MULTI_NEWLINE.sub("\n\n", text)
    return text.strip()


def _join_pdf_lines(text: str) -> str:
    """Склеивает переносы строк внутри абзацев, сохраняя пустые строки как границы абзацев."""
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    paragraphs: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        lines = [_clean_inline(line) for line in block.split("\n")]
        joined = " ".join(line for line in lines if line)
        if joined:
            paragraphs.append(joined)
    return "\n\n".join(paragraphs)


def _decode_txt(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1251", "koi8-r"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extract_txt(path: Path) -> tuple[list[TextSection], int | None]:
    text = normalize_text(_decode_txt(path.read_bytes()))
    if not text:
        return [], None
    return [TextSection(text=text, page_number=None, section_title=None)], None


def extract_pdf(path: Path) -> tuple[list[TextSection], int | None]:
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            if not reader.decrypt(""):
                raise ValueError("PDF защищён паролем — загрузите PDF без пароля")
        except ValueError:
            raise
        except Exception as exc:  # pypdf raises разные исключения при неверном пароле
            raise ValueError("PDF защищён паролем — загрузите PDF без пароля") from exc
    sections: list[TextSection] = []
    for index, page in enumerate(reader.pages, start=1):
        raw = page.extract_text() or ""
        cleaned = _join_pdf_lines(raw)
        if cleaned:
            sections.append(TextSection(text=cleaned, page_number=index, section_title=None))
    return sections, len(reader.pages)


def _iter_docx_blocks(doc: DocxDocumentType) -> Iterator[Paragraph | Table]:
    body = doc.element.body
    for child in body.iterchildren():
        tag = str(child.tag)
        if tag.endswith("}p"):
            yield Paragraph(child, doc)
        elif tag.endswith("}tbl"):
            yield Table(child, doc)


def extract_docx(path: Path) -> tuple[list[TextSection], int | None]:
    doc = DocxDocument(str(path))
    sections: list[TextSection] = []
    buffer: list[str] = []
    current_heading: str | None = None

    def flush() -> None:
        nonlocal buffer
        text = normalize_text("\n\n".join(buffer))
        if text:
            sections.append(TextSection(text=text, page_number=None, section_title=current_heading))
        buffer = []

    for block in _iter_docx_blocks(doc):
        if isinstance(block, Paragraph):
            text = _clean_inline(block.text)
            if not text:
                continue
            style_name = (block.style.name or "").strip().lower() if block.style is not None else ""
            is_title = style_name in {"title", "название"}
            is_heading = is_title or style_name.startswith("heading") or style_name.startswith("заголовок")
            if is_heading:
                flush()
                current_heading = None if is_title else text[:255]
            else:
                buffer.append(text)
        elif isinstance(block, Table):
            rows: list[str] = []
            for row in block.rows:
                cells: list[str] = []
                previous: str | None = None
                for cell in row.cells:
                    value = _clean_inline(cell.text)
                    # Объединённые ячейки python-docx возвращает несколько раз подряд.
                    if value != previous:
                        cells.append(value)
                    previous = value
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                buffer.append("\n".join(rows))
    flush()
    return sections, None


def extract_sections(path: Path, file_ext: str) -> tuple[list[TextSection], int | None]:
    """Возвращает текстовые секции документа и количество страниц (если применимо)."""
    ext = file_ext.lower()
    if ext == ".txt":
        return extract_txt(path)
    if ext == ".pdf":
        return extract_pdf(path)
    if ext == ".docx":
        return extract_docx(path)
    raise ValueError(f"Неподдерживаемый формат файла: {ext}")


def _hard_split(text: str, limit: int) -> list[str]:
    pieces: list[str] = []
    remaining = text.strip()
    while len(remaining) > limit:
        cut = remaining.rfind(" ", 0, limit + 1)
        if cut < limit // 2:
            cut = limit
        piece = remaining[:cut].strip()
        if piece:
            pieces.append(piece)
        remaining = remaining[cut:].strip()
    if remaining:
        pieces.append(remaining)
    return pieces


def _split_long_paragraph(paragraph: str, limit: int) -> list[str]:
    atoms: list[str] = []
    for sentence in _SENTENCE_SPLIT.split(paragraph):
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) <= limit:
            atoms.append(sentence)
        else:
            atoms.extend(_hard_split(sentence, limit))
    return atoms


def chunk_sections(
    sections: list[TextSection],
    chunk_size: int = 1200,
    chunk_overlap: int = 180,
    min_chunk_chars: int = 15,
) -> list[ChunkDraft]:
    """Разбивает секции на пересекающиеся чанки, не смешивая страницы и разделы."""
    if chunk_size < 200:
        raise ValueError("chunk_size должен быть не меньше 200 символов")
    chunk_overlap = max(0, min(chunk_overlap, chunk_size // 2))
    drafts: list[ChunkDraft] = []

    for section in sections:
        text = normalize_text(section.text)
        if not text:
            continue
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        atoms: list[str] = []
        for paragraph in paragraphs:
            if len(paragraph) <= chunk_size:
                atoms.append(paragraph)
            else:
                atoms.extend(_split_long_paragraph(paragraph, chunk_size))

        pieces: list[str] = []
        current = ""
        for atom in atoms:
            if not atom:
                continue
            if not current:
                current = atom
                continue
            candidate = f"{current}\n\n{atom}"
            if len(candidate) <= chunk_size:
                current = candidate
                continue

            pieces.append(current)
            overlap_text = ""
            if chunk_overlap > 0:
                tail = current[-chunk_overlap:]
                whitespace = re.search(r"\s", tail)
                overlap_text = tail[whitespace.end() :].strip() if whitespace else tail.strip()
            if overlap_text and len(overlap_text) + 2 + len(atom) <= chunk_size:
                current = f"{overlap_text}\n\n{atom}"
            else:
                current = atom
        if current:
            pieces.append(current)

        # Склеиваем слишком маленькие хвостовые фрагменты с предыдущим чанком.
        merged: list[str] = []
        for piece in (p.strip() for p in pieces):
            if len(piece) < 40 and merged and len(merged[-1]) + 2 + len(piece) <= chunk_size:
                merged[-1] = f"{merged[-1]}\n\n{piece}"
            else:
                merged.append(piece)

        for piece in merged:
            if len(piece) < min_chunk_chars:
                continue
            drafts.append(
                ChunkDraft(
                    content=piece,
                    page_number=section.page_number,
                    section_title=section.section_title,
                )
            )
    return drafts


def build_embedding_text(draft: ChunkDraft, document_title: str) -> str:
    """Текст, который векторизуется: контекст документа + содержимое чанка."""
    parts = [f"Документ: {document_title}"]
    if draft.section_title:
        parts.append(f"Раздел: {draft.section_title}")
    parts.append(draft.content)
    return "\n".join(parts)


def summarize_document(sections: list[TextSection]) -> dict[str, Any]:
    """Небольшая сводка для логов/отладки."""
    chars = sum(len(section.text) for section in sections)
    return {"sections": len(sections), "chars": chars}
