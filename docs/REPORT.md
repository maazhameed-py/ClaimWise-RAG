# ClaimWise-RAG: Technical report

## 1. Summary

ClaimWise answers insurance-policy questions with page-level citations, or says it cannot find the answer. It is two independently deployable pipelines (offline ingestion, online query) sharing a Qdrant cluster, run with Docker Compose on one AWS EC2 instance, observed with Prometheus, Grafana and Loki, evaluated with Ragas and load-tested with Locust. Section numbers follow the assignment (3 to 9).

## 2. Architecture and design decisions

| Decision | Why | Trade-off |
|---|---|---|
| Two pipelines, queue between upload and processing (Redis list, job hash, dead-letter list) | Uploads return `202` at once; OCR and embedding cannot slow queries; workers scale on their own | Redis is a single point of failure for jobs (AOF enabled) |
| Separate `embedder` service used by both pipelines | One embedding model for indexing and querying, as required; scales on its own | One more network hop (about 50 ms) |
| Qdrant 3 nodes, 3 shards, replication factor 2, write consistency 1 | Survives one node down for reads and writes | 6 shard copies on a 2 vCPU host; memory bound |
| Named vectors: dense (bge-small, 384) and sparse (BM25) | Sparse is indexed for hybrid use | Hybrid retrieval is implemented but off by default (`HYBRID=true`); it gave no clear gain on this question set (section 4) |
| Chunks split on section boundaries, 512 tokens, 10% overlap, section and page in the payload | Citations point to a page and section | OCR'd pages (3 of 5 documents) carry typos that propagate to chunks |
| Deterministic point IDs (uuid5) and SHA-256 document hash | A retried job overwrites rather than duplicates; a repeated upload is skipped | A changed file with the same name is a new document |
| Abstention by three gates: similarity threshold (0.30), "not found" from the model, and no valid citation | The assignment rewards refusing unsupported answers | Some answerable questions are refused (Section 5) |
| Traefik gateway: round robin over healthy replicas, per-client rate limit on `/query`, basic auth on `/ingest` | Load balancing and backpressure without writing a proxy | Health checks decide routing: a dependency outage must not mark replicas unhealthy (liveness check) |
| LLM client: bounded retries, one API key per attempt, fallback model, then a clear 503 | A single rate-limited key does not fail a request | Added latency on failures |
| Public access through Tailscale Funnel to a loopback-only gateway | No inbound port, fixed HTTPS URL, no domain needed | Depends on a third party |

## 3. Offline pipeline results

The five UBL policy PDFs (62 pages, three scanned) become 210 chunks with the default settings. Parsing takes about a minute, almost all of it OCR. Behaviours verified by tests and on the live server: duplicate upload skipped, invalid, empty and encrypted files fail with a reason, a bad job does not stop the worker, queries keep answering during ingestion, a queue outage pauses the worker instead of crashing it.

## 4. Quality evaluation

**Method.** 50 hand-written questions over the five policies (`eval/questions.jsonl`, reference answers checked by the team): 15 simple factual, 10 complex conditional, 10 cross-document, 5 exclusions, 5 unanswerable and 5 irrelevant. `eval/run_eval.py` asks each through the public API and `eval/score.py` computes judge-free metrics plus Ragas (faithfulness, answer relevancy, context precision, context recall, answer correctness) on the 40 answerable questions. The judge is `openai/gpt-oss-20b` on Groq. Raw answers and scores are in `eval/results/`.

**Baseline** (512-token chunks, top-k 5, `gpt-oss-120b`): the system answered 36 of 40 answerable questions (0.90), found a correct source page for 95% of them (retrieval hit), cited a correct page in 82.5% of them (citation hit), and refused all 10 unanswerable and irrelevant questions (1.0). Mean latency was 613 ms (p95 927 ms) over the public API.

**Experiments**, one change at a time against the baseline:

| Config | Answered when answerable | Retrieval hit | Citation hit | Abstain: unanswerable / irrelevant | Mean / p95 latency (ms) |
|---|---|---|---|---|---|
| Baseline (chunk 512, top-k 5, 120b) | 0.900 | 0.950 | 0.825 | 1.0 / 1.0 | 613 / 927 |
| Top-k 3 | 0.850 | 0.950 | 0.800 | 1.0 / 1.0 | 615 / 1084 |
| Top-k 10 | 0.825 | 0.950 | 0.775 | 1.0 / 1.0 | 560 / 978 |
| LLM `gpt-oss-20b` | 0.850 | 0.950 | 0.800 | 1.0 / 1.0 | 529 / 914 |
| Chunk size 256 | 0.900 | 0.950 | 0.850 | 1.0 / 1.0 | 499 / 1000 |
| Chunk size 1024 | 0.825 | 0.975 | 0.775 | 1.0 / 1.0 | 520 / 948 |

With 40 answerable questions one question is 0.025, so differences of one or two questions are within noise; only the direction of larger effects is reported.

- **Retrieval depth.** More context did not help: top-10 answered less often than top-5 and cited the right page less often, and top-3 answered less often too. Top-5 is the best of the three. We did not investigate why; a longer context may make the model more likely to answer "not found" or to cite the wrong block.
- **Model.** The 120b model answered 5 points more often than 20b with the same retrieval, at a small latency cost, so it stays the main model and 20b serves as the fallback.
- **Chunk size.** 256-token chunks matched the baseline's answer rate with the best citation accuracy (0.85), because a small chunk points to the exact page. 1024-token chunks found the right page most often (0.975) but answered less, since the answer is diluted in a large passage. Chunk size 512 or 256 is a good choice; 256 is a candidate default.
- **Ragas.** Baseline: faithfulness 0.70, answer relevancy 0.85, context precision 0.61, context recall 0.82, answer correctness 0.66. Top-3: 0.57, 0.85, 0.60, 0.82, 0.65. Faithfulness falls with less context. Top-10 scores (0.67, 0.83, 0.69, 0.85, 0.69) are partial: Groq's daily limit for the judge model (200,000 tokens per organisation) ran out and 28% of the judge calls for that run failed, none of them in the first 29 questions. The baseline and top-3 runs lost 9% and 7.5% of judge calls. The LLM and chunk-size experiments were therefore scored without the judge; the table above uses only judge-free metrics so all six configurations are comparable.

**Failure analysis.** Four answerable baseline questions were wrongly refused with "I could not find this": two cross-document questions (Q26, Q33) and two questions asking for a list of exclusions (Q38, Q40). For Q26 and Q33 Ragas context recall is 1.0, so the right passages were retrieved and the refusal came from the model or the citation gate; for Q38 and Q40 context recall is 0, so retrieval missed the passage. We have not confirmed the root causes. The refusal gates are deliberately strict: a wrong confident answer about a claim is worse than "I could not find it". Improvement options are a reranker and better handling of list-style questions. Hybrid retrieval was tried (next paragraph).


**Hybrid retrieval experiment.** Dense and BM25 results are fused with reciprocal rank fusion (`HYBRID=true`, off by default; the abstain threshold still uses the dense score). Same 50 questions, judge-free metrics, one run each:

| Metric | Dense (baseline) | Hybrid |
|---|---|---|
| Retrieval hit rate | 0.95 | 0.975 |
| Citation hit rate | 0.825 | 0.875 |
| Answered when answerable | 0.90 | 0.875 |
| Abstained on unanswerable / irrelevant | 1.0 / 1.0 | 1.0 / 1.0 |
| Latency p50 / p95 (ms) | 627 / 927 | 554 / 1131 |

On the 40 answerable questions the right page was in the retrieved set for 92.5% (dense) and 95% (hybrid) of questions, with a mean reciprocal rank of 0.784 and 0.779. Per question, hybrid gained 4 (Q09, Q20, Q26, Q40) and lost 4 (Q31, Q32, Q36, Q37); a second dense run changed 2 questions with identical retrieval, so model non-determinism alone moves a few questions. Retrieval is deterministic: the dense rerun returned the same pages as the baseline for all 50 questions, while hybrid changed the retrieved page set on 39. Conclusion: a small retrieval gain (about one question) and no clear end-to-end gain, so hybrid stays off. This was not judged with Ragas, and 50 questions with one run cannot show a small effect; whether it helps on exact-term documents such as clause numbers or codes, or on other uploaded documents, was not tested. Results: `eval/results/hybrid-*` and `eval/results/dense-rerun-*`.

## 5. Load testing

**Setup.** Locust against the public gateway on the same host (so the numbers include Traefik), 60 s per cell, 1 to 100 virtual users with 1 to 2 s think time, 1, 2 and 4 replicas of `query-api` and `embedder` (`loadtest/run_matrix.sh`). To measure the infrastructure and not Groq's free-tier limits, the LLM was replaced by `llm-mock` with 800 ms (+/- 300 ms) latency; the per-client rate limit was lifted for the test. Raw CSVs and graphs are in `loadtest/results/mock/`.

| Replicas | Users | Req/s | Avg ms | P95 ms | Errors % | Peak CPU % | Peak mem MiB |
|---|---|---|---|---|---|---|---|
| 1 | 1 | 0.4 | 874 | 1100 | 0.0 | 16 | 564 |
| 1 | 10 | 4.3 | 845 | 1100 | 0.0 | 23 | 567 |
| 1 | 25 | 10.5 | 876 | 1100 | 0.0 | 45 | 568 |
| 1 | 50 | 20.3 | 883 | 1200 | 0.0 | 75 | 573 |
| 1 | 100 | 31.3 | 1449 | 2100 | 0.0 | 102 | 586 |
| 2 | 1 | 0.4 | 908 | 1100 | 0.0 | 20 | 572 |
| 2 | 10 | 4.3 | 853 | 1100 | 0.0 | 22 | 580 |
| 2 | 25 | 10.6 | 842 | 1100 | 0.0 | 34 | 572 |
| 2 | 50 | 20.5 | 885 | 1200 | 0.0 | 48 | 572 |
| 2 | 100 | 31.8 | 1422 | 2200 | 0.0 | 109 | 585 |
| 4 | 1 | 0.4 | 819 | 1100 | 0.0 | 20 | 571 |
| 4 | 10 | 4.3 | 845 | 1100 | 0.0 | 24 | 575 |
| 4 | 25 | 10.5 | 852 | 1100 | 0.0 | 31 | 573 |
| 4 | 50 | 20.5 | 879 | 1200 | 0.0 | 47 | 573 |
| 4 | 100 | 30.5 | 1532 | 2400 | 0.0 | 44 | 583 |

![Throughput](../loadtest/results/mock/throughput.png)
![p95 latency](../loadtest/results/mock/p95_latency.png)
![CPU](../loadtest/results/mock/cpu.png)
![Memory](../loadtest/results/mock/memory.png)
![Errors](../loadtest/results/mock/errors.png)

**Reading the results.**
- No request failed in any of the 15 runs, up to 100 simultaneous users.
- Up to 50 users the latency is the mock's own 800 ms plus about 50 to 80 ms of system overhead (embedding, retrieval, gateway). The system adds little on top of the LLM.
- At 100 users latency rises to about 1.4 to 1.5 s (p95 2.1 to 2.4 s). The test is closed-loop, so requests per second is set by the number of users and their think time (about 31 at 100 users); the latency rise is the sign that the host is saturating.
- More replicas did not help: 1, 2 and 4 replicas give the same throughput, and 4 replicas had the worst p95 at 100 users. All replicas, Qdrant (three nodes), the gateway and the load generator share one 2 vCPU machine, so replicas compete for the same cores. Scaling out needs more hosts, not more containers on this one.
- Memory is flat at about 0.6 GiB for the application containers.

**Real LLM (small).** One and three users for 20 s against the real Groq API (`loadtest/results/real/`): 0.5 and 1.6 requests/s, average 624 and 563 ms, p95 about 950 ms, no errors. The run is deliberately tiny: Groq's free tier allows only about 200,000 tokens a day per organisation for the 20b model and similar for 120b, so a real-LLM load test at 50 to 100 users would exhaust the day's quota in minutes and measure Groq's limits, not ours. With the per-client rate limit on, a burst above 10 requests returns `429` with `Retry-After` instead of queueing.


## 6. Reliability and fault tolerance

Each scenario was run on the AWS server with `scripts/failure_tests.sh`; services are restored after each one. Evidence: `eval/results/failure-tests.md`.

| Scenario | What was done | Observed | Result |
|---|---|---|---|
| Embedding replica fails | 2 embedder replicas; one killed during traffic | 10 of 10 requests ok before, 15 of 15 after the kill | Pass |
| Qdrant node fails | `qdrant-3` stopped (3 nodes, replication 2) | retrieval during the outage: 10 of 10 ok | Pass |
| LLM API unavailable | `query-api` pointed at a dead LLM endpoint | HTTP 503 `llm_unavailable` with a clear message in 2.5 s (retries, then fallback model, then error) | Pass |
| Invalid document | text file named `bad.pdf` | HTTP 415 `unsupported_media_type` ("Only PDF files are accepted"), rejected by file signature before any job | Pass |
| Duplicate document | Motor policy uploaded again | `duplicate_skipped`, 0 new chunks | Pass |
| High concurrent load | 60 requests, 30 in parallel from one client | 11 answered, 49 rejected with `429` (rate limit) and none failed with a 5xx | Pass |
| Relevant context unavailable | question the documents cannot answer | "I could not find this in the policy documents.", no sources, no LLM call | Pass |

Additional behaviours verified by tests: an empty or encrypted PDF fails with a reason, a malformed job lands in the dead-letter list without stopping the worker, queries keep working while ingestion runs, and a Redis outage pauses the worker instead of crashing it. All containers use `restart: unless-stopped`, so the stack comes back after a host reboot.


## 7. Bottlenecks, limitations and improvements

**Bottlenecks**
- **One host.** Everything runs on one 2 vCPU, 8 GB instance, so replicas, Qdrant nodes and OCR compete for CPU. This is the limit on scaling (Section 5), and it is also a single point of failure: the three Qdrant nodes protect against a node or container failing, not against the host failing.
- **OCR.** Three of the five documents are scans; OCR takes about a minute for the dataset and OCR typos propagate into chunks.
- **LLM.** Groq's free tier caps tokens per day and requests per minute per organisation; rotating nine keys does not raise the organisation limit. It also limited the Ragas judge (Section 4).
- **Redis** holds the job queue and job state in one instance (AOF on), so it is a single point of failure for ingestion, although queries do not depend on it.

**Limitations**
- Retrieval is dense only. Sparse (BM25) vectors are indexed but not queried, there is no reranker and there is no response cache.
- Uploaded documents are visible to every user of the site; there are no accounts or per-user storage. Uploads need the upload password because anyone could otherwise add content.
- Password-protected PDFs are rejected, not unlocked. A worker killed mid-job leaves the job in the `running` state. There is no document versioning beyond a hash check.
- The Ragas scores are from a small judge model and a 40-question set, so they are noisy; judge-free metrics are the reliable comparison.

**Improvements, in priority order**
1. A reranker, targeting the cross-document and conditional questions. Hybrid retrieval is already built (no clear gain on these 50 questions); testing it on exact-term documents needs a larger question set and several runs per setting.
2. Better OCR or a text-layer fallback for the scanned pages, and a check of why list-style questions are missed.
3. A response cache in Redis for repeated questions, and a paid LLM tier for load testing and a stable judge.
4. Move to two or more hosts (or a managed Qdrant) so replicas add real capacity, and run Redis with a replica.
5. Per-user sessions with private uploads.
