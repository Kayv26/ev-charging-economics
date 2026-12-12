"""Build excel/EV_Data_Cleaning.xlsx with Excel itself (COM automation), refresh it, and export
the cleaned session table for SQL ingestion.

The workbook is a real working tool, not a picture of one:
  * Power Query (excel/powerquery/*.pq) reads the two raw CSVs and applies cleaning rules R1-R10
  * Station_Register / Site_Register are editable master-data tables (XLOOKUP, data validation)
  * DQ_Rules, DQ_Scorecard, Outliers, Reconciliation, Monthly_Summary are formula sheets
    (COUNTIFS, SUMIFS, XLOOKUP, LET, FILTER, QUARTILE.INC) over the Power Query output
Run:  python excel/build_workbook.py      (needs Windows + Excel 365)
"""
import csv
import time
from pathlib import Path

import win32com.client as win32

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"
OUT = HERE / "EV_Data_Cleaning.xlsx"
EXPORT = DATA / "clean" / "sessions_audit_excel.csv"

NAVY, TEAL, LIGHT, WHITE, GREY = 0x3A2A12, 0x8A7A00, 0xF7F2EE, 0xFFFFFF, 0x7F7F7F   # BGR integers
GREEN_FILL, RED_FILL = 0xCEEFC6, 0xCEC7FF

QUERIES = ["fxHmsToHours", "SessionColumns", "StationRegister", "PA_Audit", "BO_Audit",
           "Sessions_Audit", "Reference_Totals"]


def read_csv(p):
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def write_table(ws, rows, name, top="A1"):
    """Write a list of rows (header first) and turn it into an Excel table."""
    n, m = len(rows), len(rows[0])
    start = ws.Range(top)
    r0, c0 = start.Row, start.Column
    rng = ws.Range(ws.Cells(r0, c0), ws.Cells(r0 + n - 1, c0 + m - 1))
    rng.Value = rows
    lo = ws.ListObjects.Add(1, rng, None, 1)
    lo.Name = name
    lo.TableStyle = "TableStyleMedium2"
    return lo


def title(ws, text, sub):
    ws.Range("A1").Value = text
    ws.Range("A1").Font.Size, ws.Range("A1").Font.Bold, ws.Range("A1").Font.Color = 16, True, NAVY
    ws.Range("A2").Value = sub
    ws.Range("A2").Font.Color, ws.Range("A2").Font.Italic = GREY, True


def header(rng):
    rng.Font.Bold, rng.Font.Color, rng.Interior.Color = True, WHITE, NAVY


def main():
    xl = win32.DispatchEx("Excel.Application")
    try:
        build(xl)
    finally:
        for b in list(xl.Workbooks):
            b.Close(False)
        xl.Quit()


def build(xl):
    xl.Visible, xl.DisplayAlerts, xl.ScreenUpdating = False, False, False
    wb = xl.Workbooks.Add()
    names = ["Control", "Station_Register", "Site_Register", "Sessions_Audit", "DQ_Rules",
             "DQ_Scorecard", "Outliers", "Reconciliation", "Monthly_Summary"]
    while wb.Worksheets.Count < len(names):
        wb.Worksheets.Add(After=wb.Worksheets(wb.Worksheets.Count))
    for i, n in enumerate(names, 1):
        wb.Worksheets(i).Name = n
    for ws in wb.Worksheets:
        ws.Cells.Font.Name, ws.Cells.Font.Size = "Segoe UI", 10
        ws.Activate()
        xl.ActiveWindow.DisplayGridlines = False

    # ---------- Control ----------
    c = wb.Worksheets("Control")
    title(c, "EV Charging Data Cleaning Workbook",
          "Raw public session files (Palo Alto 2011-2020, Boulder 2018-2023) -> one audited session table")
    c.Range("A4").Value = "Parameter"
    c.Range("B4").Value = "Value"
    header(c.Range("A4:B4"))
    c.Range("A5").Value = "DataFolder (folder holding raw\\ reference\\ clean\\)"
    c.Range("B5").Value = str(DATA)
    wb.Names.Add("DataFolder", "=Control!$B$5")
    notes = [
        "How to use",
        "1. Set DataFolder to the project's data folder, then Data > Refresh All (about 2-4 minutes).",
        "2. Power Query applies rules R1-R10 (see DQ_Rules) and loads every raw row to Sessions_Audit with a dq_status.",
        "3. Rows with dq_status = OK are the clean dataset. Flags (no_charge, fee_flag) mark rows kept but excluded from some metrics.",
        "4. Station_Register is master data: fix a station mapping there, refresh, and every sheet updates.",
        "5. Reconciliation must show PASS on every line before the data is exported to SQL.",
        "",
        "Sources (real, public): City of Palo Alto open data 'Electric Vehicle Charging Station Usage (July 2011 - Dec 2020)';",
        "City of Boulder open data 'Electric Vehicle Charging Station Data'. No values in this workbook are synthetic.",
    ]
    for i, t in enumerate(notes):
        c.Cells(8 + i, 1).Value = t
    c.Range("A8").Font.Bold = True
    c.Columns("A").ColumnWidth, c.Columns("B").ColumnWidth = 62, 95

    # ---------- registers ----------
    sr = wb.Worksheets("Station_Register")
    reg = read_csv(DATA / "reference" / "station_register.csv")
    lo = write_table(sr, reg, "tblStationRegister")
    sites = wb.Worksheets("Site_Register")
    write_table(sites, read_csv(DATA / "reference" / "site_register.csv"), "tblSiteRegister")
    # enrichment + integrity columns (formulas)
    extra = {
        "site_name": '=XLOOKUP([@[site_key]],tblSiteRegister[site_key],tblSiteRegister[site_name],"MISSING SITE")',
        "spellings_of_station": "=COUNTIFS([station_key],[@[station_key]])",
        "register_check": '=IF(COUNTIFS([raw_station_name],[@[raw_station_name]])>1,"DUPLICATE RAW NAME",'
                          'IF([@[site_name]]="MISSING SITE","ORPHAN SITE","OK"))',
    }
    for col, f in extra.items():
        lc = lo.ListColumns.Add()
        lc.Name = col
        lc.DataBodyRange.Formula2 = f
    # data validation on the editable flag columns
    for col, allowed in (("is_public", "0,1"), ("level", "Level 1,Level 2"), ("city_code", "PA,BO")):
        dv = lo.ListColumns(col).DataBodyRange.Validation
        dv.Delete()
        dv.Add(3, 1, 1, allowed)
    sr.Columns.AutoFit()
    sites.Columns.AutoFit()

    # ---------- Power Query ----------
    # All sources are local files in this workbook's own data folder, so privacy-level isolation
    # (the "formula firewall") is switched off for this workbook only.
    wb.Queries.FastCombine = True
    for q in QUERIES:
        wb.Queries.Add(q, (HERE / "powerquery" / f"{q}.pq").read_text(encoding="utf-8"))

    def load(query, ws, cell="A1", table=None):
        conn = ("OLEDB;Provider=Microsoft.Mashup.OleDb.1;Data Source=$Workbook$;"
                f"Location={query};Extended Properties=\"\"")
        lo = ws.ListObjects.Add(0, conn, None, 1, ws.Range(cell))
        qt = lo.QueryTable
        qt.CommandType = 2
        qt.CommandText = [f"SELECT * FROM [{query}]"]
        qt.BackgroundQuery = False
        qt.RefreshStyle = 1
        lo.Name = table or f"tbl{query}"
        t0 = time.time()
        qt.Refresh(False)
        print(f"  loaded {query}: {lo.ListRows.Count:,} rows in {time.time() - t0:.0f}s")
        return lo

    print("Refreshing Power Query (this reads 407,551 raw rows)...")
    audit = load("Sessions_Audit", wb.Worksheets("Sessions_Audit"), table="tblAudit")
    for col, fmt in (("start_ts", "yyyy-mm-dd hh:mm:ss"), ("end_ts", "yyyy-mm-dd hh:mm:ss"),
                     ("start_month", "yyyy-mm-dd"), ("total_hours", "0.0000"), ("charging_hours", "0.0000"),
                     ("idle_hours", "0.0000"), ("energy_kwh", "0.0000"), ("fee_usd", "0.00")):
        audit.ListColumns(col).Range.NumberFormat = fmt
    rec_ws = wb.Worksheets("Reconciliation")
    load("Reference_Totals", rec_ws, "A20", "tblRefTotals")

    # ---------- DQ_Rules ----------
    r = wb.Worksheets("DQ_Rules")
    title(r, "Data-quality rules and how many rows each one touched",
          "Counts are live COUNTIFS over Sessions_Audit; they change if the raw files or the register change")
    rules = [
        ["rule", "city_code", "check", "rows", "action", "why"],
        ["R1", "PA", "R1 duplicate row", None, "dropped (kept first)", "Identical export rows; counting them twice inflates demand and revenue."],
        ["R1", "BO", "R1 duplicate row", None, "dropped (kept first)", "Every Boulder session before June 2023 is published twice with different record ids."],
        ["R2", "PA", "excel_serial", None, "converted", "End dates stored as Excel serial numbers (e.g. 42845.81) -> real timestamps."],
        ["R2", "BO", "iso", None, "converted", "Boulder switched from 'm/d/yyyy h:mm' to ISO 'yyyy-mm-dd hh:mm:ss' in June 2023."],
        ["R2b", "BO", "missing_end", None, "imputed", "End timestamp blank in 4 rows; recovered exactly as start + plug-in duration."],
        ["R3", "PA", "R3 station not in register", None, "dropped", "Referential integrity: every session must map to a known station."],
        ["R3", "BO", "R3 station not in register", None, "dropped", "Referential integrity: every session must map to a known station."],
        ["R4", "PA", "R4 duplicate under second station name", None, "dropped (kept first)", "'BRYANT # 1' and 'BRYANT #1' are one charger (same MAC address)."],
        ["R4", "BO", "R4 duplicate under second station name", None, "dropped (kept first)", "'COMM VITALITY / X' and 'MUNICIPAL SC / X' are one charger under two owner labels."],
        ["R5", "BO", "R5 republished with ISO dates", None, "dropped ISO copy", "Jun-Aug 2023 every session was published twice (text dates and ISO dates, seconds apart)."],
        ["R6", "PA", "R6 charging > plug-in time", None, "dropped", "A car cannot charge longer than it is plugged in: corrupt record."],
        ["R6", "BO", "R6 charging > plug-in time", None, "dropped", "A car cannot charge longer than it is plugged in: corrupt record."],
        ["R7", "PA", "R7 plug-in > 24 h", None, "dropped", "Sessions never closed by the network; they would distort dwell-time averages."],
        ["R7", "BO", "R7 plug-in > 24 h", None, "dropped", "Sessions never closed by the network; they would distort dwell-time averages."],
        ["R8", "PA", "R8 invalid duration or energy", None, "dropped", "Zero plug-in time or negative energy is physically impossible."],
        ["R8", "BO", "R8 invalid duration or energy", None, "dropped", "Zero plug-in time or negative energy is physically impossible."],
        ["R8b", "BO", "no_charge", None, "kept, flagged", "Car plugged in but drew 0 kWh: the port was still blocked, so it counts for occupancy."],
        ["R9", "PA", "missing user_id", None, "kept, blank", "Real usage without an account id (guest/app sessions); excluded from cohort analysis only."],
        ["R10", "PA", "fee_flag", None, "kept, flagged", "Fee above $1/kWh vs the $0.23/kWh tariff: overstay penalties or billing errors."],
    ]
    lo = write_table(r, rules, "tblRules", "A4")
    lo.ListColumns("rows").DataBodyRange.Formula2 = (
        '=LET(chk,[@[check]],c,[@[city_code]],'
        'SWITCH(chk,'
        '"excel_serial",COUNTIFS(tblAudit[date_format],"excel_serial",tblAudit[city_code],c,tblAudit[dq_status],"<>R1 duplicate row"),'
        '"iso",COUNTIFS(tblAudit[date_format],"iso",tblAudit[city_code],c,tblAudit[dq_status],"<>R1 duplicate row"),'
        '"missing_end",COUNTIFS(tblAudit[date_format],"missing_end",tblAudit[city_code],c,tblAudit[dq_status],"<>R1 duplicate row"),'
        '"no_charge",COUNTIFS(tblAudit[no_charge],1,tblAudit[dq_status],"OK",tblAudit[city_code],c),'
        '"missing user_id",COUNTIFS(tblAudit[user_id],"",tblAudit[dq_status],"OK",tblAudit[city_code],c),'
        '"fee_flag",COUNTIFS(tblAudit[fee_flag],"fee_above_1_usd_per_kwh",tblAudit[dq_status],"OK",tblAudit[city_code],c),'
        'COUNTIFS(tblAudit[dq_status],chk,tblAudit[city_code],c)))')
    lo.ListColumns("rows").DataBodyRange.NumberFormat = "#,##0"
    r.Columns("A:E").AutoFit()
    r.Columns("F").ColumnWidth = 95

    # ---------- DQ_Scorecard ----------
    s = wb.Worksheets("DQ_Scorecard")
    title(s, "Data-quality scorecard: raw extract vs cleaned dataset",
          "Score = 1 - (rows with the issue / rows checked). Overall = simple average of the five dimensions.")
    rows = [["dimension", "what is checked", "PA before", "PA after", "BO before", "BO after"]]
    dims = [
        ("Uniqueness", "R1, R4, R5 duplicate rows",
         lambda c: f'1-(COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"R1*")+COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"R4*")+COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"R5*"))/COUNTIFS(tblAudit[city_code],"{c}")',
         lambda c: f'LET(ids,FILTER(tblAudit[session_id],(tblAudit[city_code]="{c}")*(tblAudit[dq_status]="OK")),ROWS(UNIQUE(ids))/ROWS(ids))'),
        ("Validity", "R6-R8 impossible durations / energy",
         lambda c: f'1-(COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"R6*")+COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"R7*")+COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"R8*"))/COUNTIFS(tblAudit[city_code],"{c}")',
         lambda c: f'1-SUMPRODUCT((tblAudit[city_code]="{c}")*(tblAudit[dq_status]="OK")*((tblAudit[charging_hours]>tblAudit[total_hours]+1/60)+(tblAudit[total_hours]>24)+(tblAudit[total_hours]<=0)>0))/COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"OK")'),
        ("Consistency", "timestamps not in the standard text format",
         lambda c: f'1-COUNTIFS(tblAudit[city_code],"{c}",tblAudit[date_format],"<>text")/COUNTIFS(tblAudit[city_code],"{c}")',
         lambda c: f'1-SUMPRODUCT((tblAudit[city_code]="{c}")*(tblAudit[dq_status]="OK")*ISERROR(tblAudit[start_ts]+0))/COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"OK")'),
        ("Integrity", "sessions whose station is not in the register",
         lambda c: f'1-COUNTIFS(tblAudit[city_code],"{c}",tblAudit[station_key],"")/COUNTIFS(tblAudit[city_code],"{c}")',
         lambda c: f'1-COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"OK",tblAudit[station_key],"")/COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"OK")'),
        ("Completeness", "PA: user_id present (BO does not collect it: n/a)",
         lambda c: (f'COUNTIFS(tblAudit[city_code],"{c}",tblAudit[user_id],"<>")/COUNTIFS(tblAudit[city_code],"{c}")'
                    if c == "PA" else '"n/a"'),
         lambda c: (f'COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"OK",tblAudit[user_id],"<>")/COUNTIFS(tblAudit[city_code],"{c}",tblAudit[dq_status],"OK")'
                    if c == "PA" else '"n/a"')),
    ]
    for d, what, before, after in dims:
        rows.append([d, what, "=" + before("PA"), "=" + after("PA"), "=" + before("BO"), "=" + after("BO")])
    rows.append(["Overall DQ score", "average of the dimensions above", "=AVERAGE(C5:C9)", "=AVERAGE(D5:D9)",
                 "=AVERAGE(E5:E9)", "=AVERAGE(F5:F9)"])
    s.Range("A4:F10").Formula2 = rows
    header(s.Range("A4:F4"))
    s.Range("C5:F10").NumberFormat = "0.00%"
    s.Range("A10:F10").Font.Bold = True
    cs = s.Range("C5:F10").FormatConditions.AddColorScale(3)
    cs.ColorScaleCriteria(1).FormatColor.Color = 0x6B69F8
    cs.ColorScaleCriteria(2).FormatColor.Color = 0x84EBFF
    cs.ColorScaleCriteria(3).FormatColor.Color = 0x7BBE63
    s.Columns("A:F").AutoFit()

    # ---------- Outliers ----------
    o = wb.Worksheets("Outliers")
    title(o, "Outlier screen on clean sessions (Tukey fences: Q3 + 1.5 x IQR)",
          "Outliers are reported, not deleted: long dwell times are the business problem this project studies")
    hdr = ["metric", "city", "Q1", "median", "Q3", "upper fence", "sessions above fence", "% above fence", "max"]
    o.Range("A4:I4").Value = hdr
    header(o.Range("A4:I4"))
    row = 5
    for m in ("energy_kwh", "total_hours", "idle_hours"):
        for city in ("PA", "BO"):
            v = f'FILTER(tblAudit[{m}],(tblAudit[city_code]="{city}")*(tblAudit[dq_status]="OK"))'
            o.Cells(row, 1).Value, o.Cells(row, 2).Value = m, city
            o.Cells(row, 3).Formula2 = f"=LET(v,{v},QUARTILE.INC(v,1))"
            o.Cells(row, 4).Formula2 = f"=LET(v,{v},MEDIAN(v))"
            o.Cells(row, 5).Formula2 = f"=LET(v,{v},QUARTILE.INC(v,3))"
            o.Cells(row, 6).Formula2 = f"=E{row}+1.5*(E{row}-C{row})"
            o.Cells(row, 7).Formula2 = f'=COUNTIFS(tblAudit[{m}],">"&F{row},tblAudit[city_code],"{city}",tblAudit[dq_status],"OK")'
            o.Cells(row, 8).Formula2 = f'=G{row}/COUNTIFS(tblAudit[city_code],"{city}",tblAudit[dq_status],"OK")'
            o.Cells(row, 9).Formula2 = f"=LET(v,{v},MAX(v))"
            row += 1
    o.Range(f"C5:G{row - 1}").NumberFormat = "#,##0.00"
    o.Range(f"G5:G{row - 1}").NumberFormat = "#,##0"
    o.Range(f"H5:H{row - 1}").NumberFormat = "0.0%"
    o.Range(f"I5:I{row - 1}").NumberFormat = "#,##0.00"
    db = o.Range(f"H5:H{row - 1}").FormatConditions.AddDatabar()
    db.BarColor.Color = TEAL
    o.Columns("A:I").AutoFit()

    # ---------- Reconciliation ----------
    title(rec_ws, "Reconciliation: Excel Power Query vs independent Python cleaner",
          "Every line must PASS before the clean table is exported to SQL")
    rec = [["check", "city", "Excel value", "expected", "difference", "result"]]
    for city in ("PA", "BO"):
        ok = f'tblAudit[city_code],"{city}",tblAudit[dq_status],"OK"'
        ref = lambda col: f'XLOOKUP("{city}",tblRefTotals[city_code],tblRefTotals[{col}])'
        rec += [
            ["raw rows read = last source row", city, f'=COUNTIFS(tblAudit[city_code],"{city}")',
             f'=MAXIFS(tblAudit[source_row],tblAudit[city_code],"{city}")'],
            ["kept + dropped = raw rows", city,
             f'=COUNTIFS({ok})+COUNTIFS(tblAudit[city_code],"{city}",tblAudit[dq_status],"<>OK")',
             f'=COUNTIFS(tblAudit[city_code],"{city}")'],
            ["clean sessions", city, f"=COUNTIFS({ok})", "=" + ref("ref_sessions")],
            ["energy kWh", city, f"=SUMIFS(tblAudit[energy_kwh],{ok})", "=" + ref("ref_energy_kwh")],
            ["plug-in hours", city, f"=SUMIFS(tblAudit[total_hours],{ok})", "=" + ref("ref_total_hours")],
            ["idle hours", city, f"=SUMIFS(tblAudit[idle_hours],{ok})", "=" + ref("ref_idle_hours")],
            ["fees USD", city, f"=SUMIFS(tblAudit[fee_usd],{ok})", "=N(" + ref("ref_fee_usd") + ")"],
        ]
    n = len(rec)
    for i in range(2, n + 1):
        rec[i - 1] += [f"=C{i + 3}-D{i + 3}", f'=IF(ABS(E{i + 3})<=MAX(0.01,ABS(D{i + 3})*1E-9),"PASS","FAIL")']
    rec_ws.Range(f"A4:F{n + 3}").Formula2 = rec
    header(rec_ws.Range("A4:F4"))
    rec_ws.Range(f"C5:E{n + 3}").NumberFormat = "#,##0.00"
    res = rec_ws.Range(f"F5:F{n + 3}")
    fc = res.FormatConditions.Add(1, 3, '="PASS"')
    fc.Interior.Color = GREEN_FILL
    fc = res.FormatConditions.Add(1, 3, '="FAIL"')
    fc.Interior.Color = RED_FILL
    rec_ws.Range("A19").Value = "Python reference totals (Power Query from data/clean/sessions_clean_reference.csv)"
    rec_ws.Range("A19").Font.Bold = True
    rec_ws.Columns("A:F").AutoFit()

    # ---------- Monthly_Summary ----------
    ms = wb.Worksheets("Monthly_Summary")
    title(ms, "Monthly sessions and energy by city (clean rows only)",
          "Dynamic arrays: the month list spills from UNIQUE/SORT; values are SUMIFS/COUNTIFS")
    ms.Range("A4:E4").Value = ["month", "PA sessions", "PA kWh", "BO sessions", "BO kWh"]
    header(ms.Range("A4:E4"))
    ms.Range("A5").Formula2 = '=SORT(UNIQUE(FILTER(tblAudit[start_month],tblAudit[dq_status]="OK")))'
    ms.Range("B5").Formula2 = '=COUNTIFS(tblAudit[start_month],A5#,tblAudit[city_code],"PA",tblAudit[dq_status],"OK")'
    ms.Range("C5").Formula2 = '=SUMIFS(tblAudit[energy_kwh],tblAudit[start_month],A5#,tblAudit[city_code],"PA",tblAudit[dq_status],"OK")'
    ms.Range("D5").Formula2 = '=COUNTIFS(tblAudit[start_month],A5#,tblAudit[city_code],"BO",tblAudit[dq_status],"OK")'
    ms.Range("E5").Formula2 = '=SUMIFS(tblAudit[energy_kwh],tblAudit[start_month],A5#,tblAudit[city_code],"BO",tblAudit[dq_status],"OK")'
    ms.Range("A5:A200").NumberFormat = "mmm yyyy"
    ms.Range("B5:E200").NumberFormat = "#,##0"
    ms.Columns("A:E").ColumnWidth = 14

    xl.Calculation = -4105   # automatic
    xl.CalculateFull()
    wb.Worksheets("Control").Activate()
    if OUT.exists():
        OUT.unlink()
    wb.SaveAs(str(OUT), 51)
    print("saved", OUT)

    # print the checks so the build log shows them
    for i in range(5, n + 4):
        print("  ", rec_ws.Cells(i, 1).Value, rec_ws.Cells(i, 2).Value, rec_ws.Cells(i, 6).Value)
    for i in range(5, 11):
        print("  ", [s.Cells(i, j).Text for j in range(1, 7) if j != 2])
    for i in range(5, 5 + len(rules) - 1):
        print("  ", r.Cells(i, 1).Value, r.Cells(i, 2).Value, r.Cells(i, 4).Text)

    # export the audited session table (UTF-8 CSV) for the SQL staging load
    tmp = xl.Workbooks.Add()
    wb.Worksheets("Sessions_Audit").UsedRange.Copy(tmp.Worksheets(1).Range("A1"))
    if EXPORT.exists():
        EXPORT.unlink()
    tmp.SaveAs(str(EXPORT), 62)          # xlCSVUTF8
    tmp.Close(False)
    print("exported", EXPORT)


if __name__ == "__main__":
    main()
