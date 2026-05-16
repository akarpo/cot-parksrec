"""ACFR / CAFR utility — text dump, page search, table extraction, and OCR.

Subcommands
-----------
    acfr.py text <pdf> [--out FILE]
        Dump the full PDF to plain text (uses pdftotext if available, falls back
        to pdfplumber). Layout-preserving.

    acfr.py find <pdf> <pattern> [--context N]
        Search the PDF for a regex and print matching pages with context lines.

    acfr.py table <pdf> <page>
        Extract tables on a 1-based page number using pdfplumber and print as TSV.

    acfr.py pages <pdf>
        Print the page count.

    acfr.py ocr <pdf> [--out FILE] [--first N] [--last N] [--scale 2.5]
        OCR a scanned PDF page-by-page using pypdfium2 (rendering) + pytesseract
        (recognition). Pages are emitted with a "\\f[page N]\\n" form-feed prefix.

Examples
--------
    python acfr.py text reports/ACFR_2025.pdf --out txt/ACFR_2025.txt
    python acfr.py find reports/ACFR_2025.pdf "Budgetary Comparison Schedule"
    python acfr.py table reports/ACFR_2025.pdf 27
    python acfr.py ocr reports/ACFR_2011.pdf --first 40 --last 60 --out txt/ACFR_2011_p40-60.txt
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Force stdout/stderr to UTF-8 so we don't blow up printing non-ASCII chars on
# Windows (CP1252 default). Safe no-op on POSIX.
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def have_pdftotext() -> bool:
    return shutil.which("pdftotext") is not None


def pdf_to_text(pdf_path: Path) -> str:
    """Return the PDF text. Prefers pdftotext -layout for column preservation."""
    if have_pdftotext():
        result = subprocess.run(
            ["pdftotext", "-layout", str(pdf_path), "-"],
            check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        return result.stdout
    import pdfplumber
    parts = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, 1):
            parts.append(f"\n\f[page {i}]\n")
            parts.append(page.extract_text() or "")
    return "".join(parts)


def cmd_text(args) -> int:
    pdf = Path(args.pdf)
    text = pdf_to_text(pdf)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Wrote {len(text):,} chars to {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_find(args) -> int:
    pdf = Path(args.pdf)
    pattern = re.compile(args.pattern, re.IGNORECASE)
    import pdfplumber
    hits = 0
    with pdfplumber.open(pdf) as doc:
        for i, page in enumerate(doc.pages, 1):
            text = page.extract_text() or ""
            for m in pattern.finditer(text):
                lines = text.splitlines()
                line_idx = text[:m.start()].count("\n")
                lo = max(0, line_idx - args.context)
                hi = min(len(lines), line_idx + args.context + 1)
                print(f"=== page {i}, match {m.group(0)!r} ===")
                for j in range(lo, hi):
                    marker = ">>" if j == line_idx else "  "
                    print(f"{marker} {lines[j]}")
                print()
                hits += 1
    print(f"\n{hits} match(es)", file=sys.stderr)
    return 0 if hits else 1


def cmd_table(args) -> int:
    pdf = Path(args.pdf)
    import pdfplumber
    with pdfplumber.open(pdf) as doc:
        page = doc.pages[args.page - 1]
        tables = page.extract_tables()
        if not tables:
            print(f"(no tables detected on page {args.page})", file=sys.stderr)
            return 1
        for ti, t in enumerate(tables):
            print(f"--- table {ti+1} on page {args.page} ---")
            for row in t:
                print("\t".join("" if c is None else str(c).replace("\n", " ").strip() for c in row))
            print()
    return 0


def cmd_pages(args) -> int:
    import pdfplumber
    with pdfplumber.open(args.pdf) as doc:
        print(len(doc.pages))
    return 0


# UB-Mannheim Tesseract install default on Windows.
WIN_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

def configure_tesseract():
    import pytesseract
    if os.name == "nt" and not shutil.which("tesseract"):
        if os.path.exists(WIN_TESSERACT):
            pytesseract.pytesseract.tesseract_cmd = WIN_TESSERACT


def cmd_ocr(args) -> int:
    """Render each PDF page as an image with pypdfium2 and OCR it with pytesseract."""
    import pypdfium2 as pdfium
    import pytesseract
    configure_tesseract()

    pdf = pdfium.PdfDocument(args.pdf)
    n_pages = len(pdf)
    first = max(1, args.first or 1)
    last = min(n_pages, args.last or n_pages)
    out_parts = []
    for i in range(first, last + 1):
        page = pdf[i - 1]
        # scale=2.5 ~ 200 DPI; bumps recognition quality on small fonts.
        # Some budget books embed landscape detail tables with a non-zero
        # rotation flag — render rotated so OCR sees upright text.
        rotation = args.rotate if args.rotate is not None else 0
        bitmap = page.render(scale=args.scale, rotation=rotation)
        pil = bitmap.to_pil()
        text = pytesseract.image_to_string(pil)
        out_parts.append(f"\n\f[page {i}]\n{text}")
        if args.verbose:
            print(f"  ocr page {i}/{last}: {len(text):5d} chars", file=sys.stderr)
        page.close()
    pdf.close()

    full = "".join(out_parts)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(full, encoding="utf-8")
        print(f"Wrote {len(full):,} chars to {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(full)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("text", help="dump full PDF text")
    sp.add_argument("pdf")
    sp.add_argument("--out")
    sp.set_defaults(func=cmd_text)

    sp = sub.add_parser("find", help="regex-search the PDF, return matching pages with context")
    sp.add_argument("pdf")
    sp.add_argument("pattern")
    sp.add_argument("--context", type=int, default=3)
    sp.set_defaults(func=cmd_find)

    sp = sub.add_parser("table", help="extract tables on a 1-based page number")
    sp.add_argument("pdf")
    sp.add_argument("page", type=int)
    sp.set_defaults(func=cmd_table)

    sp = sub.add_parser("pages", help="print PDF page count")
    sp.add_argument("pdf")
    sp.set_defaults(func=cmd_pages)

    sp = sub.add_parser("ocr", help="OCR a scanned PDF using pypdfium2 + pytesseract")
    sp.add_argument("pdf")
    sp.add_argument("--out")
    sp.add_argument("--first", type=int, help="first 1-based page (default 1)")
    sp.add_argument("--last", type=int, help="last 1-based page (default last)")
    sp.add_argument("--scale", type=float, default=2.5, help="render scale (default 2.5 ≈ 200 DPI)")
    sp.add_argument("--rotate", type=int, default=None,
                    help="rotate rendered page N degrees clockwise before OCR "
                    "(try 180 if numbers come out reversed)")
    sp.add_argument("-v", "--verbose", action="store_true")
    sp.set_defaults(func=cmd_ocr)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
