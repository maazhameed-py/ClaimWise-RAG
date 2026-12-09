from prometheus_client import Counter, Gauge, Histogram

DOCUMENTS = Counter("ingest_documents_total", "Ingestion jobs by outcome", ["status"])
CHUNKS = Counter("ingest_chunks_total", "Chunks indexed")
JOB_SECONDS = Histogram(
    "ingest_job_duration_seconds",
    "Time to process one job",
    buckets=(0.1, 0.5, 1, 2, 5, 10, 30, 60, 120, 300, 600),
)
QUEUE_DEPTH = Gauge("ingest_queue_depth", "Jobs waiting in the Redis queue")
