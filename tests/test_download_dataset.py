import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest
import respx

_spec = importlib.util.spec_from_file_location(
    "download_dataset", Path(__file__).parent.parent / "scripts" / "download_dataset.py"
)
assert _spec and _spec.loader
dl = importlib.util.module_from_spec(_spec)
sys.modules["download_dataset"] = dl
_spec.loader.exec_module(dl)

PDF = b"%PDF-1.7 fake"


@pytest.fixture
def snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dl, "SNAPSHOT", {"Motor.pdf": "motor"})
    monkeypatch.setattr(dl.fetch.retry, "sleep", lambda _: None)


@respx.mock
def test_downloads_and_writes_manifest(tmp_path: Path, snapshot: None) -> None:
    respx.get(dl.BASE_URL + "Motor.pdf").mock(return_value=httpx.Response(200, content=PDF))
    with httpx.Client() as client:
        dl.download(client, tmp_path)

    assert (tmp_path / "Motor.pdf").read_bytes() == PDF
    [entry] = json.loads((tmp_path / "manifest.json").read_text())
    assert entry["policy_type"] == "motor"
    assert entry["size"] == len(PDF)
    assert entry["sha256"] == dl.sha256(PDF)


@respx.mock
def test_matching_file_is_not_downloaded_again(tmp_path: Path, snapshot: None) -> None:
    route = respx.get(dl.BASE_URL + "Motor.pdf").mock(return_value=httpx.Response(200, content=PDF))
    with httpx.Client() as client:
        dl.download(client, tmp_path)
        dl.download(client, tmp_path)
    assert route.call_count == 1


@respx.mock
def test_server_errors_are_retried_then_succeed(tmp_path: Path, snapshot: None) -> None:
    route = respx.get(dl.BASE_URL + "Motor.pdf").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, content=PDF)]
    )
    with httpx.Client() as client:
        dl.download(client, tmp_path)
    assert route.call_count == 2


@respx.mock
def test_html_instead_of_pdf_is_rejected(tmp_path: Path, snapshot: None) -> None:
    respx.get(dl.BASE_URL + "Motor.pdf").mock(
        return_value=httpx.Response(200, content=b"<html>not found</html>")
    )
    with httpx.Client() as client, pytest.raises(ValueError, match="not a PDF"):
        dl.download(client, tmp_path)
