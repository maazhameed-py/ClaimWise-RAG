"""Score saved answers: abstention accuracy, retrieval hit rate, latency and the Ragas metrics.

Run: python eval/score.py --label baseline [--skip-ragas]
Needs GROQ_API_KEYS in the environment for the Ragas judge (its keys are used in rotation).
"""

import argparse
import itertools
import json
import os
import statistics
from pathlib import Path

import httpx

HERE = Path(__file__).parent
ABSTAIN_PREFIX = "I could not find"


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1)))]


def basic_scores(questions: list[dict], answers: dict[str, dict]) -> dict:
    """Everything that needs no LLM judge."""
    result: dict = {"questions": len(questions), "errors": 0}
    by_cat: dict[str, list[bool]] = {}
    hits_retrieved: list[bool] = []
    hits_cited: list[bool] = []
    latencies: list[float] = []
    for q in questions:
        a = answers.get(q["id"])
        if a is None or "error" in a:
            result["errors"] += 1
            continue
        latencies.append(a["latency_ms"])
        abstained = a["abstained"]
        if q["answerable"]:
            by_cat.setdefault("answered_when_answerable", []).append(not abstained)
            wanted = {s["doc_id"] for s in q["sources"]}
            hits_retrieved.append(bool(wanted & {c["doc_id"] for c in a.get("contexts") or []}))
            hits_cited.append(bool(wanted & {s["doc_id"] for s in a["sources"]}))
        else:
            by_cat.setdefault(f"abstained_{q['category']}", []).append(abstained)
    for name, flags in by_cat.items():
        result[name] = round(sum(flags) / len(flags), 3)
    if hits_retrieved:
        result["retrieval_hit_rate"] = round(sum(hits_retrieved) / len(hits_retrieved), 3)
        result["citation_hit_rate"] = round(sum(hits_cited) / len(hits_cited), 3)
    if latencies:
        result["latency_ms"] = {
            "mean": round(statistics.mean(latencies)),
            "p50": round(percentile(latencies, 50)),
            "p95": round(percentile(latencies, 95)),
        }
    return result


def ragas_scores(questions: list[dict], answers: dict[str, dict], judge_model: str) -> dict:
    from fastembed import TextEmbedding
    from langchain_core.embeddings import Embeddings
    from langchain_openai import ChatOpenAI
    from ragas import EvaluationDataset, RunConfig, evaluate
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import (
        AnswerCorrectness,
        Faithfulness,
        LLMContextPrecisionWithReference,
        LLMContextRecall,
        ResponseRelevancy,
    )

    class FastEmbed(Embeddings):
        def __init__(self) -> None:
            self.encoder = TextEmbedding("BAAI/bge-small-en-v1.5")

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [v.tolist() for v in self.encoder.embed(texts)]

        def embed_query(self, text: str) -> list[float]:
            return self.embed_documents([text])[0]

    keys = itertools.cycle([k.strip() for k in os.environ["GROQ_API_KEYS"].split(",") if k.strip()])

    def rotate_key(request: httpx.Request) -> None:
        """Each judge call takes the next key, so no single key hits its per-minute limit."""
        request.headers["Authorization"] = f"Bearer {next(keys)}"

    async def rotate_key_async(request: httpx.Request) -> None:
        rotate_key(request)

    llm = LangchainLLMWrapper(
        ChatOpenAI(
            model=judge_model,
            base_url="https://api.groq.com/openai/v1",
            api_key="rotated",
            temperature=0,
            max_retries=6,
            http_client=httpx.Client(event_hooks={"request": [rotate_key]}),
            http_async_client=httpx.AsyncClient(event_hooks={"request": [rotate_key_async]}),
        )
    )
    embeddings = LangchainEmbeddingsWrapper(FastEmbed())

    rows, ids = [], []
    for q in questions:
        a = answers.get(q["id"])
        if not q["answerable"] or a is None or "error" in a:
            continue
        ids.append(q["id"])
        rows.append(
            {
                "user_input": q["question"],
                "response": a["answer"],
                "retrieved_contexts": [c["text"] for c in a.get("contexts") or []] or [""],
                "reference": q["reference_answer"],
            }
        )
    metrics = [
        Faithfulness(),
        ResponseRelevancy(strictness=1),  # Groq serves one completion per call
        LLMContextPrecisionWithReference(),
        LLMContextRecall(),
        AnswerCorrectness(),
    ]
    scores = evaluate(
        EvaluationDataset.from_list(rows),
        metrics=metrics,
        llm=llm,
        embeddings=embeddings,
        run_config=RunConfig(max_workers=6, timeout=180, max_retries=8),
        show_progress=False,
    )
    frame = scores.to_pandas()
    per_question = {
        qid: {
            k: (None if v != v else round(float(v), 3))
            for k, v in row.items()
            if isinstance(v, float)
        }
        for qid, row in zip(ids, frame.to_dict("records"), strict=True)
    }
    means = {
        col: round(float(frame[col].mean()), 3)
        for col in frame.columns
        if frame[col].dtype.kind == "f"
    }
    return {"means": means, "per_question": per_question, "judge_model": judge_model}


def markdown(label: str, scores: dict) -> str:
    lines = [f"# Evaluation: {label}", "", "| Metric | Value |", "|---|---|"]
    for key, value in scores["basic"].items():
        lines.append(f"| {key} | {value} |")
    for key, value in scores.get("ragas", {}).get("means", {}).items():
        lines.append(f"| ragas {key} | {value} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--questions", type=Path, default=HERE / "questions.jsonl")
    parser.add_argument("--results-dir", type=Path, default=HERE / "results")
    parser.add_argument("--judge-model", default="qwen/qwen3.8-27b")
    parser.add_argument("--skip-ragas", action="store_true")
    args = parser.parse_args()

    questions = load(args.questions)
    answers = {r["id"]: r for r in load(args.results_dir / f"{args.label}-answers.jsonl")}
    scores: dict = {"label": args.label, "basic": basic_scores(questions, answers)}
    if not args.skip_ragas:
        scores["ragas"] = ragas_scores(questions, answers, args.judge_model)
    (args.results_dir / f"{args.label}-scores.json").write_text(json.dumps(scores, indent=2))
    (args.results_dir / f"{args.label}-scores.md").write_text(markdown(args.label, scores))
    print(markdown(args.label, scores))


if __name__ == "__main__":
    main()
