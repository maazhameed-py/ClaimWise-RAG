import pytest
from claimwise_common.chunk import ChunkPayload
from ingestion_worker.chunking import split
from ingestion_worker.parsing import Block, Page


class WordTokenizer:
    """One token per word; ids index into a shared vocabulary."""

    def __init__(self) -> None:
        self.vocab: list[str] = []

    def encode(self, text: str) -> list[int]:
        ids = []
        for word in text.split():
            self.vocab.append(word)
            ids.append(len(self.vocab) - 1)
        return ids

    def decode(self, tokens: list[int]) -> str:
        return " ".join(self.vocab[t] for t in tokens)


def words(prefix: str, n: int) -> str:
    return " ".join(f"{prefix}{i}" for i in range(n))


def page(number: int, *blocks: tuple[str, bool]) -> Page:
    return Page(number, [Block(t, h) for t, h in blocks], ocr=False, unreadable=False)


def test_windows_overlap_and_stay_inside_a_section() -> None:
    pages = [
        page(1, ("Exclusions", True), (words("e", 25), False)),
        page(2, ("Claims", True), (words("c", 5), False)),
    ]
    chunks = split(pages, WordTokenizer(), size=10, overlap_pct=20)

    assert [(c.section, c.text.split()[0], len(c.text.split())) for c in chunks] == [
        ("Exclusions", "e0", 10),
        ("Exclusions", "e8", 10),
        ("Exclusions", "e16", 9),
        ("Claims", "c0", 5),
    ]
    assert [c.chunk_index for c in chunks] == [0, 1, 2, 3]


def test_section_spanning_pages_keeps_the_start_page_of_each_chunk() -> None:
    pages = [page(3, ("Conditions", True), (words("a", 6), False)), page(4, (words("b", 6), False))]
    chunks = split(pages, WordTokenizer(), size=6, overlap_pct=0)
    assert [(c.page, c.text.split()[0]) for c in chunks] == [(3, "a0"), (4, "b0")]


def test_text_before_first_heading_and_empty_sections() -> None:
    pages = [
        page(
            1,
            ("Whereas the insured", False),
            ("Definition", True),
            ("Accident", True),
            ("sudden event", False),
        )
    ]
    chunks = split(pages, WordTokenizer(), size=50, overlap_pct=10)
    assert [(c.section, c.text) for c in chunks] == [
        (None, "Whereas the insured"),
        ("Accident", "sudden event"),
    ]


def test_chunks_below_min_tokens_are_dropped() -> None:
    pages = [page(1, ("SESSSS", True), ("EEE", False), ("Claims", True), (words("c", 8), False))]
    chunks = split(pages, WordTokenizer(), size=50, overlap_pct=10, min_tokens=5)
    assert [(c.section, c.chunk_index) for c in chunks] == [("Claims", 0)]


@pytest.mark.parametrize("overlap_pct", [0, 10, 20])
def test_every_token_is_covered(overlap_pct: int) -> None:
    pages = [page(1, ("S", True), (words("w", 103), False))]
    chunks = split(pages, WordTokenizer(), size=16, overlap_pct=overlap_pct)
    seen = {w for c in chunks for w in c.text.split()}
    assert seen == {f"w{i}" for i in range(103)}


def test_chunks_fit_the_shared_payload_schema() -> None:
    [chunk] = split([page(7, ("Exclusions", True), ("war risks", False))], WordTokenizer(), 512, 10)
    payload = ChunkPayload(
        doc_id="motor", doc_hash="abc", doc_version=1, policy_type="motor", **vars(chunk)
    )
    assert payload.model_dump()["section"] == "Exclusions"
    assert payload.page == 7
