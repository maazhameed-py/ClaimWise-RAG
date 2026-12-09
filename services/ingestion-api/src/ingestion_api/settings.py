from pathlib import Path

from claimwise_common import ServiceSettings


class Settings(ServiceSettings):
    service_name: str = "ingestion-api"
    redis_url: str = "redis://redis:6379/0"
    uploads_dir: Path = Path("/uploads")  # shared volume, read by the workers
    max_upload_mb: int = 50
