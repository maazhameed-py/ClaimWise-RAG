from claimwise_common import ServiceSettings


class Settings(ServiceSettings):
    service_name: str = "embedder"
    embed_model: str = "BAAI/bge-small-en-v1.5"
    model_cache_dir: str | None = None
    embed_threads: int | None = None
