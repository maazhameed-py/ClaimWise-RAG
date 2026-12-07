from pathlib import Path
from typing import Any

import pymupdf
import pytest
from ingestion_worker import parsing
from ingestion_worker.parsing import Block, Line, parse_pdf
from ingestion_worker.settings import Settings

BODY = "The Company will pay for loss or damage to the insured vehicle caused by flood."
HEADINGS = ["SECTION 1 - LOSS OR DAMAGE", "GENERAL EXCEPTIONS", "CONDITIONS"]


def write_sample(path: Path, blank_page: bool = False) -> None:
    """Three pages: running header/footer, watermark, bullet, uppercase and bold headings."""
    doc = pymupdf.open()
    for n, heading in enumerate(HEADINGS, start=1):
        page = doc.new_page()
        page.insert_text((72, 40), "UBL Insurers Private Car Policy", fontsize=9)
        page.insert_text((72, 100), heading, fontsize=11)
        page.insert_text((72, 120), BODY, fontsize=10)
        page.insert_text((72, 140), " Covered while parked.", fontsize=10)
        page.insert_text((72, 170), "Exclusions:", fontname="hebo", fontsize=10)
        page.insert_text((72, 190), f"War and nuclear risks on page {n}.", fontsize=10)
        page.insert_text(
            (72, 220), "This PDF document was edited with Icecream PDF Editor.", fontsize=8
        )
        page.insert_text((72, 800), f"Page {n} of 3", fontsize=8)
    if blank_page:
        doc.new_page()
    doc.save(path)


@pytest.fixture
def settings() -> Settings:
    return Settings(ocr_enabled=False)


def texts(blocks: list[Block]) -> list[tuple[str, bool]]:
    return [(b.text, b.heading) for b in blocks]


def test_text_pdf_yields_headings_and_clean_paragraphs(tmp_path: Path, settings: Settings) -> None:
    write_sample(tmp_path / "s.pdf")
    pages = parse_pdf(tmp_path / "s.pdf", settings)

    assert [p.number for p in pages] == [1, 2, 3]
    assert texts(pages[1].blocks) == [
        ("GENERAL EXCEPTIONS", True),
        (BODY, False),
        ("Covered while parked.", False),
        ("Exclusions", True),
        ("War and nuclear risks on page 2.", False),
    ]
    assert not any(p.ocr or p.unreadable for p in pages)


def test_page_without_text_is_flagged_when_ocr_is_off(tmp_path: Path, settings: Settings) -> None:
    write_sample(tmp_path / "s.pdf", blank_page=True)
    last = parse_pdf(tmp_path / "s.pdf", settings)[-1]
    assert last.unreadable and not last.ocr and last.blocks == []


def test_page_without_text_is_ocrd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []

    def fake_ocr(_: Any, language: str, dpi: int) -> list[list[Line]]:
        calls.append((language, dpi))
        words = "the insured confirms the premium has been paid in full".split()
        return [[Line("PREMIUM PAYMENT CLAUSE", bold=False)], [Line(w, bold=False) for w in words]]

    monkeypatch.setattr(parsing, "ocr_blocks", fake_ocr)
    write_sample(tmp_path / "s.pdf", blank_page=True)
    last = parse_pdf(tmp_path / "s.pdf", Settings(ocr_dpi=200))[-1]

    assert calls == [("eng", 200)]
    assert last.ocr and not last.unreadable
    assert texts(last.blocks) == [
        ("PREMIUM PAYMENT CLAUSE", True),
        ("the insured confirms the premium has been paid in full", False),
    ]


def span(text: str, x0: float, x1: float) -> dict[str, Any]:
    return {"text": text, "bbox": (x0, 0, x1, 10), "size": 10.0, "flags": 0, "font": "Helvetica"}


def test_ocr_word_spans_get_spaces_but_touching_spans_do_not() -> None:
    ocr_words = [span("the", 0, 15), span("arbitration", 18, 60), span("of", 63, 72)]
    font_change = [span("Defin", 0, 25), span("ition", 25, 45)]
    assert parsing.join_spans(ocr_words) == "the arbitration of"
    assert parsing.join_spans(font_change) == "Definition"


@pytest.mark.parametrize(
    ("line", "heading"),
    [
        (Line("Geographical coverage:", bold=True), True),
        (Line("SECTION 2 - LIABILITY TO THIRD PARTIES", bold=False), True),
        (Line("Private Car Policy", bold=False), False),
        (Line("4.", bold=True), False),
        (Line("A" * 30 + " " + "B" * 60, bold=True), False),
    ],
)
def test_heading_rules(line: Line, heading: bool) -> None:
    assert parsing.is_heading(line) is heading
