# Dataset: UBL Insurers policy wordings

## Source and snapshot

- Source: https://ublinsurers.com/media/policy-wordings (snapshot pending instructor approval, see `PROJECT_OVERVIEW.md` §5).
- Frozen on 2026-12-07. The page lists exactly 5 PDFs; its script bundle lists the same 5.
- Reproduce: `python scripts/download_dataset.py`. PDFs go to `data/` and are git-ignored.
- `data/manifest.json` (committed) records name, URL, `policy_type`, size, SHA-256 and download date. Files whose hash already matches are not downloaded again.

## Policies by type

| File | `policy_type` | Pages | Size | Text layer |
| --- | --- | --- | --- | --- |
| Domestic-Air-Travel-Policy-Wording.pdf | travel | 19 | 5.8 MB | text |
| Home-Insurance-Policy-Wording.pdf | home | 14 | 2.4 MB | scanned |
| Motor-Insurance-Policy-Wording.pdf | motor | 3 | 1.1 MB | scanned |
| Personal-Accident-Insurance-Policy-Wording.pdf | personal_accident | 3 | 0.5 MB | scanned |
| Policy-Wording-ScheduleEx.-Countries.pdf | travel | 23 | 0.9 MB | text |

Total: 62 pages, about 10.7 MB. With the defaults (512 tokens, 10% overlap) the snapshot gives 210 chunks: travel 69 + 78, home 36, motor 19, personal accident 8. Parsing takes about 62 s, almost all of it OCR.

## Known parsing issues

| Issue | How the parser handles it |
| --- | --- |
| Home, Motor and Personal Accident (20 of 62 pages) are scanned images with no text layer | OCR with Tesseract 5 (`eng`, 300 dpi), only on pages with no text layer. About 3 s per page, ~65 s for the snapshot. |
| OCR returns one span per word and splits justified text into one-word lines | Spans with a visible gap get a space; lines are joined per text block before chunking. |
| OCR typos (e.g. "shal!", "ofearnings") and stamp/logo noise read as headings (e.g. "SME8") | Typos are kept as-is. Chunks under `MIN_CHUNK_TOKENS` (5) are dropped, which removes most stamp noise. |
| Letterhead lines (Head Office, address, UAN, Fax, website) and the "This PDF document was edited with Icecream PDF Editor" watermark | Stripped as boilerplate, together with lines repeated at the top or bottom of most pages. |
| Bullet glyph U+F0B7 | Removed. |
| Headings: bold short lines ending in `:` in the text PDFs (e.g. "Definition:", "Geographical coverage:"); UPPERCASE short lines in the scanned ones (e.g. "SECTION 1 - LOSS OR DAMAGE", "PREMIUM PAYMENT CLAUSE") | Used for section detection; chunks don't cross a section boundary and carry the section name. |

## Coverage risk for evaluation

- Only 5 documents, two of them travel. Spread the 50+ questions across all four policy types (travel, home, motor, personal accident), not mostly travel.
- Spot-check OCR quality on the Home policy when writing reference answers; cite the page, not OCR'd wording that may contain typos.

## Approval

- Status: Pending instructor approval (T2.1.2)
- Approved by: ________  Date: ________
