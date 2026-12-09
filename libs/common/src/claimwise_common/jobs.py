"""Ingestion job records and queue in Redis, shared by ingestion-api (writer) and the workers."""

from typing import Any

from redis import Redis

QUEUE_KEY = "ingest:queue"
DEAD_KEY = "ingest:dead"
JOB_TTL_S = 7 * 24 * 3600  # volatile-lru evicts only keys with a TTL, so the queue itself is safe


def job_key(job_id: str) -> str:
    return f"ingest:job:{job_id}"


class JobStore:
    """Redis hash per job (status, doc_id, chunks, error) and a list used as the work queue."""

    def __init__(self, client: Redis) -> None:
        self.client = client

    def submit(self, job_id: str, fields: dict[str, str]) -> None:
        """Record the job as queued and push it, together, so the queue never has an unknown ID."""
        pipe = self.client.pipeline()
        mapping: dict[Any, Any] = {**fields, "status": "queued"}
        pipe.hset(job_key(job_id), mapping=mapping)
        pipe.expire(job_key(job_id), JOB_TTL_S)
        pipe.lpush(QUEUE_KEY, job_id)
        pipe.execute()

    def get(self, job_id: str) -> dict[str, str] | None:
        record = {str(k): str(v) for k, v in self.client.hgetall(job_key(job_id)).items()}
        return record or None

    def update(self, job_id: str, **fields: str | int) -> None:
        mapping: dict[Any, Any] = dict(fields)
        self.client.hset(job_key(job_id), mapping=mapping)
        self.client.expire(job_key(job_id), JOB_TTL_S)

    def pop(self, timeout_s: int) -> str | None:
        """Block until a job ID is available (FIFO), or return None after timeout_s."""
        item = self.client.brpop([QUEUE_KEY], timeout=timeout_s)
        return None if item is None else str(item[1])

    def dead_letter(self, job_id: str, error: str) -> None:
        self.client.lpush(DEAD_KEY, f"{job_id}\t{error}")

    def queue_depth(self) -> int:
        return int(self.client.llen(QUEUE_KEY))
