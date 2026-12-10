# Live demo script (about 10 minutes)

URL: https://claimwise.tail3f9a03.ts.net · Grafana: `/grafana` · Backup: screenshots in `docs/demo/` and the local stack (`docker compose up -d`).

Grafana needs a login (anonymous access is off): the marker uses the read-only `viewer` account (`./scripts/grafana_viewer.sh <password>` creates it).

Before you start: open the demo page and Grafana in two tabs; check `docker compose ps` shows everything healthy on the server.

| Min | Show | Say |
|---|---|---|
| 0 to 1 | Demo page | Two pipelines share one Qdrant cluster: offline ingestion and online query. Answers always carry citations, or the system abstains. |
| 1 to 3 | Ask: "Is flood damage covered under the motor policy?" Click a citation | Embedding, retrieval from Qdrant, prompt, Groq LLM. The cited page opens in the PDF. Footer shows latency, model and request ID. |
| 3 | Ask: "Does travel insurance cover damage to a spacecraft?" then "What is the price of Bitcoin today?" | Abstains instead of inventing an answer. Evaluation scores this separately: 5/5 unanswerable and 5/5 irrelevant. |
| 3 to 5 | Click **+**, upload a PDF, ask about it | Offline pipeline: queue, worker, OCR if scanned, chunking, embedding, upsert, with queries still running. Upload the same file again: "already indexed". Upload a text file renamed .pdf: it fails with a reason and the worker keeps going. |
| 5 to 7 | Grafana: RAG overview, then Logs | Throughput, P50/P95/P99, stage latency, tokens and cost, abstention rate. In Logs paste the Request ID from the footer to follow one request across query-api and embedder. |
| 7 to 8 | Terminal: `docker compose up -d --scale query-api=4`, send a few questions, then show the per-replica throughput panel in Grafana (RAG overview) | Gateway round-robins over healthy replicas. |
| 8 to 9 | `docker kill` one embedder replica while asking questions; show the alert firing in Prometheus | Requests continue through the other replica; alerts: TargetDown, NoHealthyInstance, HighP95Latency, HighErrorRate. |
| 9 to 10 | `docs/REPORT.md` tables and graphs | Evaluation (Ragas), experiments, load test graphs, failure table, limitations. |

## If something fails

- LLM rate-limited or down: ask again after a minute; or show a saved answer screenshot. The system returns a clean 503, which is itself a documented reliability result.
- Server unreachable: run the stack locally (`docker compose up -d`, then `python scripts/ingest_dataset.py`) and demo on http://localhost:8080.
- Public URL not loading: use the SSH tunnel `ssh -L 8080:localhost:8080 ubuntu@<ip>`.
