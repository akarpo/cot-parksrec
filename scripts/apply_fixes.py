"""One-shot script: apply hand-curated maintenance + capital values to data/budgets.json."""
import json

MAINT_FIXES = {
    2012: {
        "maintenance_adopted": 2089861,
        "maintenance_note": "Parks Maintenance Division within combined Parks-and-Recreation Department",
    },
    2013: {
        "maintenance_adopted": 2321557,
        "maintenance_note": "Parks Department total (Division labeled 'Parks Department'; 'Parks Maintenance' relabel begins FY2014)",
    },
}

OPERATING_FIXES = {
    # FY2011 (FY2010-11 budget book — 3-year compressed format due to financial crisis)
    # The "50-page summary" turned out to contain General Fund Expenditures by Object
    # AND Capital Projects Fund detail. Pulled from p.20 (Object) and p.44 (Capital).
    2011: {
        "parks_dept_adopted": 7524747,
        "format_detected": "era_C_3year_compressed_resolved",
        "operating_page": 20,
        "notes_resolved": "FY2010-11 budget was a 3-year (FY10-11/11-12/12-13) compressed budget due to 2009-10 financial crisis; Total Parks & Recreation FY10-11 adopted = $7,524,747 (combined Parks+Rec dept, pre-split)",
    },
}

CAPITAL_FIXES = {
    # Era A — OCR-derived sums of per-category "REC Parks and Recreation" lines
    # in each year's Capital Plan section. FY2002-03 includes ~$8.6M Community
    # Center construction year.
    2003: {
        "parks_capital_projects": 13038970,
        "capital_notes": "approximate — OCR'd sum of Capital Plan categories (Land $1.49M + Park Improvements $2.80M + Buildings/Community Center $8.57M + Equipment $0.18M)",
    },
    2004: {
        "parks_capital_projects": 2906000,
        "capital_notes": "approximate — OCR'd sum of Capital Plan categories (Land $0.40M + Buildings/Community Center finish $2.51M); other categories OCR-mangled",
    },
    2005: {
        "parks_capital_projects": 4698450,
        "capital_notes": "approximate — backfilled from FY2005-06 budget's prior column (Parks &amp; Recreation Capital Plan year-2 column); other sub-categories not isolatable",
    },
    2006: {
        "parks_capital_projects": 4438400,
        "capital_notes": "approximate — FY2005-06 Capital Plan Parks &amp; Recreation sub-section total (multiple sub-categories sum); operating-vs-capital boundaries less clean in this era",
    },
    2011: {
        "parks_capital_projects": 812640,
        "capital_notes": "FY2010-11 budget Capital Fund Total - Parks &amp; Recreation (p.44): Parks Admin $0 + Community Center $42,000 + Park Development $770,640 = $812,640",
        "maintenance_adopted": 2162588,
        "maintenance_note": "FY2010-11 estimated Parks Maintenance Division (from FY2011-12 budget book's prior-year column)",
    },
    2014: {
        "parks_capital_projects": 247500,
        "capital_notes": "FY2013-14 budget Capital Fund Total - Parks &amp; Recreation: 770 Park Development $0 + 755 Community Center / Recreation $247,500 = $247,500. Modest year — Capital activity was minimal during recovery from financial crisis.",
    },
    2022: {
        "parks_capital_projects": 4812557,
        "parks_capital_only": 2026824,
        "recreation_capital_only": 2785733,
        "capital_notes": "FY21/22 actual from FY2024-25 budget's prior column (Parks Maint Dept $2.03M + Rec Dept $2.79M)",
    },
    2024: {
        "parks_capital_projects": 16466161,
        "parks_capital_only": 13066132,
        "recreation_capital_only": 3400029,
        "capital_notes": "FY23/24 amended (Stine Pavilion + Ice Rink peak construction year) from FY2024-25 budget's prior column",
    },
}

def main():
    path = r"C:\Users\Alex\Downloads\cot-parksrec\data\budgets.json"
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    idx = {r["acfr_fiscal_year"]: i for i, r in enumerate(data)}
    all_fixes = {}
    for fy, fixes in OPERATING_FIXES.items():
        all_fixes.setdefault(fy, {}).update(fixes)
    for fy, fixes in MAINT_FIXES.items():
        all_fixes.setdefault(fy, {}).update(fixes)
    for fy, fixes in CAPITAL_FIXES.items():
        all_fixes.setdefault(fy, {}).update(fixes)
    for fy, fixes in all_fixes.items():
        i = idx.get(fy)
        if i is None:
            continue
        for k, v in fixes.items():
            data[i][k] = v
        print(f"FY{fy}: applied {len(fixes)} fields")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print("Done")

if __name__ == "__main__":
    main()
