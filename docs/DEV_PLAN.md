# ClaimWise RAG: Development Plan (Epics, Features, Tasks, Subtasks)

> Deadline: **Thursday 10 December 2026**. 10 epics, 35 features. RAG design: see `PROJECT_OVERVIEW.md` section 3. Last updated: 6 December 2026.
> Owners: **Muhammad Umair (Umair)** = offline RAG (ingestion, embeddings, Qdrant, evaluation) plus its deployment (CI/CD, Qdrant cluster, logging). **Maaz Hameed (Maaz)** = online RAG (retrieval, reranking, LLM, abstention) plus its deployment (Compose, gateway, scaling, metrics, alerts, live VM). Both build RAG and both deploy.

## How to use this plan

| Level | In GitHub | Label | Gets a branch/PR? |
| --- | --- | --- | --- |
| Epic | Issue | `type:epic` | No |
| Feature | Sub-issue of its epic, assigned a milestone and owner | `type:feature` | No |
| Task | Sub-issue of its feature, 2 to 4 hours of work | `type:task` | Yes, grouped into PRs (see [PR grouping](#pr-grouping)) |
| Subtask | Checklist (`- [ ]`) in the task's description | none | No |

- A feature closes when all its tasks are merged; an epic closes when all its features are closed.
- IDs: `T2.3.1` = first task of feature `F2.3` of epic `E2`. Put the ID at the start of the issue title, e.g. `T2.3.1 Ingestion API`.
- Branch name: `<type>/<issue#>-<short-name>`, e.g. `feat/41-groq-client`; for a grouped PR, `<type>/pr<n>-<short-name>`, e.g. `feat/pr1-query-answers`.

## Day 1 kickoff (before any feature code)

**Lead: Maaz Hameed.** The lead runs the syncs, keeps the board current, makes the final call on technical disagreements, cuts scope if a milestone slips, and owns the submission checklist.

**1. Both: kickoff**
- [ ] Confirm roles (Umair: offline side, Maaz: online side and lead), bonus picks and the daily sync times
- [ ] Both: install Docker, Python 3.12, uv, pre-commit; create your own Groq API keys (several, comma-separated in `GROQ_API_KEYS`; keep them in `.env` only)

**2. Maaz: repo setup**
- [ ] Create the GitHub repo and invite Umair (Write access, or Admin if you want to share settings work)
- [ ] Repo skeleton: `services/`, `libs/common/`, `infra/`, `eval/`, `loadtest/`, `data/`, `docs/`, `.gitignore`, `.env.example`, `pyproject.toml` (uv workspace), `.pre-commit-config.yaml`
- [ ] Push the skeleton to `main` (the only direct push ever), then turn on rulesets: PR required, 1 approval, squash only, no force push
- [ ] CODEOWNERS following the ownership in this file
- [ ] First PR: add `PROJECT_OVERVIEW.md`, `DEV_PLAN.md`, `ENGINEERING_RULES.md` to `docs/`; Umair reviews and approves

**2. Umair: project setup and data**
- [ ] Labels (type, area, priority), milestones M0 to M4 with due dates, Projects board with Status, Owner, Milestone fields
- [ ] PR template and issue templates (epic, feature, task, bug, experiment)
- [ ] Download the dataset snapshot, write `data/manifest.json` with SHA-256 hashes; ask the instructor to confirm it

**3. Both: backlog and first PRs**
- [ ] Enter the backlog as issues with sub-issues: Maaz enters E1, E4, E6, E7, E9, E10; Umair enters E2, E3, E5, E8
- [ ] Umair: `ci.yml` (lint, typecheck, test, Docker build) on a hello-world service, then add the checks as required in the ruleset
- [ ] **Reminder, repo owner:** after `ci.yml` has run once, edit the `protect-main` ruleset (Settings → Rules → Rulesets): tick "Require status checks to pass", add `lint`, `typecheck`, `test`, `docker-build`, tick "Require branches to be up to date", save
- [ ] Both: contracts PR (`openapi.yaml`, chunk payload schema, Qdrant collection definition, shared logger and metrics in `libs/common`); Maaz adds the architecture doc

**4. Then:** feature work for M0 (see milestones below). Day 1 goal: one question answered with citations through `docker compose up --build -d`, tagged `v0.1.0`.

## PR grouping

Agreed to save review time before the deadline: related tasks share a PR, on top of the PRs already open on 7 December. `#n` is a GitHub issue; `T…` tasks have no issue yet.

| PR | Maaz | Umair |
| --- | --- | --- |
| 1 | Query answers: #17, #18, #20, #21, #22, #24, #25, #26 | CI: #11 (small, goes first) |
| 2 | Metrics and alerts: #48, #53, #54, #56 | Embedder and Qdrant collection: T3.1.1, T3.1.2, T5.1.1 |
| 3 | Deployment: #38, #40, #41, #43, #44 | Dataset and parsing: T2.1.1, T2.1.2, T2.2.1 to T2.2.3 |
| 4 | Load and failure tests: #59, #61, #62, #63, #65, #67, #68, T8.1.2 | Ingestion pipeline: T2.3.1 to T2.3.3, T2.4.1, T2.5.1, #66 |
| 5 | Docs and demo: #3, #71, #73, #75, #77 | Project setup and checks: #5, #8, #9, #12, #13 |
| 6 | | Logs and cluster: #50, #51, T5.2.1, T5.2.2 |
| 7 | | Evaluation and results: T8.1.1, T8.2.1, T8.2.2, T8.3.0 to T8.3.4, #74 |

Only if time allows: #28, #30, #32, #33, T2.4.2, T3.2.1, T8.2.3. #7 is closed by hand.

- Start each PR from a fresh `main`.
- Write `Closes` before every issue number, and list only work that is really done.
- Umair's PR 2 unblocks real retrieval for query answers, so it follows CI directly.

### Final-day rules (from 9 December 2026, deadline 10 December midday)

These replace the review rules in the kickoff list and in E1. The `main` ruleset now needs 0 approvals.

- **No PR review.** Open your PR, wait for green CI (lint, typecheck, test, docker-build, pr-title), then merge it yourself. Nobody approves.
- **Merge when green, one PR at a time.** Before starting a branch, and before merging if `main` moved, pull the latest `main`.
- **PR title needs a scope:** `type(scope): ...`. Scopes: ingestion, worker, embedder, query, llm, qdrant, gateway, obs, eval, loadtest, infra, docs. Otherwise `pr-title` fails.
- **Stay in your own folders.** Umair: `ingestion-api`, `ingestion-worker`, `embedder`, `eval`, `data`, `.github/workflows`, `infra/qdrant`, `infra/loki`, `infra/alloy`. Maaz: `query-api`, `llm-mock`, `loadtest`, `infra/grafana`, `infra/prometheus`, `infra/traefik`, `docker-compose.yml`. Need a change in the other person's folder? Message them first.
- **Fewer, bigger PRs are fine.** Umair may merge his PR 1 to 7 groups into fewer PRs (`Closes #n` before every issue, only for work really done).
- **Self-review is the only review.** Check your whole diff against the task checklist and `docs/openapi.yaml` before merging. Never skip or delete tests to get green.
- **Stuck on CI? Message, don't wait.** Do not block on the other person.

## Cross-person dependencies

Most work runs in parallel. These are the places where one person's task needs the other's output, and how to avoid waiting:

| Waiting task | Needs first | Who waits | How not to wait |
| --- | --- | --- | --- |
| All coding | Repo skeleton (T1.2.1) | Umair | Umair does labels, templates and the dataset meanwhile |
| Required CI checks in the ruleset | `ci.yml` (T1.3.1) | Maaz's first PRs | Merge with review only until CI exists, then make the checks required |
| Query API retrieval (T4.1.1) | Qdrant collection and chunk payload schema (T5.1.1, T2.2.3) | Maaz | Agree the schema in the contracts PR (below); test with a few hand-inserted points |
| Query embedding (T4.1.1) | Embedder API (T3.1.1) | Maaz | Agree `POST /embed` in the contract; use a stub client returning fixed vectors |
| Running Qdrant and workers locally | Compose baseline (T6.1.1) | Umair | `docker run qdrant/qdrant` until Compose lands; Maaz merges Compose early |
| Hybrid query (T4.6.2) | Sparse vectors indexed (T4.6.1) | Maaz | Collection has both vectors from day 1; build the query against a small test set |
| Logs in Loki (T7.2.2) | Services logging JSON via `libs/common` | Umair | Shared logger is part of the contracts PR |
| Ragas baseline (F8.2) | Working `/query` with citations (F4.1 to F4.3) | Umair | Write questions and the runner first; run the baseline once `/query` works |
| Load tests (F9.2) | Question pool (F8.1) and llm-mock (F9.1) | Maaz | Start with the 10 sample questions from the brief |
| Rerank experiment (T8.3.0) | Reranker (F4.4) | Umair | Run chunk-size and top-k experiments first |
| Qdrant node failure test (T9.3.1) | 3-node cluster (F5.2) | Umair | Do the other failure tests first |
| VM deploy (F6.4) | A working stack on `main` | Maaz | Prepare the VM and tunnel early with a hello-world container |

**The rule that removes most waiting:** on day 1, open one small **contracts PR** before feature work, reviewed by both: `openapi.yaml` (`/query`, `/embed`, `/ingest`), the chunk payload schema, the Qdrant collection definition (`dense` + `sparse` vectors, payload indexes), and the shared logger and metrics helpers in `libs/common`. After it merges, each person builds against the contract with stubs and nobody blocks the other.

## Milestones

| Milestone | Day | Exit criteria | Release |
| --- | --- | --- | --- |
| M0 Foundations and skeleton | Sun 6 Dec | Core docs merged; repo, rules, board, CI green; one PDF answers one question with a citation via `docker compose up --build -d` | v0.1.0 |
| M1 Full pipelines | Mon 7 Dec | All PDFs ingested by N workers with metadata; dedupe; invalid files handled; abstention; timeouts and retries; secrets; smoke test in CI; 25 questions | v0.2.0 |
| M2 Observability and scale | Tue 8 Dec | Metrics and logs in Loki; dashboards; 3 alerts; Qdrant 3-node cluster; Traefik + replicas; llm-mock; 50+ questions; Ragas baseline overnight | v0.3.0 |
| M3 Measure | Wed 9 Dec | Load tests 1/2/4 replicas x 5 workloads; 7 failure scenarios; 3 experiments; Redis caches | v0.4.0 |
| M4 Ship | Thu 10 Dec | Live URL; README; report with graphs; demo rehearsed; code freeze 4 h before deadline | v1.0.0 |

## Overview

| Epic | Features (milestone) | Owner |
| --- | --- | --- |
| E1 Project foundations | F1.1 Core docs (M0); F1.2 GitHub config (M0); F1.3 CI pipeline (M0 to M1) | Both, Umair for CI |
| E2 Dataset and ingestion | F2.1 Snapshot (M0); F2.2 Parsing and chunking (M0); F2.3 Queue and workers (M1); F2.4 Dedupe and versioning (M1); F2.5 Failure handling (M1) | Umair |
| E3 Embedding service | F3.1 Embedder API (M0); F3.2 Embedding cache (M3) | Umair, Maaz for the cache |
| E4 Query pipeline | F4.1 Query API (M0); F4.2 LLM client (M1); F4.3 Prompt, citations, abstention (M1); F4.4 Reranker (M3); F4.5 Answer cache (M3); F4.6 Hybrid search (M2) | Maaz, Umair for sparse indexing |
| E5 Vector database | F5.1 Single node (M0); F5.2 3-node cluster (M2) | Umair |
| E6 Deployment and scaling | F6.1 Compose baseline (M0); F6.2 Secrets (M1); F6.3 Gateway and replicas (M2); F6.4 VM and live URL (M4) | Maaz |
| E7 Observability | F7.1 Metrics; F7.2 Logs; F7.3 Dashboards; F7.4 Alerts (all M2) | Maaz, Umair for logs |
| E8 Evaluation | F8.1 Question set (M1 to M2); F8.2 Ragas runner (M2); F8.3 Experiments (M3) | Umair, questions split 50/50 |
| E9 Load and reliability testing | F9.1 llm-mock (M2); F9.2 Load tests (M3); F9.3 Failure scenarios (M3) | Maaz, Umair for ingestion cases |
| E10 Submission | F10.1 README (M4); F10.2 Report (M4); F10.3 Demo (M4) | Both |

---

## E1 Project foundations (Both)

- [ ] **F1.1 Core docs** · M0 · Both
  - [ ] **T1.1.1 Charter and requirements matrix** (Both)
    - [ ] Scope in/out, bonus picks, roles and lead, working agreement
    - [ ] One row per assignment requirement (R-3.1.1 …) with an evidence column
  - [ ] **T1.1.2 Architecture and API contract** (Maaz)
    - [ ] Diagram, service and port table, sync vs queue calls
    - [ ] `openapi.yaml` for `/query`, `/ingest`, `/health`; error model and `X-Request-ID`
  - [ ] **T1.1.3 Engineering rules and Definition of Done** (Umair)
    - [ ] Branch, commit, review and testing rules; how to run locally
    - [ ] DoD checklist copied into the PR template

- [ ] **F1.2 GitHub config and board** · M0 · Both
  - [ ] **T1.2.1 Repo and rulesets** (Maaz)
    - [ ] Protect `main`: PR, 1 approval, required checks, no force push
    - [ ] Squash merge only; CODEOWNERS
  - [ ] **T1.2.2 Templates** (Umair)
    - [ ] PR template; issue templates for epic, feature, task, bug, experiment
  - [ ] **T1.2.3 Labels, milestones and board** (Umair)
    - [ ] Type, area and priority labels; milestones M0 to M4 with dates
    - [ ] Projects board with Status, Owner, Milestone fields; auto-move on merge

- [ ] **F1.3 CI pipeline** · M0 to M1 · Umair
  - [ ] **T1.3.1 `ci.yml`** (M0)
    - [ ] ruff, mypy, pytest matrix over services, Docker build with cache
    - [ ] Conventional Commit check on PR titles
    - [ ] After the first run, repo owner adds the checks as required in the `protect-main` ruleset (Settings → Rules → Rulesets → Require status checks to pass + up to date); later add `compose-smoke` once `smoke.yml` runs
  - [ ] **T1.3.2 `smoke.yml`** (M1)
    - [ ] Compose up with llm-mock, wait for health checks
    - [ ] Ingest 2 PDFs, run 3 queries, assert citations and one abstention; dump logs on failure
  - [ ] **T1.3.3 Security checks** (M1)
    - [ ] gitleaks in pre-commit and CI; Dependabot for pip, Docker, Actions

## E2 Dataset and ingestion (Umair)

- [ ] **F2.1 Dataset snapshot and manifest** · M0 · Umair
  - [x] **T2.1.1 Download script and manifest**
    - [x] Download the policy PDFs once; `data/manifest.json` with name, URL, size, SHA-256, date
    - [x] Store PDFs outside git (shared drive or release asset)
  - [ ] **T2.1.2 Dataset doc**
    - [x] Policy list by type (motor, home, travel, …), known parsing issues (`docs/DATASET.md`)
    - [ ] Send to the instructor for approval

- [x] **F2.2 Parsing and chunking** · M0 · Umair
  - [x] **T2.2.1 PDF parser**
    - [x] PyMuPDF text per page; strip headers, footers and extra whitespace
    - [x] Flag pages with almost no text (scanned); OCR them with Tesseract
  - [x] **T2.2.2 Chunker**
    - [x] Token-based size and overlap from config (256 / 512 / 1,024; 0 / 10 / 20%)
    - [x] Detect section headings and attach them to chunks
  - [x] **T2.2.3 Chunk schema in `libs/common`**
    - [x] `doc_id`, `doc_hash`, `doc_version`, `policy_type` (indexed), `page`, `section`, `chunk_index`, `text`
    - [x] Unit tests on a sample PDF

- [ ] **F2.3 Queue and workers** · M1 · Umair
  - [ ] **T2.3.1 Ingestion API**
    - [ ] `POST /ingest` (upload or path), validate type and size, push job to a Redis list
    - [ ] `GET /ingest/{job_id}` status
  - [ ] **T2.3.2 Worker**
    - [ ] Block on the Redis list, parse, chunk, embed in batches (dense + BM25 sparse), upsert to Qdrant
    - [ ] Runs as N replicas: `--scale ingestion-worker=3`
  - [ ] **T2.3.3 Ingestion metrics and logs**
    - [ ] Chunks per second, documents indexed, failures; JSON log per job

- [ ] **F2.4 Dedupe and versioning** · M1 · Umair
  - [ ] **T2.4.1 Duplicate check**
    - [ ] Skip a file whose SHA-256 is already indexed; log `duplicate_skipped`
    - [ ] Deterministic point IDs (uuid5 of hash + chunk index) so retries cannot duplicate
  - [ ] **T2.4.2 New versions**
    - [ ] Same `doc_id`, new hash: index new points, then delete old ones by filter

- [ ] **F2.5 Failure handling** · M1 · Umair
  - [ ] **T2.5.1 Bad input does not crash ingestion**
    - [ ] Corrupt, empty, password-protected and non-PDF files: log, dead-letter list, continue
    - [ ] Tests with each bad file type

## E3 Embedding service (Umair, Maaz for the cache)

- [x] **F3.1 Embedder API** · M0 · Umair
  - [x] **T3.1.1 Embed endpoint**
    - [x] `POST /embed` with a batch of texts; bge-small-en-v1.5 baked into the image
    - [x] Same normalisation for documents and queries (bge query prefix for queries)
  - [x] **T3.1.2 Health and metrics**
    - [x] Liveness and readiness (model loaded); embed latency histogram, batch size

- [ ] **F3.2 Redis embedding cache** · M3 · Maaz (same Redis cache code as the answer cache)
  - [ ] **T3.2.1 Cache by text hash**
    - [ ] Key on model name + text hash, TTL; hit and miss counters
    - [ ] Measure latency with and without cache for the report

## E4 Query pipeline (Maaz)

- [ ] **F4.1 Query API and retrieval** · M0 · Maaz
  - [ ] **T4.1.1 `POST /query`**
    - [ ] Request-ID middleware from `libs/common`; embed the query via the embedder
    - [ ] Qdrant search with top-k from config; return chunks with payload
  - [ ] **T4.1.2 Retrieval statistics**
    - [ ] Histogram of top score, number of hits, retrieval latency; retrieved `doc_id`s in the log
  - [ ] **T4.1.3 Cross-document retrieval**
    - [ ] Detect policy types named in the question (motor, home, travel, …)
    - [ ] Two or more types: top-3 per type via Qdrant payload filter, then merge

- [ ] **F4.2 LLM client** · M1 · Maaz
  - [ ] **T4.2.1 Groq client with timeout**
    - [ ] OpenAI-compatible client, 15 s timeout, key from a Docker secret
    - [ ] Unit test with a mocked response
  - [ ] **T4.2.2 Bounded retries and fallback**
    - [ ] tenacity: 3 attempts, exponential backoff on 429 and 5xx
    - [ ] Rotate across `GROQ_API_KEYS` on 429, then fall back to `openai/gpt-oss-20b`; graceful 503 with a clear message after the last attempt
  - [ ] **T4.2.3 Token and cost metrics**
    - [ ] `llm_tokens_total{direction}`, `llm_cost_usd_total` from a price table; LLM latency histogram

- [ ] **F4.3 Prompt, citations and abstention** · M1 · Maaz
  - [ ] **T4.3.1 Prompt template**
    - [ ] Numbered context blocks with doc, page, section; cite as [n]; answer only from context
  - [ ] **T4.3.2 Abstention**
    - [ ] Abstain without calling the LLM when the top score is under a threshold
    - [ ] Abstain when the LLM returns the agreed "not in documents" marker; `abstained=true`
  - [ ] **T4.3.3 Response shape and tests**
    - [ ] `answer`, `sources[]` (doc, page, section, score), `latency_ms`, `request_id`
    - [ ] Tests with the spacecraft and Bitcoin questions

- [ ] **F4.4 Reranker** · M3 · Maaz
  - [ ] **T4.4.1 Cross-encoder rerank**
    - [ ] bge-reranker-base: retrieve 20, rerank to top 5; on/off flag in config
    - [ ] Rerank latency metric

- [ ] **F4.5 Answer cache** · M3 · Maaz
  - [ ] **T4.5.1 Redis exact-query cache**
    - [ ] Key on normalised question + config hash, TTL; hit and miss counters

- [ ] **F4.6 Hybrid search** · M2 · Umair (T4.6.1 sparse indexing), Maaz (T4.6.2 hybrid query)
  - [ ] **T4.6.1 Sparse vectors at ingestion**
    - [ ] fastembed `Qdrant/bm25` sparse embeddings for each chunk, stored as the `sparse` named vector
    - [ ] Same tokenisation for queries; unit test that exact clause words match
  - [ ] **T4.6.2 Hybrid query**
    - [ ] Qdrant Query API: dense top-20 + sparse top-20 prefetch, RRF fusion, then top-k (or rerank)
    - [ ] `RETRIEVAL_MODE=dense|hybrid` config flag; per-mode latency metric

## E5 Vector database (Umair)

- [x] **F5.1 Single node** · M0 · Umair
  - [x] **T5.1.1 Qdrant service and collection**
    - [x] Named volume for persistence; init script creating the collection with named vectors `dense` (384 dims, cosine) and `sparse` (BM25, IDF modifier)
    - [x] Payload indexes on `doc_id` and `doc_hash`

- [ ] **F5.2 3-node cluster** · M2 · Umair
  - [ ] **T5.2.1 Distributed mode**
    - [ ] 3 Qdrant nodes with cluster enabled, a volume each
    - [ ] Collection with `shard_number=2`, `replication_factor=2`; check placement via the cluster API
  - [ ] **T5.2.2 Node-failure check**
    - [ ] Stop one node during queries; record what keeps working and what fails

## E6 Deployment and scaling (Maaz)

- [ ] **F6.1 Compose baseline** · M0 · Maaz
  - [ ] **T6.1.1 `docker-compose.yml`**
    - [ ] Health checks, `depends_on` with `condition: service_healthy`, restart policies
    - [ ] CPU and memory limits per service; `.env.example`

- [ ] **F6.2 Secrets** · M1 · Maaz
  - [ ] **T6.2.1 Docker secrets**
    - [ ] API keys as compose secrets, read with pydantic-settings
    - [ ] Log filter that redacts key, token and authorization fields

- [ ] **F6.3 Gateway and replicas** · M2 · Maaz
  - [ ] **T6.3.1 Traefik**
    - [ ] Docker provider labels for query-api and ingestion-api; round robin; Traefik metrics on
  - [ ] **T6.3.2 Scaling demo**
    - [ ] `--scale query-api=4 --scale embedder=2`; per-replica request counts in Grafana
    - [ ] Timeouts on every internal HTTP call

- [ ] **F6.4 VM deploy and live URL** · M4 · Maaz
  - [ ] **T6.4.1 Cloud VM**
    - [ ] Provision VM, install Docker, clone repo, add secrets, `docker compose up --build -d`
  - [ ] **T6.4.2 Public URLs**
    - [ ] Cloudflare Tunnel for Grafana and the API; Grafana admin login set, anonymous viewer for dashboards

## E7 Observability (Maaz, Umair for logs)

- [ ] **F7.1 Metrics** · M2 · Maaz
  - [ ] **T7.1.1 Shared instrumentation in `libs/common`**
    - [ ] Request count, error count, latency histogram (P50/P95/P99) for every FastAPI service
    - [ ] Stage histograms: embed, retrieve, rerank, LLM
  - [ ] **T7.1.2 Prometheus scrape config**
    - [ ] All services, Qdrant `/metrics`, cAdvisor, Traefik, Redis exporter

- [ ] **F7.2 Centralized logs** · M2 · Umair
  - [ ] **T7.2.1 Structured logs**
    - [ ] structlog JSON: timestamp, service, request_id, latency_ms, doc_ids, error, LLM failure reason
  - [ ] **T7.2.2 Alloy to Loki**
    - [ ] Alloy ships Docker logs to Loki; Loki datasource in Grafana; trace one request ID across services

- [ ] **F7.3 Dashboards** · M2 · Maaz
  - [ ] **T7.3.1 RAG overview dashboard**
    - [ ] Throughput, P50/P95/P99, error rate, stage latency, tokens, cost, abstention rate
  - [ ] **T7.3.2 Infrastructure dashboard**
    - [ ] CPU and memory per container, Qdrant vector count and latency, ingestion throughput
    - [ ] Provisioned from JSON in `infra/grafana`

- [ ] **F7.4 Alerts** · M2 · Maaz
  - [ ] **T7.4.1 Alert rules**
    - [ ] P95 latency > 5 s for 2 min; error rate > 5% for 2 min; `up == 0` for 1 min
    - [ ] Trigger each on purpose and screenshot it firing

## E8 Evaluation (Umair)

- [ ] **F8.1 Question set** · M1 to M2 · Both: each writes half and verifies the other's half
  - [ ] **T8.1.1 First 25 questions** (Umair, Mon 7 Dec)
    - [ ] Simple factual and exclusions first; reference answer and source page for each
  - [ ] **T8.1.2 Remaining questions to 50+** (Maaz, Tue 8 Dec)
    - [ ] Complex, cross-document, unanswerable, irrelevant
    - [ ] Cross-verification: each person checks the other's half against the PDFs

- [ ] **F8.2 Ragas runner** · M2 · Umair
  - [ ] **T8.2.1 Evaluation script**
    - [ ] Calls `/query` per question; saves answer, contexts, latency
    - [ ] Throttles to the rate limit; resumes after failures
  - [ ] **T8.2.2 Metrics and report**
    - [ ] Faithfulness, answer relevancy, context precision, context recall, answer correctness (Groq judge, throttled to the free-tier limits; run overnight if needed)
    - [ ] Abstention accuracy scored separately for unanswerable and irrelevant
    - [ ] JSON + Markdown table output; baseline run Tuesday night
  - [ ] **T8.2.3 (Stretch) RAG quality panel in Grafana** (Umair)
    - [ ] Push each run's Ragas scores and abstention accuracy to a Prometheus Pushgateway, labelled by config
    - [ ] Grafana "RAG quality" panel showing scores per run and config

- [ ] **F8.3 Experiments** · M3 · Umair
  - [ ] **T8.3.0 Retrieval mode: dense / hybrid / hybrid + rerank** (30-question subset)
  - [ ] **T8.3.1 Chunk size 256 / 512 / 1,024** (one collection per setting, 30-question subset)
  - [ ] **T8.3.2 Top-k 3 / 5 / 10**
  - [ ] **T8.3.4 Results table and trade-off notes** (quality, latency, resources, cost)

## E9 Load and reliability testing (Maaz)

- [ ] **F9.1 Simulated LLM** · M2 · Maaz
  - [ ] **T9.1.1 llm-mock service**
    - [ ] OpenAI-compatible endpoint with configurable latency and error rate; switch by env var

- [ ] **F9.2 Load tests** · M3 · Maaz
  - [ ] **T9.2.1 Locust scenarios**
    - [ ] Question pool from the eval set; 1 / 10 / 25 / 50 / 100 users
  - [ ] **T9.2.2 Run matrix**
    - [ ] Script: replicas 1 / 2 / 4 x 5 workloads, headless, CSV + `docker stats` capture
    - [ ] Real LLM at 1 and 10 users only, reported separately; document rate limits
  - [ ] **T9.2.3 Graphs**
    - [ ] Throughput, avg and P95 latency, error rate, CPU by replica count

- [ ] **F9.3 Failure scenarios** · M3 · Maaz (Umair for ingestion cases)
  - [ ] **T9.3.1 Service failures** (Maaz): kill embedder replica, LLM unavailable, 100-user overload; (Umair): stop a Qdrant node
  - [ ] **T9.3.2 Data failures** (Umair): invalid upload, duplicate upload
  - [ ] **T9.3.3 Abstention check** (Maaz): no relevant context returns an abstention
  - [ ] **T9.3.4 Evidence table**: injection method, expected vs actual, screenshot of metric or log

## E10 Submission (Both)

- [ ] **F10.1 README and API docs** · M4 · Maaz
  - [ ] **T10.1.1 README**
    - [ ] Prerequisites, `.env` and secrets, `docker compose up --build -d`, scaling commands
    - [ ] API docs (OpenAPI link), dataset, evaluation questions with answers, live URLs

- [ ] **F10.2 Technical report** · M4 · Both
  - [ ] **T10.2.1 Architecture and design decisions** (Maaz)
  - [ ] **T10.2.2 Experiments and evaluation results** (Umair)
  - [ ] **T10.2.3 Load, reliability, bottlenecks, limitations, improvements** (Maaz, Umair reviews)

- [ ] **F10.3 Demo** · M4 · Both
  - [ ] **T10.3.1 Demo script and backup**
    - [ ] Pre-ingested data, scripted questions, scaling and failure demo steps
    - [ ] Backup screen recording; rehearse twice

## Related links

- Strategy and playbook (shared doc): https://claude.ai/artifact/PTSVJWnoPh3SqJoqcgdBhS
- Dataset (policy wordings): https://ublinsurers.com/media/policy-wordings
- Groq rate limits: https://console.groq.com/docs/rate-limits
