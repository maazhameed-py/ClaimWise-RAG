# ClaimWise RAG: Architecture

Design rationale is in `PROJECT_OVERVIEW.md` section 3. The HTTP contract is [`openapi.yaml`](openapi.yaml).

## Diagram

```mermaid
flowchart LR
    subgraph Online["Online pipeline"]
        C[Client / Locust] --> GW[Traefik :8080]
        GW --> Q[query-api xN :8000]
        Q --> E[embedder xN :8001]
        Q --> R[(Redis :6379)]
        Q --> LLM[Groq, Gemini fallback]
    end
    subgraph Offline["Offline pipeline"]
        P[PDFs] --> GW
        GW --> IA[ingestion-api :8002]
        IA --> JQ[(Redis job list)]
        JQ --> W[ingestion-worker xN]
        W --> E
    end
    Q -- search --> QD[(Qdrant 3 nodes :6333)]
    W -- upsert --> QD
    M[Prometheus, Grafana, Loki + Alloy, cAdvisor] -. scrape / collect .- Online
    M -. scrape / collect .- Offline
```

## Services and ports

| Service | Port | Scaling | Owner |
| --- | --- | --- | --- |
| `gateway` (Traefik) | 8080 | 1 | Maaz |
| `query-api` | 8000 | replicas | Maaz |
| `embedder` | 8001 | replicas | Umair |
| `ingestion-api` | 8002 | 1 to 2 | Umair |
| `ingestion-worker` | none | N workers | Umair |
| `qdrant` (x3) | 6333 / 6334 | cluster | Umair |
| `redis` | 6379 | 1 | Both |
| `llm-mock` | 8003 | 1 | Maaz |
| `prometheus` | 9090 | 1 | Maaz |
| `grafana` | 3000 | 1 | Maaz |
| `loki` / `alloy` | 3100 / 12345 | 1 | Umair |
| `cadvisor` | 8081 | 1 | Maaz |

Ports are defaults, set per service in `.env`.

## Sync vs queue calls

| Call | Style | Timeout | Notes |
| --- | --- | --- | --- |
| client to `query-api` | sync HTTP via gateway | LLM path up to 15 s | answer, sources, or abstention |
| `query-api` to `embedder` | sync HTTP | 5 s | retry up to 3 on timeout and 5xx |
| `query-api` to Qdrant | sync gRPC/HTTP | 5 s | hybrid Query API call |
| `query-api` to LLM | sync HTTPS | 15 s | tenacity 3 attempts across `GROQ_API_KEYS`, then `gpt-oss-20b`, then 503 |
| `query-api` to Redis | sync | 1 s | cache miss on failure, never an error |
| client to `ingestion-api` | sync, returns `202` + `job_id` | 5 s | validates type and size |
| `ingestion-api` to `ingestion-worker` | **queue** (Redis list) | none | decouples upload from processing |
| `ingestion-worker` to `embedder` | sync HTTP, batched | 5 s | retries bounded |
| `ingestion-worker` to Qdrant | sync, batched upsert | 5 s | deterministic point IDs |

## Cross-cutting rules (from `ENGINEERING_RULES.md` section 7)

- `X-Request-ID` is read or created at the edge and passed on every downstream call and log line.
- Errors use `{"error": {"code", "message", "request_id"}}`; no stack traces.
- Every service exposes `/health/live`, `/health/ready` and `/metrics`, and logs JSON.
- Online services are stateless; shared state lives in Redis or Qdrant.

## Qdrant collection (agreed with the offline side)

One collection, named vectors `dense` (384, cosine) and `sparse` (BM25, IDF modifier), payload indexes on `doc_id` and `doc_hash`. Payload: `doc_id, doc_hash, doc_version, policy_type, page, section, chunk_index, text`. Umair defines the chunk schema in `libs/common` and the init script.
