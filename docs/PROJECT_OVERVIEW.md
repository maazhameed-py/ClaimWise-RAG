# ClaimWise RAG: Project Overview

> **ClaimWise RAG**: a scalable, observable RAG system that answers insurance policy questions (coverage, exclusions, eligibility, claims) with clause-level citations. Repo: `claimwise-rag`.

> Assignment 03, Machine Learning Operations (MLOps). Team of two, split by pipeline so both build RAG and both deploy: **Muhammad Umair** = offline RAG + data platform (ingestion, embeddings, Qdrant cluster, CI/CD, logging, evaluation); **Maaz Hameed** = online RAG + serving platform (retrieval, reranking, LLM, Compose, gateway, scaling, metrics, alerts, live VM). **Team lead: Maaz Hameed.**
> Deadline: **Thursday 10 December 2026**. Last updated: 6 December 2026.

## 1. What we are building

A question-answering system over real insurance policy documents (UBL Insurers policy wordings). A user asks a question such as *"Does motor insurance cover flood damage?"* and the system answers **only from the policy documents**, with **citations** (document, page, section). If the documents do not contain the answer, it **abstains** instead of guessing.

The grade is not about the chatbot. It is about showing, with measurements, that the system is:

| Quality | What we must demonstrate |
| --- | --- |
| Scalable | Stateless services scale horizontally behind a load balancer; Qdrant is sharded and replicated |
| Reliable | Health checks, timeouts, bounded retries, graceful failures, abstention |
| Observable | Prometheus metrics, Grafana dashboards, centralized logs in Loki, 3+ alerts |
| Measured | Ragas quality metrics, 3+ experiments, load tests at 1/2/4 replicas, failure tests |
| Deployable | One command: `docker compose up --build -d` |

## 2. Scope

**In scope (required):** offline ingestion pipeline, online query pipeline, Qdrant cluster, Docker Compose deployment, monitoring and logging, alerts, Ragas evaluation on 50+ questions, 3 experiments, load testing, reliability testing, live URL, README, technical report, live demo.

**Bonus we will do:** hybrid dense + sparse (BM25) search, reranking, Redis caching (embeddings and answers), incremental indexing and document versioning. CI regression gate on RAG quality only if time allows.

**Stretch, only after M3 is done (in this order):** CI quality regression gate, OpenTelemetry + Tempo tracing, semantic (similar-question) cache, RabbitMQ instead of the Redis queue.

**Out of scope:** Kubernetes, Kafka, chat history, agentic or graph RAG, a polished UI.

## 3. Architecture

Two independently deployable pipelines share one Qdrant cluster. The same embedding model and preprocessing are used for indexing and querying.

```mermaid
flowchart LR
    subgraph Online["Online pipeline (query)"]
        C[Client / Locust] --> GW[Traefik gateway]
        GW --> Q[query-api x N]
        Q --> E[embedder x N]
        Q --> R[(Redis cache)]
        Q --> LLM[LLM API: Groq, key rotation]
    end
    subgraph Offline["Offline pipeline (ingestion)"]
        P[Policy PDFs] --> IA[ingestion-api]
        IA --> JQ[(Redis job queue)]
        JQ --> W[ingestion-worker x N]
        W --> E
    end
    Q -- search --> QD[(Qdrant cluster: 3 nodes, 2 shards, RF 2)]
    W -- upsert --> QD
    M[Prometheus, Grafana, Loki + Alloy, cAdvisor] -. scrape / collect .- Online
    M -. scrape / collect .- Offline
```

### Services

| Service | Responsibility | Scaling | Owner |
| --- | --- | --- | --- |
| `gateway` (Traefik) | Single entry point, round-robin load balancing across replicas | 1 | Maaz |
| `query-api` | Embed query, retrieve from Qdrant, (rerank), build prompt, call LLM, return answer + citations or abstain | Replicas | Maaz |
| `embedder` | `POST /embed`, bge-small-en-v1.5 baked into the image | Replicas | Umair |
| `ingestion-api` | Accept uploads, validate, push jobs to the queue | 1 to 2 | Umair |
| `ingestion-worker` | Parse, clean, chunk, embed, dedupe, upsert | Multiple workers | Umair |
| `qdrant` x3 | Vector storage with persistent volumes | Sharding + replication | Umair |
| `redis` | Job queue and caches | 1 | Both |
| `llm-mock` | Simulated LLM for infrastructure load tests | 1 | Maaz |
| `prometheus`, `grafana`, `loki`, `alloy`, `cadvisor` | Monitoring stack, deployed separately | 1 each | Maaz (metrics, dashboards, alerts), Umair (Loki, Alloy) |

> Retrieval and generation are merged into `query-api` to fit the deadline. The embedder stays separate, so independent scaling is still demonstrated.

### Request flow (online)

1. Client sends `POST /query` to the gateway; a `X-Request-ID` is created or forwarded.
2. `query-api` checks the answer cache, then calls `embedder` for the query vector.
3. Qdrant search returns top-k chunks with payload (doc, page, section). Optional rerank to top 5.
4. If the best score is below the threshold, abstain without calling the LLM.
5. Otherwise build the prompt with numbered context, call the LLM (timeout, 3 retries, fallback).
6. Return `answer`, `sources[]`, `abstained`, `latency_ms`, `request_id`. Record metrics and a JSON log line.

### Ingestion flow (offline)

1. Upload or path sent to `POST /ingest`; file type and size validated; job pushed to the Redis list.
2. A worker takes the job, computes SHA-256; if already indexed, logs `duplicate_skipped` and stops.
3. Parse with PyMuPDF (page numbers), clean, detect sections, split into token chunks.
4. Embed in batches via `embedder`; upsert with deterministic IDs (uuid5 of hash + chunk index).
5. A new version of the same document replaces old points. Bad files go to a dead-letter list; ingestion keeps running.

### RAG design: what kind of RAG we build

We build a **single-turn, grounded advanced RAG with hybrid search**: dense + sparse (BM25) retrieval fused with Reciprocal Rank Fusion, a cross-encoder reranker, a strict prompt that forces citations, and two-layer abstention.

We deliberately do **not** build conversational RAG (chat memory), agentic RAG (tool-calling, multi-step planning), GraphRAG or query rewriting. Each would add a new thing to evaluate and debug, and the grade rewards measured reliability and quality, not RAG complexity. They go in the report as future work.

| Stage | Decision | Default | Varied in experiments |
| --- | --- | --- | --- |
| Chunking | Token-based chunks that do not cross detected section boundaries; each chunk keeps doc, page and section | 512 tokens, 10% overlap | 256 / 512 / 1,024; 0 / 10 / 20% |
| Embedding | Same model and normalisation for documents and queries; queries get the bge retrieval prefix | bge-small-en-v1.5 | (optional) bge-base |
| Query handling | Question used as-is after whitespace/case normalisation; detect policy type words (motor, home, travel, …) | no rewriting | none |
| Index | One Qdrant collection with two named vectors from day 1: `dense` (bge-small, cosine) and `sparse` (BM25 via fastembed `Qdrant/bm25`, IDF modifier), so switching mode needs no re-indexing | both stored | none |
| Retrieval | Hybrid: dense top-20 + sparse top-20, fused with RRF in one Qdrant Query API call; dense-only kept as a config option | hybrid, top-k 5 | dense / hybrid / hybrid + rerank; top-k 3 / 5 / 10 |
| Cross-document questions | If the question names two or more policy types, retrieve top-3 per type (Qdrant payload filter) and merge | on | none |
| Reranking | Rerank the fused top 20 with bge-reranker-base, keep top 5 | on in the final config | off / on |
| Context building | Numbered blocks `[n] (Policy name, p. 7, Exclusions) text`, capped at about 3K tokens | 5 blocks | follows top-k |
| Generation | Temperature 0, max 400 output tokens, answer only from context, cite `[n]` after each claim, mention conditions and exclusions | gpt-oss-120b | (optional) gpt-oss-20b |
| Abstention, layer 1 | If the best retrieval score is below a threshold, abstain **without calling the LLM** (saves quota, stops off-topic answers) | threshold tuned on the unanswerable and irrelevant questions | none |
| Abstention, layer 2 | The prompt tells the LLM to reply exactly `NOT_FOUND` when the context does not answer the question | on | none |
| Citations | Map each `[n]` back to its source; return only cited sources; drop citations to numbers that don't exist | on | none |
| Caching | Exact-question answer cache and embedding cache in Redis | on from M3 | on / off (latency only) |

Prompt skeleton (lives in `services/query-api/src/query_api/answer.txt`, versioned with the code):

```text
You are an insurance policy assistant. Answer ONLY from the numbered context below.
- Cite the supporting block after every claim, like [2].
- Include conditions, limits and exclusions that apply.
- If the context does not contain the answer, reply exactly: NOT_FOUND
Context:
[1] (Motor Private Car Policy, p. 7, Exclusions) ...
[2] ...
Question: {question}
Answer:
```

Response returned by `POST /query`:

```json
{
  "request_id": "b1f4…",
  "answer": "Flood damage is covered under ... [1]. It is excluded when ... [3].",
  "abstained": false,
  "sources": [{"ref": 1, "doc_id": "motor-private-car", "page": 7, "section": "Perils covered", "score": 0.82}],
  "latency_ms": 1840,
  "config": {"chunk": 512, "top_k": 5, "rerank": false, "model": "openai/gpt-oss-120b"}
}
```

When abstaining: `"abstained": true`, `"answer": "I could not find this in the policy documents."`, `"sources": []`.

## 4. Technology stack

| Area | Choice |
| --- | --- |
| Language and tooling | Python 3.12, uv, FastAPI, httpx, tenacity, pydantic-settings, structlog |
| PDF parsing / chunking | PyMuPDF; token-based splitter (tiktoken) with section detection |
| Embeddings | BAAI/bge-small-en-v1.5 (384 dims); bge-base-en-v1.5 as an experiment option |
| Reranker | BAAI/bge-reranker-base |
| Vector DB | Qdrant, distributed mode, 3 nodes, `shard_number=2`, `replication_factor=2` |
| LLM | Groq free tier: `openai/gpt-oss-120b` (answers), `openai/gpt-oss-20b` (experiments and fallback); Ragas judge on Groq `openai/gpt-oss-120b`, throttled and run overnight. Several keys in `GROQ_API_KEYS` |
| Gateway | Traefik (Docker provider) |
| Queue / cache | Redis |
| Monitoring | Prometheus, Grafana, cAdvisor; Loki + Grafana Alloy for logs |
| Load testing | Locust |
| Evaluation | Ragas |
| CI/CD | GitHub Actions; images on GHCR |
| Live deployment | Cloud VM + Cloudflare Tunnel |

Free-tier limits (checked 5 Dec 2026, recheck before load tests): Groq 30 requests/min, 8K tokens/min, 200K tokens/day per model. One full 50-question evaluation uses about 150K tokens.

## 5. Dataset

- Source: UBL Insurers policy wordings, https://ublinsurers.com/media/policy-wordings (instructor-approved snapshot).
- Snapshot frozen once; `data/manifest.json` records file name, URL, size, SHA-256 and download date. PDFs are stored outside git.
- Chunk metadata: `doc_id`, `doc_hash`, `doc_version`, `policy_type`, `page`, `section`, `chunk_index`.

## 6. Evaluation

- **Question set:** 50+ questions with manually verified reference answers and source references, in `eval/questions.jsonl`.

| Category | Minimum | Our target |
| --- | --- | --- |
| Simple factual | 15 | 16 |
| Complex and conditional | 10 | 11 |
| Cross-document reasoning | 10 | 11 |
| Exclusions and limitations | 5 | 6 |
| Unanswerable | 5 | 5 |
| Irrelevant | 5 | 5 |

- **Metrics:** faithfulness, answer relevancy, context precision, context recall, answer correctness (Ragas), latency (from our own instrumentation), abstention accuracy scored separately.
- **Experiments:** retrieval mode (dense / hybrid / hybrid + rerank), chunk size (256 / 512 / 1,024), top-k (3 / 5 / 10). Baseline: dense, chunk 512, overlap 10%, top-k 5, no rerank.

### Quality targets

These are our own targets, not numbers from the assignment. They decide when the system is "good enough" and become the baseline for the CI quality gate.

| Area | Metric | Minimum | Stretch |
| --- | --- | --- | --- |
| Ragas | Faithfulness | ≥ 0.85 | ≥ 0.90 |
| Ragas | Answer relevancy | ≥ 0.85 | ≥ 0.90 |
| Ragas | Context precision | ≥ 0.75 | ≥ 0.85 |
| Ragas | Context recall | ≥ 0.80 | ≥ 0.90 |
| Ragas | Answer correctness | ≥ 0.70 | ≥ 0.80 |
| Abstention | Correct abstention on irrelevant questions | 100% | 100% |
| Abstention | Correct abstention on unanswerable questions | ≥ 80% | 100% |
| Abstention | Wrong abstention on answerable questions | ≤ 10% | ≤ 5% |
| Citations | Answers citing the reference document | ≥ 90% | ≥ 95% |
| Latency (real LLM, 1 user) | End-to-end P50 / P95 | ≤ 3 s / ≤ 6 s | ≤ 2 s / ≤ 4 s |
| Latency | Retrieval P95 (embed + search) | ≤ 200 ms | ≤ 100 ms |
| Latency | Cached answer | ≤ 100 ms | ≤ 50 ms |
| Scaling (llm-mock, 50 users) | Throughput gain from 1 to 2 / 4 replicas | ≥ 1.6x / ≥ 2.5x | ≥ 1.8x / ≥ 3.2x |
| Scaling (llm-mock) | Error rate up to 50 users | < 1% | 0% |
| Scaling (llm-mock, 100 users) | Overload behaviour | 429/503 with clear errors, no crashes | same, errors < 5% |
| Reliability | Failure scenarios passing | 7 of 7 | 7 of 7 |
| Ingestion | Duplicate points after re-uploading every PDF | 0 | 0 |
| Cost | Estimated LLM cost per 1,000 queries | reported | reported and cut by caching |

If a minimum is missed, report the real number and the cause (for example, a scanned PDF or a weak reference answer) rather than tuning the evaluation set to hit it.

## 7. Required metrics, logs and alerts

- Metrics: throughput, end-to-end latency (P50/P95/P99), embed/retrieve/LLM latency, error rate, CPU and memory per service, input/output tokens, estimated LLM cost, ingestion throughput, Qdrant vector count, query latency and storage.
- Logs (JSON): timestamp, service, request_id, latency_ms, retrieved doc_ids, errors, LLM failures. Never credentials or personal data.
- Alerts: high P95 latency, high error rate, service down.

## 8. Testing and benchmarking

- **Load tests:** 1 / 10 / 25 / 50 / 100 users x 1 / 2 / 4 replicas. Infrastructure runs use `llm-mock`; real-LLM runs (1 and 10 users) are reported separately.
- **Reliability tests:** embedder replica down, Qdrant node down, LLM unavailable, invalid upload, duplicate upload, high load, no relevant context.

## 9. Deliverables

- [ ] GitHub repo: source, architecture diagram, Dockerfiles, Compose
- [ ] README: install, deploy, API docs, dataset, evaluation questions with reference answers
- [ ] Live URL: Grafana dashboards and logs
- [ ] Load test scripts and results; Ragas scripts and results
- [ ] Technical report: architecture, experiments, bottlenecks, limitations, improvements
- [ ] Live demo

## 10. Timeline

| Day | Milestone | Release |
| --- | --- | --- |
| Sun 6 Dec | M0 Foundations and walking skeleton | v0.1.0 |
| Mon 7 Dec | M1 Full pipelines | v0.2.0 |
| Tue 8 Dec | M2 Observability and scale | v0.3.0 |
| Wed 9 Dec | M3 Measure: load, reliability, experiments | v0.4.0 |
| Thu 10 Dec | M4 Ship: live URL, report, demo | v1.0.0 |

Details: see `DEV_PLAN.md`. Working rules: see `ENGINEERING_RULES.md`.

## Related links

- Strategy and playbook (shared doc): https://claude.ai/artifact/PTSVJWnoPh3SqJoqcgdBhS
- Dataset (policy wordings): https://ublinsurers.com/media/policy-wordings
- Groq rate limits: https://console.groq.com/docs/rate-limits
