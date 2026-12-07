# CLAUDE.md: ClaimWise RAG

Scalable, observable RAG for insurance policy Q&A (FastAPI services, Qdrant cluster, Docker Compose, Prometheus/Grafana/Loki, Ragas, Locust). Deadline 10 Dec 2026.
Source of truth: `docs/PROJECT_OVERVIEW.md` (design), `docs/DEV_PLAN.md` (tasks), `docs/ENGINEERING_RULES.md` (rules). Read only the section you need, not whole files.

## How to work
- One PR group (see `docs/DEV_PLAN.md`, PR grouping) at a time, on its own branch `<type>/<issue#>-<name>`. Stay inside that group's scope; list anything else as a follow-up instead of doing it.
- Plan first in 3 to 6 bullets, then implement. Ask only if a decision changes the design.
- Read only the files you need. Search (grep/glob) before opening files; never read `data/`, PDFs, lock files, `.venv/` or generated results.
- Keep replies short: what changed, how to test, open questions. No long explanations unless asked.
- Never commit secrets; never touch `.env`; never push to `main`; never skip or delete tests to get green.

## Code: minimum code, maximum impact
- Write the smallest change that fully solves the task. No speculative features, no "might need later" options, no unused parameters.
- Reuse before writing: check `libs/common` (settings, logging, metrics, request ID, chunk schema, HTTP client with timeout/retry) and the standard library first.
- Prefer well-known libraries over hand-rolled code (FastAPI, httpx, tenacity, pydantic-settings, structlog, qdrant-client, fastembed).
- No dead code, no commented-out code, no debug prints, no duplicated logic, no wrapper classes that add nothing.
- Small, typed functions with clear names; docstrings only where the "why" isn't obvious. No comments that repeat the code.
- Config via `pydantic-settings`, never hard-coded values (timeouts, top-k, chunk size, model names).
- Every outbound call has a timeout; retries are bounded (tenacity, max 3, only on timeouts/429/5xx).
- Efficient by default: batch embeddings and Qdrant upserts, async I/O in services, load models once at startup, no N+1 calls.
- Edit existing files in place; create a new file only when needed. Don't reformat unrelated code.

## Tests and checks
- Add or update tests for the behaviour you changed (pytest; mock LLM and HTTP with respx; no network or model downloads in unit tests).
- Before finishing, run only what is relevant: `ruff check --fix`, `ruff format`, `mypy <changed paths>`, `pytest <changed service>`. Fix failures; don't add `# noqa` or `type: ignore` without a reason.

- Before opening a PR, review the whole diff against each task's checklist and `docs/openapi.yaml`. Test what must not match or be accepted, keep framework behaviour you wrap (e.g. exception headers), validate caller input, and say what was not verified.

## Stack conventions
- Python 3.12, uv workspace, one `pyproject.toml` per service.
- Services expose `/health/live`, `/health/ready`, `/metrics`; log JSON with `request_id`.
- Qdrant collection uses named vectors `dense` (bge-small, 384, cosine) and `sparse` (BM25); chunk payload: `doc_id, doc_hash, doc_version, page, section, chunk_index, text`.
- Commits and PR titles: Conventional Commits, e.g. `feat(worker): skip duplicate documents by hash`.
