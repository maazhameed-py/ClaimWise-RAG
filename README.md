# ClaimWise-RAG

Scalable, observable Retrieval-Augmented Generation for insurance policy Q&A. Ask about coverage, exclusions, eligibility and claim procedures and get an answer with page-level citations, or an explicit "not found" when the documents do not say.

Two independently deployable pipelines share one Qdrant cluster: an **offline** ingestion pipeline (upload, parse, OCR, chunk, embed, index) and an **online** query pipeline (embed, retrieve, prompt, LLM, cited answer). Everything runs with Docker Compose, with Prometheus, Grafana and Loki for observability, Ragas for quality evaluation and Locust for load tests.

- **Live URL:** https://claimwise.tail3f9a03.ts.net (demo page, `/grafana` dashboards and logs, `/docs` API). The server is shut down after marking.
- **Dataset:** the 5 UBL Insurers policy wordings in [docs/DATASET.md](docs/DATASET.md)
- **Architecture:** [docs/architecture.md](docs/architecture.md) · **Report:** [docs/REPORT.md](docs/REPORT.md) · **API contract:** [docs/openapi.yaml](docs/openapi.yaml)

## Architecture

```mermaid
flowchart LR
    subgraph Online["Online pipeline"]
        C[Client / Locust] --> GW[Traefik gateway]
        GW --> Q[query-api x N]
        Q --> E[embedder x N]
        Q --> LLM[Groq LLM API]
    end
    subgraph Offline["Offline pipeline"]
        U[PDF upload] --> GW
        GW --> IA[ingestion-api]
        IA --> RQ[(Redis queue)]
        RQ --> W[ingestion-worker x N]
        W --> E
    end
    Q -- search --> QD[(Qdrant: 3 nodes, 3 shards, replication 2)]
    W -- upsert --> QD
    M[Prometheus + Grafana + Loki/Alloy] -. metrics and logs .- Online
    M -. metrics and logs .- Offline
```

| Component | Technology |
|---|---|
| Vector database | Qdrant, 3-node cluster, 3 shards, replication factor 2, named vectors `dense` (bge-small, 384, cosine) and `sparse` (BM25) |
| Embedding | BAAI/bge-small-en-v1.5 (open source, served by the `embedder` service) |
| LLM | Groq `openai/gpt-oss-120b`, fallback `gpt-oss-20b`, API keys rotated per call |
| API | FastAPI services behind a Traefik gateway (round-robin load balancing, health-based routing) |
| Queue | Redis list with a job record per upload and a dead-letter list |
| Monitoring | Prometheus, Grafana (3 provisioned dashboards), 4 alert rules |
| Logging | Grafana Loki with Alloy shipping every container's JSON logs |
| Evaluation | Ragas with a Groq judge, plus abstention and retrieval metrics |
| Load testing | Locust against the gateway, with an OpenAI-compatible LLM mock |

## Run it

Prerequisites: Docker with Compose v2, and a Groq API key.

```bash
git clone https://github.com/maazhameed-py/ClaimWise-RAG && cd ClaimWise-RAG
cp .env.example .env     # then edit .env: set GROQ_API_KEYS, INGEST_BASIC_AUTH, GRAFANA_ADMIN_PASSWORD
python scripts/download_dataset.py         # the 5 policy PDFs into data/ (checked by SHA-256)
docker compose up --build -d
python scripts/ingest_dataset.py           # indexes the PDFs through the gateway (uses INGEST_AUTH=user:password)
```

Open http://localhost:8080 (demo page), http://localhost:8080/grafana (dashboards; log in as `admin` with `GRAFANA_ADMIN_PASSWORD`, or as the read-only viewer created by `scripts/grafana_viewer.sh`) and http://localhost:8080/docs (Swagger).

`INGEST_BASIC_AUTH` is a bcrypt/htpasswd line in single quotes; make one with
`docker run --rm httpd:2.4-alpine htpasswd -nbB admin 'YourPassword'`. Keep the single quotes, or Compose will treat the `$` signs as variables.

Scale a service independently: `docker compose up -d --scale query-api=4 --scale embedder=2 --scale ingestion-worker=3`.

## API

| Method and path | Purpose |
|---|---|
| `POST /query` `{"question", "doc_id"?}` | Cited answer, or `abstained: true`. Per-client rate limit (default 2 req/s, burst 10) |
| `GET /documents/{doc_id}` | The cited PDF (open at `#page=N`) |
| `POST /ingest` (multipart `file`, optional `doc_id`, `policy_type`) | Queue a PDF; returns `202` and a `job_id`. HTTP basic auth |
| `GET /ingest/{job_id}` | `queued`, `running`, `done`, `duplicate_skipped` or `failed` with a reason |
| `GET /health/live`, `/health/ready`, `/metrics` | On every service |

Errors use `{"error": {"code", "message", "request_id"}}`. Every request carries an `X-Request-ID` that appears in all services' logs. Full contract: [docs/openapi.yaml](docs/openapi.yaml).

## How it behaves

- **Abstains** when the best match is below a similarity threshold, when the model finds nothing, or when the answer carries no valid citation. Greetings get a short friendly reply without calling the LLM.
- **Incremental indexing:** uploads are processed by separate workers; queries keep running. Re-uploading the same file is skipped by SHA-256; point IDs are deterministic, so a retry never duplicates chunks. Invalid, encrypted or empty PDFs fail the job with a reason and never stop the worker.
- **Scanned PDFs** (3 of the 5 policies) go through Tesseract OCR automatically.
- **Resilience:** every outbound call has a timeout; retries are bounded (3) and only on timeouts, 429 and 5xx; a failed embedder replica or Qdrant node is routed around; the LLM falls back to a smaller model, then returns a clear 503.
- **Secrets:** the Groq keys are a Docker secret, never in the repo, images or logs.

## Evaluation, load tests, failure tests

```bash
# 50 questions with reference answers: eval/questions.jsonl
docker compose --profile eval run --rm eval python run_eval.py --label baseline
docker compose --profile eval run --rm eval python score.py --label baseline    # Ragas + abstention + latency
./scripts/run_experiments.sh                 # top-k 3/5/10, LLM 120b vs 20b, chunk size 256/512/1024
MODE=mock ./loadtest/run_matrix.sh           # 1/2/4 replicas x 1/10/25/50/100 users, simulated LLM
python loadtest/plot.py --mode mock          # table and graphs
./scripts/failure_tests.sh                   # section 9 scenarios with an evidence table
```

Results and analysis: [docs/REPORT.md](docs/REPORT.md). Raw outputs: `eval/results/` and `loadtest/results/`.

Evaluation set: 15 simple factual, 10 complex and conditional, 10 cross-document, 5 exclusions, 5 unanswerable, 5 irrelevant. Reference answers and source pages were taken from the indexed policy text. Abstention is scored separately for unanswerable and irrelevant questions.

## Monitoring and logs

Grafana (`/grafana`) has three dashboards: **RAG overview** (throughput, P50/P95/P99, error rate, per-stage latency, tokens, LLM cost, abstention rate), **Infrastructure** (CPU and memory per container, Qdrant, Redis, ingestion) and **Logs** (volume and errors per service, and a Request ID box that traces one request across services). Alerts (Prometheus): `TargetDown`, `NoHealthyInstance*`, `HighP95Latency`, `HighErrorRate`.

## Deployment (what the live URL runs)

One AWS EC2 instance (Sydney, 2 vCPU, 8 GB, 4 GB swap) runs the same Compose stack. No inbound port is open except SSH: the public HTTPS URL is Tailscale Funnel proxying to the loopback-only gateway. Everything is tagged `Project=claimwise` and removed by a teardown script after marking.

## Repository layout

```
services/   query-api, embedder, ingestion-api, ingestion-worker, llm-mock
libs/common shared settings, logging, metrics, request ID, chunk schema, job store
infra/      prometheus, grafana (provisioned dashboards), loki, alloy
eval/       questions, Ragas runner and scorer, results
loadtest/   Locust scenario, matrix runner, plots, results
scripts/    dataset download and ingestion, experiments, failure tests
docs/       design, dataset, architecture, report, API contract
```

## Limitations

See the report. In short: the free Groq tier limits throughput; the dataset is 5 documents (3 scanned); the reference answers were written by the team from the indexed text; the 2 vCPU test host bounds how far replica scaling can show.
