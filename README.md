# The Idle-Port Problem: EV charging network economics

**Should a city add chargers, change prices, or fix operations?** This project uses 407,551 real
charging sessions from Palo Alto (CA) and Boulder (CO) to show that most "no free charger"
moments are caused by cars that have *finished* charging, not by too few ports. It measures which
part of a price change fixes that, and prices each option with a Monte Carlo scenario model.

Excel (Power Query) · MySQL 8 · Python (pandas, statsmodels, scikit-learn) · Power BI (PBIP, DAX)

**[Open the live dashboard](https://app.powerbi.com/view?r=eyJrIjoiOWFjZjQ1NzctMzY4ZS00NGE3LThiN2ItM2I5NDAxNGU4ZDExIiwidCI6IjM4ZjYyOTI2LTc1NTktNGFlZi04NGFlLWNiNWUxNzI0MDZmYiJ9)** (Power BI, no sign-in needed; all 6 pages)

![Executive page](reports/screenshots/powerbi_1_executive.jpg)

Other pages: [root cause](reports/screenshots/powerbi_2_root_cause.jpg) · [operations](reports/screenshots/powerbi_3_operations.jpg) · [forecast](reports/screenshots/powerbi_4_forecast.jpg) · [action plan](reports/screenshots/powerbi_5_action_plan.jpg) · [data quality](reports/screenshots/powerbi_6_data_quality.jpg)

## Headline results
| | |
|---|---|
| Capacity lost to idle cars | When a Palo Alto site was full, an already-charged car held a port **53%** of the time (Boulder 33%) |
| Effect of Palo Alto's 2017 fees | sessions **−43%** (95% CI −46 to −39), idle time per session **−41%** |
| Overstay fee alone (difference-in-differences) | idle **−0.23 h/session** (p = 0.002); energy bought unchanged (p = 0.09) |
| Concentration | top **1%** of drivers cause **50%** of idle hours |
| Silent outages | **613** found, about **2.4%** of demand lost |
| Boulder 2024 demand forecast | **39.7k** sessions (80% interval 29.6k-45.7k); ETS beats naive by 24% MAE at 4 weeks |
| Best lever | Boulder overstay fee: **$12.8k/yr** P50 ($9.9k-$15.9k), blocked hours −40%, no new hardware |
| Worst lever | adding Palo Alto ports: **−$3.1k/yr** per site, negative in every simulation |

Read next: [executive summary](docs/executive_summary.md) · [insights report](docs/insights_report.md) ·
[business case](docs/business_case.md) · [data-quality report](docs/data_quality_report.md) ·
[data model](docs/data_model.md) · [Power BI guide and DAX](docs/powerbi_guide.md)

## What each tool does here
| Layer | Files | What it does |
|---|---|---|
| **Excel** | `excel/EV_Data_Cleaning.xlsx`, `excel/powerquery/*.pq`, `excel/build_workbook.py` | Power Query cleans both raw files with 11 documented rules and tags every row with its outcome. Station register with XLOOKUP, COUNTIFS and data validation. DQ scorecard (before/after, 5 dimensions), Tukey outlier fences (LET/FILTER), 14-line SUMIFS reconciliation (all PASS), dynamic-array monthly summary. |
| **Python reference cleaner** | `pipeline/` | An independent pandas implementation of the same rules. `tests/test_reconcile.py` checks it against the Excel output row by row (336,289 ids, all values within 0.0001). |
| **SQL** | `sql/01-04_*.sql`, `sql/load_mysql.py` | MySQL star schema (5 facts, 7 dimensions, model tables). Date dimension built with a recursive CTE. 10 load checks. **25 analysis queries**: window functions, cohorts, retention, rolling 7/28-day, MoM/YoY, a recursive outage-streak query, Pareto, break-even. Output in `sql/results/`. |
| **Python analysis** | `python/evlib/`, `python/run_analysis.py`, `python/notebooks/*.ipynb` | Hour-by-hour occupancy replay (unit-tested). Interrupted time series with HAC errors and a placebo test. Within-driver Wilcoxon test. Difference-in-differences. ETS / Poisson GLM / naive forecasts with rolling-origin backtests. K-means segmentation. Poisson outage detection. Unit economics and Monte Carlo scenarios. |
| **Power BI** | `powerbi/EVChargingEconomics.pbip`, `powerbi/build_pbip.py` | 22 tables, 15 relationships, 71 documented DAX measures (time intelligence, what-if parameters, causal estimates, data quality). 6 pages: Executive, Root cause, Operations, Forecast, Action plan, Data quality. Analysis pages use public stations only (336,056 sessions), matching the Python analysis. Dark theme in Montserrat, sidebar navigation, KPI tiles with monthly sparklines, ranked bar charts. |

## Data
| Source | Raw rows | Period |
|---|---:|---|
| [City of Palo Alto: EV charging station usage](https://data.paloalto.gov/datasets/194693/electric-vehicle-charging-station-usage-july-2011-dec-2020/) | 259,415 | Jul 2011 - Dec 2020 |
| [City of Boulder: EV charging station energy consumption](https://open-data.bouldercolorado.gov/api/download/v1/items/95992b3938be4622b07f0b05eba95d4c/csv?layers=0) | 148,136 | Jan 2018 - Nov 2023 |

All rows are real. No synthetic data is used. Numbers the data does not contain (electricity cost,
network fees, maintenance, capex) are labelled assumptions with low/high ranges and sources in
[`data/model/assumptions.csv`](data/model/assumptions.csv). Every scenario carries those ranges
through 10,000 Monte Carlo draws.

## How to run it (Windows)
Requires Python 3.11+, Excel 365 (for the workbook step), MySQL 8 (optional), Power BI Desktop (optional).

```powershell
pip install -r requirements.txt
```
1. Save the two CSV downloads as `data/raw/paloalto_sessions.csv` and `data/raw/boulder_sessions.csv`.
2. Build the station and site registers, then run the reference cleaner:
```powershell
python pipeline/build_registers.py
```
```powershell
python pipeline/clean_reference.py
```
3. Build the Excel workbook and refresh Power Query (about 4 minutes; Excel opens in the background):
```powershell
python excel/build_workbook.py
```
   Then export its data-quality results for the dashboard:
```powershell
python excel/export_dq_tables.py
```
4. Check that Excel and Python agree:
```powershell
python -m pytest tests -q
```
5. Run the analysis and execute the notebooks:
```powershell
python python/run_analysis.py
```
```powershell
python python/make_notebooks.py
```
6. Optional, MySQL: create a login path once (it asks for your password and stores it), then load:
```powershell
mysql_config_editor set --login-path=evproj --host=localhost --user=root --password
```
```powershell
python sql/load_mysql.py
```
7. Optional, Power BI: regenerate the project, copy the `powerbi` folder to a short path such as
   `C:\evpbi` (Windows path-length limit), open the `.pbip`, set the **DataFolder** parameter to this
   repository's `data` folder and refresh. Details in [the guide](docs/powerbi_guide.md).
```powershell
python powerbi/build_pbip.py
```

## What was verified
- `pytest`: 18 tests pass (Excel vs Python reconciliation, occupancy hand-checked cases).
- Excel Reconciliation sheet: 14 of 14 checks PASS.
- MySQL 8.0.46: schema, load, 10 checks PASS, all 25 queries return results.
- Power BI Desktop (May 2026), 12 Dec 2026: full refresh with no errors, all 6 pages render with live
  data. Dashboard figures checked against the Python outputs: Boulder overstay revenue $14,161,
  port-hours freed 4,632, site margins (each city at its own electricity cost), Monte Carlo P50 $12,836,
  DQ totals 407,551 raw / 71,262 removed / 336,289 clean. Screenshots in `reports/screenshots/`.

## Honest limits
- Two cities and Level 2 chargers only. Boulder publishes no prices or driver ids, so pricing
  effects are measured in Palo Alto and transferred to Boulder as a scenario.
- Part of Palo Alto's idle decline was an existing trend (placebo test: −14%). That is why the
  recommendation uses the difference-in-differences estimate, not the raw before/after.
- The 13-month planning forecast extrapolates recent growth and showed a +7% bias in backtests.

## Repository layout
```
data/raw          source CSVs as downloaded
data/reference    station and site registers (conformed master data)
data/clean        Excel export (every raw row + its DQ outcome) and Python reference output
data/model        analysis outputs used by SQL and Power BI
excel/            workbook, Power Query M files, builder script
pipeline/         Python reference cleaner
python/           analysis library, runner, notebooks
sql/              schema, transforms, checks, 25 queries, loader, saved results
powerbi/          PBIP project, generator, theme
reports/          figures and dashboard screenshots
docs/             business case, DQ report, insights, executive summary, model, Power BI guide
tests/            reconciliation and occupancy tests
```
