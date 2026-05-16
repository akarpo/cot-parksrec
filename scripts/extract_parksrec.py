"""Extract Parks & Recreation figures from a City of Troy ACFR / CAFR PDF.

The script:

  1. Locates the General Fund Budget/Actual statement by scanning every page
     for a Parks line and a General Fund header.

  2. Extracts the actuals for sub-lines:
       - "Parks and recreation" (combined, used FY2003 – FY2013)
       - "Parks"                (split from FY2014 onward)
       - "Recreation"           (split from FY2014 onward)
       - "Library and museum"   (combined, FY2003 – FY2011, then Library only in FY2012/13)
       - "Historic village (and nature center)"
       - "Total recreation and culture" / "Total culture and recreation"

  3. (Best-effort) Looks at the capital-asset rollforward footnote and pulls
     "Park improvements" / "Library book" additions as a CapEx proxy.

Output is one JSON record per PDF.

Usage
-----
    python extract_parksrec.py reports/ACFR_2025.pdf
    python extract_parksrec.py reports/*.pdf --out data/parksrec.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import pdfplumber

# OCR is optional — only required for scanned PDFs.
try:
    import pypdfium2 as _pdfium
    import pytesseract as _pytesseract
    _OCR_AVAILABLE = True
except ImportError:
    _OCR_AVAILABLE = False

_WIN_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
if _OCR_AVAILABLE and os.name == "nt":
    import shutil as _shutil
    if not _shutil.which("tesseract") and os.path.exists(_WIN_TESSERACT):
        _pytesseract.pytesseract.tesseract_cmd = _WIN_TESSERACT

# ---------------------------------------------------------------------------
# helpers

# Match a comma-formatted number, possibly wrapped in parens, possibly $-prefixed.
# NO internal spaces — the leading-digit pdftotext artifact is fixed by clean_text.
NUM = r"\$?\(?\s*\d{1,3}(?:,\d{3})+\)?|\$?\(?\s*\d+\)?"

# pdfplumber/pdftotext sometimes splits 8+ digit numbers like "10,049,719" into
# "1 0,049,719". Restrict to that specific 8-9 digit shape so we don't collapse
# unrelated adjacent numbers like "8,741 8,741".
LEADING_DIGIT_ARTIFACT = re.compile(r"(?<![\d,])(\d)\s+(\d,\d{3},\d{3})\b")

# Also fix the smaller artifact "2 64,500" -> "264,500" (6-7 digit numbers).
SMALL_DIGIT_ARTIFACT = re.compile(r"(?<![\d,])(\d)\s+(\d{2,3},\d{3})(?![\d,])")

# OCR artifact (FY2007 style): "8 ,607,457" — digit, space, comma, 3 digits, comma, 3 digits.
DIGIT_SPACE_COMMA = re.compile(r"(?<![\d,])(\d)\s+(,\d{3},\d{3})\b")

# OCR artifact (FY2006 style): periods used as thousands separators ("8.640.600").
# Heuristic: replace a period between 1-3 digits and 3 more digits when it is
# followed downstream by either ",\d{3}" or end-of-number — i.e. inside what
# looks like a comma-separated number context. Conservative version: collapse
# patterns like "8.640.600" -> "8,640,600" (digit.3digits.3digits).
PERIOD_AS_COMMA = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{3})\.(\d{3})(?!\d)")


def clean_text(text: str) -> str:
    text = LEADING_DIGIT_ARTIFACT.sub(r"\1\2", text)
    text = SMALL_DIGIT_ARTIFACT.sub(r"\1\2", text)
    text = DIGIT_SPACE_COMMA.sub(r"\1\2", text)
    # Run the period-as-comma fix to a fixed point in case patterns chain.
    prev = None
    while prev != text:
        prev = text
        text = PERIOD_AS_COMMA.sub(r"\1,\2,\3", text)
    return text


def clean_num(s: str) -> Optional[int]:
    s = s.strip()
    if not s or s in {"-", "—", "$-"}:
        return 0
    neg = "(" in s and ")" in s
    digits = re.sub(r"[^\d]", "", s)
    if not digits:
        return None
    n = int(digits)
    return -n if neg else n


# ---------------------------------------------------------------------------
# Records

@dataclass
class YearRecord:
    fiscal_year: int
    pdf: str
    reporting_fund: str = ""
    general_fund_page: Optional[int] = None
    parks_actual: Optional[int] = None
    recreation_actual: Optional[int] = None
    parks_and_rec_combined_actual: Optional[int] = None
    library_actual: Optional[int] = None
    library_and_museum_actual: Optional[int] = None
    historical_actual: Optional[int] = None
    rec_culture_total_actual: Optional[int] = None
    transfers_out_actual: Optional[int] = None
    capital_asset_page: Optional[int] = None
    park_additions: Optional[int] = None
    library_book_additions: Optional[int] = None
    raw_section_text: str = ""


# ---------------------------------------------------------------------------
# Header detection: anchor on a "Parks" line item plus a General Fund hint

PARKS_LINE_ANCHOR = re.compile(
    r"^\s*[.,\-:;·•]?\s*Parks(?:\s+and\s+[Rr]ecreation)?\s+\$?\s*\d{1,3}(?:[,.]\d{3})+",
    re.MULTILINE,
)
GENERAL_FUND_HINT = re.compile(r"General Fund", re.IGNORECASE)
BUDGET_HINT = re.compile(r"\b(Budget|Budgetary|Appropriations)\b")


def find_gf_budget_page(doc, ocr_pages: Optional[dict] = None) -> tuple[Optional[int], Optional[str]]:
    """Return (page_no, text) for the General Fund budget/actual page.

    Strategy: scan every page, score by Parks line + General Fund + Budget
    + Library; return the page with highest score that contains all anchors.

    If `ocr_pages` is provided, those page texts override pdfplumber's output
    on a per-page basis.
    """
    best = None
    best_score = 0
    for i, page in enumerate(doc.pages, 1):
        txt = (ocr_pages or {}).get(i) or page.extract_text() or ""
        if not PARKS_LINE_ANCHOR.search(txt):
            continue
        if not GENERAL_FUND_HINT.search(txt) or not BUDGET_HINT.search(txt):
            continue
        # Score: prefer pages that mention Library and a budget header
        score = 1
        if re.search(r"Library", txt):
            score += 1
        if re.search(r"Total (recreation|culture) and (culture|recreation)", txt, re.IGNORECASE):
            score += 2
        if re.search(r"Total expenditures", txt, re.IGNORECASE):
            score += 1
        if re.search(r"For the (Fiscal )?Year Ended", txt, re.IGNORECASE):
            score += 1
        if score > best_score:
            best_score = score
            best = (i, txt)
    if best:
        return best
    return None, None


# ---------------------------------------------------------------------------
# Line parsing

LABEL_LINE = re.compile(
    r"^\s*[.,\-:;·•]?\s*"   # tolerate stray leading punctuation (OCR artifact: ".Parks")
    r"(?P<label>"
    r"Parks\s+and\s+[Rr]ecreation"      # combined
    r"|Parks"                            # split
    r"|Recreation"
    r"|Library\s+and\s+museum"
    r"|Library"
    r"|Historic(?:al)?\s+village(?:\s+and\s+nature\s+center)?"
    r"|Total\s+(?:recreation\s+and\s+culture|culture\s+and\s+recreation)"
    r")"
    r"\s+(?P<a>" + NUM + r")"
    r"\s+(?P<b>" + NUM + r")"
    r"\s+(?P<c>" + NUM + r")"
    r"(?:\s+(?P<d>" + NUM + r"))?",
    re.MULTILINE | re.IGNORECASE,
)

TRANSFERS_LINE = re.compile(
    r"^\s*Transfers?\s+out\s+"
    r"(?P<a>" + NUM + r")\s+"
    r"(?P<b>" + NUM + r")\s+"
    r"(?P<c>" + NUM + r")",
    re.MULTILINE | re.IGNORECASE,
)


def parse_lines(text: str) -> dict:
    text = clean_text(text)
    out = {
        "parks_actual": None,
        "recreation_actual": None,
        "parks_and_rec_combined_actual": None,
        "library_actual": None,
        "library_and_museum_actual": None,
        "historical_actual": None,
        "rec_culture_total_actual": None,
        "transfers_out_actual": None,
    }
    for m in LABEL_LINE.finditer(text):
        label = m.group("label").lower()
        actual = clean_num(m.group("c"))
        if re.match(r"parks\s+and\s+recreation", label):
            out["parks_and_rec_combined_actual"] = actual
        elif label == "parks":
            out["parks_actual"] = actual
        elif label == "recreation":
            out["recreation_actual"] = actual
        elif label.startswith("library and museum"):
            out["library_and_museum_actual"] = actual
        elif label == "library":
            out["library_actual"] = actual
        elif label.startswith("historic"):
            out["historical_actual"] = actual
        elif label.startswith("total"):
            out["rec_culture_total_actual"] = actual
    to = TRANSFERS_LINE.search(text)
    if to:
        out["transfers_out_actual"] = clean_num(to.group("c"))
    return out


# ---------------------------------------------------------------------------
# Capital asset footnote (best-effort)

CAPITAL_ASSETS_HEADERS = re.compile(
    r"(capital assets[^\n]*\b(activity|rollforward|changes)\b|"
    r"changes in capital assets|"
    r"capital asset activity)",
    re.IGNORECASE,
)
LIBRARY_BOOKS = re.compile(
    r"library\s*(books?|materials?)\s*(?:/|and|&)?\s*(audio[-\s]?visual)?", re.IGNORECASE,
)
PARK_IMPROVE = re.compile(r"park\s+improvements?|park\s+&\s+rec(reation)?\s+improvements?", re.IGNORECASE)


ACC_DEPR = re.compile(r"accumulated depreciation|less.{0,4}depreciation", re.IGNORECASE)


def extract_capital_asset(doc, ocr_pages: Optional[dict] = None) -> tuple[Optional[int], Optional[int], Optional[int]]:
    """Find the capital-asset rollforward footnote and pull additions for
    Park improvements and Library books / audio visual.

    The rollforward lists each asset class twice — once in the "assets being
    depreciated" section (additions = column 2) and once in the "less accumulated
    depreciation" section (additions = column 2, but that's depreciation expense,
    not capital additions). We must take the FIRST match per class and stop at
    the depreciation section."""
    for i, page in enumerate(doc.pages, 1):
        txt = (ocr_pages or {}).get(i) or page.extract_text() or ""
        if not CAPITAL_ASSETS_HEADERS.search(txt):
            continue
        cleaned = clean_text(txt)
        # Truncate at the accumulated-depreciation section to avoid the second
        # occurrence of each asset-class line.
        depr = ACC_DEPR.search(cleaned)
        scan = cleaned[:depr.start()] if depr else cleaned
        park = None
        library = None
        for line in scan.splitlines():
            if PARK_IMPROVE.search(line) and park is None:
                nums = re.findall(NUM, line)
                vals = [clean_num(n) for n in nums]
                vals = [v for v in vals if v is not None]
                if len(vals) >= 2:
                    park = vals[1]
            if LIBRARY_BOOKS.search(line) and library is None:
                nums = re.findall(NUM, line)
                vals = [clean_num(n) for n in nums]
                vals = [v for v in vals if v is not None]
                if len(vals) >= 2:
                    library = vals[1]
        if park is not None or library is not None:
            return i, park, library
    return None, None, None


# ---------------------------------------------------------------------------
# Pipeline

def fy_from_filename(p: Path) -> int:
    m = re.search(r"(20\d{2})", p.name)
    return int(m.group(1)) if m else 0


def is_scanned_pdf(doc, threshold: int = 200) -> bool:
    """A PDF is "scanned" if average extractable chars per page is below `threshold`."""
    n = max(1, len(doc.pages))
    total = sum(len(p.extract_text() or "") for p in doc.pages)
    return (total / n) < threshold


def ocr_pages(pdf_path: Path, page_range: range, cache_dir: Path, scale: float = 2.5) -> dict:
    """OCR a range of 1-based pages, caching to txt/{stem}.ocr.txt. Returns {page_no: text}.

    The cache is a concatenation of all OCR'd pages with \"\\f[page N]\\n\" separators
    so subsequent runs can parse the file back into a dict.
    """
    if not _OCR_AVAILABLE:
        raise RuntimeError("pypdfium2 + pytesseract required for OCR fallback")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"{pdf_path.stem}.ocr.txt"

    # Load existing cache
    cached: dict[int, str] = {}
    if cache_file.exists():
        raw = cache_file.read_text(encoding="utf-8")
        for m in re.finditer(r"\f\[page (\d+)\]\n(.*?)(?=\f\[page \d+\]|\Z)", raw, re.DOTALL):
            cached[int(m.group(1))] = m.group(2)

    # OCR any pages not in cache
    needed = [p for p in page_range if p not in cached]
    if needed:
        print(f"  OCR'ing {len(needed)} pages from {pdf_path.name}...", file=sys.stderr)
        pdf = _pdfium.PdfDocument(str(pdf_path))
        for p in needed:
            page = pdf[p - 1]
            pil = page.render(scale=scale).to_pil()
            text = _pytesseract.image_to_string(pil)
            cached[p] = text
            page.close()
        pdf.close()
        # Rewrite cache with sorted pages
        out = "".join(f"\f[page {p}]\n{cached[p]}" for p in sorted(cached))
        cache_file.write_text(out, encoding="utf-8")
        print(f"  cached to {cache_file}", file=sys.stderr)

    return {p: cached[p] for p in page_range if p in cached}


# Heuristic page range to scan for the GF budget statement in a scanned PDF.
# Across FY2003-2022 the budget statement lands on PDF pages 36-52, so we
# OCR a slightly wider window to catch outliers.
SCANNED_OCR_RANGE = range(30, 90)


def extract_one(pdf_path: Path) -> YearRecord:
    rec = YearRecord(fiscal_year=fy_from_filename(pdf_path), pdf=str(pdf_path))
    with pdfplumber.open(pdf_path) as doc:
        ocr_overlay = None
        if is_scanned_pdf(doc) and _OCR_AVAILABLE:
            txt_dir = pdf_path.parent.parent / "txt"
            ocr_overlay = ocr_pages(pdf_path, SCANNED_OCR_RANGE, txt_dir)
        page_no, page_text = find_gf_budget_page(doc, ocr_overlay)
        rec.general_fund_page = page_no
        if page_text:
            parsed = parse_lines(page_text)
            rec.parks_actual = parsed["parks_actual"]
            rec.recreation_actual = parsed["recreation_actual"]
            rec.parks_and_rec_combined_actual = parsed["parks_and_rec_combined_actual"]
            rec.library_actual = parsed["library_actual"]
            rec.library_and_museum_actual = parsed["library_and_museum_actual"]
            rec.historical_actual = parsed["historical_actual"]
            rec.rec_culture_total_actual = parsed["rec_culture_total_actual"]
            rec.transfers_out_actual = parsed["transfers_out_actual"]
            # Stash a representative slice for human review
            block = re.search(
                r"((?:Recreation and culture|Culture and recreation|Parks and recreation|Parks)[^\n].*?(?:Total\s+(?:recreation|culture)|Total expenditures))",
                clean_text(page_text), re.IGNORECASE | re.DOTALL,
            )
            rec.raw_section_text = block.group(0)[:800] if block else page_text[:600]
            rec.reporting_fund = "General Fund (line items)"
        cap_page, park_add, library_add = extract_capital_asset(doc, ocr_overlay)
        rec.capital_asset_page = cap_page
        rec.park_additions = park_add
        rec.library_book_additions = library_add
    return rec


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pdfs", nargs="+")
    p.add_argument("--out")
    args = p.parse_args()

    paths = []
    for pat in args.pdfs:
        expanded = glob.glob(pat)
        if expanded:
            paths.extend(expanded)
        else:
            paths.append(pat)
    paths = sorted({Path(p) for p in paths}, key=fy_from_filename)

    records = []
    for path in paths:
        print(f"extracting {path.name}...", file=sys.stderr)
        try:
            rec = extract_one(path)
        except Exception as e:
            print(f"  ERROR: {e}", file=sys.stderr)
            continue
        records.append(asdict(rec))

    out = json.dumps(records, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(out, encoding="utf-8")
        print(f"\nWrote {len(records)} records to {args.out}", file=sys.stderr)
    else:
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
