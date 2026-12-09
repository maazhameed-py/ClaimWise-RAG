"""One job: check the file, skip duplicates, parse, chunk, embed and upsert to Qdrant."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from qdrant_client import QdrantClient

from ingestion_worker.chunking import Tokenizer, split
from ingestion_worker.indexing import (
    DenseEmbedder,
    SparseModel,
    build_points,
    is_indexed,
)
from ingestion_worker.parsing import parse_pdf
from ingestion_worker.settings import Settings

# Same words query-api uses to detect a policy type in a question.
POLICY_TYPE_WORDS = {
    "personal_accident": r"personal[-_ ]accident",
    "motor": r"motor|car|vehicle",
    "home": r"home|house",
    "travel": r"travel|trip|flight",
}


class BadInput(Exception):
    """The file itself is unusable (corrupt, empty, encrypted, no text); retrying cannot help."""


@dataclass(frozen=True)
class Indexer:
    settings: Settings
    qdrant: QdrantClient
    embedder: DenseEmbedder
    sparse: SparseModel
    tokenizer: Tokenizer


@dataclass(frozen=True)
class Outcome:
    status: str  # "done" or "duplicate_skipped"
    chunks: int


def infer_policy_type(name: str) -> str:
    for policy_type, words in POLICY_TYPE_WORDS.items():
        if re.search(words, name, re.IGNORECASE):
            return policy_type
    return "other"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def check_pdf(path: Path) -> None:
    """Raise BadInput for a file that is not a readable, unencrypted PDF with pages."""
    if path.stat().st_size == 0:
        raise BadInput("empty file")
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                raise BadInput("password-protected PDF")
            if doc.page_count == 0:
                raise BadInput("PDF has no pages")
    except BadInput:
        raise
    except Exception as exc:  # pymupdf raises FileDataError, RuntimeError or ValueError
        raise BadInput(f"not a readable PDF: {exc}") from exc


def index_pdf(path: Path, doc_id: str, policy_type: str, ix: Indexer) -> Outcome:
    check_pdf(path)
    doc_hash = sha256_of(path)
    if is_indexed(ix.qdrant, ix.settings.qdrant_collection, doc_hash):
        return Outcome("duplicate_skipped", 0)

    s = ix.settings
    try:
        pages = parse_pdf(path, s)
    except Exception as exc:
        raise BadInput(f"could not parse PDF: {exc}") from exc
    chunks = split(pages, ix.tokenizer, s.chunk_size, s.chunk_overlap_pct, s.min_chunk_tokens)
    if not chunks:
        raise BadInput("no extractable text (blank or unreadable scan)")

    texts = [c.text for c in chunks]
    dense = ix.embedder.embed(texts)
    sparse = list(ix.sparse.embed(texts))
    points = build_points(
        chunks, dense, sparse, doc_id, doc_hash, policy_type or infer_policy_type(doc_id)
    )
    # One upsert for the whole document: a crash can't leave a half-indexed file that the
    # duplicate check above would then skip forever.
    ix.qdrant.upsert(s.qdrant_collection, points=points, wait=True)
    return Outcome("done", len(chunks))
