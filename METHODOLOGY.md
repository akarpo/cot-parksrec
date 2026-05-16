# Methodology — How this analysis was built

This document is the **how-to** for the City of Troy financial-document analyses
in this repo and its companion [`cot-library`](../cot-library/). The same
toolkit and the same workflow produce both. Use this file as the recipe when
replicating the analysis for a different department (library, public safety,
etc.) or for a different city that publishes ACFRs and budgets the same way.

## 1. The two document types — and what each tells you

| Document | Time orientation | What it shows | Granularity |
| --- | --- | --- | --- |
| **ACFR / CAFR** (Annual Comprehensive Financial Report) | Backward-looking — *what was spent* | Audited actuals for the prior fiscal year, aggregated to **function** level (e.g., one "Parks" line, one "Recreation" line) in the General Fund Budgetary Comparison Statement. Plus capital-asset rollforward at the asset-class level. | Coarse — function totals only. No project-level CapEx. |
| **Adopted Budget** | Forward-looking — *what we plan to spend* | Three-year-forward operating budget broken down by **Business Unit** within each Department, with rollups of multiple prior years' actuals for comparison. Capital Projects Fund detail with **project-level** line items. | Fine — sub-department line items, project-by-project capital. |

**Rule of thumb:**
- Want to track long-run operating expense growth and compare to inflation? Use **ACFRs**.
- Want to know what Parks &amp; Rec actually *did* with the money — maintenance vs. equipment vs. specific park projects? Use **adopted budgets**.

Both documents quote the same totals in the end, so they cross-check each
other: the ACFR's "Recreation" line should match the budget book's
"Department Total: Recreation" for the same fiscal year (with the ACFR being
the audited actual and the budget being the as-passed plan, so they differ by
a few percent).

## 2. The toolkit

Everything lives in [`scripts/`](./scripts/) and is mirrored across both
`cot-parksrec` and `cot-library`. All scripts assume Python 3.10+.

### `acfr.py` — generic PDF utility

Despite the name, this is used for ACFRs **and** adopted budgets — both are
PDFs. Subcommands:

| Subcommand | What it does | When to use |
| --- | --- | --- |
| `text <pdf> [--out FILE]` | Dump the full PDF to plain text (pdftotext, layout-preserving). | First step for any new document. Most narrative content is readable; **detailed tables often are not** — see § "Pitfalls". |
| `find <pdf> <regex> [--context N]` | Find pages whose text matches a regex; print page numbers and surrounding lines. | Locate Department sections, Stine mentions, the Capital Projects Fund Summary, etc. |
| `table <pdf> <page>` | Extract structured tables on a 1-based page using pdfplumber. | Try this first on number-heavy pages; falls through to OCR if nothing comes back. |
| `pages <pdf>` | Print PDF page count. | Sanity check before OCR'ing a range. |
| `ocr <pdf> [--first N] [--last N]` | Render with pypdfium2, recognize with Tesseract. Caches output. | **Required** when `text`/`table` come back empty on a detail page — see § "Pitfalls". |

### `extract_parksrec.py` — ACFR-specific extractor

Locates the General Fund Budget-to-Actual statement in each ACFR and pulls
actuals for Parks / Recreation / Library / Historic Village / Total lines.
Handles OCR layout artifacts (`1 0,049,719`, `8 ,607,457`, `8.640.600`).
Auto-falls-back to OCR if the PDF has no text layer (FY2011). Caches OCR to
`txt/{stem}.ocr.txt`.

**To adapt to another department** (e.g., Public Safety, Public Works): copy
this file, change the label regex (`LABEL_LINE`), and re-aim the section anchor
(`PARKS_LINE_ANCHOR`).

### `fetch_budgets.py` — budget-document downloader

Hardcoded manifest of adopted-budget URLs from troymi.gov. Idempotent
(`download` skips files that already exist). Skips the FY2026-27 *proposed*
budget by design. Add a row to the manifest when the City publishes a new
budget.

### Required system tooling

- **`pdftotext`** (Poppler) — for `acfr.py text`. On Windows, ships with Git Bash. Fall-back is `pdfplumber.extract_text()`.
- **Tesseract 5.x** — for OCR. Install on Windows with `winget install --id UB-Mannheim.TesseractOCR`. The script auto-detects the install at `C:\Program Files\Tesseract-OCR\tesseract.exe`.
- **Python packages**: `pdfplumber`, `pypdfium2`, `pytesseract`. Install with `pip install pdfplumber pypdfium2 pytesseract`.

## 3. The workflow — step-by-step

### Step 1: Inventory and download

1. Open the City's financial-documents page in a browser to confirm what's available.
2. Update `scripts/fetch_budgets.py`'s `BUDGETS` manifest with any new entries.
3. Run `python scripts/fetch_budgets.py --dest budgets`.

For ACFRs, do the equivalent — there's no committed downloader yet because the
companion `cot-library` repo already has them mirrored in `reports/`; for
`cot-parksrec` we just copied them across.

### Step 2: Locate the sections of interest

Each year's adopted budget has the same skeleton:

| Section | Typical PDF-page range (FY24-25) | What it contains |
| --- | --- | --- |
| Table of Contents | p. 3–4 | Budget-page references (NOT PDF page numbers — offset ~9 pages for front matter) |
| Manager's budget message | p. 5–25 | Narrative on major projects, including big capital like Stine |
| General Fund Department detail | p. ~190–230 | Per-department line items by Business Unit (see § 4) |
| Special Revenue Funds | p. ~210–225 | Library Fund, Major Streets, Local Streets, Refuse, Drug Forfeiture |
| Capital Projects Fund Summary | p. ~236–250 | **Project-by-project capital plan by department** |
| Debt Service | p. ~232–234 | Annual P&amp;I schedule |

Use `acfr.py find <pdf> "<Department Name>"` to anchor on the exact PDF page
for the year you're looking at.

### Step 3: OCR the detail tables

Once you've found the section, run:

```bash
python scripts/acfr.py ocr budgets/Adopted_Budget_FY2024-25.pdf \
    --first 193 --last 197 \
    --out txt/Budget_FY2024-25_p193-197_ocr.txt
```

Then `grep` / read for the numbers you need. Each Business Unit line typically
has 8 columns: prior-2 actual, prior-1 actual, current original, current
amended, **NEW adopted**, % change, NEW+1 projected, NEW+2 projected.

### Step 4: Cross-check against the ACFR

The "Department Total" in the budget book is the **adopted** budget for that
year; the ACFR for the same fiscal year reports the **actual**. Variance
usually 1–10%. If you see a 20%+ swing, look for a footnote or an amended
budget — possibly a mid-year reorg.

### Step 5: Capital plan extraction

The Capital Projects Fund Summary section (§ 2) is where project-level CapEx
lives. Look for these substructures:

- **By classification** (Land Improvements / Building Improvements / etc.) — one
  page of pie-chart-style totals.
- **By department, with project list** — multi-page detail. For Parks &
  Recreation specifically, the relevant department code is **770 Parks
  Maintenance** for park projects and **756 Recreation** for Community
  Center–related capital. Sub-codes name specific parks (Boulan, Firefighters,
  Stine, Sylvan Glen, etc.).

This is where you find dollars-by-project. **It is not in the ACFR.**

## 4. Anatomy of a Department page

Each Department in an adopted budget follows a consistent template:

```
<Department name>
Director / Manager — <name>
Department Statement (narrative)
Department Functions (bullets)
Performance Indicators (table)
Personnel Summary (Full Time / Part Time counts, 4 years)
Operating Budget History (bar chart, 10-ish years)
─── (page break — OCR-required content follows) ───
Business Unit detail tables:
  Business Unit: NNN <name>
    Personal Services      <8 columns of $$$>
    Supplies               <8 columns>
    Other Service Charges  <8 columns>
    Capital Outlay         <8 columns>
    Debt Service           <8 columns>
    Business Unit Total: <name>  <8 columns>
Department Total: <name>   <8 columns>
```

Column order (FY2024-25 budget, may shift in older years — verify):

1. *prior-2* actual
2. *prior-1* actual
3. *current* original budget
4. *current* amended budget
5. **adopted** (the new year)
6. % change vs current
7. *new+1* projected
8. *new+2* projected

## 5. Pitfalls

### 5.1 Budget-book detail tables are vector-rendered

The most important quirk: **the detail tables in adopted budgets are not text**. They are
vector paths (PDF drawing instructions that *visually* render numbers but are
not selectable text). Both `pdftotext` and `pdfplumber.extract_text` return
near-empty strings for those pages.

**Diagnosis:** if a page has fewer than ~300 characters of extractable text
but is clearly a number-heavy page, it's vector-rendered. Run OCR.

**Implication for cot-library replication:** when you analyze the Library
Department in any year's budget, you will need to OCR pages ~p.222–230 of the
budget (Library section). The ACFR Library Fund pages, by contrast, are
real text.

### 5.2 Page-number offsets

The budget book uses two numbering systems:

- **Budget page number** — what's printed at the bottom of each page; what the
  TOC references; what citations should quote.
- **PDF page index** — what `pdfplumber` / `acfr.py` need.

These differ by 8–10 pages because of front-matter (cover, TOC, transmittal
letter). The offset can shift year-to-year. Sanity-check by reading the
printed page number after OCR.

### 5.3 OCR artifacts on large numbers

Three artifacts that the `clean_text` pre-processor in `extract_parksrec.py`
handles. **If you re-use the regex framework for a different document type,
copy these in:**

| Artifact | Example | Fix |
| --- | --- | --- |
| Leading-digit split on 8+ digit numbers | `1 0,049,719` (should be `10,049,719`) | `LEADING_DIGIT_ARTIFACT` |
| Digit-space-comma | `8 ,607,457` (should be `8,607,457`) | `DIGIT_SPACE_COMMA` |
| OCR'd thousands-period | `8.640.600` (should be `8,640,600`) | `PERIOD_AS_COMMA` |

### 5.4 Scanned-image PDFs (no text layer)

`extract_parksrec.py` already handles this: it detects when avg chars/page
&lt; 200 and auto-falls-back to OCR. For ACFRs, the only known case in this
analysis is **FY2011**. For budgets, none of the FY2005-06 through FY2025-26
budgets are fully scanned, but the *detail tables* inside them are
vector-rendered (see § 5.1), which is operationally the same problem.

### 5.5 Column drift across years

The 8-column layout described in § 4 is the FY2018-19+ format. Older budgets
(FY2005-06 to FY2017-18) use 4 or 5 columns. **Always validate the column
order against a known cross-check before automating extraction.** Easiest
cross-check: the **Department Total** in the budget should equal the **ACFR
actual** for the same year, plus or minus a few percent.

### 5.6 Department-code stability

Department numbers (e.g., 770 Parks Maintenance, 756 Recreation, 790 Library,
804 Museum) appear stable over the FY2014+ window we have detail data for. We
have not verified them pre-2014; use with caution if extending earlier.

## 6. Cot-library replication checklist

To run the same analysis on Library spending in the budget books:

- [ ] Make sure `cot-library/budgets/` exists (it doesn't yet — run `python scripts/fetch_budgets.py --dest budgets` from `cot-library/`; the manifest is shared).
- [ ] In each year's budget, the Library section is in **Special Revenue Funds** (Fund 270 or similar), not General Fund Departments. Use `acfr.py find <budget.pdf> "Library Fund"` to anchor.
- [ ] Capital Projects Fund: Department **790 Library** has its own block with `Books/Materials` and building improvements line items. This is where the cot-library "Transfers Out → Capital Projects" actually go and what they fund. **You can break the Transfers Out down into materials vs. facility work**, which the ACFR alone does not let you do.
- [ ] Cross-check against `cot-library/index.html`'s Era 3 table — the FY25 budget for Library Fund (`$1,730,000` transfers in to Capital Projects per the FY24-25 budget's "Library Fund $1,730,000" line) is the planned counterpart to the ACFR's actual `$1,159,339` for FY25.
- [ ] Look at the budget-book's narrative section (typically the Manager's transmittal letter) for Library project mentions — windows-and-doors replacement, Technology Center Design, etc., are all named there with dollar amounts.

## 7. Reproducibility

All output is committed to the repo:

- `data/parksrec.json` — machine-readable extracted ACFR figures.
- `txt/` (gitignored, but content is regenerable) — text extracts and OCR caches.
- `budgets/` — downloaded PDFs.
- `reports/` — downloaded ACFRs.

Running the workflow end-to-end is:

```bash
# ACFRs (one-time, already done)
python scripts/extract_parksrec.py reports/*.pdf --out data/parksrec.json

# Budgets — fetch and extract text
python scripts/fetch_budgets.py --dest budgets
for f in budgets/*.pdf; do
  python scripts/acfr.py text "$f" --out "txt/$(basename "$f" .pdf).txt"
done

# Ad-hoc OCR on detail tables, as needed
python scripts/acfr.py ocr budgets/Adopted_Budget_FY2024-25.pdf \
    --first 193 --last 197 --out txt/Parks_detail.txt
```
