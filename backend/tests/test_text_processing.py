"""Юнит-тесты извлечения текста (TXT/DOCX/PDF), нормализации и разбиения на чанки."""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document as DocxDocument
from reportlab.pdfgen import canvas

from app.services.text_processing import (
    TextSection,
    build_embedding_text,
    chunk_sections,
    extract_docx,
    extract_pdf,
    extract_txt,
    normalize_text,
)


def test_normalize_text_removes_artifacts() -> None:
    raw = "  Первая строка  \r\n\r\n\r\n\r\nВторая\xa0строка\x00  \r\n"
    assert normalize_text(raw) == "Первая строка\n\nВторая строка"


def test_extract_txt_supports_utf8_bom_and_cp1251(tmp_path: Path) -> None:
    utf8_path = tmp_path / "utf8.txt"
    utf8_path.write_bytes("\ufeffОтпуск — 28 дней".encode("utf-8"))
    sections, pages = extract_txt(utf8_path)
    assert pages is None
    assert [s.text for s in sections] == ["Отпуск — 28 дней"]

    cp1251_path = tmp_path / "cp1251.txt"
    cp1251_path.write_bytes("Отпуск — 28 дней".encode("cp1251"))
    sections_cp, _ = extract_txt(cp1251_path)
    assert [s.text for s in sections_cp] == ["Отпуск — 28 дней"]


def test_extract_docx_keeps_headings_and_tables(tmp_path: Path) -> None:
    path = tmp_path / "policy.docx"
    doc = DocxDocument()
    doc.add_heading("Регламент отпусков", level=1)
    doc.add_paragraph("Ежегодный отпуск составляет 28 календарных дней.")
    doc.add_heading("Таблица сроков", level=2)
    doc.add_paragraph("Заявление подаётся за 14 дней.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Этап"
    table.cell(0, 1).text = "Срок"
    table.cell(1, 0).text = "Согласование"
    table.cell(1, 1).text = "3 дня"
    doc.save(path)

    sections, pages = extract_docx(path)
    assert pages is None
    assert len(sections) == 2
    assert sections[0].section_title == "Регламент отпусков"
    assert "28 календарных дней" in sections[0].text
    assert sections[1].section_title == "Таблица сроков"
    assert "Заявление подаётся за 14 дней." in sections[1].text
    assert "Согласование | 3 дня" in sections[1].text


def test_extract_pdf_splits_pages(tmp_path: Path) -> None:
    path = tmp_path / "guide.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 720, "Office guide page one")
    pdf.showPage()
    pdf.drawString(72, 720, "Guest pass page two")
    pdf.showPage()
    pdf.save()

    sections, pages = extract_pdf(path)
    assert pages == 2
    assert [s.page_number for s in sections] == [1, 2]
    assert "Office guide page one" in sections[0].text
    assert "Guest pass page two" in sections[1].text


def test_chunk_sections_respects_size_and_overlap() -> None:
    paragraphs = [f"Абзац {i}. " + ("Текст регламента для проверки разбиения. " * 10) for i in range(4)]
    section = TextSection(text="\n\n".join(paragraphs), page_number=1, section_title="Раздел 1")
    drafts = chunk_sections([section], chunk_size=700, chunk_overlap=120)

    assert len(drafts) >= 2
    assert all(len(d.content) <= 700 for d in drafts)
    assert all(d.page_number == 1 and d.section_title == "Раздел 1" for d in drafts)
    # Пересечение: начало следующего чанка взято из конца предыдущего.
    overlap_probe = drafts[1].content[:40]
    assert overlap_probe in drafts[0].content


def test_chunk_sections_keeps_pages_separate() -> None:
    sections = [
        TextSection(text="Первая страница с достаточным количеством текста.", page_number=1),
        TextSection(text="Вторая страница с достаточным количеством текста.", page_number=2),
    ]
    drafts = chunk_sections(sections, chunk_size=1200, chunk_overlap=100)

    assert len(drafts) == 2
    assert drafts[0].page_number == 1 and "Вторая страница" not in drafts[0].content
    assert drafts[1].page_number == 2 and "Первая страница" not in drafts[1].content


def test_chunk_sections_skips_short_and_validates_size() -> None:
    assert chunk_sections([TextSection(text="Коротко")]) == []
    with pytest.raises(ValueError):
        chunk_sections([TextSection(text="Длинный текст " * 50)], chunk_size=100)


def test_chunk_sections_splits_long_paragraph() -> None:
    long_paragraph = " ".join(
        f"Предложение номер {i} описывает порядок согласования заявки." for i in range(1, 80)
    )
    drafts = chunk_sections([TextSection(text=long_paragraph)], chunk_size=600, chunk_overlap=80)

    assert len(drafts) >= 3
    assert all(len(d.content) <= 600 for d in drafts)
    assert all(d.content.strip() for d in drafts)
    assert "Предложение номер 1" in drafts[0].content


def test_chunk_sections_hard_splits_unbroken_text() -> None:
    drafts = chunk_sections([TextSection(text="а" * 1300)], chunk_size=400, chunk_overlap=0)
    assert [len(d.content) for d in drafts] == [400, 400, 400, 100]


def test_build_embedding_text_includes_title_and_section() -> None:
    from app.services.text_processing import ChunkDraft

    draft = ChunkDraft(content="Текст фрагмента", page_number=2, section_title="Оплата труда")
    text = build_embedding_text(draft, "Положение об оплате труда")
    assert text.startswith("Документ: Положение об оплате труда")
    assert "Раздел: Оплата труда" in text
    assert text.endswith("Текст фрагмента")
