"""Token-window chunks that never cross a detected section boundary."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

from ingestion_worker.parsing import Page


class Tokenizer(Protocol):
    def encode(self, text: str) -> list[int]: ...

    def decode(self, tokens: list[int]) -> str: ...


@dataclass(frozen=True)
class TextChunk:
    page: int
    section: str | None
    chunk_index: int
    text: str


def sections(
    pages: list[Page], tokenizer: Tokenizer
) -> Iterator[tuple[str | None, list[int], list[int]]]:
    """Yield (section, tokens, page of each token); text before the first heading has no section.

    Heading text stays in the section's tokens so it is embedded too: short bold lines in the
    wordings are often content ("limited to US$ 2,500"), not just titles. Consecutive headings
    accumulate into the next section, and trailing headings are still emitted.
    """
    section: str | None = None
    tokens: list[int] = []
    token_pages: list[int] = []
    has_body = False
    for page in pages:
        for block in page.blocks:
            if block.heading and has_body:
                yield section, tokens, token_pages
                tokens, token_pages, has_body = [], [], False
            if block.heading:
                section = block.text
            else:
                has_body = True
            ids = tokenizer.encode(block.text + "\n")
            tokens += ids
            token_pages += [page.number] * len(ids)
    if tokens:
        yield section, tokens, token_pages


def split(
    pages: list[Page], tokenizer: Tokenizer, size: int, overlap_pct: int, min_tokens: int = 1
) -> list[TextChunk]:
    """Chunks under min_tokens are dropped: in OCR'd scans they are stamp and logo noise."""
    step = size - size * overlap_pct // 100
    chunks: list[TextChunk] = []
    for section, tokens, token_pages in sections(pages, tokenizer):
        for start in range(0, len(tokens), step):
            window = tokens[start : start + size]
            text = tokenizer.decode(window).strip()
            if text and len(window) >= min_tokens:
                chunks.append(TextChunk(token_pages[start], section, len(chunks), text))
            if start + size >= len(tokens):
                break
    return chunks
