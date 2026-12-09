#!/usr/bin/env bash
# Reliability scenarios from the assignment (section 9). Run on the server from the repo root:
#   ./scripts/failure_tests.sh | tee eval/results/failure-tests.md
# Prints a markdown evidence table. Restores the stack after each scenario.
set -uo pipefail

GW=${GATEWAY:-http://localhost:8080}
Q='{"question":"Is flood damage covered under the motor policy?"}'
rows=()
row() { rows+=("| $1 | $2 | $3 | $4 |"); }

ask() { curl -s -o /tmp/ft.out -w '%{http_code} %{time_total}' -m 30 "$GW/query" -XPOST \
          -H 'content-type: application/json' -d "$Q"; }

burst() {  # n requests, 0.7s apart (under the per-client limit); prints "ok/total"
  local n=$1 ok=0 code
  for _ in $(seq "$n"); do
    code=$(ask | cut -d' ' -f1); [ "$code" = 200 ] && ok=$((ok + 1)); sleep 0.7
  done
  echo "$ok/$n"
}

wait_healthy() { for _ in $(seq 40); do
  [ "$(docker compose ps --format '{{.Status}}' "$1" | grep -vc '(healthy)')" = 0 ] && return; sleep 3; done; }

# 1. Embedding replica fails
docker compose up -d --scale embedder=2 embedder >/dev/null 2>&1; wait_healthy embedder
before=$(burst 10)
victim=$(docker compose ps -q embedder | head -1); docker kill "$victim" >/dev/null
after=$(burst 15)
row "Embedding replica fails" "2 embedder replicas; one killed mid-traffic" \
    "before: $before ok; after kill: $after ok" "$([ "${after%/*}" -ge 13 ] && echo PASS || echo CHECK)"
docker compose up -d --scale embedder=1 embedder >/dev/null 2>&1; wait_healthy embedder

# 2. Qdrant node fails
docker stop claimwise-qdrant-3-1 >/dev/null; sleep 5
res=$(burst 10)
row "Qdrant node fails" "qdrant-3 stopped (3 nodes, replication 2)" "retrieval during outage: $res ok" \
    "$([ "${res%/*}" -ge 9 ] && echo PASS || echo CHECK)"
docker start claimwise-qdrant-3-1 >/dev/null; sleep 15

# 3. LLM API unavailable (unreachable endpoint): bounded wait, clear error
LLM_BASE_URL=http://127.0.0.1:9 docker compose up -d --force-recreate query-api >/dev/null 2>&1; wait_healthy query-api
out=$(ask); code=${out%% *}; secs=${out##* }
row "LLM API unavailable" "query-api pointed at a dead LLM endpoint" \
    "HTTP $code in ${secs}s: $(head -c 90 /tmp/ft.out)" \
    "$([ "$code" = 503 ] && echo PASS || echo CHECK)"
docker compose up -d --force-recreate query-api >/dev/null 2>&1; wait_healthy query-api

# 4. Invalid document uploaded
printf 'this is not a pdf' > /tmp/bad.pdf
docker run --rm --network claimwise_claimwise -v /tmp:/t curlimages/curl -s -XPOST \
    http://ingestion-api:8003/ingest -F "file=@/t/bad.pdf" >/tmp/ft.job
job=$(sed -n 's/.*"job_id":"\([a-f0-9]*\)".*/\1/p' /tmp/ft.job); sleep 8
status=$(docker run --rm --network claimwise_claimwise curlimages/curl -s "http://ingestion-api:8003/ingest/$job")
row "Invalid document uploaded" "text file named bad.pdf" "$status" \
    "$(echo "$status" | grep -q '"failed"' && echo PASS || echo CHECK)"

# 5. Duplicate document uploaded
f=$(ls data/Motor-Insurance-Policy-Wording.pdf)
docker run --rm --network claimwise_claimwise -v "$PWD/data:/d" curlimages/curl -s -XPOST \
    http://ingestion-api:8003/ingest -F "file=@/d/$(basename "$f")" >/tmp/ft.job
job=$(sed -n 's/.*"job_id":"\([a-f0-9]*\)".*/\1/p' /tmp/ft.job); sleep 8
status=$(docker run --rm --network claimwise_claimwise curlimages/curl -s "http://ingestion-api:8003/ingest/$job")
row "Duplicate document uploaded" "Motor policy uploaded again" "$status" \
    "$(echo "$status" | grep -q duplicate_skipped && echo PASS || echo CHECK)"

# 6. High concurrent load: controlled backpressure (per-client rate limit)
codes=$(seq 60 | xargs -P 30 -I{} curl -s -o /dev/null -w '%{http_code}\n' -m 30 "$GW/query" -XPOST \
    -H 'content-type: application/json' -d "$Q" | sort | uniq -c | tr -s ' ' | tr '\n' ';')
row "High concurrent load" "60 requests, 30 in parallel, from one client" "status counts: $codes" \
    "$(echo "$codes" | grep -q 429 && echo PASS || echo CHECK)"

# 7. Relevant context unavailable
curl -s -m 30 "$GW/query" -XPOST -H 'content-type: application/json' \
    -d '{"question":"Does travel insurance cover damage to a spacecraft?"}' >/tmp/ft.out
row "Relevant context unavailable" "question the documents cannot answer" \
    "$(head -c 160 /tmp/ft.out)" "$(grep -q '"abstained":true' /tmp/ft.out && echo PASS || echo CHECK)"

echo "| Scenario | What I did | Observed | Result |"
echo "|---|---|---|---|"
printf '%s\n' "${rows[@]}"
