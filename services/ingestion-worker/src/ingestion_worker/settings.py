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
