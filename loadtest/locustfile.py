"""Locust scenario: users ask the evaluation questions through the gateway.

Run (see run_matrix.sh): locust -f locustfile.py --headless -u 25 -r 10 -t 60s --host http://gateway:80
"""

import json
import random
from pathlib import Path

from locust import HttpUser, between, task

QUESTIONS = [
    json.loads(line)["question"]
    for line in Path("/eval/questions.jsonl").read_text().splitlines()
    if line.strip()
]


class Asker(HttpUser):
    wait_time = between(1, 2)  # think time between questions

    @task
    def ask(self) -> None:
        question = random.choice(QUESTIONS)  # noqa: S311 load shaping, not security
        self.client.post("/query", json={"question": question}, name="/query")
