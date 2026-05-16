# CoT-ParksRec

Analysis of City of Troy, Michigan **Parks &amp; Recreation** operating expenditures
as reported in the City's Comprehensive / Annual Comprehensive Financial Reports
(CAFRs / ACFRs), fiscal years **2003 through 2025**.

Open [`index.html`](./index.html) in a browser for the full write-up with
embedded year-by-year tables and PDF links.

## What's in this repo

| Path | Contents |
| --- | --- |
| `index.html` | The analysis as a single static page. |
| `METHODOLOGY.md` | **How the analysis was built** — workflow, tooling, pitfalls. Read this before adapting the analysis to another department. |
| `reports/` | The City's ACFR / CAFR PDFs, FY2003 – FY2025. |
| `budgets/` | The City's Adopted Budget PDFs, FY2005-06 – FY2025-26 (excludes FY2026-27 proposed by design). |
| `scripts/acfr.py` | Generic PDF utility: full-text dump, regex page search, page-level table extraction, **OCR** (for scanned PDFs and the vector-rendered detail tables in budget books). |
| `scripts/extract_parksrec.py` | Locates the General Fund Budget-to-Actual statement and extracts Parks / Recreation / Library / Historic village line actuals from each ACFR. |
| `scripts/fetch_budgets.py` | Idempotent downloader for adopted-budget PDFs from troymi.gov. |
| `data/parksrec.json` | Extracted ACFR figures (output of `extract_parksrec.py`). |
| `txt/` *(gitignored)* | Intermediate text dumps and OCR caches. |
| (linked out) | FY2000–FY2002 CAFR scans (33–34 MB each) link to the City's CMS, same as cot-library. |

## How the figures were extracted

```bash
python scripts/extract_parksrec.py reports/*.pdf --out data/parksrec.json
```

The script reads each ACFR with `pdfplumber`, finds the General Fund
Budget-to-Actual schedule (header text changes by era), and pulls the actuals
column for these line items:

- **`Parks` / `Recreation`** — separate lines from FY2014 onward
- **`Parks and recreation`** — combined line, FY2003 – FY2013
- **`Library` / `Library and museum`** — for cross-check vs the
  [`cot-library`](../cot-library/) analysis
- **`Historic village`** / **`Historic village and nature center`**
- **`Total recreation and culture`** / **`Total culture and recreation`**

Three OCR / layout artifacts are normalized:

1. **Leading-digit split** on 8+ digit numbers — `1 0,049,719` → `10,049,719`
2. **Digit-space-comma split** — `8 ,607,457` → `8,607,457` (FY2007 PDF artifact)
3. **OCR'd thousands-period** — `8.640.600` → `8,640,600` (FY2006 OCR artifact)

## OCR fallback for scanned ACFRs

The FY2011 ACFR is a scanned image PDF with no embedded text layer.
`extract_parksrec.py` auto-detects this (avg chars/page below threshold) and
falls back to OCR using **pypdfium2** (page render) and **pytesseract**
(recognition). OCR output is cached to `txt/{stem}.ocr.txt` so subsequent
runs are fast.

Setup (Windows):

```powershell
winget install --id UB-Mannheim.TesseractOCR
pip install pypdfium2 pytesseract
```

`acfr.py` also exposes a standalone `ocr` subcommand for ad-hoc page ranges:

```bash
python scripts/acfr.py ocr reports/ACFR_2011.pdf --first 40 --last 55 --out txt/ACFR_2011_p40-55.txt
```

## Known gaps

- **FY2000–FY2002**: linked-out 33–34 MB scanned CAFRs, not yet processed.
- **CapEx**: There is no per-function "Park improvements" line in the
  capital-asset rollforward — the ACFR does not let you read Parks-tagged
  CapEx directly. See `index.html` § "Is Parks &amp; Rec spending broken into
  CapEx vs. OpEx?"

## Source

All financial reports are published by the City of Troy, MI on the
[Financial Documents page](https://troymi.gov/departments/city_manager/financial_services/financial_documents.php)
of the city website. Files are mirrored here for stable citation; the City's
copies remain authoritative.

## Related

- [`cot-library`](../cot-library/) — same methodology applied to Public Library
  funding (FY2000 – FY2025). Identical `scripts/` are mirrored across both repos.
- [`METHODOLOGY.md`](./METHODOLOGY.md) — the recipe. Read first if replicating
  this analysis for another department.
