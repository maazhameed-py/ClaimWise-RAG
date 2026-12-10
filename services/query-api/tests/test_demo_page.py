import re

from fastapi.testclient import TestClient
from query_api.main import create_app
from query_api.settings import Settings


def page() -> tuple[TestClient, str]:
    client = TestClient(create_app(Settings(groq_api_keys="test-key")))
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    return client, resp.text


def test_root_serves_the_demo_page() -> None:
    _, html = page()
    assert "<title>ClaimWise" in html
    assert 'fetch("/query"' in html


def test_page_has_no_external_resources_and_never_injects_model_text_as_html() -> None:
    _, html = page()
    # Works offline and behind any proxy: no CDN scripts, styles, fonts or images.
    assert not re.search(r"""(?:src|href)=["']https?://""", html)
    assert "@import" not in html
    # Answers and sources come from an LLM and documents: only text nodes are allowed.
    assert "innerHTML" not in html and "insertAdjacentHTML" not in html
    assert "document.write" not in html


def test_page_is_not_part_of_the_api_schema() -> None:
    client, _ = page()
    assert "/" not in client.get("/openapi.json").json()["paths"]


def test_page_has_an_upload_form_that_sends_the_login_and_polls_the_job() -> None:
    _, html = page()
    assert 'id="plus"' in html and 'accept=".pdf,application/pdf"' in html
    assert 'fetch("/ingest"' in html and '"Basic "' in html
    assert "duplicate_skipped" in html and '"failed"' in html


def test_page_has_password_toggle_pdf_rules_and_document_picker() -> None:
    _, html = page()
    assert 'id="eye"' in html and "PDF only" in html and "Hide password" in html
    assert "Only PDF files are supported" in html and "claimwise-uploads" in html
    assert "Up to 3 files at once" in html and "is over " in html
    assert "/ingest/documents/" in html and "Delete one first" in html
    assert 'fetch("/documents")' in html and "doc_ids" in html and 'fetch("/suggest"' in html
    assert "up to 3 documents" in html and "Searched, not used" in html
    assert "history" not in html.lower()
