from pydantic import BaseModel


class ChunkPayload(BaseModel):
    """Qdrant point payload shared by the ingestion worker (writer) and query-api (reader)."""

    doc_id: str
    doc_hash: str
    doc_version: int
    policy_type: str
    page: int
    section: str | None
    chunk_index: int
    text: str
