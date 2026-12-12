"""Run every analysis and write the model tables (data/model/*.csv) used by SQL and Power BI,
plus the report figures (reports/figures/*.png). Takes about a minute.
Run:  python python/run_analysis.py
"""
import json
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import numpy as np
import pandas as pd

from evlib import economics as eco
from evlib.downtime import detect
from evlib.experiment import CONTROL_SITE, did_weekly, overstay_billing, summary, weekly_panel, within_driver
from evlib.forecast import backtest, daily_series, forecast_with_intervals, score
from evlib.load import FEE_START, FIG, MODEL, sessions
from evlib.occupancy import all_site_hours
from evlib.segments import segment

warnings.filterwarnings("ignore")
MODEL.mkdir(parents=True, exist_ok=True)
FIG.mkdir(parents=True, exist_ok=True)

# one fixed colour per entity, never reassigned (colour-blind-safe blue/orange pair + neutrals)
CITY = {"PA": "#2E6DB4", "BO": "#D9731A"}
CITY_NAME = {"PA": "Palo Alto", "BO": "Boulder"}
INK, MUTED, GRID = "#1F2933", "#6B7280", "#E5E7EB"
plt.rcParams.update({"font.family": "Segoe UI", "font.size": 9, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID,
                     "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.titleweight": "bold", "axes.titlesize": 10, "axes.titlelocation": "left",
                     "lines.linewidth": 1.6, "figure.dpi": 150, "savefig.bbox": "tight"})
facts = {}


def save(fig, name):
    fig.savefig(FIG / name)
    plt.close(fig)


# 1 occupancy replay -------------------------------------------------------------------
h = all_site_hours()
h.to_csv(MODEL / "site_hour.csv.gz", index=False, float_format="%.4f")
g = h.assign(city=h.site_key.str[:2]).groupby("city")[["available_ph", "occupied_ph", "charging_ph", "full_h", "blocked_h"]].sum()
facts["occupancy"] = {c: {"occupancy": r.occupied_ph / r.available_ph, "idle_share_of_occupied": 1 - r.charging_ph / r.occupied_ph,
                          "blocked_share_of_full": r.blocked_h / r.full_h} for c, r in g.iterrows()}

# 2 pricing natural experiment ---------------------------------------------------------
its = summary().assign(test="fee_introduction_2017-08-01")
placebo = summary(break_date=pd.Timestamp("2016-08-01")).assign(test="placebo_2016-08-01")
did = pd.DataFrame([did_weekly(v) for v in ("idle_hours", "total_hours", "energy_kwh")]).assign(test="did_overstay_vs_energy_only")
pd.concat([its, placebo], ignore_index=True).to_csv(MODEL / "experiment_its.csv", index=False)
did.to_csv(MODEL / "experiment_did.csv", index=False)
overstay_billing().to_csv(MODEL / "overstay_billing.csv", index=False)
wd = within_driver()
facts["within_driver"] = {"drivers": len(wd), "idle_pre": wd.idle_pre.mean(), "idle_post": wd.idle_post.mean(),
                          "share_reduced": float((wd.idle_post < wd.idle_pre).mean())}
w = weekly_panel()
w.to_csv(MODEL / "pa_weekly_panel.csv")
fig, ax = plt.subplots(1, 2, figsize=(10, 3.2))
for a_, col, ttl in ((ax[0], "sessions_per_station", "Sessions per station per week"),
                     (ax[1], "idle_h", "Mean idle hours per session")):
    a_.plot(w.index, w[col], color=CITY["PA"], lw=0.8, alpha=0.6)
    a_.plot(w.index, w[col].rolling(8, center=True).mean(), color=INK, lw=1.8)
    a_.axvline(FEE_START, color=MUTED, ls="--", lw=1)
    a_.text(FEE_START, a_.get_ylim()[1] * 0.97, "  fee starts Aug 2017", color=MUTED, va="top")
    a_.set_title(ttl)
fig.suptitle("Palo Alto, fixed panel of 17 stations open since Aug 2015 (weekly; dark line = 8-week average)", x=0.01, y=1.02,
             ha="left", color=MUTED, fontsize=9)
save(fig, "01_pa_fee_its.png")

s = sessions()
p = s[(s.city_code == "PA") & (s.start_ts >= FEE_START - pd.DateOffset(years=1)) & (s.start_ts < FEE_START + pd.DateOffset(years=1))]
p = p.assign(group=np.where(p.site_key == CONTROL_SITE, "Energy fee only", "Energy + overstay fee"),
             month=p.start_ts.dt.to_period("M").dt.start_time)
m = p.pivot_table(index="month", columns="group", values="idle_hours", aggfunc="mean")
fig, ax = plt.subplots(figsize=(7.5, 3.2))
for col, c in (("Energy + overstay fee", CITY["PA"]), ("Energy fee only", MUTED)):
    ax.plot(m.index, m[col], color=c, marker="o", ms=3)
    ax.text(m.index[-1], m[col].iloc[-1], "  " + col, color=c, va="center")
ax.axvline(FEE_START, color=MUTED, ls="--", lw=1)
ax.set_title("Idle hours per session, Palo Alto, 12 months either side of the fee")
ax.set_ylabel("hours")
save(fig, "02_pa_did_idle.png")

# 3 forecast -----------------------------------------------------------------------------
fc_rows, scores = [], []
for metric in ("sessions", "kwh"):
    y = daily_series(metric=metric)
    bt = backtest(y)
    sc = score(bt).assign(metric=metric, horizon_days=28)
    bt_long = backtest(y, folds=3, horizon=91)
    sc_long = score(bt_long).assign(metric=metric, horizon_days=91)
    scores += [sc.reset_index(), sc_long.reset_index()]
    # the 13-month planning forecast uses the model that wins the 91-day backtest (it must carry
    # yearly seasonality); the 4-week winner is the operational model
    if metric == "sessions":
        best = sc_long.index[0]
        f = forecast_with_intervals(y, best, bt_long).assign(metric=metric, model=best)
        f_sessions = f
    else:
        # kWh plan = sessions plan x trailing-12-month kWh per session, so the two plans agree
        # (the 91-day backtest cannot separate ETS and GLM for kWh: MAE 115 vs 117)
        per_session = y.iloc[-365:].sum() / daily_series(metric="sessions").iloc[-365:].sum()
        f = f_sessions.assign(forecast=f_sessions.forecast * per_session, p10=f_sessions.p10 * per_session,
                              p90=f_sessions.p90 * per_session, metric=metric, model="sessions_x_kwh")
        facts["kwh_per_session_trailing_12m"] = per_session
    hist = pd.DataFrame({"date": y.index, "actual": y.values, "metric": metric})
    fc_rows += [hist, f]
    bt.assign(metric=metric).to_csv(MODEL / f"forecast_backtest_{metric}.csv", index=False)
fc = pd.concat(fc_rows, ignore_index=True)
fc.to_csv(MODEL / "forecast_daily.csv", index=False)
pd.concat(scores, ignore_index=True).to_csv(MODEL / "forecast_scores.csv", index=False)
d = fc[fc.metric == "sessions"]
wk = d.set_index("date").resample("W")[["actual", "forecast", "p10", "p90"]].sum(min_count=7)
fig, ax = plt.subplots(figsize=(9, 3.2))
ax.plot(wk.index, wk.actual, color=CITY["BO"], label="actual")
ax.plot(wk.index, wk.forecast, color=INK, ls="--", label="forecast")
ax.fill_between(wk.index, wk.p10, wk.p90, color=CITY["BO"], alpha=0.15, lw=0, label="80% interval")
ax.set_title("Boulder public network: weekly sessions, actual and forecast to Dec 2024")
ax.legend(frameon=False, loc="upper left")
save(fig, "03_bo_forecast.png")

# 4 segments ------------------------------------------------------------------------------
f, prof, diag, k = segment()
f.reset_index().to_csv(MODEL / "driver_segment.csv", index=False)
prof.reset_index().to_csv(MODEL / "segment_profile.csv", index=False)
diag.to_csv(MODEL / "segment_k_selection.csv", index=False)
fig, ax = plt.subplots(figsize=(7, 2.8))
yy = np.arange(len(prof))
ax.barh(yy + 0.2, prof.drivers_share, height=0.36, color=MUTED, label="share of drivers")
ax.barh(yy - 0.2, prof.idle_hours_share, height=0.36, color=CITY["PA"], label="share of idle hours")
ax.set_yticks(yy, prof.index)
ax.invert_yaxis()
ax.xaxis.set_major_formatter(mtick.PercentFormatter(1))
ax.legend(frameon=False, loc="lower right")
ax.set_title("Palo Alto drivers with 10+ sessions, Aug 2017 - Feb 2020")
save(fig, "04_segments.png")

# 5 outages -------------------------------------------------------------------------------
o, daily = detect()
o.to_csv(MODEL / "outage.csv", index=False)
yr = o.groupby([o.start.dt.year.rename("year"), "city_code"]).lost_sessions.sum().unstack()
fig, ax = plt.subplots(figsize=(7, 2.8))
for c in ("PA", "BO"):
    last = yr[c].dropna()
    ax.plot(last.index, last.values, color=CITY[c], marker="o", ms=3)
    ax.text(last.index[-1], last.iloc[-1], "  " + CITY_NAME[c], color=CITY[c], va="center")
ax.set_title("Sessions lost to silent outages per year (estimated)")
save(fig, "05_outages.png")

# 6 economics and scenarios -----------------------------------------------------------------
eco.A.to_csv(MODEL / "assumptions.csv", index=False)
pnl = pd.concat([eco.site_pnl("PA"), eco.site_pnl("BO")], ignore_index=True)
pnl.to_csv(MODEL / "site_pnl.csv", index=False)
s1, s1q, _ = eco.scenario_idle_fee_boulder()
s2 = eco.scenario_outage_sla()
s3 = eco.scenario_ports()
rows = [{"scenario_id": "S1", "scenario": "Boulder adds a $2/h overstay fee", "city_code": "BO",
         "metric": "annual net USD", "p10": s1q[0.1], "p50": s1q[0.5], "p90": s1q[0.9],
         "detail": json.dumps({k: round(float(v), 3) for k, v in s1["central"].items()})}]
for c, r in s2.iterrows():
    rows.append({"scenario_id": "S2", "scenario": "Fix silent outages within 48 h", "city_code": c,
                 "metric": "annual net USD", "p10": r.value_p10, "p50": r.value_p50, "p90": r.value_p90,
                 "detail": json.dumps({k: round(float(r[k]), 1) for k in ("outages", "outage_days", "recovered_sessions", "recovered_kwh")})})
for _, r in s3.iterrows():
    rows.append({"scenario_id": "S3", "scenario": f"{r.action} at {r.site_key}", "city_code": r.city_code,
                 "metric": "annual net USD", "p10": r.net_p10, "p50": r.net_p50, "p90": r.net_p90,
                 "detail": json.dumps({"full_hours": round(float(r.full_hours), 1), "turned_away_est": round(float(r.turned_away_est), 1),
                                       "prob_positive": round(float(r.prob_positive), 3)})})
sc = pd.DataFrame(rows)
sc.to_csv(MODEL / "scenario_results.csv", index=False)
pd.DataFrame(s1).T.reset_index(names="case").to_csv(MODEL / "scenario_s1_detail.csv", index=False)

fig, ax = plt.subplots(figsize=(8, 0.42 * len(sc) + 0.8))
yy = np.arange(len(sc))
cols = [CITY[c] for c in sc.city_code]
ax.hlines(yy, sc.p10, sc.p90, color=cols, lw=5, alpha=0.35)
ax.scatter(sc.p50, yy, color=cols, s=24, zorder=3)
ax.axvline(0, color=INK, lw=0.8)
ax.set_yticks(yy, [f"{a}  {b} ({CITY_NAME[c]})" for a, b, c in zip(sc.scenario_id, sc.scenario, sc.city_code)])
ax.invert_yaxis()
ax.xaxis.set_major_formatter(mtick.StrMethodFormatter("${x:,.0f}"))
ax.set_title("Annual net impact: P10-P90 range (bar) and P50 (dot)")
save(fig, "06_scenarios.png")

facts["scenarios"] = sc[["scenario_id", "scenario", "city_code", "p10", "p50", "p90"]].to_dict("records")
facts["pnl_pa_total"] = pnl[pnl.city_code == "PA"][["revenue", "energy_cost", "network_fees", "maintenance", "operating_margin"]].sum().to_dict()
(MODEL / "facts.json").write_text(json.dumps(facts, indent=2, default=float))
print("model tables:", sorted(x.name for x in MODEL.glob("*")))
print("figures:", sorted(x.name for x in FIG.glob("*.png")))
