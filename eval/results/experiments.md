| Config | Faithfulness | Relevancy | Ctx precision | Ctx recall | Correctness | Retrieval hit | Abstain: unanswerable | Abstain: irrelevant | Mean ms | P95 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline | 0.70 | 0.85 | 0.61 | 0.82 | 0.66 | 0.95 | 1.0 | 1.0 | 613 | 927 |
| topk3 | 0.57 | 0.85 | 0.60 | 0.82 | 0.65 | 0.95 | 1.0 | 1.0 | 615 | 1084 |
| topk10 | 0.67 | 0.83 | 0.69 | 0.85 | 0.69 | 0.95 | 1.0 | 1.0 | 560 | 978 |
| llm_gpt-oss-20b | n/a | n/a | n/a | n/a | n/a | 0.95 | 1.0 | 1.0 | 529 | 914 |
| chunk256 | n/a | n/a | n/a | n/a | n/a | 0.95 | 1.0 | 1.0 | 499 | 1000 |
| chunk1024 | n/a | n/a | n/a | n/a | n/a | 0.975 | 1.0 | 1.0 | 520 | 948 |
