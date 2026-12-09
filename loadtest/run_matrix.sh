#!/usr/bin/env bash
# Replica x users matrix against the gateway. Run on the server from the repo root.
#   MODE=mock  ./loadtest/run_matrix.sh     simulated LLM (infrastructure capacity)
#   MODE=real  ./loadtest/run_matrix.sh     real Groq (end to end, tiny, rate limited)
set -euo pipefail

MODE=${MODE:-mock}
REPLICAS=${REPLICAS:-"1 2 4"}
USERS=${USERS:-"1 10 25 50 100"}
DURATION=${DURATION:-60s}
OUT=loadtest/results/$MODE
mkdir -p "$OUT"

# Lift the per-client limit: all virtual users share one IP.
export QUERY_RATE_PER_S=100000 QUERY_RATE_BURST=100000
if [ "$MODE" = mock ]; then
  export LLM_BASE_URL=http://llm-mock:8004
  docker compose --profile loadtest up -d llm-mock
fi

for r in $REPLICAS; do
  docker compose up -d --scale query-api="$r" --scale embedder="$r" query-api embedder
  sleep 25
  for u in $USERS; do
    tag="${MODE}_r${r}_u${u}"
    echo "== $tag"
    (while true; do
       docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}' >> "$OUT/$tag.stats.csv"
       sleep 5
     done) &
    sampler=$!
    docker compose --profile loadtest run --rm -T locust -f /mnt/locust/locustfile.py \
      --headless -u "$u" -r 10 -t "$DURATION" --host http://gateway:80 \
      --csv "/mnt/locust/results/$MODE/$tag" --only-summary || true
    kill "$sampler" 2>/dev/null || true
    sleep 10
  done
done

# Back to the normal single-replica stack and the default limit.
unset QUERY_RATE_PER_S QUERY_RATE_BURST LLM_BASE_URL
docker compose up -d --scale query-api=1 --scale embedder=1 query-api embedder
