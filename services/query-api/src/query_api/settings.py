from claimwise_common import ServiceSettings


class Settings(ServiceSettings):
    service_name: str = "query-api"
    qdrant_url: str = "http://qdrant:6333"
    qdrant_timeout_s: int = 5
    qdrant_collection: str = "policies"
    embedder_url: str = "http://embedder:8001"
    embedder_timeout_s: float = 2.0  # per attempt
    embedder_budget_s: float = 5.0  # all attempts together
    top_k: int = 5
