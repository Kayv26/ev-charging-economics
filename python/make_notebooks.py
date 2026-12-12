"""Generate and execute the analysis notebooks (python/notebooks/*.ipynb).
The notebooks are thin: the logic lives in evlib (tested), the notebooks show the evidence.
Run after run_analysis.py:  python python/make_notebooks.py
"""
from pathlib import Path

import nbformat as nbf
from nbclient import NotebookClient

HERE = Path(__file__).resolve().parent
OUT = HERE / "notebooks"
OUT.mkdir(exist_ok=True)

SETUP = """import sys, json, warnings
from pathlib import Path
sys.path.insert(0, str(Path.cwd().parent))
warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
from IPython.display import Image, display
pd.set_option("display.width", 160); pd.set_option("display.max_columns", 30)
pd.set_option("display.float_format", lambda x: f"{x:,.3f}")
from evlib.load import sessions, stations, sites, MODEL, FIG, FEE_START
s = sessions()"""

NOTEBOOKS = {
    "01_eda_and_data_quality.ipynb": [
        ("md", "# 1. Exploratory analysis and data quality\n"
               "Clean sessions come from the Excel Power Query output (`dq_status = OK`), which is reconciled row by row "
               "against an independent pandas cleaner (`tests/test_reconcile.py`). Public chargers only."),
        ("code", SETUP),
        ("md", "## What survived cleaning, by rule"),
        ("code", "log = pd.read_csv(MODEL.parent / 'clean' / 'dq_log_reference.csv')\nlog"),
        ("md", "## Size and coverage"),
        ("code", "s.groupby('city_code').agg(sessions=('session_id','size'), stations=('station_key','nunique'),\n"
                 "    sites=('site_key','nunique'), first=('start_ts','min'), last=('start_ts','max'),\n"
                 "    kwh=('energy_kwh','sum'), drivers=('user_id','nunique'))"),
        ("md", "## Session shape: plug-in time, charging time, idle time\n"
               "Idle time = plugged in but no longer charging. It is the capacity problem this project studies."),
        ("code", "s.groupby('city_code')[['total_hours','charging_hours','idle_hours','energy_kwh']].describe(percentiles=[.5,.9,.99]).T"),
        ("code", "q = s.assign(idle_gt_2h=s.idle_hours>2, plug_gt_4h=s.total_hours>4, no_charge=s.no_charge==1)\n"
                 "q.groupby('city_code')[['idle_gt_2h','plug_gt_4h','no_charge']].mean()"),
        ("md", "## Arrival pattern by hour (share of sessions)"),
        ("code", "a = s.assign(hour=s.start_ts.dt.hour, weekday=s.start_ts.dt.dayofweek<5)\n"
                 "pd.crosstab(a.hour, [a.city_code, a.weekday], normalize='columns').round(3).T"),
        ("md", "## Occupancy replay (exact, per site-hour)\n"
               "`evlib.occupancy` replays every session to get, for each site and clock hour, the port-hours that existed, "
               "were occupied, were charging, and the hours a site was **full** and **blocked** (full while at least one car "
               "had finished charging). Hand-checked in `tests/test_occupancy.py`."),
        ("code", "h = pd.read_csv(MODEL / 'site_hour.csv.gz', parse_dates=['hour_ts'])\n"
                 "t = h.assign(city=h.site_key.str[:2]).groupby('city')[['available_ph','occupied_ph','charging_ph','full_h','blocked_h']].sum()\n"
                 "t['occupancy'] = t.occupied_ph/t.available_ph; t['idle_share_of_occupied'] = 1-t.charging_ph/t.occupied_ph\n"
                 "t['blocked_share_of_full'] = t.blocked_h/t.full_h; t"),
        ("code", "x = h.assign(hour=h.hour_ts.dt.hour, wd=h.hour_ts.dt.dayofweek<5)\n"
                 "x = x[x.wd].groupby([x.site_key.str[:2].rename('city'),'hour'])[['occupied_ph','available_ph','blocked_h']].sum()\n"
                 "x['occupancy'] = x.occupied_ph/x.available_ph\n"
                 "x.occupancy.unstack(0).loc[7:20]"),
        ("md", "## Anomaly screen: statistical outliers (reported, not deleted)"),
        ("code", "def tukey(v):\n    q1,q3 = v.quantile([.25,.75]); f = q3+1.5*(q3-q1); return pd.Series({'fence':f,'share_above':(v>f).mean(),'max':v.max()})\n"
                 "pd.concat({c: s[s.city_code==c][['energy_kwh','total_hours','idle_hours']].apply(tukey) for c in ['PA','BO']})"),
    ],
    "02_pricing_natural_experiment.ipynb": [
        ("md", "# 2. Did charging for charging work? Palo Alto, August 2017\n"
               "On 1 Aug 2017 Palo Alto started billing $0.23/kWh (confirmed in the data: median fee/kWh = 0.230) and, at most "
               "sites, an overstay fee after 20 minutes. Three designs, from weakest to strongest:\n"
               "1. **Interrupted time series** on a fixed panel of 17 stations (trend + yearly seasonality, Newey-West errors), "
               "with a **placebo** break one year earlier.\n"
               "2. **Within-driver** comparison: the same people, 12 months before vs after.\n"
               "3. **Difference-in-differences**: sites billed for overstay vs the one site that only charged for energy."),
        ("code", SETUP),
        ("code", "display(Image(FIG / '01_pa_fee_its.png'))"),
        ("code", "its = pd.read_csv(MODEL / 'experiment_its.csv')\n"
                 "its[['test','metric','effect_pct','ci_pct_low','ci_pct_high','p_value','pre_12m_mean']]"),
        ("md", "**Reading it.** Sessions per station and idle time drop sharply at the real break. The placebo break shows no "
               "drop in sessions. It does show a smaller idle-time drift, so the idle effect is partly a continuing "
               "trend. Designs 2 and 3 address that."),
        ("code", "from evlib.experiment import within_driver\nfrom scipy import stats\n"
                 "w = within_driver()\nprint(len(w), 'drivers active in both years')\n"
                 "print('mean idle h before %.3f, after %.3f' % (w.idle_pre.mean(), w.idle_post.mean()))\n"
                 "print('share of drivers who idled less:', round((w.idle_post < w.idle_pre).mean(), 3))\n"
                 "stats.wilcoxon(w.idle_post, w.idle_pre)"),
        ("md", "## Overstay billing is site by site"),
        ("code", "ob = pd.read_csv(MODEL / 'overstay_billing.csv')\n"
                 "ob.pivot(index='site_key', columns='year', values='share_billed').round(2)"),
        ("md", "Rinconada Library (PA-S06) never billed overstay, and Mitchell Park (PA-S05) started in Feb 2019. "
               "That gives a control group for the overstay fee specifically."),
        ("code", "display(Image(FIG / '02_pa_did_idle.png'))\n"
                 "pd.read_csv(MODEL / 'experiment_did.csv')"),
        ("md", "**Conclusion.** The energy price alone (control site) cut idle time by about 0.15 h per session. The overstay "
               "fee cut it by about **0.23 h more** (95% CI 0.09-0.37 h, p = 0.002). Energy delivered per session did not "
               "change significantly. The fee changed parking behaviour, not charging need. This estimate drives "
               "scenario S1."),
    ],
    "03_forecast_segments_outages_scenarios.ipynb": [
        ("md", "# 3. Forecast, driver segments, silent outages and scenarios"),
        ("code", SETUP),
        ("md", "## 3.1 Boulder demand forecast\nRolling-origin backtest, 8 folds x 28 days (operations) and 3 folds x 91 days "
               "(planning). The naive benchmark is same-weekday-last-week."),
        ("code", "pd.read_csv(MODEL / 'forecast_scores.csv')"),
        ("code", "display(Image(FIG / '03_bo_forecast.png'))\n"
                 "f = pd.read_csv(MODEL / 'forecast_daily.csv', parse_dates=['date'])\n"
                 "f[f.metric=='sessions'].dropna(subset=['forecast']).set_index('date').resample('QE')[['forecast','p10','p90']].sum()"),
        ("md", "The planning model extrapolates the 2022-23 growth (about +40% a year). Treat the 2024 total as a 'trend continues' "
               "case. The 80% interval only reflects past forecast errors, not a change in trend."),
        ("md", "## 3.2 Driver segments (K-means, k chosen by silhouette)"),
        ("code", "pd.read_csv(MODEL / 'segment_k_selection.csv')"),
        ("code", "display(Image(FIG / '04_segments.png'))\n"
                 "pd.read_csv(MODEL / 'segment_profile.csv').set_index('segment').T"),
        ("md", "Silhouette is modest (about 0.23). Driver behaviour is a continuum, so the segments are a targeting aid, not "
               "natural classes."),
        ("md", "## 3.3 Silent outages\nA station with a usual demand of several sessions a day that records none for days is "
               "probably broken. Flag runs where P(zero sessions) < 1% under Poisson arrivals."),
        ("code", "o = pd.read_csv(MODEL / 'outage.csv', parse_dates=['start','end'])\n"
                 "display(Image(FIG / '05_outages.png'))\n"
                 "o.groupby('city_code').agg(outages=('outage_id','size'), days=('days','sum'), lost_sessions=('lost_sessions','sum'),\n"
                 "    median_days=('days','median'), over_30_days=('days', lambda d: (d>30).sum()))"),
        ("md", "## 3.4 Unit economics and scenarios\nAll non-observed inputs are in `assumptions.csv` with ranges and sources. "
               "Results are P10/P50/P90 over 10,000 Monte Carlo draws."),
        ("code", "pd.read_csv(MODEL / 'assumptions.csv')[['assumption_id','value','low','high','unit','kind']]"),
        ("code", "p = pd.read_csv(MODEL / 'site_pnl.csv')\n"
                 "p[['city_code','site_key','ports','sessions','revenue','energy_cost','operating_margin','occupancy','full_h','blocked_h','breakeven_occupancy']]"),
        ("code", "display(Image(FIG / '06_scenarios.png'))\n"
                 "pd.read_csv(MODEL / 'scenario_results.csv')[['scenario_id','scenario','city_code','p10','p50','p90']]"),
        ("code", "pd.read_csv(MODEL / 'scenario_s1_detail.csv')"),
    ],
}

for name, cells in NOTEBOOKS.items():
    nb = nbf.v4.new_notebook()
    nb.cells = [nbf.v4.new_markdown_cell(c) if k == "md" else nbf.v4.new_code_cell(c) for k, c in cells]
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    NotebookClient(nb, timeout=600, kernel_name="python3", resources={"metadata": {"path": str(OUT)}}).execute()
    nbf.write(nb, OUT / name)
    print("executed", name)
