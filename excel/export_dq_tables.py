"""Export the workbook's data-quality results (DQ_Rules, DQ_Scorecard, Reconciliation) to CSV for Power BI.

Reads the values Excel calculated on its last refresh, so run excel/build_workbook.py first.
Run:  python excel/export_dq_tables.py
Writes data/model/dq_rules.csv, dq_scorecard.csv, dq_reconciliation.csv.
"""
from pathlib import Path

import openpyxl
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "model"
RAW_ROWS = {"PA": 259_415, "BO": 148_136}


def rows(ws, first_header):
    """Rows of the first table on a sheet whose header row starts with first_header."""
    head, data = None, []
    for r in ws.iter_rows(values_only=True):
        if head is None:
            if r and r[0] == first_header:
                head = [h for h in r if h is not None]
            continue
        if not r or r[0] is None:
            break
        data.append(dict(zip(head, r[:len(head)])))
    return pd.DataFrame(data)


def main():
    wb = openpyxl.load_workbook(ROOT / "excel" / "EV_Data_Cleaning.xlsx", data_only=True, read_only=True)

    rules = rows(wb["DQ_Rules"], "rule").rename(columns={"city_code": "city_code", "rows": "rows_affected"})
    rules["outcome"] = rules.action.map(lambda a: "removed" if a.startswith("dropped") else
                                        ("fixed" if a in ("converted", "imputed") else "kept, flagged"))
    rules["rule_label"] = rules.rule.map({
        "R1": "Duplicate rows", "R2": "Non-standard date format", "R2b": "Missing end time", "R3": "Unknown station",
        "R4": "Same session, two station names", "R5": "Republished with ISO dates", "R6": "Charging > plug-in time",
        "R7": "Plug-in > 24 h", "R8": "Invalid duration or energy", "R8b": "Zero-energy session",
        "R9": "Missing driver id", "R10": "Fee above $1/kWh"}) + " (" + rules.city_code + ")"
    rules["rule_order"] = rules.rule.str.extract(r"R(\d+)")[0].astype(int) * 10 + rules.rule.str.endswith("b").astype(int)
    rules.to_csv(OUT / "dq_rules.csv", index=False)

    sc = rows(wb["DQ_Scorecard"], "dimension")
    long = []
    for _, r in sc.iterrows():
        for city in ("PA", "BO"):
            b, a = r[f"{city} before"], r[f"{city} after"]
            if isinstance(b, str):          # 'n/a' (Boulder has no driver id)
                continue
            long.append({"dimension": r["dimension"], "checked": r["what is checked"], "city_code": city,
                         "score_before": float(b), "score_after": float(a)})
    long = pd.DataFrame(long)
    long["dim_order"] = long.dimension.map({d: i for i, d in enumerate(sc.dimension)})
    long.to_csv(OUT / "dq_scorecard.csv", index=False)

    rec = rows(wb["Reconciliation"], "check")
    rec.columns = ["check", "city_code", "excel_value", "expected", "difference", "result"]
    rec = rec[rec.result.isin(["PASS", "FAIL"])]
    rec.to_csv(OUT / "dq_reconciliation.csv", index=False)

    removed = rules[rules.outcome == "removed"].groupby("city_code").rows_affected.sum()
    print("rules", len(rules), "| scorecard rows", len(long), "| reconciliation", rec.result.value_counts().to_dict())
    for c, raw in RAW_ROWS.items():
        print(c, "raw", raw, "removed", int(removed.get(c, 0)), "clean", raw - int(removed.get(c, 0)))


if __name__ == "__main__":
    main()
