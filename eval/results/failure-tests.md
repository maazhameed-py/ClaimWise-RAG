# Failure tests

Run on the AWS server with `scripts/failure_tests.sh`; services are restored after each scenario.

| Scenario | What I did | Observed | Result |
|---|---|---|---|
| Embedding replica fails | 2 embedder replicas; one killed mid-traffic | before: 10/10 ok; after kill: 15/15 ok | PASS |
| Qdrant node fails | qdrant-3 stopped (3 nodes, replication 2) | retrieval during outage: 10/10 ok | PASS |
| LLM API unavailable | query-api pointed at a dead LLM endpoint | HTTP 503 in 2.516609s: {"error":{"code":"llm_unavailable","message":"The answer service is busy or unavailable. P | PASS |
| Invalid document uploaded | text file named bad.pdf | {"error":{"code":"unsupported_media_type","message":"Only PDF files are accepted"}} HTTP 415 | PASS |
| Duplicate document uploaded | Motor policy uploaded again | {"job_id":"4f32cd91db054991a5ccf80275eae45a","status":"duplicate_skipped","doc_id":"Motor-Insurance-Policy-Wording","chunks":0} | PASS |
| High concurrent load | 60 requests, 30 in parallel, from one client | status counts:  11 200; 49 429; | PASS |
| Relevant context unavailable | question the documents cannot answer | {"request_id":"c1706a3f134348aa8e20dad3a9605ebb","answer":"I could not find this in the policy documents.","abstained":true,"sources":[],"latency_ms":261,"confi | PASS |
