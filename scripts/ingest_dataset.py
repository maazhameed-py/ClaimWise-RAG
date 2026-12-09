"""Upload the PDFs listed in data/manifest.json to a running ingestion-api and wait for them.

Run: INGEST_AUTH=user:password python scripts/ingest_dataset.py [--api http://127.0.0.1:8080]
Run scripts/download_dataset.py first. Safe to repeat: files already indexed come back as
duplicate_skipped.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

DATA = Path(__file__).resolve().parent.parent / "data"
DONE = {"done", "duplicate_skipped", "failed"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8080", help="gateway URL")
    parser.add_argument("--auth", default=os.environ.get("INGEST_AUTH", ""), help="user:password")
    parser.add_argument("--timeout-s", type=float, default=1800)
    args = parser.parse_args()

    manifest = json.loads((DATA / "manifest.json").read_text())
    jobs: dict[str, str] = {}
    user, _, password = args.auth.partition(":")
    auth = httpx.BasicAuth(user, password) if args.auth else None
    with httpx.Client(base_url=args.api, timeout=60, auth=auth) as client:
        for entry in manifest:
            path = DATA / entry["name"]
            if not path.is_file():
                print(f"missing {path.name}: run scripts/download_dataset.py", file=sys.stderr)
                return 1
            with path.open("rb") as f:
                resp = client.post(
                    "/ingest",
                    files={"file": (path.name, f, "application/pdf")},
                    data={"doc_id": path.stem, "policy_type": entry["policy_type"]},
                )
            resp.raise_for_status()
            jobs[resp.json()["job_id"]] = path.name
            print(f"queued {path.name}")

        deadline = time.monotonic() + args.timeout_s
        pending = dict(jobs)
        failed = False
        while pending and time.monotonic() < deadline:
            for job_id, name in list(pending.items()):
                body = client.get(f"/ingest/{job_id}").json()
                if body["status"] in DONE:
                    del pending[job_id]
                    failed |= body["status"] == "failed"
                    print(
                        f"{name}: {body['status']} chunks={body.get('chunks', 0)}"
                        f" {body.get('error', '')}"
                    )
            time.sleep(3)
    if pending:
        print(f"timed out waiting for: {', '.join(pending.values())}", file=sys.stderr)
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
