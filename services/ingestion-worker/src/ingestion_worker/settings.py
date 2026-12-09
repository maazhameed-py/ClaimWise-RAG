from pathlib import Path

from claimwise_common import ServiceSettings
from pydantic import Field

# Letterhead and editor watermark found in the UBL snapshot (see docs/DATASET.md).
DEFAULT_BOILERPLATE = (
    r"edited with Icecream PDF Editor|^Head Office|^UAN\b|^Fax\b|ublinsurers\.com|Jami Commercial"
)


class Settings(ServiceSettings):
    service_name: str = "ingestion-worker"
    chunk_size: int = Field(default=512, gt=0)
    chunk_overlap_pct: int = Field(default=10, ge=0, lt=100)
    encoding_name: str = "cl100k_base"  # tiktoken encoding used for chunk sizes
    min_chunk_tokens: int = 5
    min_page_chars: int = 50
    ocr_enabled: bool = True
    ocr_language: str = "eng"
    ocr_dpi: int = 300
    boilerplate_pattern: str = DEFAULT_BOILERPLATE

    redis_url: str = "redis://redis:6379/0"
    queue_timeout_s: int = 5  # how long to block on the queue before checking for shutdown
    uploads_dir: Path = Path("/uploads")  # shared volume written by ingestion-api
    documents_dir: Path = Path("/documents")  # kept copies, served to readers by query-api
    qdrant_url: str = "http://qdrant:6333"
    qdrant_timeout_s: int = 60  # an upsert carries a whole document
    qdrant_collection: str = "policies"
    embedder_url: str = "http://embedder:8001"
    embedder_timeout_s: float = 60.0  # one batch of long chunks on 1 CPU takes seconds
    embed_request_size: int = 16  # texts per /embed call (the embedder accepts up to 64)
    sparse_model: str = "Qdrant/bm25"
    model_cache_dir: str | None = None
    metrics_port: int = 8002
