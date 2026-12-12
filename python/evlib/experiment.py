"""Did Palo Alto's August 2017 fee change charging behaviour? (interrupted time series)

Design
  * weekly Palo Alto series, Aug 2015 - Feb 2020 (stops before COVID-19 lockdowns)
  * model: y_t = a + b*trend + c*post + d*post*trend_since + Fourier(52 weeks, K=3) + e_t
  * Newey-West (HAC, 8 lags) standard errors because weekly errors are autocorrelated
  * placebo: the same model with a fake break on 2016-08-01 (one year early) must show no jump
  * within-driver check: drivers active in both the 12 months before and after compare with
    themselves, which removes 'different people started using the chargers'
Only the 17 stations already operating before Aug 2015 are used (a fixed panel), so stations
opening during the window do not masquerade as a fee effect.
"""
import numpy as np
import pandas as pd
import statsmodels.api as sm

from .load import FEE_START, sessions

START, END = pd.Timestamp("2015-08-01"), pd.Timestamp("2020-03-01")


def weekly_panel(break_date=FEE_START) -> pd.DataFrame:
    s = sessions()
    s = s[s.city_code == "PA"]
    first = s.groupby("station_key").start_ts.min()
    old = first[first < START].index                                       # fixed panel of stations
    s = s[(s.start_ts >= START) & (s.start_ts < END)]
    s = s[s.station_key.isin(old)]
    s = s.assign(week=s.start_ts.dt.to_period("W-SUN").dt.start_time)
    w = s.groupby("week").agg(sessions=("session_id", "size"), kwh=("energy_kwh", "sum"),
                              idle_h=("idle_hours", "mean"), plug_h=("total_hours", "mean"),
                              long_idle=("idle_hours", lambda x: (x > 2).mean()),
                              drivers=("user_id", "nunique"), stations=("station_key", "nunique"))
    w["sessions_per_station"] = w.sessions / w.stations
    w = w.iloc[1:-1]                                                       # drop partial edge weeks
    return w


def its(series: pd.Series, break_date=FEE_START, K=3, log=False):
    y = np.log(series) if log else series
    n = np.arange(len(y))
    t_years = n / 52.0
    post = (y.index >= break_date).astype(float)
    since = np.where(post == 1, t_years - t_years[post.argmax()], 0.0)
    X = pd.DataFrame({"trend": t_years, "post": post, "post_trend": since}, index=y.index)
    woy = 2 * np.pi * y.index.isocalendar().week.values.astype(float) / 52.18
    for k in range(1, K + 1):
        X[f"s{k}"], X[f"c{k}"] = np.sin(k * woy), np.cos(k * woy)
    m = sm.OLS(y, sm.add_constant(X)).fit(cov_type="HAC", cov_kwds={"maxlags": 8})
    return m


def summary(log_vars=("sessions_per_station", "kwh"), break_date=FEE_START) -> pd.DataFrame:
    w = weekly_panel(break_date)
    rows = []
    for var in ["sessions_per_station", "idle_h", "long_idle", "plug_h", "drivers"]:
        log = var in log_vars or var == "drivers"
        m = its(w[var], break_date, log=log)
        b, lo, hi = m.params["post"], *m.conf_int().loc["post"]
        pre_mean = w.loc[w.index < break_date, var].tail(52).mean()
        rows.append({"metric": var, "effect": b, "ci_low": lo, "ci_high": hi, "p_value": m.pvalues["post"],
                     "scale": "log (x100 = %)" if log else "level", "pre_12m_mean": pre_mean,
                     "effect_pct": (np.exp(b) - 1) if log else b / pre_mean,
                     "ci_pct_low": (np.exp(lo) - 1) if log else lo / pre_mean,
                     "ci_pct_high": (np.exp(hi) - 1) if log else hi / pre_mean})
    return pd.DataFrame(rows)


def within_driver() -> pd.DataFrame:
    s = sessions()
    s = s[(s.city_code == "PA") & s.user_id.notna()]
    pre = s[(s.start_ts >= FEE_START - pd.DateOffset(years=1)) & (s.start_ts < FEE_START)]
    post = s[(s.start_ts >= FEE_START) & (s.start_ts < FEE_START + pd.DateOffset(years=1))]
    a = pre.groupby("user_id").agg(n_pre=("session_id", "size"), idle_pre=("idle_hours", "mean"),
                                   kwh_pre=("energy_kwh", "mean"))
    b = post.groupby("user_id").agg(n_post=("session_id", "size"), idle_post=("idle_hours", "mean"),
                                    kwh_post=("energy_kwh", "mean"))
    both = a.join(b, how="inner")
    both = both[(both.n_pre >= 3) & (both.n_post >= 3)]
    return both


CONTROL_SITE = "PA-S06"     # Rinconada Library: energy fee from Aug 2017 but never billed for overstay


def overstay_billing(min_overstay_h=1.0) -> pd.DataFrame:
    """Share of long-overstay sessions that were billed more than the energy price, by site and year."""
    s = sessions()
    p = s[(s.city_code == "PA") & (s.start_ts >= FEE_START) & (s.energy_kwh > 0)].copy()
    p["overstay_h"] = (p.idle_hours - 20 / 60).clip(lower=0)
    p["non_energy_usd"] = p.fee_usd - 0.23 * p.energy_kwh
    q = p[p.overstay_h > min_overstay_h]
    return (q.groupby(["site_key", q.start_ts.dt.year.rename("year")])
             .apply(lambda g: pd.Series({"long_overstay_sessions": len(g),
                                         "share_billed": (g.non_energy_usd > 0.5).mean(),
                                         "usd_per_overstay_hour": g.non_energy_usd.sum() / g.overstay_h.sum()}))
             .reset_index())


def did_weekly(var="idle_hours", window_years=1):
    """Difference-in-differences: sites with energy fee + overstay fee vs the energy-fee-only site.
    Estimated as an interrupted time series on the weekly treated-minus-control gap (HAC errors)."""
    s = sessions()
    p = s[(s.city_code == "PA") & (s.start_ts >= FEE_START - pd.DateOffset(years=window_years))
          & (s.start_ts < FEE_START + pd.DateOffset(years=window_years))].copy()
    p["group"] = np.where(p.site_key == CONTROL_SITE, "energy_fee_only", "energy_plus_overstay")
    p["week"] = p.start_ts.dt.to_period("W-SUN").dt.start_time
    w = p.pivot_table(index="week", columns="group", values=var, aggfunc="mean").iloc[1:-1].dropna()
    gap = w["energy_plus_overstay"] - w["energy_fee_only"]
    X = pd.DataFrame({"post": (gap.index >= FEE_START).astype(float)}, index=gap.index)
    m = sm.OLS(gap, sm.add_constant(X)).fit(cov_type="HAC", cov_kwds={"maxlags": 8})
    pre, post = w[w.index < FEE_START].mean(), w[w.index >= FEE_START].mean()
    return {"metric": var, "control_change": post["energy_fee_only"] - pre["energy_fee_only"],
            "treated_change": post["energy_plus_overstay"] - pre["energy_plus_overstay"],
            "did": m.params["post"], "ci_low": m.conf_int().loc["post", 0], "ci_high": m.conf_int().loc["post", 1],
            "p_value": m.pvalues["post"], "pre_treated_mean": pre["energy_plus_overstay"], "weeks": len(gap)}
