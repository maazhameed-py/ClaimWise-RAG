from claimwise_common import ServiceSettings


class Settings(ServiceSettings):
    service_name: str = "embedder"
    embed_model: str = "BAAI/bge-small-en-v1.5"
    sparse_model: str = "Qdrant/bm25"
    model_cache_dir: str | None = None
    embed_threads: int | None = None
    # Small inference batches keep memory flat under the container limit (64 long chunks: 325 s
    # at the default batch size vs 33 s at 8, on 1 CPU / 1 GB).
    embed_batch_size: int = 8
