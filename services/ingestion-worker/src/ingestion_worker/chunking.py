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
    """Yield (section, tokens, page of each token); text before the first heading has no section."""
    section: str | None = None
    tokens: list[int] = []
    token_pages: list[int] = []
    for page in pages:
        for block in page.blocks:
            if block.heading:
                if tokens:
                    yield section, tokens, token_pages
                section, tokens, token_pages = block.text, [], []
            else:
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
