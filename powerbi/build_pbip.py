"""Generate the Power BI project (PBIP: TMDL semantic model + PBIR report) from compact specs.

Output: powerbi/EVChargingEconomics.pbip  (open it in Power BI Desktop, then Refresh)
The model imports the CSV outputs of the pipeline from the DataFolder parameter.
Run:  python powerbi/build_pbip.py
"""
import json
import os
import shutil
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
NAME = "EVChargingEconomics"
SM = HERE / f"{NAME}.SemanticModel"
RP = HERE / f"{NAME}.Report"
# The committed project uses a neutral path; running this script writes your own data folder in.
DATA_FOLDER = os.environ.get("EV_DATA_FOLDER") or str(ROOT / "data")


def gid(*parts) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "ev-charging/" + "/".join(parts)))


def q(name: str) -> str:
    return f"'{name}'" if not name.replace("_", "").isalnum() else name


# ----------------------------------------------------------------------------- data tables
CSV = 'Csv.Document(File.Contents(DataFolder & "{path}"), [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv])'
GZ = ('Csv.Document(Binary.Decompress(File.Contents(DataFolder & "{path}"), Compression.GZip), '
      '[Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv])')

T, I, D, S, DT, DTE, B = "string", "int64", "double", "string", "dateTime", "dateTime", "boolean"
M_TYPE = {T: "type text", I: "Int64.Type", D: "type number", DT: "type datetime", B: "type logical"}

TABLES = {
    # name: (source path, gz?, [(column, dataType, format or None, summarize)], extra M steps, description)
    "fact_session": ("\\clean\\sessions_audit_excel.csv", False, [
        ("session_id", T, None, "none"), ("city_code", T, None, "none"), ("station_key", T, None, "none"),
        ("site_key", T, None, "none"), ("is_public", I, "0", "none"), ("user_id", T, None, "none"),
        ("start_ts", DT, "yyyy-mm-dd hh:nn", "none"), ("end_ts", DT, "yyyy-mm-dd hh:nn", "none"),
        ("total_hours", D, "#,0.00", "sum"), ("charging_hours", D, "#,0.00", "sum"), ("idle_hours", D, "#,0.00", "sum"),
        ("energy_kwh", D, "#,0.0", "sum"), ("no_charge", I, "0", "sum"), ("fee_usd", D, "$#,0.00", "sum"),
        ("fee_flag", T, None, "none")],
        ['Ok = Table.SelectRows(Promoted, each [dq_status] = "OK" and [is_public] = "1")'],
        "One row per clean session at a public station (Power Query dq_status = OK; 233 Boulder fleet-depot sessions excluded, as in the analysis). Grain: one car plugged into one port."),
    "fact_site_hour": ("\\model\\site_hour.csv.gz", True, [
        ("site_key", T, None, "none"), ("hour_ts", DT, "yyyy-mm-dd hh:nn", "none"),
        ("available_ph", D, "#,0.0", "sum"), ("occupied_ph", D, "#,0.0", "sum"), ("charging_ph", D, "#,0.0", "sum"),
        ("full_h", D, "#,0.0", "sum"), ("blocked_h", D, "#,0.0", "sum")], [],
        "Exact occupancy replay per site and clock hour (python/evlib/occupancy.py)."),
    "fact_outage": ("\\model\\outage.csv", False, [
        ("outage_id", T, None, "none"), ("station_key", T, None, "none"), ("city_code", T, None, "none"),
        ("start", DT, "yyyy-mm-dd", "none"), ("end", DT, "yyyy-mm-dd", "none"), ("days", I, "#,0", "sum"),
        ("baseline", D, "0.00", "none"), ("lost_sessions", D, "#,0", "sum"), ("lost_kwh", D, "#,0", "sum")], [],
        "Silent outages: runs of zero-use days with P(no sessions) < 1% under the station's usual demand."),
    "fact_forecast": ("\\model\\forecast_daily.csv", False, [
        ("date", DT, "yyyy-mm-dd", "none"), ("metric", T, None, "none"), ("actual", D, "#,0", "sum"),
        ("forecast", D, "#,0", "sum"), ("p10", D, "#,0", "sum"), ("p90", D, "#,0", "sum"), ("model", T, None, "none")], [],
        "Boulder daily actuals (from Jul 2021) and the planning forecast to Dec 2024 with an 80% interval."),
    "forecast_scores": ("\\model\\forecast_scores.csv", False, [
        ("model", T, None, "none"), ("MAE", D, "#,0.0", "none"), ("RMSE", D, "#,0.0", "none"), ("WAPE", D, "0.0%", "none"),
        ("bias_pct", D, "0.0%", "none"), ("weekly_WAPE", D, "0.0%", "none"), ("MAE_vs_naive", D, "0.0%", "none"),
        ("metric", T, None, "none"), ("horizon_days", I, "0", "none")], [],
        "Rolling-origin backtest scores: 8 x 28-day folds (operations) and 3 x 91-day folds (planning)."),
    "site_pnl": ("\\model\\site_pnl.csv", False, [
        ("site_key", T, None, "none"), ("city_code", T, None, "none"), ("sessions", I, "#,0", "sum"),
        ("kwh", D, "#,0", "sum"), ("revenue", D, "$#,0", "sum"), ("ports", I, "0", "sum"),
        ("energy_cost", D, "$#,0", "sum"), ("network_fees", D, "$#,0", "sum"), ("maintenance", D, "$#,0", "sum"),
        ("operating_margin", D, "$#,0", "sum"), ("occupancy", D, "0.0%", "none"), ("breakeven_occupancy", D, "0.0%", "none"),
        ("full_h", D, "#,0", "sum"), ("blocked_h", D, "#,0", "sum")], [],
        "Reference-year site P&L (PA 2019; BO Dec 2022 - Nov 2023 at the published hourly tariff)."),
    "scenario_results": ("\\model\\scenario_results.csv", False, [
        ("scenario_id", T, None, "none"), ("scenario", T, None, "none"), ("city_code", T, None, "none"),
        ("p10", D, "$#,0", "sum"), ("p50", D, "$#,0", "sum"), ("p90", D, "$#,0", "sum")], [],
        "Monte Carlo scenario results (10,000 draws over the assumption ranges)."),
    "assumptions": ("\\model\\assumptions.csv", False, [
        ("assumption_id", T, None, "none"), ("value", D, "#,0.000", "none"), ("low", D, "#,0.000", "none"),
        ("high", D, "#,0.000", "none"), ("unit", T, None, "none"), ("kind", T, None, "none"), ("source", T, None, "none")], [],
        "Every input that is not measured in the data, with its range and source."),
    "experiment": ("\\model\\experiment_its.csv", False, [
        ("test", T, None, "none"), ("metric", T, None, "none"), ("effect_pct", D, "0.0%", "none"),
        ("ci_pct_low", D, "0.0%", "none"), ("ci_pct_high", D, "0.0%", "none"), ("p_value", D, "0.0000", "none")], [],
        "Interrupted time series of the Aug 2017 fee on a fixed panel of 17 stations, plus a placebo year."),
    "segment_profile": ("\\model\\segment_profile.csv", False, [
        ("segment", T, None, "none"), ("drivers", I, "#,0", "sum"), ("sessions", I, "#,0", "sum"),
        ("mean_plug_h", D, "0.00", "none"), ("idle_share", D, "0.0%", "none"),
        ("drivers_share", D, "0.0%", "sum"), ("sessions_share", D, "0.0%", "sum"),
        ("idle_hours_share", D, "0.0%", "sum"), ("fees_share", D, "0.0%", "sum")], [],
        "Palo Alto driver segments (K-means on 8 behaviour features, drivers with 10+ paid-era sessions)."),
    "dim_site": ("\\reference\\site_register.csv", False, [
        ("site_key", T, None, "none"), ("city_code", T, None, "none"), ("site_name", T, None, "none"),
        ("address", T, None, "none")], [], "Charging sites (a car park or street block with one or more stations)."),
    "dim_station": ("\\reference\\station_register.csv", False, [
        ("station_key", T, None, "none"), ("site_key", T, None, "none"), ("station_name", T, None, "none"),
        ("ports", I, "0", "sum"), ("level", T, None, "none")],
        ['Dedup = Table.Distinct(Typed0, {"station_key"})'],
        "Conformed stations (the register maps every raw spelling to one station)."),
    "experiment_did": ("\\model\\experiment_did.csv", False, [
        ("test", T, None, "none"), ("metric", T, None, "none"), ("did", D, "+0.00;-0.00;0.00", "none"),
        ("ci_low", D, "0.00", "none"), ("ci_high", D, "0.00", "none"), ("p_value", D, "0.0000", "none"),
        ("pre_treated_mean", D, "0.00", "none"), ("weeks", I, "0", "none")], [],
        "Difference-in-differences: overstay-fee sites vs the energy-fee-only site (Rinconada Library), weekly, HAC errors."),
    "overstay_billing": ("\\model\\overstay_billing.csv", False, [
        ("site_key", T, None, "none"), ("year", I, "0", "none"), ("long_overstay_sessions", D, "#,0", "sum"),
        ("share_billed", D, "0.0%", "none"), ("usd_per_overstay_hour", D, "$0.00", "none")], [],
        "Palo Alto, per site and year: sessions idling over 1 h and the share billed above the energy price."),
    "dq_rules": ("\\model\\dq_rules.csv", False, [
        ("rule", T, None, "none"), ("city_code", T, None, "none"), ("check", T, None, "none"),
        ("rows_affected", I, "#,0", "sum"), ("action", T, None, "none"), ("why", T, None, "none"),
        ("outcome", T, None, "none"), ("rule_label", T, None, "none"), ("rule_order", I, "0", "none")], [],
        "Data-quality rules from the Excel workbook (DQ_Rules sheet) with the rows each touched."),
    "dq_scorecard": ("\\model\\dq_scorecard.csv", False, [
        ("dimension", T, None, "none"), ("checked", T, None, "none"), ("city_code", T, None, "none"),
        ("score_before", D, "0.0%", "none"), ("score_after", D, "0.0%", "none"), ("dim_order", I, "0", "none")], [],
        "Data-quality scorecard, raw vs clean, per dimension and city (Excel DQ_Scorecard sheet)."),
    "dq_reconciliation": ("\\model\\dq_reconciliation.csv", False, [
        ("check", T, None, "none"), ("city_code", T, None, "none"), ("excel_value", D, "#,0.00", "none"),
        ("expected", D, "#,0.00", "none"), ("difference", D, "0.0000", "none"), ("result", T, None, "none")], [],
        "Excel Power Query vs the independent Python cleaner (Excel Reconciliation sheet)."),
}

COMPUTED = {  # extra columns added in M after typing: (name, dataType, format, M expression)
    "fact_session": [("start_date", DT, "yyyy-mm-dd", "DateTime.From(DateTime.Date([start_ts]))"),
                     ("start_hour", I, "0", "Time.Hour([start_ts])")],
    "fact_site_hour": [("date", DT, "yyyy-mm-dd", "DateTime.From(DateTime.Date([hour_ts]))"),
                       ("hour_of_day", I, "0", "Time.Hour([hour_ts])")],
    "fact_forecast": [("forecast_date", DT, "yyyy-mm-dd", "DateTime.From(DateTime.Date([date]))")],
    "fact_outage": [("start_date", DT, "yyyy-mm-dd", "DateTime.From(DateTime.Date([start]))")],
    "dim_site": [("site_label", T, None, 'Text.Trim(Text.BeforeDelimiter([site_name], " (")) & " (" & [city_code] & ")"')],
    "experiment": [("test_label", T, None, 'if Text.StartsWith([test], "fee") then "Fee, Aug 2017" else "Placebo, Aug 2016"'),
                   ("metric_label", T, None, 'Record.FieldOrDefault([sessions_per_station = "Sessions per station", '
                    'idle_h = "Idle h per session", long_idle = "Sessions idle > 2 h", plug_h = "Plug-in h per session", '
                    'drivers = "Active drivers"], [metric], [metric])')],
}


def m_source(name):
    path, gz, cols, extra, _ = TABLES[name]
    src = (GZ if gz else CSV).format(path=path)
    types = ", ".join(f'{{"{c}", {M_TYPE[t]}}}' for c, t, _, _ in cols)
    steps = [f"Source = {src}",
             "Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars=true])",
             'Clean = Table.RenameColumns(Promoted, {{Table.ColumnNames(Promoted){0}, Text.Replace(Table.ColumnNames(Promoted){0}, "\\uFEFF", "")}})']
    prev = "Clean"
    for e in extra:
        e = e.replace("Promoted", prev)
        if e.startswith("Dedup"):
            continue
        steps.append(e)
        prev = e.split(" = ")[0]
    steps.append(f"Kept = Table.SelectColumns({prev}, {{{', '.join(chr(34) + c + chr(34) for c, *_ in cols)}}})")
    steps.append(f'Typed0 = Table.TransformColumnTypes(Kept, {{{types}}}, "en-US")')
    prev = "Typed0"
    for e in extra:
        if e.startswith("Dedup"):
            steps.append(e)
            prev = "Dedup"
    for c, t, _, expr in COMPUTED.get(name, []):
        steps.append(f"Add_{c} = Table.AddColumn({prev}, \"{c}\", each {expr}, {M_TYPE[t]})")
        prev = f"Add_{c}"
    steps.append(f"Result = {prev}")
    return "let\n" + ",\n".join("    " + s for s in steps) + "\nin\n    Result"


DATE_M = """let
    Dates = List.Dates(#date(2011, 7, 1), Duration.Days(#date(2024, 12, 31) - #date(2011, 7, 1)) + 1, #duration(1, 0, 0, 0)),
    T0 = Table.FromList(Dates, Splitter.SplitByNothing(), {"Date"}),
    T1 = Table.TransformColumnTypes(T0, {{"Date", type date}}),
    T2 = Table.AddColumn(T1, "Year", each Date.Year([Date]), Int64.Type),
    T3 = Table.AddColumn(T2, "Month Start", each Date.StartOfMonth([Date]), type date),
    T4 = Table.AddColumn(T3, "Week Start", each Date.StartOfWeek([Date], Day.Monday), type date),
    T5 = Table.AddColumn(T4, "Month", each Date.ToText([Date], "MMM", "en-US"), type text),
    T6 = Table.AddColumn(T5, "Month Number", each Date.Month([Date]), Int64.Type),
    T7 = Table.AddColumn(T6, "Weekday", each Date.ToText([Date], "ddd", "en-US"), type text),
    T8 = Table.AddColumn(T7, "Is Weekend", each Date.DayOfWeek([Date], Day.Monday) >= 5, type logical),
    T9 = Table.TransformColumnTypes(T8, {{"Date", type datetime}, {"Month Start", type datetime}, {"Week Start", type datetime}})
in
    T9"""
DATE_COLS = [("Date", DT, "yyyy-mm-dd", "none"), ("Year", I, "0", "none"), ("Month Start", DT, "mmm yyyy", "none"),
             ("Week Start", DT, "yyyy-mm-dd", "none"), ("Month", T, None, "none"), ("Month Number", I, "0", "none"),
             ("Weekday", T, None, "none"), ("Is Weekend", B, None, "none")]

CITY_M = """let
    Source = #table(type table [city_code = text, city_name = text, state = text, city_order = Int64.Type],
        {{"PA", "Palo Alto", "CA", 1}, {"BO", "Boulder", "CO", 2}})
in
    Source"""
CITY_COLS = [("city_code", T, None, "none"), ("city_name", T, None, "none"), ("state", T, None, "none"), ("city_order", I, "0", "none")]

DRIVER_M = (CSV.format(path="\\model\\driver_segment.csv"))
DRIVER_M = f"""let
    Source = {DRIVER_M},
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    Kept = Table.SelectColumns(Promoted, {{"user_id", "segment"}}),
    Typed = Table.TransformColumnTypes(Kept, {{{{"user_id", type text}}, {{"segment", type text}}}})
in
    Typed"""
DRIVER_COLS = [("user_id", T, None, "none"), ("segment", T, None, "none")]

# what-if parameters (calculated tables)
PARAMS = {
    "Idle Fee": ("Idle Fee USD per h", "GENERATESERIES(0, 5, 0.5)", 2.0, "$0.00"),
    "Idle Response": ("Idle Time Change", "GENERATESERIES(-0.6, 0, 0.05)", -0.33, "0%"),
    "Energy Cost": ("Energy Cost USD per kWh", "GENERATESERIES(0.10, 0.30, 0.01)", 0.20, "$0.00"),
}

RELS = [  # from (many) -> to (one)
    ("fact_session", "start_date", "dim_date", "Date"),
    ("fact_session", "station_key", "dim_station", "station_key"),
    ("fact_session", "user_id", "dim_driver", "user_id"),
    ("dim_station", "site_key", "dim_site", "site_key"),
    ("dim_site", "city_code", "dim_city", "city_code"),
    ("fact_site_hour", "site_key", "dim_site", "site_key"),
    ("fact_site_hour", "date", "dim_date", "Date"),
    ("fact_outage", "station_key", "dim_station", "station_key"),
    ("fact_outage", "start_date", "dim_date", "Date"),
    ("site_pnl", "site_key", "dim_site", "site_key"),
    ("fact_forecast", "forecast_date", "dim_date", "Date"),
    ("overstay_billing", "site_key", "dim_site", "site_key"),
    ("dq_rules", "city_code", "dim_city", "city_code"),
    ("dq_scorecard", "city_code", "dim_city", "city_code"),
    ("dq_reconciliation", "city_code", "dim_city", "city_code"),
]

# ----------------------------------------------------------------------------- measures
BO_REF = 'dim_date[Date] >= DATE(2022, 12, 1), dim_date[Date] < DATE(2023, 12, 1), dim_city[city_code] = "BO"'
MEASURES = [  # (folder, name, DAX, format, description)
    ("Core", "Sessions", "COUNTROWS(fact_session)", "#,0", "Clean charging sessions."),
    ("Core", "Energy kWh", "SUM(fact_session[energy_kwh])", "#,0", "Energy delivered."),
    ("Core", "Energy MWh", "DIVIDE([Energy kWh], 1000)", "#,0", "Energy delivered, MWh."),
    ("Core", "Plug-in Hours", "SUM(fact_session[total_hours])", "#,0", "Hours cars were plugged in (occupying a port)."),
    ("Core", "Idle Hours", "SUM(fact_session[idle_hours])", "#,0", "Plugged in but no longer charging."),
    ("Core", "Idle Share", "DIVIDE([Idle Hours], [Plug-in Hours])", "0.0%", "Share of plugged-in time spent not charging."),
    ("Core", "Avg Idle h", "DIVIDE([Idle Hours], [Sessions])", "0.00", "Mean idle hours per session."),
    ("Core", "Long Idle Share", "DIVIDE(CALCULATE([Sessions], fact_session[idle_hours] > 2), [Sessions])", "0.0%",
     "Share of sessions idling more than 2 hours after charging finished."),
    ("Core", "Revenue USD", "SUM(fact_session[fee_usd])", "$#,0", "Fees billed (Palo Alto only; Boulder publishes none)."),
    ("Core", "Drivers", "DISTINCTCOUNT(fact_session[user_id])", "#,0", "Distinct driver accounts (Palo Alto only)."),
    ("Capacity", "Port-hours Available", "SUM(fact_site_hour[available_ph])", "#,0", "Port-hours that existed."),
    ("Capacity", "Occupancy", "DIVIDE(SUM(fact_site_hour[occupied_ph]), [Port-hours Available])", "0.0%",
     "Share of port-hours with a car plugged in."),
    ("Capacity", "Charging Utilisation", "DIVIDE(SUM(fact_site_hour[charging_ph]), [Port-hours Available])", "0.0%",
     "Share of port-hours delivering energy."),
    ("Capacity", "Full Hours", "SUM(fact_site_hour[full_h])", "#,0", "Hours when every port at a site was occupied."),
    ("Capacity", "Blocked Hours", "SUM(fact_site_hour[blocked_h])", "#,0",
     "Full hours during which at least one car had already finished charging."),
    ("Capacity", "Blocked Share of Full", "DIVIDE([Blocked Hours], [Full Hours])", "0.0%",
     "How much of the 'no free port' time was caused by idle cars."),
    ("Capacity", "Occupancy Trend", "IF(CALCULATE(DISTINCTCOUNT(fact_site_hour[date])) >= 20, [Occupancy])", "0.0%",
     "Occupancy for months with at least 20 days of data (drops the 12-hour stub on 1 Dec 2023). Used by sparklines."),
    ("Capacity", "Blocked Trend", "IF(CALCULATE(DISTINCTCOUNT(fact_site_hour[date])) >= 20, [Blocked Share of Full])", "0.0%",
     "Blocked share for months with at least 20 days of data. Used by sparklines."),
    ("Capacity", "Site Rank by Full Hours", "IF(HASONEVALUE(dim_site[site_key]), RANKX(ALLSELECTED(dim_site[site_key]), [Full Hours], , DESC, Dense))",
     "0", "Rank among the sites in the current selection."),
    ("Time Intelligence", "Sessions PY", "CALCULATE([Sessions], SAMEPERIODLASTYEAR(dim_date[Date]))", "#,0", "Same period last year."),
    ("Time Intelligence", "Sessions YoY %", "IF([Sessions PY] >= 1000 && NOT ISBLANK([Sessions]), DIVIDE([Sessions] - [Sessions PY], [Sessions PY]))", "0.0%", "Year-over-year change (hidden when last year had under 1,000 sessions, e.g. the 2011-12 launch)."),
    ("Time Intelligence", "Sessions PM", "CALCULATE([Sessions], DATEADD(dim_date[Date], -1, MONTH))", "#,0", "Previous month."),
    ("Time Intelligence", "Sessions MoM %", "IF([Sessions PM] > 0, DIVIDE([Sessions] - [Sessions PM], [Sessions PM]))", "0.0%", "Month-over-month change."),
    ("Time Intelligence", "Sessions YTD", "TOTALYTD([Sessions], dim_date[Date])", "#,0", "Year to date."),
    ("Time Intelligence", "Sessions Rolling 28D",
     "CALCULATE([Sessions], DATESINPERIOD(dim_date[Date], MAX(dim_date[Date]), -28, DAY))", "#,0", "Trailing 28 days."),
    ("Time Intelligence", "Energy kWh YoY %",
     "VAR py = CALCULATE([Energy kWh], SAMEPERIODLASTYEAR(dim_date[Date])) RETURN IF(py > 0, DIVIDE([Energy kWh] - py, py))", "0.0%", "Year-over-year change in energy."),
    ("Pricing", "PA Avg Idle h", 'CALCULATE([Avg Idle h], dim_city[city_code] = "PA")', "0.00", "Palo Alto mean idle hours per session."),
    ("Pricing", "PA Sessions", 'CALCULATE([Sessions], dim_city[city_code] = "PA")', "#,0", "Palo Alto sessions."),
    ("Pricing", "Idle h Before Fee",
     'CALCULATE([Avg Idle h], REMOVEFILTERS(fact_session), dim_city[city_code] = "PA", dim_date[Date] >= DATE(2016, 8, 1), dim_date[Date] < DATE(2017, 8, 1))', "0.00",
     "Palo Alto, 12 months before the Aug 2017 fee."),
    ("Pricing", "Idle h After Fee",
     'CALCULATE([Avg Idle h], REMOVEFILTERS(fact_session), dim_city[city_code] = "PA", dim_date[Date] >= DATE(2017, 8, 1), dim_date[Date] < DATE(2018, 8, 1))', "0.00",
     "Palo Alto, 12 months after the fee."),
    ("Pricing", "Idle Change After Fee", "DIVIDE([Idle h After Fee] - [Idle h Before Fee], [Idle h Before Fee])", "0.0%",
     "Simple before/after change (the notebook's ITS and DiD control for trend and season)."),
    ("Pricing", "ITS Idle Effect", 'CALCULATE(MAX(experiment[effect_pct]), experiment[test] = "fee_introduction_2017-08-01", experiment[metric] = "idle_h")',
     "+0.0%;-0.0%;0.0%", "Fee effect on idle h per session, interrupted time series (trend, season, HAC errors)."),
    ("Pricing", "ITS Sessions Effect", 'CALCULATE(MAX(experiment[effect_pct]), experiment[test] = "fee_introduction_2017-08-01", experiment[metric] = "sessions_per_station")',
     "+0.0%;-0.0%;0.0%", "Fee effect on sessions per station, interrupted time series."),
    ("Pricing", "DiD Idle h", 'CALCULATE(MAX(experiment_did[did]), experiment_did[metric] = "idle_hours")', '+0.00" h";-0.00" h";0.00" h"',
     "Extra change in idle h per session at overstay-fee sites vs the energy-fee-only site."),
    ("Pricing", "Billed Share", "DIVIDE(SUMX(overstay_billing, overstay_billing[long_overstay_sessions] * overstay_billing[share_billed]), SUM(overstay_billing[long_overstay_sessions]))",
     "0%", "Share of sessions idling over 1 h that were billed an overstay fee (paid era)."),
    ("Pricing", "Segment Driver Share", "SUM(segment_profile[drivers_share])", "0.0%", "Share of drivers in the segment."),
    ("Pricing", "Segment Idle Share", "SUM(segment_profile[idle_hours_share])", "0.0%", "Share of idle hours caused by the segment."),
    ("Forecast", "Forecast Actual Sessions", 'CALCULATE(SUM(fact_forecast[actual]), fact_forecast[metric] = "sessions")', "#,0", "Boulder actual sessions."),
    ("Forecast", "Forecast Sessions", 'CALCULATE(SUM(fact_forecast[forecast]), fact_forecast[metric] = "sessions")', "#,0", "Planning forecast."),
    ("Forecast", "Forecast P10", 'CALCULATE(SUM(fact_forecast[p10]), fact_forecast[metric] = "sessions")', "#,0", "Lower bound of the 80% interval."),
    ("Forecast", "Forecast P90", 'CALCULATE(SUM(fact_forecast[p90]), fact_forecast[metric] = "sessions")', "#,0", "Upper bound of the 80% interval."),
    ("Forecast", "Forecast Sessions 2024", "CALCULATE([Forecast Sessions], REMOVEFILTERS(dim_date), dim_date[Year] = 2024)", "#,0", "Total 2024 forecast. Ignores date selections, so clicking a week on the chart does not change it."),
    ("Forecast", "Actual Sessions Last 12M",
     "CALCULATE([Forecast Actual Sessions], REMOVEFILTERS(dim_date), dim_date[Date] >= DATE(2022, 12, 1), dim_date[Date] < DATE(2023, 12, 1))", "#,0",
     "Dec 2022 - Nov 2023, the model's training series (the export's last partial day is dropped)."),
    ("Forecast", "Forecast Growth vs Last 12M", "VAR f = [Forecast Sessions 2024] VAR a = [Actual Sessions Last 12M] RETURN IF(NOT ISBLANK(f) && a > 0, DIVIDE(f, a) - 1)", "0.0%",
     "Implied growth if the 2022-23 trend continues."),
    ("Forecast", "Wk Actual", 'IF(CALCULATE(COUNT(fact_forecast[actual]), fact_forecast[metric] = "sessions") = 7, [Forecast Actual Sessions])',
     "#,0", "Weekly actual sessions, full weeks only (partial first/last weeks would show as false dips)."),
    ("Forecast", "Wk Forecast", 'IF(CALCULATE(COUNT(fact_forecast[forecast]), fact_forecast[metric] = "sessions") = 7, [Forecast Sessions])',
     "#,0", "Weekly forecast, full weeks only."),
    ("Forecast", "Wk P10", 'IF(CALCULATE(COUNT(fact_forecast[p10]), fact_forecast[metric] = "sessions") = 7, [Forecast P10])', "#,0", "Weekly P10, full weeks only."),
    ("Forecast", "Wk P90", 'IF(CALCULATE(COUNT(fact_forecast[p90]), fact_forecast[metric] = "sessions") = 7, [Forecast P90])', "#,0", "Weekly P90, full weeks only."),
    ("Forecast", "Best 4-week WAPE", 'CALCULATE(MIN(forecast_scores[WAPE]), REMOVEFILTERS(forecast_scores), forecast_scores[metric] = "sessions", forecast_scores[horizon_days] = 28)',
     "0.0%", "Lowest weighted absolute % error, 28-day backtest, sessions."),
    ("Forecast", "MAE vs Naive 28d", 'CALCULATE(MIN(forecast_scores[MAE_vs_naive]), forecast_scores[metric] = "sessions", forecast_scores[horizon_days] = 28)',
     "+0.0%;-0.0%;0.0%", "Error vs the naive same-weekday forecast, 28-day backtest (negative = better)."),
    ("Outages", "Outages", "COUNTROWS(fact_outage)", "#,0", "Detected silent outages."),
    ("Outages", "Outage Days", "SUM(fact_outage[days])", "#,0", "Station-days lost to outages."),
    ("Outages", "Lost Sessions", "SUM(fact_outage[lost_sessions])", "#,0", "Sessions that the outage stations would normally have served."),
    ("Outages", "Lost Session Share", "DIVIDE([Lost Sessions], [Lost Sessions] + [Sessions])", "0.0%", "Lost sessions as a share of demand."),
    ("Financial", "Energy Cost Value", "SELECTEDVALUE('Energy Cost'[Energy Cost USD per kWh], 0.20)", "$0.00", "What-if: electricity cost."),
    ("Financial", "Site Margin at Energy Cost",
     'SUMX(site_pnl, site_pnl[revenue] - site_pnl[kwh] * IF(site_pnl[city_code] = "PA", [Energy Cost Value], 0.12) - site_pnl[ports] * (264 + 400))',
     "$#,0", "Reference-year site margin: Palo Alto at the selected electricity cost, Boulder at its own $0.12/kWh assumption; "
     "network $264 and maintenance $400 per port per year."),
    ("Financial", "PA Operating Margin at Energy Cost",
     'CALCULATE([Site Margin at Energy Cost], REMOVEFILTERS(site_pnl), site_pnl[city_code] = "PA")',
     "$#,0", "Palo Alto 2019 margin after energy, network ($264/port) and maintenance ($400/port)."),
    ("Financial", "S1 Monte Carlo P50", 'CALCULATE(SUM(scenario_results[p50]), REMOVEFILTERS(scenario_results), scenario_results[scenario_id] = "S1")', "$#,0",
     "Boulder overstay fee, median of 10,000 Monte Carlo draws (includes extra sessions and billing uncertainty)."),
    ("Scenario", "Idle Fee Value", "SELECTEDVALUE('Idle Fee'[Idle Fee USD per h], 2)", "$0.00", "What-if: overstay fee per hour."),
    ("Scenario", "Idle Response Value", "SELECTEDVALUE('Idle Response'[Idle Time Change], -0.33)", "0%",
     "What-if: change in idle time per session (Palo Alto DiD central estimate -33%)."),
    ("Scenario", "Boulder Idle Fee Revenue",
     "VAR fee = [Idle Fee Value] VAR r = [Idle Response Value] RETURN "
     f"CALCULATE(SUMX(fact_session, MAX(fact_session[idle_hours] * (1 + r) - 1 / 3, 0)) * fee * 0.95, REMOVEFILTERS(fact_session), {BO_REF})",
     "$#,0", "Boulder last 12 months: billable overstay hours after the behaviour response x fee x 95% billed."),
    ("Scenario", "Boulder Idle Hours Freed",
     f"CALCULATE([Idle Hours], REMOVEFILTERS(fact_session), {BO_REF}) * -[Idle Response Value]", "#,0", "Port-hours released for other drivers."),
    ("Data Quality", "Raw Rows", 'CALCULATE(SUM(dq_reconciliation[excel_value]), dq_reconciliation[check] = "raw rows read = last source row")',
     "#,0", "Rows in the raw city exports."),
    ("Data Quality", "Clean Rows", 'CALCULATE(SUM(dq_reconciliation[excel_value]), dq_reconciliation[check] = "clean sessions")',
     "#,0", "Sessions that passed every rule (includes 233 fleet-depot sessions)."),
    ("Data Quality", "Rows Removed", 'CALCULATE(SUM(dq_rules[rows_affected]), REMOVEFILTERS(dq_rules), VALUES(dim_city[city_code]), dq_rules[outcome] = "removed")', "#,0", "Rows dropped by a rule."),
    ("Data Quality", "Rows Affected", "SUM(dq_rules[rows_affected])", "#,0", "Rows a rule touched (removed, fixed or flagged)."),
    ("Data Quality", "DQ Score Before", "AVERAGE(dq_scorecard[score_before])", "0.0%", "Average of the dimension scores on the raw extract."),
    ("Data Quality", "DQ Score After", "AVERAGE(dq_scorecard[score_after])", "0.0%", "Average of the dimension scores after cleaning."),
    ("Data Quality", "BO Score Before", 'CALCULATE(MAX(dq_scorecard[score_before]), REMOVEFILTERS(dq_scorecard), dq_scorecard[dimension] = "Overall DQ score", dq_scorecard[city_code] = "BO")',
     "0.0%", "Boulder overall DQ score on the raw extract."),
    ("Data Quality", "BO Score After", 'CALCULATE(MAX(dq_scorecard[score_after]), REMOVEFILTERS(dq_scorecard), dq_scorecard[dimension] = "Overall DQ score", dq_scorecard[city_code] = "BO")',
     "0.0%", "Boulder overall DQ score after cleaning."),
    ("Data Quality", "Checks Passed", 'CALCULATE(COUNTROWS(dq_reconciliation), dq_reconciliation[result] = "PASS")', "0",
     "Excel vs Python reconciliation lines that pass."),
]

# ----------------------------------------------------------------------------- writers
SORT_BY = {("dim_city", "city_name"): "city_order", ("dq_rules", "rule"): "rule_order",
           ("dq_rules", "rule_label"): "rule_order", ("dq_scorecard", "dimension"): "dim_order"}


def col_tmdl(c, t, fmt, summ, src=None, key=False, hidden=False, tbl=""):
    lines = [f"\tcolumn {q(c)}", f"\t\tdataType: {t}"]
    if fmt:
        lines.append(f"\t\tformatString: {fmt}")
    if key:
        lines.append("\t\tisKey")
    sort_col = SORT_BY.get((tbl, c))
    if sort_col:
        lines.append(f"\t\tsortByColumn: {sort_col}")
    if hidden:
        lines.append("\t\tisHidden")
    lines += [f"\t\tlineageTag: {gid('col', tbl, c)}", f"\t\tsummarizeBy: {summ}", f"\t\tsourceColumn: {src or c}", "",
              "\t\tannotation SummarizationSetBy = Automatic", ""]
    return "\n".join(lines)


def partition(name, kind, expr):
    body = "\n".join("\t\t\t\t" + l for l in expr.splitlines())
    return f"\tpartition {q(name)} = {kind}\n\t\tmode: import\n\t\tsource =\n{body}\n\n"


def table_file(name, cols, expr, kind="m", desc=None, extra="", date_table=False):
    out = (f"/// {desc}\n" if desc else "") + f"table {q(name)}\n\tlineageTag: {gid('table', name)}\n"
    if date_table:
        out += "\tdataCategory: Time\n"
    out += "\n" + extra
    for c in cols:
        out += col_tmdl(*c[:4], key=(date_table and c[0] == "Date"), tbl=name) + "\n"
    out += partition(name, kind, expr)
    out += "\tannotation PBI_ResultType = Table\n"
    return out


def write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def build_model():
    shutil.rmtree(SM, ignore_errors=True)
    d = SM / "definition"
    write(SM / ".platform", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": gid("sm")}}, indent=2))
    write(SM / "definition.pbism", json.dumps({"$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json", "version": "4.2", "settings": {}}, indent=2))
    write(d / "database.tmdl", "database\n\tcompatibilityLevel: 1600\n")
    names = ["dim_date", "dim_city", "dim_driver", *TABLES, *PARAMS, "_Measures"]
    write(d / "model.tmdl", "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
          "\tsourceQueryCulture: en-US\n\tdataAccessOptions\n\t\tlegacyRedirects\n\t\treturnErrorValuesAsNull\n\n"
          + "".join(f"ref table {q(n)}\n" for n in names))
    write(d / "expressions.tmdl",
          f'/// Folder that holds raw\\ reference\\ clean\\ model\\ (change it if the project moves)\n'
          f'expression DataFolder = "{DATA_FOLDER}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
          f"\tlineageTag: {gid('param', 'DataFolder')}\n\n\tannotation PBI_ResultType = Text\n")
    tdir = d / "tables"
    write(tdir / "dim_date.tmdl", table_file("dim_date", DATE_COLS, DATE_M, desc="Calendar Jul 2011 - Dec 2024.", date_table=True))
    write(tdir / "dim_city.tmdl", table_file("dim_city", CITY_COLS, CITY_M, desc="Cities in the study."))
    write(tdir / "dim_driver.tmdl", table_file("dim_driver", DRIVER_COLS, DRIVER_M, desc="Palo Alto drivers with a behaviour segment."))
    for name, (_, _, cols, _, desc) in TABLES.items():
        allc = cols + [(c, t, f, "none") for c, t, f, _ in COMPUTED.get(name, [])]
        write(tdir / f"{name}.tmdl", table_file(name, allc, m_source(name), desc=desc))
    for tname, (col, dax, default, fmt) in PARAMS.items():
        out = (f"/// What-if parameter (default {default})\ntable {q(tname)}\n\tlineageTag: {gid('table', tname)}\n\n"
               + col_tmdl(col, D, fmt, "none", src="[Value]", tbl=tname) + "\n" + partition(tname, "calculated", dax)
               + "\tannotation PBI_Id = " + gid("pid", tname).replace("-", "") + "\n")
        write(tdir / f"{tname}.tmdl", out)
    ms = f"/// All measures, grouped in display folders\ntable _Measures\n\tlineageTag: {gid('table', '_Measures')}\n\n"
    for folder, name, dax, fmt, desc in MEASURES:
        ms += (f"\t/// {desc}\n\tmeasure {q(name)} = {dax}\n\t\tformatString: {fmt}\n"
               f"\t\tdisplayFolder: {folder}\n\t\tlineageTag: {gid('measure', name)}\n\n")
    ms += col_tmdl("placeholder", I, None, "none", hidden=True, tbl="_Measures") + "\n"
    ms += partition("_Measures", "m", 'let\n    Source = #table(type table [placeholder = Int64.Type], {})\nin\n    Source')
    write(tdir / "_Measures.tmdl", ms)
    rel = ""
    for ft, fc, tt, tc in RELS:
        rel += f"relationship {gid('rel', ft, fc, tt)}\n\tfromColumn: {q(ft)}.{q(fc)}\n\ttoColumn: {q(tt)}.{q(tc)}\n\n"
    write(d / "relationships.tmdl", rel)


# ----------------------------------------------------------------------------- report (PBIR)
VC = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/1.0.0/schema.json"
ROLES = {"card": ["Values"], "lineChart": ["Category", "Y", "Series"], "clusteredBarChart": ["Category", "Y"],
         "clusteredColumnChart": ["Category", "Y"], "tableEx": ["Values"], "slicer": ["Values"]}


def field(ref):
    kind, rest = ref.split(":", 1)
    if kind == "M":
        return ({"Measure": {"Expression": {"SourceRef": {"Entity": "_Measures"}}, "Property": rest}},
                f"_Measures.{rest}", rest)
    table, col = rest.split(".", 1)
    return ({"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": col}}, f"{table}.{col}", col)


def lit(v):
    return {"expr": {"Literal": {"Value": v}}}


LABELS = {  # readable column headers in tables (projection displayName)
    "test_label": "Test", "metric_label": "Metric", "effect_pct": "Effect", "ci_pct_low": "CI low", "ci_pct_high": "CI high",
    "p_value": "p-value", "site_name": "Site", "site_label": "Site", "outage_id": "Outage", "station_key": "Station",
    "start": "Start", "end": "End", "days": "Days", "lost_sessions": "Sessions lost", "horizon_days": "Horizon (d)",
    "model": "Model", "MAE": "MAE", "WAPE": "WAPE", "bias_pct": "Bias", "MAE_vs_naive": "vs naive", "scenario_id": "ID",
    "scenario": "Scenario", "city_code": "City", "p10": "P10", "p50": "P50", "p90": "P90", "site_key": "Site",
    "revenue": "Revenue", "occupancy": "Occupancy", "breakeven_occupancy": "Break-even",
    "assumption_id": "Assumption", "value": "Value", "low": "Low", "high": "High", "kind": "Kind",
    "Site Margin at Energy Cost": "Margin", "Blocked Share of Full": "Blocked %", "Full Hours": "Full h",
    "Blocked Hours": "Blocked h", "Segment Driver Share": "Share of drivers", "Segment Idle Share": "Share of idle hours",
    "Wk Actual": "Actual", "Wk Forecast": "Forecast", "Wk P10": "P10", "Wk P90": "P90", "Sessions YoY %": "YoY change",
    "rule": "Rule", "rule_label": "Check", "rows_affected": "Rows", "action": "Action", "why": "Why it matters",
    "DQ Score Before": "Raw extract", "DQ Score After": "Cleaned", "Rows Affected": "Rows", "Billed Share": "Billed",
    "Lost Sessions": "Sessions lost", "Idle Share": "Idle share", "Occupancy": "Occupancy", "Sessions": "Sessions",
    "MAE vs Naive 28d": "Error vs naive",
}
FONT = "Montserrat"
INK, INK2, INK3 = "#FFFFFF", "#B9A8CC", "#8E7AA6"
ACCENT, ACCENT2, VIOLET, TEAL, MUTED = "#FF3D8B", "#FFA51F", "#A78BFA", "#2DD4BF", "#6E5A8A"
CARD_BG, SIDE_BG, LINE = "#1E1030", "#170C25", "#3B2352"
SIDE_W, X0, X1 = 200, 216, 1264          # sidebar width, content left/right edge
CW = X1 - X0                              # content width 1048


def color(c):
    return {"solid": {"color": lit(f"'{c}'")}}


def flag(v):
    return lit("true" if v else "false")


NO_CHROME = {k: [{"properties": {"show": lit("false")}}] for k in ("background", "border", "dropShadow", "title")}
NO_CHROME["padding"] = [{"properties": {k: lit("0D") for k in ("top", "bottom", "left", "right")}}]
NO_UNITS = {"labelDisplayUnits": lit("1D")}


def visual(name, vtype, x, y, w, h, title, roles, z=0, objects=None, vco=None, sort_desc=None):
    qs = {}
    for role, refs in roles.items():
        projs = []
        for r in refs:
            f, qref, native = field(r)
            pr = {"field": f, "queryRef": qref, "nativeQueryRef": native}
            if native in LABELS:
                pr["displayName"] = LABELS[native]
            projs.append(pr)
        qs[role] = {"projections": projs}
    query = {"queryState": qs}
    sort_ref = sort_desc or (roles["Y"][0] if vtype == "clusteredBarChart" and roles.get("Y") else None)
    if sort_ref:  # rank bars largest first
        query["sortDefinition"] = {"sort": [{"field": field(sort_ref)[0], "direction": "Descending"}], "isDefaultSort": True}
    if vtype == "clusteredBarChart":
        objects = dict(objects or {})
        objects.setdefault("categoryAxis", [{"properties": {"maxMarginFactor": lit("40L")}}])
    container = {"title": [{"properties": {"show": lit("true"), "text": lit(f"'{title}'")}}]}
    if vco:
        container = vco
    v = {"$schema": VC, "name": name,
         "position": {"x": x, "y": y, "z": z, "height": h, "width": w, "tabOrder": z},
         "visual": {"visualType": vtype, "query": query, "drillFilterOtherVisuals": True,
                    "visualContainerObjects": container}}
    if objects:
        v["visual"]["objects"] = objects
    return v


# ---------------------------------------------------------------- building blocks (each returns a list of makers)
def V(vtype, x, y, w, h, title, roles, objects=None, vco=None, sort_desc=None):
    return [lambda n, z: visual(n, vtype, x, y, w, h, title, roles, z, objects, vco, sort_desc)]


def run(text, size, col, bold=False):
    st = {"fontFamily": FONT, "fontSize": f"{size}pt", "color": col}
    if bold:
        st["fontWeight"] = "bold"
    return {"value": text, "textStyle": st}


def T(x, y, w, h, paras, bg=None, radius=14, pad=0, border=None):
    """Text box. paras: list of paragraphs, each a list of runs (see run())."""
    def mk(n, z):
        vco = {"title": [{"properties": {"show": lit("false")}}],
               "dropShadow": [{"properties": {"show": lit("false")}}],
               "padding": [{"properties": {k: lit(f"{pad}D") for k in ("top", "bottom", "left", "right")}}],
               "background": [{"properties": {"show": flag(bg), **({"color": color(bg), "transparency": lit("0D")} if bg else {})}}],
               "border": [{"properties": {"show": flag(border), **({"color": color(border), "radius": lit(f"{radius}D")} if border else {})}}]}
        return {"$schema": VC, "name": n, "position": {"x": x, "y": y, "z": z, "height": h, "width": w, "tabOrder": z},
                "visual": {"visualType": "textbox",
                           "objects": {"general": [{"properties": {"paragraphs": [{"textRuns": p} for p in paras]}}]},
                           "visualContainerObjects": vco}}
    return [mk]


def gradient(measure):
    """Bar colour scale purple -> magenta -> orange by value (as in the reference designs)."""
    L = lambda c: {"Literal": {"Value": f"'{c}'"}}
    rule = {"linearGradient3": {"min": {"color": L("#7C3AED")}, "mid": {"color": L(ACCENT)}, "max": {"color": L(ACCENT2)},
                                "nullColoringStrategy": {"strategy": L("asZero")}}}
    inp = {"Measure": {"Expression": {"SourceRef": {"Entity": "_Measures"}}, "Property": measure}}
    return {"dataPoint": [{"properties": {"fill": {"solid": {"color": {"expr": {"FillRule": {"Input": inp, "FillRule": rule}}}}}},
                           "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}]}}],
            "legend": [{"properties": {"show": lit("false")}}]}


def series_colors(pairs):
    return {"dataPoint": [{"properties": {"fill": color(c)}, "selector": {"metadata": f"_Measures.{m}"}} for m, c in pairs]}


def tile(x, y, w, h, title, measure, spark=None, units=None, size=22, c=ACCENT):
    """KPI tile like the reference: small caps label, big value, optional monthly sparkline."""
    out = T(x, y, w, h, [[run(title.upper(), 7.5, INK2, True)]], bg=CARD_BG, border=LINE, pad=12)
    lab = {"fontSize": lit(f"{size}D"), "color": color(INK)}
    if units is not None:
        lab["labelDisplayUnits"] = lit(f"{units}D")
    vy, vh = (y + 24, 42) if spark else (y + 30, h - 38)
    out += V("card", x + 4, vy, w - 8, vh, title, {"Values": [f"M:{measure}"]},
             {"labels": [{"properties": lab}], "categoryLabels": [{"properties": {"show": lit("false")}}]}, NO_CHROME)
    if spark:
        out += V("areaChart", x + 4, y + h - 62, w - 8, 58, title, {"Category": ["C:dim_date.Month Start"], "Y": [f"M:{spark}"]},
                 {"categoryAxis": [{"properties": {"show": lit("false")}}], "valueAxis": [{"properties": {"show": lit("false")}}],
                  "legend": [{"properties": {"show": lit("false")}}],
                  **series_colors([(spark, c)])}, NO_CHROME)
    return out


def tiles(y, h, specs):
    """A row of equal tiles across the content area. specs: (title, measure, spark, units, colour)."""
    n, gap = len(specs), 10
    w = (CW - gap * (n - 1)) / n
    out = []
    for i, (title, m, spark, units, c) in enumerate(specs):
        out += tile(round(X0 + i * (w + gap)), y, round(w), h, title, m, spark, units, 22 if w < 200 else 24, c)
    return out


def header(title, subtitle, scope):
    return (T(X0, 8, 760, 56, [[run(title.upper(), 17, INK, True)], [run(subtitle, 9, INK2)]])
            + T(X1 - 300, 16, 300, 40, [[run(scope, 7.5, INK2)]], bg=CARD_BG, border=LINE, radius=20, pad=6))


_M = lambda src: {"Measure": {"Expression": {"SourceRef": src}, "Property": "Sessions"}}
HAS_DATA = {"filters": [{
    "name": "hasSessions", "field": _M({"Entity": "_Measures"}), "type": "Advanced",
    "filter": {"Version": 2, "From": [{"Name": "m", "Entity": "_Measures", "Type": 0}],
               "Where": [{"Condition": {"Not": {"Expression": {"Comparison": {
                   "ComparisonKind": 0, "Left": _M({"Source": "m"}), "Right": {"Literal": {"Value": "null"}}}}}}}]}}]}


def sidebar(controls=(), note=None):
    """Left panel: brand, vertical page navigator, page filters, notes and sources."""
    out = T(0, 0, SIDE_W, 720, [[run(" ", 1, SIDE_BG)]], bg=SIDE_BG, radius=0)
    out += T(16, 16, 172, 52, [[run("⚡ IDLE-PORT", 15, INK, True)], [run("EV charging network economics", 7.5, INK2)]])

    def nav(n, z):
        return {"$schema": VC, "name": n, "position": {"x": 12, "y": 84, "z": z, "height": 6 * 38, "width": 176, "tabOrder": z},
                "visual": {"visualType": "pageNavigator",
                           "objects": {"layout": [{"properties": {"orientation": lit("1D")}}],
                                       "fill": [{"properties": {"fillColor": color(ACCENT), "transparency": lit("0D")},
                                                 "selector": {"id": "selected"}}],
                                       "text": [{"properties": {"fontColor": color(INK)}, "selector": {"id": "selected"}}],
                                       "outline": [{"properties": {"lineColor": color(ACCENT)}, "selector": {"id": "selected"}}]},
                           "visualContainerObjects": NO_CHROME}}
    out += [nav]
    y = 330
    if controls:
        out += T(16, y, 172, 18, [[run("FILTERS", 7.5, INK3, True)]])
        y += 22
        for kind, ref, title in controls:
            h = 66
            obj = {"data": [{"properties": {"mode": lit("'Dropdown'")}}],
                   "selection": [{"properties": {"singleSelect": lit("true" if kind == "dropdown" else "false")}}]}
            mk = V("slicer", 12, y, 176, h, title, {"Values": [ref]}, obj,
                   {"title": [{"properties": {"show": lit("true"), "text": lit(f"'{title}'"), "fontSize": lit("9D")}}],
                    "background": [{"properties": {"show": lit("true"), "color": color(CARD_BG), "transparency": lit("0D")}}],
                    "dropShadow": [{"properties": {"show": lit("false")}}]})[0]
            if ref.startswith("C:dim_"):  # list only values that have data under the other filters
                mk = (lambda m: lambda n, z: {**m(n, z), "filterConfig": HAS_DATA})(mk)
            out += [mk]
            y += h + 6
    if note:
        out += T(12, y + 6, 176, 604 - y, [[run("HOW TO READ", 7.5, ACCENT2, True)]] + [[run(t, 7.5, "#E9DFF2")] for t in note],
                 bg=CARD_BG, border=LINE, pad=10)
    out += T(16, 618, 172, 96, [[run("SOURCES", 7, INK3, True)],
                                [run("Palo Alto open data 2011-20, Boulder open data 2018-23. Public stations.", 6.5, INK3)]])
    return out


def note(x, y, w, h, title, lines):
    return T(x, y, w, h, [[run(title.upper(), 8, ACCENT2, True)]] + [[run("•  " + t, 9, "#E9DFF2")] for t in lines],
             bg=CARD_BG, border=LINE, pad=14)


CITY = ("dropdown", "C:dim_city.city_name", "City")
YEAR = ("multi", "C:dim_date.Year", "Year")
COL2 = (X0, X0 + 524, 518)               # two equal columns: x left, x right, width
L_W, R_X, R_W = 640, X0 + 652, CW - 652  # wide left (640) + right (396)

PAGES = [
    {"id": "exec", "name": "Executive", "title": "Executive Command Centre",
     "subtitle": "How big is the network, how busy is it, and how much capacity do idle cars take?",
     "scope": "Palo Alto 2011-20  ·  Boulder 2018-23  ·  public stations",
     "sidebar": sidebar([CITY, YEAR]),
     "body": tiles(72, 132, [("Sessions", "Sessions", "Sessions", 1, ACCENT),
                             ("Energy, MWh", "Energy MWh", "Energy MWh", 1, ACCENT2),
                             ("Port occupancy", "Occupancy", "Occupancy Trend", None, VIOLET),
                             ("Idle share", "Idle Share", "Idle Share", None, ACCENT),
                             ("Blocked by idle cars", "Blocked Share of Full", "Blocked Trend", None, ACCENT2),
                             ("Fees billed, PA", "Revenue USD", "Revenue USD", None, TEAL)])
     + V("areaChart", X0, 216, L_W, 252, "Sessions per month by city",
         {"Category": ["C:dim_date.Month Start"], "Y": ["M:Sessions"], "Series": ["C:dim_city.city_name"]})
     + V("clusteredBarChart", R_X, 216, R_W, 496, "Idle share of plug-in time, by site",
         {"Category": ["C:dim_site.site_label"], "Y": ["M:Idle Share"]}, gradient("Idle Share"))
     + V("lineChart", X0, 480, 314, 232, "Sessions, year-over-year change",
         {"Category": ["C:dim_date.Month Start"], "Y": ["M:Sessions YoY %"], "Series": ["C:dim_city.city_name"]})
     + note(X0 + 326, 480, 314, 232, "Key findings (full period)", [
         "When a Palo Alto site was full, an already-charged car held a port 53% of the time (Boulder 33%).",
         "The overstay fee cut idle time by 0.23 h per session; the energy price mostly cut sessions (-43%).",
         "1% of drivers cause 50% of idle hours.",
         "Boulder demand is growing about 45% a year."])},

    {"id": "root", "name": "Root Cause", "title": "Root Cause: pricing and behaviour",
     "subtitle": "Did Palo Alto's 1 Aug 2017 fees change behaviour, and who causes idle time?",
     "scope": "Palo Alto  ·  fees from 1 Aug 2017  ·  $0.23/kWh + $2/h",
     "sidebar": sidebar(note=[
         "Raw change = 12 months after vs before; it includes the existing downward trend.",
         "ITS controls for trend and season. DiD compares overstay-fee sites with a site that only charged for energy.",
         "Billing was uneven across sites."]),
     "body": tiles(72, 132, [("Idle h/session, raw change", "Idle Change After Fee", "PA Avg Idle h", None, VIOLET),
                             ("Fee effect on idle time (ITS)", "ITS Idle Effect", None, None, ACCENT),
                             ("Overstay fee alone (DiD)", "DiD Idle h", None, None, ACCENT2),
                             ("Fee effect on sessions (ITS)", "ITS Sessions Effect", "PA Sessions", None, TEAL)])
     + V("areaChart", COL2[0], 216, COL2[2], 252, "Palo Alto: mean idle hours per session",
         {"Category": ["C:dim_date.Month Start"], "Y": ["M:PA Avg Idle h"]})
     + V("clusteredBarChart", COL2[1], 216, COL2[2], 252, "Long overstays actually billed, by site (2017-2020)",
         {"Category": ["C:dim_site.site_label"], "Y": ["M:Billed Share"]}, gradient("Billed Share"))
     + V("tableEx", COL2[0], 480, COL2[2], 232, "Interrupted time series vs placebo (fixed 17-station panel)",
         {"Values": ["C:experiment.test_label", "C:experiment.metric_label", "C:experiment.effect_pct",
                     "C:experiment.ci_pct_low", "C:experiment.ci_pct_high", "C:experiment.p_value"]})
     + V("clusteredBarChart", COL2[1], 480, COL2[2], 232, "Driver segments: share of drivers vs share of idle hours",
         {"Category": ["C:segment_profile.segment"], "Y": ["M:Segment Driver Share", "M:Segment Idle Share"]},
         series_colors([("Segment Driver Share", VIOLET), ("Segment Idle Share", ACCENT)]), sort_desc="M:Segment Idle Share")},

    {"id": "ops", "name": "Operations", "title": "Operational Performance",
     "subtitle": "When are ports full, which sites saturate, and where are chargers silently broken?",
     "scope": "Both cities  ·  hour-by-hour occupancy replay",
     "sidebar": sidebar([CITY, YEAR], note=[
         "Silent outage = zero-use days very unlikely (p < 1%) for that station."]),
     "body": tiles(72, 132, [("Port occupancy", "Occupancy", "Occupancy Trend", None, VIOLET),
                             ("Silent outages found", "Outages", None, 1, ACCENT),
                             ("Station-days lost", "Outage Days", None, 1, ACCENT2),
                             ("Sessions lost", "Lost Sessions", None, 1, ACCENT),
                             ("Share of demand lost", "Lost Session Share", None, None, TEAL)])
     + V("clusteredColumnChart", COL2[0], 216, COL2[2], 252, "Port occupancy by hour of day",
         {"Category": ["C:fact_site_hour.hour_of_day"], "Y": ["M:Occupancy"]}, gradient("Occupancy"))
     + V("tableEx", COL2[1], 216, COL2[2], 252, "Site saturation (sorted by full hours)",
         {"Values": ["C:dim_site.site_label", "M:Occupancy", "M:Full Hours", "M:Blocked Hours", "M:Blocked Share of Full"]},
         sort_desc="M:Full Hours")
     + V("tableEx", COL2[0], 480, COL2[2], 232, "Silent outages, largest first",
         {"Values": ["C:fact_outage.outage_id", "C:dim_station.station_key", "C:fact_outage.start", "C:fact_outage.end",
                     "C:fact_outage.days", "C:fact_outage.lost_sessions"]})
     + V("clusteredBarChart", COL2[1], 480, COL2[2], 232, "Sessions lost to silent outages, by station",
         {"Category": ["C:dim_station.station_key"], "Y": ["M:Lost Sessions"]}, gradient("Lost Sessions"))},

    {"id": "pred", "name": "Forecast", "title": "Predictive: Boulder demand",
     "subtitle": "How much demand should Boulder plan for, and how accurate is the model?",
     "scope": "Boulder  ·  public stations  ·  data to 30 Nov 2023",
     "sidebar": sidebar(note=[
         "ETS beats a naive forecast by 24% at 4 weeks.",
         "The 2024 plan uses the Poisson model (best at 91 days); it ran +7% high in backtests.",
         "Partial weeks are hidden."]),
     "body": tiles(72, 132, [("Actual, Dec 22 - Nov 23", "Actual Sessions Last 12M", None, 1, ACCENT),
                             ("Planning forecast, 2024", "Forecast Sessions 2024", None, 1, ACCENT2),
                             ("Implied growth", "Forecast Growth vs Last 12M", None, None, VIOLET),
                             ("Best 4-week error (WAPE)", "Best 4-week WAPE", None, None, TEAL)])
     + V("lineChart", X0, 216, CW, 292, "Weekly sessions: actual, forecast and 80% interval",
         {"Category": ["C:dim_date.Week Start"], "Y": ["M:Wk Actual", "M:Wk Forecast", "M:Wk P10", "M:Wk P90"]},
         series_colors([("Wk Actual", ACCENT), ("Wk Forecast", ACCENT2), ("Wk P10", MUTED), ("Wk P90", MUTED)]))
     + V("tableEx", X0, 520, L_W, 192, "Backtest accuracy (rolling origin)",
         {"Values": ["C:forecast_scores.metric", "C:forecast_scores.horizon_days", "C:forecast_scores.model",
                     "C:forecast_scores.MAE", "C:forecast_scores.WAPE", "C:forecast_scores.bias_pct", "C:forecast_scores.MAE_vs_naive"]})
     + V("clusteredBarChart", R_X, 520, R_W, 192, "Error vs naive, 4-week sessions (lower is better)",
         {"Category": ["C:forecast_scores.model"], "Y": ["M:MAE vs Naive 28d"]},
         series_colors([("MAE vs Naive 28d", VIOLET)]), sort_desc="M:MAE vs Naive 28d")},

    {"id": "action", "name": "Action Plan", "title": "Strategic Action Plan",
     "subtitle": "What is each lever worth? Change the what-if inputs on the left to test the assumptions.",
     "scope": "PA reference year 2019  ·  BO Dec 2022 - Nov 2023",
     "sidebar": sidebar([("dropdown", "C:Idle Fee.Idle Fee USD per h", "Fee $/h (default 2)"),
                         ("dropdown", "C:Idle Response.Idle Time Change", "Idle change (def. -33%)"),
                         ("dropdown", "C:Energy Cost.Energy Cost USD per kWh", "PA $/kWh (default 0.20)")],
                        note=None),
     "body": tiles(72, 132, [("Boulder overstay revenue / yr", "Boulder Idle Fee Revenue", None, 1, ACCENT),
                             ("Boulder port-hours freed / yr", "Boulder Idle Hours Freed", None, 1, ACCENT2),
                             ("Palo Alto 2019 operating margin", "PA Operating Margin at Energy Cost", None, 1, VIOLET),
                             ("Overstay fee, Monte Carlo P50", "S1 Monte Carlo P50", None, 1, TEAL)])
     + V("tableEx", COL2[0], 216, COL2[2], 250, "Scenario results (Monte Carlo P10 / P50 / P90, USD per year)",
         {"Values": ["C:scenario_results.scenario_id", "C:scenario_results.scenario", "C:scenario_results.city_code",
                     "C:scenario_results.p10", "C:scenario_results.p50", "C:scenario_results.p90"]})
     + V("tableEx", COL2[0], 478, COL2[2], 234, "Assumptions behind the numbers",
         {"Values": ["C:assumptions.assumption_id", "C:assumptions.value", "C:assumptions.low", "C:assumptions.high",
                     "C:assumptions.kind"]})
     + V("tableEx", COL2[1], 216, COL2[2], 496, "Site P&L in the reference year (margin at your electricity cost)",
         {"Values": ["C:dim_site.site_label", "C:site_pnl.revenue", "M:Site Margin at Energy Cost", "C:site_pnl.occupancy",
                     "C:site_pnl.breakeven_occupancy"]}, sort_desc="M:Site Margin at Energy Cost")},

    {"id": "dq", "name": "Data Quality", "title": "Data Quality: raw vs clean",
     "subtitle": "What was wrong with the city exports, what each rule did, and how the score changed.",
     "scope": "Excel Power Query  ·  reconciled with Python",
     "sidebar": sidebar([CITY], note=[
         "Every defect was found in the real files.",
         "Palo Alto scores 99.4% before and after: its only gap is guest sessions with no driver id, which are kept.",
         "Clean sessions include 233 fleet-depot sessions."]),
     "body": tiles(72, 132, [("Raw rows", "Raw Rows", None, 1, MUTED),
                             ("Rows removed", "Rows Removed", None, 1, ACCENT),
                             ("Clean sessions", "Clean Rows", None, 1, TEAL),
                             ("Boulder DQ score, raw", "BO Score Before", None, None, ACCENT),
                             ("Boulder DQ score, clean", "BO Score After", None, None, TEAL),
                             ("Excel = Python checks", "Checks Passed", None, 1, VIOLET)])
     + V("clusteredBarChart", COL2[0], 216, COL2[2], 252, "Rows affected by each rule",
         {"Category": ["C:dq_rules.rule_label"], "Y": ["M:Rows Affected"]}, gradient("Rows Affected"))
     + V("clusteredColumnChart", COL2[1], 216, COL2[2], 252, "Score by dimension: raw extract vs cleaned",
         {"Category": ["C:dq_scorecard.dimension"], "Y": ["M:DQ Score Before", "M:DQ Score After"]},
         series_colors([("DQ Score Before", ACCENT), ("DQ Score After", TEAL)]))
     + V("tableEx", X0, 480, CW, 232, "Rules applied",
         {"Values": ["C:dq_rules.rule", "C:dq_rules.rule_label", "C:dq_rules.rows_affected", "C:dq_rules.action", "C:dq_rules.why"]})},
]


def build_report():
    shutil.rmtree(RP, ignore_errors=True)
    d = RP / "definition"
    write(RP / ".platform", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME}, "config": {"version": "2.0", "logicalId": gid("rp")}}, indent=2))
    write(RP / "definition.pbir", json.dumps({"$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/1.0.0/schema.json", "version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}}, indent=2))
    theme = json.loads((HERE / "theme" / "EVChargingTheme.json").read_text(encoding="utf-8"))
    write(RP / "StaticResources" / "RegisteredResources" / "EVChargingTheme.json", json.dumps(theme, indent=2))
    write(RP / "StaticResources" / "SharedResources" / "BaseThemes" / "CY26SU05.json",
          (HERE / "theme" / "BaseThemes" / "CY26SU05.json").read_text(encoding="utf-8"))
    write(d / "version.json", json.dumps({"$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json", "version": "2.0.0"}, indent=2))
    write(d / "report.json", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/1.0.0/schema.json",
        "themeCollection": {"baseTheme": {"name": "CY26SU05", "reportVersionAtImport": "5.68", "type": "SharedResources"},
                            "customTheme": {"name": "EVChargingTheme.json", "reportVersionAtImport": "5.68", "type": "RegisteredResources"}},
        "layoutOptimization": "None",
        "resourcePackages": [{"name": "SharedResources", "type": "SharedResources",
                              "items": [{"name": "CY26SU05", "path": "BaseThemes/CY26SU05.json", "type": "BaseTheme"}]},
                             {"name": "RegisteredResources", "type": "RegisteredResources",
                              "items": [{"name": "EVChargingTheme.json", "path": "EVChargingTheme.json", "type": "CustomTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True}}, indent=2))
    write(d / "pages" / "pages.json", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.0.0/schema.json",
        "pageOrder": [p["id"] for p in PAGES], "activePageName": PAGES[0]["id"]}, indent=2))
    for pg in PAGES:
        pd_ = d / "pages" / pg["id"]
        write(pd_ / "page.json", json.dumps({
            "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/1.0.0/schema.json",
            "name": pg["id"], "displayName": pg["name"], "displayOption": "FitToPage", "height": 720, "width": 1280}, indent=2))
        makers = pg["sidebar"] + header(pg["title"], pg["subtitle"], pg["scope"]) + pg["body"]
        for i, mk in enumerate(makers):
            v = mk(f"{pg['id']}_{i:02d}", i)
            write(pd_ / "visuals" / v["name"] / "visual.json", json.dumps(v, indent=2))
    write(HERE / f"{NAME}.pbip", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/pbip/pbipProperties/1.0.0/schema.json",
        "version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}], "settings": {"enableAutoRecovery": True}}, indent=2))


if __name__ == "__main__":
    build_model()
    build_report()
    print("written", HERE / f"{NAME}.pbip")
