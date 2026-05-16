"""Download City of Troy adopted budget PDFs from troymi.gov.

The City posts adopted budgets at varying paths under troymi.gov. This script
takes a manifest (URL + target filename) and downloads each PDF to
``budgets/`` if not already present. Idempotent — existing files are skipped.

URLs were collected by scraping
``https://troymi.gov/departments/city_manager/financial_services/financial_documents.php``
and selecting only adopted/final budgets (the FY2026-27 *proposed* budget is
deliberately excluded).

Usage
-----
    python scripts/fetch_budgets.py                  # download all
    python scripts/fetch_budgets.py --only 2024-25   # one year
    python scripts/fetch_budgets.py --list           # show manifest
"""
from __future__ import annotations

import argparse
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://troymi.gov/"

# (fiscal-year label, target filename, URL path relative to BASE)
# Filenames intentionally use the FY label so they sort chronologically.
BUDGETS: list[tuple[str, str, str]] = [
    ("2025-26", "Adopted_Budget_FY2025-26.pdf",
     "Departments/Finance/Documents/ADOPTED BUDGET (5.8.25).pdf"),
    ("2024-25", "Adopted_Budget_FY2024-25.pdf",
     "24-25 - Budget Document - Adopted - Web Version.pdf"),
    ("2023-24", "Adopted_Budget_FY2023-24.pdf",
     "Departments/Finance/Final Adopted Budget - Web Version.pdf"),
    ("2022-23", "Adopted_Budget_FY2022-23.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/22-23AdoptedBudget -Web Version.pdf"),
    ("2021-22", "Adopted_Budget_FY2021-22.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/22AdoptedBudget - Web Version.pdf"),
    ("2020-21", "Adopted_Budget_FY2020-21.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2020-21 Budget - Final2Web.pdf"),
    ("2019-20", "Adopted_Budget_FY2019-20.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2019-2020 Budget - Adopted.pdf"),
    ("2018-19", "Adopted_Budget_FY2018-19.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2018-2019 Budget.pdf"),
    ("2017-18", "Adopted_Budget_FY2017-18.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2017-2018budget.pdf"),
    ("2016-17", "Adopted_Budget_FY2016-17.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2016-2017 Budget.pdf"),
    ("2015-16", "Adopted_Budget_FY2015-16.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2015-2016 Budget.pdf"),
    ("2014-15", "Adopted_Budget_FY2014-15.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2014-2015 Budget.pdf"),
    ("2013-14", "Adopted_Budget_FY2013-14.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2013-2014 Budget.pdf"),
    ("2012-13", "Adopted_Budget_FY2012-13.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2012-2013 Budget.pdf"),
    ("2011-12", "Adopted_Budget_FY2011-12.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2011-2012 Budget.pdf"),
    ("2010-11", "Adopted_Budget_FY2010-11.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2010-2011 Budget.pdf"),
    ("2009-10", "Adopted_Budget_FY2009-10.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2009-2010 Budget.pdf"),
    ("2008-09", "Adopted_Budget_FY2008-09.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2008-2009 Budget.pdf"),
    ("2007-08", "Adopted_Budget_FY2007-08.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2007-2008 Budget.pdf"),
    ("2006-07", "Adopted_Budget_FY2006-07.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2006-2007 Budget.pdf"),
    ("2005-06", "Adopted_Budget_FY2005-06.pdf",
     "Departments/City Manager/Financial Services/Financial Documents/Budget/2005-2006 Budget.pdf"),
    # Older budgets, "FYE" naming convention (BUDGET_FYE YYYY = budget adopted FOR fiscal year ending June YYYY).
    # These live at the site root rather than under the Budget/ subfolder.
    ("2004-05", "Adopted_Budget_FY2004-05.pdf", "BUDGET_FYE 2005.PDF"),
    ("2003-04", "Adopted_Budget_FY2003-04.pdf", "BUDGET_FYE 2004.PDF"),
    ("2002-03", "Adopted_Budget_FY2002-03.pdf", "BUDGET_FYE 2003.PDF"),
    # Earlier still — fall outside the ACFR analysis range but available on the City CMS:
    ("2001-02", "Adopted_Budget_FY2001-02.pdf", "BUDGET_FYE 2002.PDF"),
    ("1998-99", "Adopted_Budget_FY1998-99.pdf", "BUDGET_FYE 1999.PDF"),
]

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def url_for(relpath: str) -> str:
    # Quote each path segment individually so spaces and slashes stay correct.
    parts = relpath.split("/")
    quoted = "/".join(urllib.parse.quote(p) for p in parts)
    return BASE + quoted


def download(url: str, dest: Path) -> tuple[bool, int]:
    if dest.exists() and dest.stat().st_size > 0:
        return False, dest.stat().st_size
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return True, len(data)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dest", default="budgets", help="output directory (default: budgets)")
    p.add_argument("--only", help="only download this FY (e.g. 2024-25)")
    p.add_argument("--list", action="store_true", help="print manifest and exit")
    args = p.parse_args()

    if args.list:
        for fy, name, rel in BUDGETS:
            print(f"  {fy}  {name}  ->  {url_for(rel)}")
        return 0

    dest_dir = Path(args.dest)
    skipped = downloaded = errors = 0
    for fy, name, rel in BUDGETS:
        if args.only and args.only != fy:
            continue
        url = url_for(rel)
        target = dest_dir / name
        print(f"[{fy}] {name} ... ", end="", flush=True)
        try:
            fetched, size = download(url, target)
            if fetched:
                print(f"downloaded {size:,} bytes")
                downloaded += 1
                time.sleep(0.5)  # be a polite neighbor
            else:
                print(f"already present ({size:,} bytes)")
                skipped += 1
        except Exception as e:
            print(f"ERROR: {e}")
            errors += 1
    print(f"\n{downloaded} downloaded, {skipped} skipped, {errors} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
