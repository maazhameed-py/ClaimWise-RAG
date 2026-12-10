#!/usr/bin/env bash
# Evaluation experiments: top-k, LLM model and chunk size. Run on the server from the repo root.
# Each config: restart the affected services, ask the 50 questions, score with Ragas.
# Restores the baseline stack at the end.
set -euo pipefail

JUDGE=${JUDGE:-openai/gpt-oss-20b}  # SKIP_RAGAS=1 scores without the judge (Groq daily token cap)
run() {  # label; a config that already has scores is skipped, so the script can be resumed
  [ -f "eval/results/$1-scores.json" ] && return
  docker compose --profile eval run --rm -T eval python run_eval.py --label "$1"
  docker compose --profile eval run --rm -T eval python score.py --label "$1" --judge-model "$JUDGE" ${SKIP_RAGAS:+--skip-ragas}
}
wait_api() { for _ in $(seq 40); do curl -sf localhost:8080/health/ready >/dev/null && return; sleep 3; done; }

# Baseline: 512-token chunks, top-k 5, gpt-oss-120b
run baseline

# Top-k 3 and 10
for k in 3 10; do
  TOP_K=$k docker compose up -d --force-recreate query-api; wait_api
  run "topk$k"
done
docker compose up -d --force-recreate query-api; wait_api

# Hybrid retrieval: dense and BM25 fused (config key HYBRID)
HYBRID=true docker compose up -d --force-recreate query-api; wait_api
run hybrid
docker compose up -d --force-recreate query-api; wait_api

# LLM: the smaller model as the main model
LLM_MODEL=openai/gpt-oss-20b docker compose up -d --force-recreate query-api; wait_api
run llm_gpt-oss-20b
docker compose up -d --force-recreate query-api; wait_api

# Chunk size 256 and 1024: one collection each, dataset re-ingested
for size in 256 1024; do
  export QDRANT_COLLECTION="policies_c$size" CHUNK_SIZE=$size
  docker compose up -d qdrant-init
  docker compose up -d --force-recreate ingestion-worker query-api; wait_api
  docker run --rm --network claimwise_claimwise -v "$PWD:/app" -w /app python:3.12-slim \
    sh -c "pip install -q httpx && python scripts/ingest_dataset.py --api http://ingestion-api:8003"
  run "chunk$size"
done
unset QDRANT_COLLECTION CHUNK_SIZE
docker compose up -d --force-recreate ingestion-worker query-api; wait_api

python3 eval/compare.py baseline topk3 topk10 hybrid llm_gpt-oss-20b chunk256 chunk1024 > eval/results/experiments.md
cat eval/results/experiments.md
