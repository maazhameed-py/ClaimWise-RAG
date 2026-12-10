# ClaimWise RAG: Architecture

Design rationale is in `PROJECT_OVERVIEW.md` section 3. The HTTP contract is [`openapi.yaml`](openapi.yaml).

## Diagram

```mermaid
flowchart LR
    subgraph Online["Online pipeline"]
        C[Client / Locust] --> GW[Traefik :8080]
        GW --> Q[query-api xN :8000]
        Q --> E[embedder xN :8001]
        Q --> LLM[Groq, key rotation]
    end
    subgraph Offline["Offline pipeline"]
        P[PDFs] --> GW
        GW --> IA[ingestion-api :8003]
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
| `ingestion-api` | 8003 | 1 to 2 | Umair |
| `ingestion-worker` | 8002 (metrics only) | N workers | Umair |
| `qdrant` (x3) | 6333 / 6334 | cluster | Umair |
| `redis` | 6379 | 1 | Both |
| `llm-mock` | 8004 | 1 (load-test profile) | Maaz |
| `prometheus` | 9090 | 1 | Maaz |
| `grafana` | 3000 | 1 | Maaz |
| `loki` / `alloy` | 3100 / 12345 | 1 | Umair |
| `cadvisor` | 8080 (internal) | 1 | Maaz |

Ports are defaults, set per service in `.env`.

## Sync vs queue calls

| Call | Style | Timeout | Notes |
| --- | --- | --- | --- |
| client to `query-api` | sync HTTP via gateway | LLM path up to 15 s | answer, sources, or abstention |
| `query-api` to `embedder` | sync HTTP | 5 s | retry up to 3 on timeout and 5xx |
| `query-api` to Qdrant | sync HTTP | 5 s | dense vector search (sparse vectors are indexed but not yet queried) |
| `query-api` to LLM | sync HTTPS | 10 s main model, 5 s fallback | bounded retries across `GROQ_API_KEYS` (one key per attempt), then `gpt-oss-20b`, then 503 |
| client to `ingestion-api` | sync, returns `202` + `job_id` | 5 s | validates PDF signature and size; basic auth at the gateway |
| `ingestion-api` to `ingestion-worker` | **queue** (Redis list) | none | decouples upload from processing |
| `ingestion-worker` to `embedder` | sync HTTP, batched (16 texts) | 60 s | retries bounded |
| `ingestion-worker` to Qdrant | sync, batched upsert | 5 s | deterministic point IDs |

## Cross-cutting rules (from `ENGINEERING_RULES.md` section 7)

- `X-Request-ID` is read or created at the edge and passed on every downstream call and log line.
- Errors use `{"error": {"code", "message", "request_id"}}`; no stack traces.
- Every service exposes `/health/live`, `/health/ready` and `/metrics`, and logs JSON.
- Online services are stateless; shared state lives in Redis or Qdrant.

## Qdrant collection (agreed with the offline side)

One collection, named vectors `dense` (384, cosine) and `sparse` (BM25, IDF modifier), payload indexes on `doc_id` and `doc_hash`. Payload: `doc_id, doc_hash, doc_version, policy_type, page, section, chunk_index, text`. The chunk schema lives in `libs/common`; `qdrant-init` creates the collection with 3 shards and replication factor 2 once all three nodes have joined.

## Public access and storage

- The gateway listens on `127.0.0.1:8080` only. A public HTTPS URL comes from Tailscale Funnel on the host, so the AWS security group stays SSH-only.
- Uploaded PDFs are kept in a `documents` volume (written by the worker, read-only in `query-api`) so a citation can open the cited page.
- Logs: every container's stdout (JSON) goes through Alloy to Loki; Grafana has Prometheus and Loki datasources.
