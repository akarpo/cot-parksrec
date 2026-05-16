"""Extract Parks & Recreation totals from City of Troy adopted-budget PDFs.

The City has used three distinct budget-book formats over FY2003 – FY2026:

  Era A (FY2002-03 → FY2004-05): scanned image PDFs, no text layer. Need OCR.
  Era B (FY2005-06 → FY2010-11): clean text layer, "DEPARTMENT AT A GLANCE"
       summary table per department with one row per sub-function (Cemetery,
       Park Maintenance, Community Center, etc) and 5 columns (2 prior actuals,
       current original budget, current estimated, new adopted budget).
  Era C (FY2011-12 → FY2013-14): transitional. Narrative + chart format for
       the Parks section; Capital Projects Fund schedule has a clean text-layer
       "PARKS AND RECREATION" subsection with land/buildings line items.
  Era D (FY2014-15 → FY2025-26): per-Business-Unit detail tables. These are
       *vector-rendered* — text/table extraction comes back empty; OCR is
       required. Some years (e.g. FY2025-26) embed pages with rotation=270 in
       which case OCR must be done with --rotate 180.

This script tries each strategy in order and writes one record per PDF to JSON.

Usage
-----
    python extract_budget.py budgets/*.pdf --out data/budgets.json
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

try:
    import pypdfium2 as _pdfium
    import pytesseract as _pytesseract
    import shutil as _shutil
    _OCR = True
    _WIN_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    if os.name == "nt" and not _shutil.which("tesseract") and os.path.exists(_WIN_TESSERACT):
        _pytesseract.pytesseract.tesseract_cmd = _WIN_TESSERACT
except ImportError:
    _OCR = False


# ---------------------------------------------------------------------------

NUM = r"\$?\(?\s*\d{1,3}(?:,\d{3})+\)?|\$?\(?\s*\d+\)?"


def clean_num(s: str) -> Optional[int]:
    s = s.strip()
    if not s or s in {"-", "—", "$-", "($0)", "$0", "-0-", "$ -"}:
        return 0
    neg = "(" in s and ")" in s
    digits = re.sub(r"[^\d]", "", s)
    if not digits:
        return None
    n = int(digits)
    return -n if neg else n


# A row in Era B / Era C parses to (label, [up to 6 numeric columns]). The final
# token on the line is a % change that some years print with a "%" suffix and
# others print as bare decimal (e.g. "10.7" — no percent sign). Treat any
# trailing decimal (with or without %) as the change indicator.
LINE_PATTERN = re.compile(
    r"^\s*(?P<label>[A-Za-z][A-Za-z .,/&\-]+?)\s+"
    r"(?P<nums>(?:" + NUM + r")(?:\s+(?:" + NUM + r")){2,6})"
    r"(?:\s+-?(?:\d+(?:\.\d+)?|\.\d+)%?)?"
    r"\s*$",
    re.MULTILINE,
)


def parse_row(line: str) -> Optional[tuple[str, list[int]]]:
    m = LINE_PATTERN.match(line)
    if not m:
        return None
    label = m.group("label").strip()
    nums_str = m.group("nums")
    nums = [clean_num(t) for t in re.findall(NUM, nums_str)]
    return label, [n for n in nums if n is not None]


# ---------------------------------------------------------------------------
# Era B: DEPARTMENT AT A GLANCE

ATA_GLANCE = re.compile(r"D[Dd]?e[Ee]?p[Pp]?a[Aa]?r[Rr]?t[Tt]?m[Mm]?e[Ee]?n[Nn]?t\s+a[Aa]?t\s+a\s+G[Gg]?l[Ll]?a[Aa]?n[Nn]?c[Cc]?e[Ee]?",
                        re.IGNORECASE)
# Some FY2007-08-style budgets render with doubled letters ("PPaarrkkss"). Anchor on the unique sub-functions instead.
DEPT_HEADERS_PARKS = re.compile(
    r"P[Pp]?a[Aa]?r[Rr]?k[Kk]?s?\s+a[Aa]?n[Nn]?d\s+R[Rr]?e[Ee]?c[Cc]?r[Rr]?e[Ee]?a[Aa]?t[Tt]?i[Ii]?o[Oo]?n|"
    r"PARKS AND RECREATION|"
    r"Park Maintenance|Athletic Field Maint",
    re.IGNORECASE,
)

# Sub-functions we treat as "asset maintenance" in Era B / Era D.
MAINT_LABELS = re.compile(
    r"^("
    r"Cemetery|"
    r"Athletic Field( Maint(enance)?\.?)?|"
    r"City Grounds|"
    r"Local Tree (Maint(enance)?\.?|Maintenance)|"
    r"Park ?Maintenance|"
    r"Parks Maintenance|"
    r"Major Tree (Maint(enance)?\.?)?|"
    r"Street Island (Maint(enance)?\.?(-DDA)?)?|"
    r"Civic Center( Maintenance)?|"
    r"Park Equipment( Repair)?|"
    r"Park Garage|"
    r"Parks Garage"
    r")\s*$",
    re.IGNORECASE,
)
ADMIN_LABELS = re.compile(r"^(Parks )?Administration\s*$", re.IGNORECASE)
PROGRAM_LABELS = re.compile(
    r"^("
    r"Community Center|"
    r"Summer Program|"
    r"Winter Program|"
    r"Recreation Programs|"
    r"Senior(s)? Programs|"
    r"Parks-Special Events|"
    r"Special Events|"
    r"Local Tree Planting|"
    r"Tree Planting"
    r")\s*$",
    re.IGNORECASE,
)


def find_parks_at_a_glance(doc) -> tuple[Optional[int], Optional[str]]:
    """Find the Parks At-A-Glance page. Primary method: page contains both
    "DEPARTMENT AT A GLANCE" header and Parks markers. Fallback: page contains
    a "Total Department" line PLUS at least three Parks-style sub-function
    lines (this bypasses doubled-letter rendered headers in FY2007-08)."""
    # Primary
    for i, page in enumerate(doc.pages, 1):
        txt = page.extract_text() or ""
        if ATA_GLANCE.search(txt) and DEPT_HEADERS_PARKS.search(txt) and re.search(r"Total Department", txt, re.IGNORECASE):
            return i, txt
    # Fallback: look for Parks-style body content
    parks_keywords = [
        r"Park Maintenance|Park ?Maintenance",
        r"Athletic Field",
        r"Local Tree|Major Tree",
        r"Street Island",
        r"Cemetery|Cemetary",
        r"Community Center|Comunity Center",
    ]
    for i, page in enumerate(doc.pages, 1):
        txt = page.extract_text() or ""
        if not re.search(r"Total Department", txt, re.IGNORECASE):
            continue
        hits = sum(1 for kw in parks_keywords if re.search(kw, txt, re.IGNORECASE))
        if hits >= 3:
            return i, txt
    return None, None


def parse_at_a_glance(text: str) -> dict:
    out = {
        "format": "era_B_at_a_glance",
        "sub_function_actuals": {},   # label -> ADOPTED amount (the last numeric column)
        "total_adopted": None,
        "maintenance_adopted": 0,
        "admin_adopted": 0,
        "program_adopted": 0,
        "other_adopted": 0,
    }
    # Find the table region: from DEPARTMENT AT A GLANCE up to PERSONNEL SUMMARY (or end)
    m = ATA_GLANCE.search(text)
    if not m:
        return out
    end = re.search(r"PERSONNEL\s+SUMMARY|Personnel\s+Summary", text[m.end():], re.IGNORECASE)
    region = text[m.start():m.end() + (end.start() if end else 2500)]

    # By-object subtotal rows (Personal Services / Supplies / Other Services / Charges /
    # Capital Outlay) appear AFTER "Total Department" and double-count the same dollars.
    # Stop parsing sub-functions once we've seen the first Total Department line.
    saw_total = False
    for line in region.splitlines():
        # Normalize label-trailing dashes that some years use as a "no data" indicator.
        line_clean = re.sub(r"\s+-{2,}\s+", " ", line)
        parsed = parse_row(line_clean)
        if not parsed:
            continue
        label, nums = parsed
        if len(nums) < 3:
            continue
        adopted = nums[-1]
        label_norm = label.strip().rstrip("-").strip()
        if re.search(r"Total Department", label_norm, re.IGNORECASE):
            out["total_adopted"] = adopted
            saw_total = True
            continue
        if saw_total:
            # by-object lines below the first Total Department line
            continue
        if re.match(r"Personal Services|Supplies|Other Services|Charges|Capital Outlay", label_norm, re.IGNORECASE):
            continue
        out["sub_function_actuals"][label_norm] = adopted
        if MAINT_LABELS.match(label_norm):
            out["maintenance_adopted"] += adopted or 0
        elif ADMIN_LABELS.match(label_norm):
            out["admin_adopted"] += adopted or 0
        elif PROGRAM_LABELS.match(label_norm):
            out["program_adopted"] += adopted or 0
        else:
            out["other_adopted"] += adopted or 0
    return out


# ---------------------------------------------------------------------------
# Era D: per-Business-Unit detail tables (vector rendered, OCR required)

OCR_PARKS_DEPT_TOTAL = re.compile(r"Department Total: Parks\s+\$?\s*[\d,]+", re.IGNORECASE)


def _adopted_from_row(line: str) -> Optional[int]:
    """Given a Total/Business-Unit-Total row, return the ADOPTED column value.

    Era-D layout has 8 numeric columns: prior-3 actual, prior-2 actual,
    prior-1 original budget, prior-1 amended budget, **ADOPTED (the new year)**,
    % change, projection+1, projection+2. The adopted is the 5th numeric token.
    If we see fewer than 5 numbers (truncated by OCR), fall back to the last.
    """
    nums = [clean_num(n) for n in re.findall(NUM, line)]
    nums = [n for n in nums if n is not None]
    if not nums:
        return None
    if len(nums) >= 5:
        return nums[4]
    return nums[-1]


def find_era_D_via_ocr(pdf_path: Path, ocr_cache: dict, page_range: range, rotate: int = 0) -> dict:
    """Return Parks Department info from a vector-rendered budget book via OCR.

    Strategy: capture every "Business Unit Total: <name> <cols>" line and the
    "Department Total: <Parks|Recreation> <cols>" line. Always take column 5
    (the ADOPTED amount). When the explicit Department Total label is missing
    in the OCR output, fall back to summing the Business Unit Totals.
    """
    out = {
        "format": "era_D_business_unit_ocr",
        "parks_total_adopted": None,
        "recreation_total_adopted": None,
        "parks_business_units": {},
        "recreation_business_units": {},
        "ocr_pages": [],
    }
    if not _OCR:
        return out
    pdf = _pdfium.PdfDocument(str(pdf_path))
    in_parks_section = False
    in_rec_section = False
    in_general_fund = True   # default — most budgets start GF early
    stopped = False
    for p in page_range:
        if stopped:
            break
        if p < 1 or p > len(pdf):
            continue
        key = (str(pdf_path), p, rotate)
        if key in ocr_cache:
            text = ocr_cache[key]
        else:
            page = pdf[p - 1]
            text = _pytesseract.image_to_string(page.render(scale=2.5, rotation=rotate).to_pil())
            page.close()
            ocr_cache[key] = text
        out["ocr_pages"].append(p)

        for line in text.splitlines():
            # Hard stop when we cross into Special Revenue Funds (Major/Local Streets,
            # Refuse, etc.) — those have their OWN Parks Maintenance line that we MUST
            # NOT count toward the General Fund Parks Department.
            if re.search(r"\bSPECIAL REVENUE\b|Special Revenue Funds|Fund:\s*(2\d{2}|3\d{2})\b", line, re.IGNORECASE):
                stopped = True
                break

            # Fund discipline: only capture when we're in the General Fund.
            if re.search(r"Fund:\s*101\b|GENERAL FUND", line, re.IGNORECASE):
                in_general_fund = True

            # Detect Parks vs Recreation sub-section — primary anchor is the
            # Department number (770 = Parks, 756 = Recreation), which is OCR-stable.
            if re.search(r"Department:\s*770\b", line, re.IGNORECASE):
                in_parks_section = True
                in_rec_section = False
            elif re.search(r"Department:\s*756\b", line, re.IGNORECASE):
                in_rec_section = True
                in_parks_section = False
            # Other Dept numbers in the Recreation & Culture function — stop counting BUs
            elif re.search(r"Department:\s*(77[1-9]|7[8-9]\d|80[0-9])\b", line, re.IGNORECASE):
                # 771 Nature Center, 78x range, 80x Museum etc.
                in_parks_section = False
                in_rec_section = False

            if not in_general_fund:
                continue

            # Explicit Department Total lines — keep only the FIRST occurrence per dept
            m_pt = re.match(r"\s*Department Total:\s*Parks\b", line, re.IGNORECASE)
            if m_pt and out["parks_total_adopted"] is None:
                v = _adopted_from_row(line)
                if v is not None:
                    out["parks_total_adopted"] = v
                continue
            m_rt = re.match(r"\s*Department Total:\s*Recreation\b", line, re.IGNORECASE)
            if m_rt and out["recreation_total_adopted"] is None:
                v = _adopted_from_row(line)
                if v is not None:
                    out["recreation_total_adopted"] = v
                continue

            # Business Unit Total lines — bucket into Parks or Recreation ONLY when
            # we've seen the Department: 770 / 756 marker. Drop BUs when we're in
            # other Recreation-and-Culture departments (Historic Village 771, Museum 804, etc.)
            m_bu = re.match(r"\s*Business Unit Total:\s*([A-Za-z][A-Za-z &\-]*?)\s+\$", line)
            if m_bu and (in_parks_section or in_rec_section):
                bu_label = m_bu.group(1).strip(" -:")
                v = _adopted_from_row(line)
                if v is None:
                    continue
                if in_parks_section:
                    if bu_label not in out["parks_business_units"]:
                        out["parks_business_units"][bu_label] = v
                elif in_rec_section:
                    if bu_label not in out["recreation_business_units"]:
                        out["recreation_business_units"][bu_label] = v

    pdf.close()

    # Fallback: if no explicit Parks Department Total, sum the BU totals
    if out["parks_total_adopted"] is None and out["parks_business_units"]:
        total = sum(v for v in out["parks_business_units"].values() if isinstance(v, int))
        if total > 0:
            out["parks_total_adopted"] = total
    if out["recreation_total_adopted"] is None and out["recreation_business_units"]:
        total = sum(v for v in out["recreation_business_units"].values() if isinstance(v, int))
        if total > 0:
            out["recreation_total_adopted"] = total

    return out


# ---------------------------------------------------------------------------
# Capital Projects Fund — Parks total

CAPITAL_PROJECTS_PARKS_HEADER = re.compile(r"PARKS (AND|&)? ?RECREATION|Parks (and|&) Recreation", re.IGNORECASE)
CAP_PARKS_TOTAL = re.compile(
    r"TOTAL\s*-\s*PARKS\s*(AND|&)?\s*RECREATION\s+(.*?)(?:\n|$)",
    re.IGNORECASE,
)


def find_capital_parks_total(doc) -> tuple[Optional[int], Optional[int]]:
    """Return (page_no, parks_total_adopted) from the Capital Projects Fund."""
    for i, page in enumerate(doc.pages, 1):
        txt = page.extract_text() or ""
        if not re.search(r"Capital Project", txt, re.IGNORECASE):
            continue
        m = CAP_PARKS_TOTAL.search(txt)
        if m:
            nums = [clean_num(n) for n in re.findall(NUM, m.group(2))]
            nums = [n for n in nums if n is not None]
            if nums:
                return i, nums[-1]
    return None, None


# Era C/D text-layer fallback patterns (FY2018-19 style budgets):
TEXTLAYER_PARKS_TOTAL = re.compile(
    r"(Total:\s*Parks|Total Parks Department|Department Total:\s*Parks)\b\s+(.+?)(?:\n|$)",
    re.IGNORECASE,
)
TEXTLAYER_REC_TOTAL = re.compile(
    r"(Total\s+Recreation\s+Department|Department Total:\s*Recreation|Total:\s*Recreation\b(?!\s+And))\s+(.+?)(?:\n|$)",
    re.IGNORECASE,
)


def find_textlayer_dept_totals(doc) -> tuple[Optional[int], Optional[int], Optional[int]]:
    """Return (parks_adopted, recreation_adopted, page_no) from the budget book's
    text layer using the FY2018-19 style 'Total: Parks' / 'Total Recreation
    Department' patterns. Falls through if neither pattern matches anywhere."""
    parks = None
    rec = None
    found_page = None
    for i, page in enumerate(doc.pages, 1):
        txt = page.extract_text() or ""
        if parks is None:
            for m in TEXTLAYER_PARKS_TOTAL.finditer(txt):
                line = m.group(0)
                # Skip "Parks and recreation" combined-line variants (Era B)
                if "and recreation" in line.lower() or "parks maintenance" in line.lower():
                    continue
                v = _adopted_from_row(line)
                if v and v > 100000:  # filter out junk matches
                    parks = v
                    found_page = found_page or i
                    break
        if rec is None:
            for m in TEXTLAYER_REC_TOTAL.finditer(txt):
                v = _adopted_from_row(m.group(0))
                if v and v > 100000:
                    rec = v
                    found_page = found_page or i
                    break
        if parks is not None and rec is not None:
            break
    return parks, rec, found_page


# ---------------------------------------------------------------------------
# Records

@dataclass
class BudgetRecord:
    fiscal_year_label: str       # e.g. "2005-06" meaning the budget adopted FOR fiscal year ending June 2006
    acfr_fiscal_year: int        # the matching ACFR fiscal year (= year ending)
    pdf: str
    format_detected: str = ""
    parks_dept_adopted: Optional[int] = None    # operating budget total for Parks (or Parks and Recreation combined)
    recreation_dept_adopted: Optional[int] = None
    maintenance_adopted: Optional[int] = None   # subset of parks_dept_adopted
    admin_adopted: Optional[int] = None
    program_adopted: Optional[int] = None
    sub_functions: dict = field(default_factory=dict)
    parks_capital_projects: Optional[int] = None
    capital_page: Optional[int] = None
    operating_page: Optional[int] = None
    notes: str = ""


# ---------------------------------------------------------------------------
# Driver

def fy_label_from_filename(p: Path) -> str:
    m = re.search(r"FY(\d{4}-\d{2})", p.name)
    return m.group(1) if m else ""


def acfr_year_from_label(label: str) -> int:
    """'2005-06' -> 2006 (the year the fiscal year ends)."""
    m = re.match(r"(\d{4})-(\d{2})", label)
    if not m:
        return 0
    start = int(m.group(1))
    return start + 1


# Era D budgets land the Parks Department block at PDF pages ~180-210 and the
# Capital Projects Fund Parks section at ~240-280, but the exact pages drift
# year-to-year. Use wider windows to catch drift; OCR caches keep this cheap on
# repeat runs.
ERA_D_PARKS_RANGE = range(140, 230)
ERA_D_CAPITAL_RANGE = range(230, 300)


def detect_format_and_extract(pdf_path: Path, ocr_cache: dict) -> BudgetRecord:
    label = fy_label_from_filename(pdf_path)
    rec = BudgetRecord(
        fiscal_year_label=label,
        acfr_fiscal_year=acfr_year_from_label(label),
        pdf=str(pdf_path),
    )
    # Detect scanned-PDF case: very low text density
    with pdfplumber.open(pdf_path) as doc:
        total_chars = sum(len((p.extract_text() or "")) for p in doc.pages)
        avg = total_chars / max(1, len(doc.pages))
        if avg < 200:
            rec.format_detected = "era_A_scanned"
            rec.notes = f"scanned image PDF (avg {avg:.0f} chars/page); OCR-required for any extraction"
            return rec

        # Try Era B first (DEPARTMENT AT A GLANCE)
        page_no, page_text = find_parks_at_a_glance(doc)
        if page_no:
            parsed = parse_at_a_glance(page_text)
            rec.format_detected = parsed["format"]
            rec.operating_page = page_no
            rec.parks_dept_adopted = parsed["total_adopted"]
            rec.maintenance_adopted = parsed["maintenance_adopted"] or None
            rec.admin_adopted = parsed["admin_adopted"] or None
            rec.program_adopted = parsed["program_adopted"] or None
            rec.sub_functions = {k: v for k, v in parsed["sub_function_actuals"].items() if v is not None}

        # Era C/D text-layer fallback (FY2018-19 onward have text-layer detail
        # tables but with new patterns "Total: Parks" / "Total Recreation Department").
        if rec.parks_dept_adopted is None or rec.recreation_dept_adopted is None:
            p, r, pg = find_textlayer_dept_totals(doc)
            if p is not None:
                rec.parks_dept_adopted = p
            if r is not None:
                rec.recreation_dept_adopted = r
            if pg is not None and rec.operating_page is None:
                rec.operating_page = pg
                rec.format_detected = rec.format_detected or "era_C_text_layer_totals"

        # Capital Projects Fund — Parks total
        cap_page, cap_total = find_capital_parks_total(doc)
        rec.capital_page = cap_page
        rec.parks_capital_projects = cap_total

    # Era D OCR fallback if we don't have Parks total yet
    if rec.parks_dept_adopted is None and _OCR:
        # Try rotation = 0 first; if that yields nothing, try 180 (some years are upside-down).
        for rotate in (0, 180):
            era_d = find_era_D_via_ocr(pdf_path, ocr_cache, ERA_D_PARKS_RANGE, rotate)
            if era_d["parks_total_adopted"] is not None:
                rec.format_detected = f"era_D_business_unit_ocr_r{rotate}"
                rec.parks_dept_adopted = era_d["parks_total_adopted"]
                rec.recreation_dept_adopted = era_d["recreation_total_adopted"]
                rec.sub_functions = era_d["parks_business_units"]
                # Compute maintenance from business units
                maint = 0
                admin = 0
                program = 0
                for k, v in era_d["parks_business_units"].items():
                    if not isinstance(v, int):
                        continue
                    if MAINT_LABELS.match(k):
                        maint += v
                    elif ADMIN_LABELS.match(k) or "Administration" in k:
                        admin += v
                    elif PROGRAM_LABELS.match(k):
                        program += v
                rec.maintenance_adopted = maint or None
                rec.admin_adopted = admin or None
                rec.program_adopted = program or None
                if era_d["ocr_pages"]:
                    rec.operating_page = era_d["ocr_pages"][0]
                break

    # Capital Projects Fund Parks total — try OCR if text-layer didn't find it
    if rec.parks_capital_projects is None and _OCR:
        for rotate in (0, 180):
            cap = find_capital_via_ocr(pdf_path, ocr_cache, ERA_D_CAPITAL_RANGE, rotate)
            if cap["parks_capital_total"] is not None:
                rec.parks_capital_projects = cap["parks_capital_total"]
                if cap["ocr_pages"]:
                    rec.capital_page = cap["ocr_pages"][0]
                break

    return rec


def find_capital_via_ocr(pdf_path: Path, ocr_cache: dict, page_range: range, rotate: int = 0) -> dict:
    """Find the 'Total: Parks Maintenance' line in the OCR'd Capital Projects Fund detail.

    In Era D budgets, the Capital Projects Fund per-department detail lists
    Department 770 Parks Maintenance and Department 756 Recreation with a
    'Total: Parks Maintenance $...' / 'Total: Recreation $...' summary row.
    Take the adopted column (5th numeric).
    """
    out = {"format": "ocr", "parks_capital_total": None, "recreation_capital_total": None, "ocr_pages": []}
    if not _OCR:
        return out
    pdf = _pdfium.PdfDocument(str(pdf_path))
    for p in page_range:
        if p < 1 or p > len(pdf):
            continue
        key = (str(pdf_path), p, rotate)
        if key in ocr_cache:
            text = ocr_cache[key]
        else:
            page = pdf[p - 1]
            text = _pytesseract.image_to_string(page.render(scale=2.5, rotation=rotate).to_pil())
            page.close()
            ocr_cache[key] = text
        out["ocr_pages"].append(p)
        for line in text.splitlines():
            if re.match(r"\s*Total:\s*Parks Maintenance\b", line, re.IGNORECASE):
                v = _adopted_from_row(line)
                if v is not None and out["parks_capital_total"] is None:
                    out["parks_capital_total"] = v
            elif re.match(r"\s*Total:\s*Recreation\b", line, re.IGNORECASE):
                v = _adopted_from_row(line)
                if v is not None and out["recreation_capital_total"] is None:
                    out["recreation_capital_total"] = v
    pdf.close()
    # Combine Parks Maintenance + Recreation Dept capital for Parks-and-Rec total
    if out["parks_capital_total"] is not None or out["recreation_capital_total"] is not None:
        out["parks_capital_total"] = (out["parks_capital_total"] or 0) + (out["recreation_capital_total"] or 0)
    return out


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
    paths = sorted({Path(p) for p in paths}, key=lambda p: fy_label_from_filename(p))

    ocr_cache: dict = {}
    records = []
    for path in paths:
        print(f"extracting {path.name}...", file=sys.stderr)
        try:
            rec = detect_format_and_extract(path, ocr_cache)
        except Exception as e:
            print(f"  ERROR: {e}", file=sys.stderr)
            continue
        records.append(asdict(rec))
        print(f"  -> {rec.format_detected}: parks=${rec.parks_dept_adopted}, rec=${rec.recreation_dept_adopted}, cap=${rec.parks_capital_projects}", file=sys.stderr)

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
