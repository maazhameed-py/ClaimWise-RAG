"""Download the frozen policy-wording snapshot and write data/manifest.json.

Run: python scripts/download_dataset.py
PDFs stay out of git (data/*.pdf is ignored); the manifest is committed so everyone can verify
their copy by SHA-256. Files already on disk with the recorded hash are not downloaded again.
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic_settings import BaseSettings
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

BASE_URL = "https://ublinsurers.com/media/policy-wordings/"

# Snapshot, instructor approval pending (docs/DATASET.md).
# File name -> policy_type (used in the chunk payload).
SNAPSHOT = {
    "Domestic-Air-Travel-Policy-Wording.pdf": "travel",
    "Home-Insurance-Policy-Wording.pdf": "home",
    "Motor-Insurance-Policy-Wording.pdf": "motor",
    "Personal-Accident-Insurance-Policy-Wording.pdf": "personal_accident",
    "Policy-Wording-ScheduleEx.-Countries.pdf": "travel",
}


class DownloadSettings(BaseSettings):
    data_dir: Path = Path(__file__).resolve().parent.parent / "data"
    download_timeout_s: float = 60.0


class RetryableStatus(Exception):
    """Server answered 429 or 5xx."""


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential_jitter(initial=1, max=10),
    retry=retry_if_exception_type((httpx.TransportError, RetryableStatus)),
    reraise=True,
)
def fetch(client: httpx.Client, url: str) -> bytes:
    resp = client.get(url)
    if resp.status_code == 429 or resp.status_code >= 500:
        raise RetryableStatus(f"{resp.status_code} {url}")
    resp.raise_for_status()
    if not resp.content.startswith(b"%PDF"):
        raise ValueError(f"not a PDF: {url}")
    return resp.content


def download(client: httpx.Client, data_dir: Path) -> list[dict[str, object]]:
    manifest_path = data_dir / "manifest.json"
    known = {}
    if manifest_path.exists():
        known = {e["name"]: e for e in json.loads(manifest_path.read_text(encoding="utf-8"))}

    entries = []
    for name, policy_type in SNAPSHOT.items():
        path = data_dir / name
        previous = known.get(name)
        if previous and path.exists() and sha256(path.read_bytes()) == previous["sha256"]:
            entries.append(previous)
            continue
        content = fetch(client, BASE_URL + name)
        path.write_bytes(content)
        entries.append(
            {
                "name": name,
                "url": BASE_URL + name,
                "policy_type": policy_type,
                "size": len(content),
                "sha256": sha256(content),
                "downloaded_at": datetime.now(UTC).date().isoformat(),
            }
        )
    manifest_path.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    return entries


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def main() -> None:
    settings = DownloadSettings()
    settings.data_dir.mkdir(exist_ok=True)
    with httpx.Client(timeout=settings.download_timeout_s, follow_redirects=True) as client:
        for entry in download(client, settings.data_dir):
            print(f"{entry['name']}: {entry['size']} bytes, sha256 {str(entry['sha256'])[:12]}...")


if __name__ == "__main__":
    main()
