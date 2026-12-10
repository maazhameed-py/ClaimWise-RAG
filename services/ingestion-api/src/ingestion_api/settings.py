from pathlib import Path

from claimwise_common import ServiceSettings
from claimwise_common.collection import SYSTEM_DOC_IDS


class Settings(ServiceSettings):
    service_name: str = "ingestion-api"
    redis_url: str = "redis://redis:6379/0"
    uploads_dir: Path = Path("/uploads")  # shared volume, read by the workers
    max_upload_mb: int = 20
    documents_dir: Path = Path("/documents")  # PDFs kept by the workers, removed on delete
    qdrant_url: str = "http://qdrant:6333"
    qdrant_timeout_s: int = 5
    qdrant_collection: str = "policies"
    system_doc_ids: list[str] = list(SYSTEM_DOC_IDS)
    max_uploaded_docs: int = 5  # uploads kept at once; the policies do not count
