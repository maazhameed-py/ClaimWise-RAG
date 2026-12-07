# ClaimWise RAG: Engineering Rules

> How we build, test, review and ship. Both teammates follow these rules for every change, including docs.
> If a rule gets in the way, change it through a PR to this file, not by skipping it. Last updated: 6 December 2026.

## 1. The workflow, end to end

```
Issue (task) → branch → commits → PR → CI green → review → squash merge → auto-deploy/release
```

1. **No work without an issue.** Every change starts from a task issue in `DEV_PLAN.md` (or a new bug issue). Move it to *In progress* on the board and assign yourself.
2. **Branch from fresh `main`:** `git switch main && git pull && git switch -c feat/41-groq-client`.
3. **Commit small and often** using Conventional Commits (section 3).
4. **Open a PR early** (draft is fine) and link the issue with `Closes #41`.
5. **CI must be green** before asking for review.
6. **The other teammate reviews.** You never merge your own unreviewed PR.
7. **Squash merge**, delete the branch, the issue closes automatically and the card moves to *Done*.

## 2. Branches

- `main` is protected and always deployable. No direct pushes, no force pushes.
- Branch name: `<type>/<issue#>-<short-kebab-name>`; for a grouped PR, `<type>/pr<n>-<short-kebab-name>`, e.g. `feat/pr1-query-answers`
  - `feat/23-qdrant-upsert`, `fix/57-retry-timeout`, `docs/4-architecture`, `test/61-locust-scenarios`, `ci/12-smoke-test`, `chore/9-deps`
- One PR group from `DEV_PLAN.md` per branch; one PR closes several related issues. Branches live less than one day; rebase on `main` if it moved: `git fetch && git rebase origin/main`.

## 3. Commits (Conventional Commits)

Format: `<type>(<scope>): <imperative summary>`

| Type | Use for |
| --- | --- |
| `feat` | New behaviour |
| `fix` | Bug fix |
| `test` | Adding or fixing tests only |
| `docs` | Documentation only |
| `ci` | GitHub Actions, workflows |
| `perf` | Performance improvement |
| `refactor` | Code change with no behaviour change |
| `chore` | Dependencies, config, tooling |

Scopes: `ingestion`, `worker`, `embedder`, `query`, `llm`, `qdrant`, `gateway`, `obs`, `eval`, `loadtest`, `infra`, `docs`.

Examples: `feat(worker): skip duplicate documents by content hash` · `fix(llm): cap retries at 3 with backoff` · `test(query): abstain on out-of-domain questions`

The PR title must follow the same format; it becomes the squash commit on `main` and feeds the changelog.

## 4. Pull requests

**Size:** a PR covers a whole group and may close several issues, with `Closes` before each number. Split it only if it cannot be reviewed in one sitting.

**Every PR description contains** (the template enforces this):
- What and why, with `Closes #<issue>` and the requirement ID (e.g. `R-3.1.4`)
- How to test it (exact commands or curl calls)
- Evidence when relevant: test output, dashboard screenshot, eval numbers
- The Definition of Done checklist (section 11)

**Merge rules (enforced by branch protection):**
- 1 approval from the other teammate; approvals reset when new commits are pushed
- Required checks green: `lint`, `typecheck`, `test`, `docker-build`, `compose-smoke`
- All review conversations resolved
- Squash merge only

## 5. Code review

**Response time:** review within 2 hours during working hours (5-day deadline). If you cannot, say so in the PR.

**Reviewer checks:**
- [ ] Does it do what the issue asks, and nothing unrelated?
- [ ] Are there tests, and do they test behaviour, not implementation details?
- [ ] Every outbound call has a timeout; retries are bounded; failures return a clear error
- [ ] Metrics and structured logs added for new code paths; no secrets in logs
- [ ] Config comes from environment/secrets, not hard-coded
- [ ] Readable: clear names, no dead code, no commented-out blocks
- [ ] Docs updated if behaviour, API or setup changed

**Comment prefixes** so the author knows what is blocking:
- `blocking:` must be fixed before merge
- `suggestion:` improve if cheap, otherwise open a follow-up issue
- `question:` need an answer, not necessarily a change
- `nit:` style or taste, never blocks

Approve with comments when only suggestions and nits are left. Be specific and kind: comment on the code, not the person.

## 6. Code standards

- **Python 3.12**, dependencies managed with **uv** (`pyproject.toml` + `uv.lock` committed).
- **Formatting and linting:** `ruff format` and `ruff check` (rules: E, F, I, B, UP, S). No warnings on `main`.
- **Types:** type hints on every function; `mypy --strict` on `libs/common`, `mypy` default on services.
- **Configuration:** `pydantic-settings` classes; every variable listed in `.env.example`; no magic numbers in code (timeouts, top-k, chunk size live in config).
- **No `print`.** Use the shared structlog logger.
- **Shared code** (logging, metrics, request-ID middleware, chunk schema, settings base) lives in `libs/common`; never copy-paste it between services.
- **Pre-commit hooks** (install once with `pre-commit install`): ruff, ruff-format, mypy, gitleaks, end-of-file fixer.

## 7. Service standards (every service)

| Requirement | Rule |
| --- | --- |
| Health | `GET /health/live` (process up) and `GET /health/ready` (dependencies reachable, model loaded); used by Compose `healthcheck` |
| Timeouts | Every HTTP/DB/LLM call has an explicit timeout (defaults: internal 5 s, Qdrant 5 s, LLM 15 s) |
| Retries | tenacity, max 3 attempts, exponential backoff with jitter, only on retryable errors (timeouts, 429, 5xx) |
| Errors | Return JSON `{"error": {"code", "message", "request_id"}}` with a correct status code; never a stack trace |
| Request ID | Read `X-Request-ID` or create one; pass it on every downstream call; include it in every log line and response |
| Metrics | `/metrics` endpoint; request count, error count, latency histogram, plus stage-specific metrics |
| Logs | JSON to stdout: `timestamp`, `level`, `service`, `request_id`, `event`, `latency_ms`, plus context (doc_ids, error) |
| Stateless | No local state in online services; anything shared goes to Redis or Qdrant, so replicas are interchangeable |
| Resources | CPU and memory limits set in Compose |

## 8. Testing strategy

We use a test pyramid: many fast unit tests, fewer integration tests, a few end-to-end checks, plus the RAG-specific quality and performance tests.

| Level | What it tests | Tools | Where | Runs |
| --- | --- | --- | --- | --- |
| **Unit** | One function or class in isolation: chunker sizes and overlap, hash/dedupe logic, prompt builder, abstention rule, retry policy, config parsing | pytest, mocks for LLM/HTTP (respx) | `services/*/tests/unit` | Every PR (`test` job), under 2 min |
| **Integration** | A service with its real dependencies: worker → Qdrant upsert, query-api → embedder → Qdrant, Redis cache | pytest + Testcontainers (Qdrant, Redis) or Compose; LLM mocked | `services/*/tests/integration` | Every PR touching that service |
| **Smoke / end-to-end** | The whole stack starts and works: ingest 2 PDFs, ask 3 questions, get citations and one abstention | `docker compose` + pytest/curl, `llm-mock` | `tests/e2e` | Every PR (`compose-smoke` job) |
| **Regression (bugs)** | Every fixed bug gets a test that fails before the fix and passes after | pytest | next to the code it covers | Every PR |
| **Regression (RAG quality)** | Answer quality has not dropped: Ragas on a fixed 15-question subset compared with `eval/baseline.json`; fail if faithfulness or context recall drops by more than 0.05 | Ragas, real LLM | `eval/` | Nightly and on PRs labelled `run-eval` |
| **Full evaluation** | 50+ questions, all metrics, abstention accuracy, experiments | Ragas | `eval/` | Manually, per experiment |
| **Load / performance** | Throughput, latency, errors at 1 to 100 users and 1/2/4 replicas | Locust | `loadtest/` | Manually on the VM (M3) |
| **Reliability / chaos** | The 7 failure scenarios behave as expected | scripts + `docker stop`/`kill` | `tests/reliability` | Manually (M3), results in the report |

**Testing rules:**
- Unit tests never call a real LLM or the network, and never download models.
- Use pytest markers: `@pytest.mark.integration`, `@pytest.mark.e2e`, `@pytest.mark.eval`; the default `pytest` run is unit only.
- Coverage target: 70% for `libs/common` and the core logic (chunker, dedupe, prompt, abstention). Don't chase coverage in glue code.
- Test data: small fixture PDFs in `tests/fixtures/` (including one corrupt and one empty PDF for failure tests). Never commit the full dataset.
- A flaky test is a bug: fix it or open an issue the same day. Never skip a test to get a green build.
- Evaluation and load-test results are committed as files (`eval/results/`, `loadtest/results/`) with the commit SHA and config they ran on.

## 9. CI/CD pipeline

| Workflow | Trigger | Jobs | Must pass to merge |
| --- | --- | --- | --- |
| `ci.yml` | Every PR, push to `main` | `lint` (ruff), `typecheck` (mypy), `test` (unit + integration, matrix per changed service), `docker-build` (buildx with cache), PR-title check | Yes |
| `smoke.yml` | PRs touching `services/`, `libs/`, `infra/`, Compose | `compose-smoke`: build, start with `llm-mock`, wait for health, ingest, query, assert; upload logs on failure | Yes |
| `security.yml` | Every PR, weekly | gitleaks, pip-audit, Trivy image scan | Advisory (fix highs) |
| `eval-gate.yml` | Nightly, label `run-eval` | Ragas regression on 15 questions; posts a metrics table as a PR comment | Advisory, blocking if time allows |
| `release.yml` | Push to `main` | release-please changelog/tag; on tag: push images to GHCR, deploy to the VM (`docker compose pull && docker compose up -d`) | n/a |

**CI rules:**
- `main` red = stop and fix it first. Whoever merged the breaking PR fixes or reverts it within 1 hour.
- Only build/test what changed (path filters) so CI stays under 10 minutes.
- Never disable a check to merge.

## 10. Secrets and data

- Real keys live only in `.env` (git-ignored), Docker secrets and GitHub Actions secrets. `.env.example` has dummy values only.
- Keys are never pasted in chat, issues, PRs, logs or screenshots. The log redaction filter removes fields matching `key`, `token`, `secret`, `authorization`.
- Each teammate uses their own Groq keys locally (comma-separated in `GROQ_API_KEYS`); the shared deployment uses repo/VM secrets.
- If a key leaks: revoke it at the provider immediately, then clean up.
- The dataset snapshot is frozen; changing it needs a PR to the dataset doc and a new manifest.

## 11. Definition of Done

A task is done only when all of these are true:

- [ ] Linked issue and requirement ID
- [ ] CI green: lint, types, unit + integration tests, Docker build, compose smoke test
- [ ] New behaviour has tests; fixed bugs have a regression test
- [ ] Metrics and JSON logs for new code paths
- [ ] Timeouts and bounded retries on every outbound call
- [ ] Docs updated (README, API contract, ADR, this file) where affected
- [ ] No secrets or personal data in code, logs or commits
- [ ] Reviewed and approved by the other teammate, squash-merged, branch deleted

## 12. Releases and versions

- Semantic versioning, one tag per milestone: `v0.1.0` (M0) · `v0.2.0` (M1) · `v0.3.0` (M2) · `v0.4.0` (M3) · `v1.0.0` (submission).
- Changelog generated from PR titles by release-please. Images tagged with the version and the commit SHA.
- Keep the last good tag deployable: if a deploy breaks, roll back with `git checkout <tag>` + `docker compose up -d`.

## 13. Decisions and documentation

- Any significant technical choice gets a one-page ADR in `docs/adr/NNNN-title.md` (context, options, decision, consequences), merged through a PR.
- Experiments get an *Experiment* issue: hypothesis, parameters, results table, conclusion. These feed the technical report.

## 14. Working together

- Two 10-minute syncs a day: morning (plan, blockers) and evening (merge, tag the milestone).
- Blocked for more than 30 minutes? Say so in the issue and ping your teammate.
- Ownership is split by pipeline, so both of you build RAG and both deploy (Umair: offline RAG, Qdrant cluster, CI/CD, logging, evaluation; Maaz: online RAG, Compose, gateway, scaling, metrics, alerts, live VM). It decides who is accountable, not who is allowed to touch code. Each person takes at least one task in the other's area per milestone.
- Code freeze 4 hours before the deadline on Thursday 10 December: after that, only fixes for the demo.
