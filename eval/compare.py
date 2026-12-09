"""Combine scored runs into one comparison table.

Run: python eval/compare.py baseline topk3 topk10 ... > eval/results/experiments.md
"""

import json
import sys
from pathlib import Path

RESULTS = Path(__file__).parent / "results"
COLUMNS = [
    ("faithfulness", "Faithfulness"),
    ("answer_relevancy", "Relevancy"),
    ("llm_context_precision_with_reference", "Ctx precision"),
    ("context_recall", "Ctx recall"),
    ("answer_correctness", "Correctness"),
]


def main(labels: list[str]) -> None:
    head = ["Config", *(name for _, name in COLUMNS)]
    head += ["Retrieval hit", "Abstain: unanswerable", "Abstain: irrelevant", "Mean ms", "P95 ms"]
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for label in labels:
        scores = json.loads((RESULTS / f"{label}-scores.json").read_text())
        basic, ragas = scores["basic"], scores.get("ragas", {}).get("means", {})
        cells = [label]
        cells += [f"{ragas[key]:.2f}" if key in ragas else "n/a" for key, _ in COLUMNS]
        cells += [
            str(basic.get("retrieval_hit_rate", "n/a")),
            str(basic.get("abstained_unanswerable", "n/a")),
            str(basic.get("abstained_irrelevant", "n/a")),
            str(basic["latency_ms"]["mean"]),
            str(basic["latency_ms"]["p95"]),
        ]
        print("| " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main(sys.argv[1:])
