"""PDF to cleaned pages of heading and paragraph blocks, with OCR for pages without a text layer."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf

from ingestion_worker.settings import Settings

BULLETS = re.compile(r"[·•●▪]")
EDGE_LINES = 2  # lines checked at the top and bottom of each page for running headers/footers
HEADING_MAX_CHARS = 80
HEADING_MAX_WORDS = 12
SPACE_GAP = 0.15  # horizontal gap between spans, as a fraction of font size, that reads as a space


@dataclass(frozen=True)
class Line:
    text: str
    bold: bool


@dataclass(frozen=True)
class Block:
    text: str
    heading: bool


@dataclass(frozen=True)
class Page:
    number: int
    blocks: list[Block]
    ocr: bool
    unreadable: bool


def parse_pdf(path: Path, settings: Settings) -> list[Page]:
    raw: list[tuple[list[list[Line]], bool]] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            blocks = text_blocks(page.get_text("dict"))
            ocr = settings.ocr_enabled and char_count(blocks) < settings.min_page_chars
            if ocr:
                blocks = ocr_blocks(page, settings.ocr_language, settings.ocr_dpi)
            raw.append((blocks, ocr))

    repeated = repeated_edge_lines([blocks for blocks, _ in raw])
    boilerplate = re.compile(settings.boilerplate_pattern, re.IGNORECASE)
    pages = []
    for number, (blocks, ocr) in enumerate(raw, start=1):
        kept = [
            [
                ln
                for ln in block
                if edge_key(ln.text) not in repeated and not boilerplate.search(ln.text)
            ]
            for block in blocks
        ]
        out = to_blocks(kept)
        unreadable = sum(len(b.text) for b in out) < settings.min_page_chars
        pages.append(Page(number, out, ocr, unreadable))
    return pages


def ocr_blocks(page: Any, language: str, dpi: int) -> list[list[Line]]:
    textpage = page.get_textpage_ocr(language=language, dpi=dpi, full=True)
    return text_blocks(page.get_text("dict", textpage=textpage))


def text_blocks(page_dict: dict[str, Any]) -> list[list[Line]]:
    blocks = []
    for block in page_dict["blocks"]:
        lines = []
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            text = " ".join(BULLETS.sub(" ", join_spans(spans)).split())
            if text:
                bold_chars = sum(
                    len(s["text"]) for s in spans if s["flags"] & 16 or "Bold" in s["font"]
                )
                lines.append(Line(text, bold_chars * 2 > sum(len(s["text"]) for s in spans)))
        if lines:
            blocks.append(lines)
    return blocks


def join_spans(spans: list[dict[str, Any]]) -> str:
    """OCR gives one span per word with no spaces, so a visible gap between spans becomes a space;
    spans that touch (a font change mid-word in a text PDF) are joined directly."""
    text = ""
    prev_x1: float | None = None
    for span in spans:
        gap = span["bbox"][0] - prev_x1 if prev_x1 is not None else 0.0
        if text and not text[-1].isspace() and gap > SPACE_GAP * span["size"]:
            text += " "
        text += span["text"]
        prev_x1 = span["bbox"][2]
    return text


def char_count(blocks: list[list[Line]]) -> int:
    return sum(len(ln.text) for block in blocks for ln in block)


def edge_key(text: str) -> str:
    """Page numbers differ per page, so digits are ignored when matching running headers/footers."""
    return re.sub(r"\d+", "#", text.lower())


def repeated_edge_lines(pages: list[list[list[Line]]]) -> set[str]:
    counts: Counter[str] = Counter()
    for blocks in pages:
        lines = [ln.text for block in blocks for ln in block]
        counts.update({edge_key(t) for t in lines[:EDGE_LINES] + lines[-EDGE_LINES:]})
    threshold = max(3, math.ceil(len(pages) / 2))
    return {key for key, n in counts.items() if n >= threshold}


def is_heading(line: Line) -> bool:
    """Bold short lines in text PDFs ("Exclusions:"); UPPERCASE short lines in OCR'd scans."""
    text = line.text.rstrip(":").strip()
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 3 or len(text) > HEADING_MAX_CHARS or len(text.split()) > HEADING_MAX_WORDS:
        return False
    uppercase = sum(c.isupper() for c in letters) >= 0.8 * len(letters)
    return line.bold or uppercase


def to_blocks(blocks: list[list[Line]]) -> list[Block]:
    """Join a block's body lines into one paragraph (OCR splits justified text into word-lines)."""
    out: list[Block] = []
    for lines in blocks:
        paragraph: list[str] = []
        for line in lines:
            if is_heading(line):
                if paragraph:
                    out.append(Block(" ".join(paragraph), heading=False))
                    paragraph = []
                out.append(Block(line.text.rstrip(":").strip(), heading=True))
            else:
                paragraph.append(line.text)
        if paragraph:
            out.append(Block(" ".join(paragraph), heading=False))
    return out
