"""Ask every evaluation question and save answers, retrieved chunks and latency.

Run: python eval/run_eval.py --label baseline [--api http://query-api:8000]
Resumes: questions already in the output file are skipped, so a rate-limit stop loses nothing.
"""

import argparse
import json
import time
from pathlib import Path

import httpx

HERE = Path(__file__).parent


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def ask(client: httpx.Client, question: str, retries: int) -> dict:
    for attempt in range(retries):
        try:
            resp = client.post("/query", json={"question": question, "include_contexts": True})
            if resp.status_code == 200:
                return resp.json()
            error = f"HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            error = type(exc).__name__
        time.sleep(2 ** (attempt + 1))
    return {"error": error}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://query-api:8000")
    parser.add_argument("--label", required=True)
    parser.add_argument("--questions", type=Path, default=HERE / "questions.jsonl")
    parser.add_argument("--out-dir", type=Path, default=HERE / "results")
    parser.add_argument("--sleep-s", type=float, default=1.0, help="pause between questions")
    parser.add_argument("--retries", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0, help="only the first N questions")
    args = parser.parse_args()

    questions = load(args.questions)[: args.limit or None]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / f"{args.label}-answers.jsonl"
    done = {r["id"] for r in load(out)} if out.exists() else set()

    with httpx.Client(base_url=args.api, timeout=60) as client, out.open("a") as sink:
        for q in questions:
            if q["id"] in done:
                continue
            start = time.perf_counter()
            body = ask(client, q["question"], args.retries)
            wall_ms = round((time.perf_counter() - start) * 1000)
            record = {"id": q["id"], "wall_ms": wall_ms, **body}
            sink.write(json.dumps(record, ensure_ascii=False) + "\n")
            sink.flush()
            print(q["id"], "error" if "error" in body else f"{body['latency_ms']} ms", flush=True)
            time.sleep(args.sleep_s)


if __name__ == "__main__":
    main()
