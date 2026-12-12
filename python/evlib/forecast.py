"""Daily demand forecast for the Boulder public network (the only city with recent data).

Training window starts 2021-07-01, after COVID-19 restrictions ended, so the model learns
current behaviour rather than the lockdown collapse and rebound.
Models compared on a rolling-origin backtest (8 folds x 28 days, Apr-Nov 2023):
  naive7   same weekday last week (the benchmark any model must beat)
  ets      Holt-Winters, additive damped trend + 7-day seasonality
  glm      Poisson regression: trend + weekday + yearly Fourier terms + US federal holidays
Prediction intervals are empirical: quantiles of backtest errors by horizon week, so they
reflect how wrong the model really was rather than a textbook assumption.
"""
import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from pandas.tseries.holiday import USFederalHolidayCalendar
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from .load import sessions

TRAIN_START = pd.Timestamp("2021-07-01")
HOLIDAYS = USFederalHolidayCalendar().holidays("2018-01-01", "2025-12-31")


def daily_series(city="BO", metric="sessions") -> pd.Series:
    s = sessions()
    s = s[(s.city_code == city) & (s.start_ts >= TRAIN_START)]
    g = s.groupby(s.start_ts.dt.normalize())
    y = g.size() if metric == "sessions" else g.energy_kwh.sum()
    y = y.asfreq("D", fill_value=0).iloc[:-1]           # last day is partial (export cut-off)
    y.index.name = "date"
    return y.astype(float)


def _design(idx: pd.DatetimeIndex, t0: pd.Timestamp) -> pd.DataFrame:
    X = pd.DataFrame(index=idx)
    X["trend"] = (idx - t0).days / 365.25
    for d in range(1, 7):
        X[f"dow{d}"] = (idx.dayofweek == d).astype(float)
    doy = 2 * np.pi * idx.dayofyear / 365.25
    for k in (1, 2, 3):
        X[f"s{k}"], X[f"c{k}"] = np.sin(k * doy), np.cos(k * doy)
    X["holiday"] = idx.isin(HOLIDAYS).astype(float)
    X["xmas_week"] = ((idx.month == 12) & (idx.day >= 24) | (idx.month == 1) & (idx.day <= 1)).astype(float)
    return sm.add_constant(X, has_constant="add")


def fit_predict(model: str, y: pd.Series, horizon: int) -> pd.Series:
    future = pd.date_range(y.index[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
    if model == "naive7":
        last = y.iloc[-7:].values
        return pd.Series(np.resize(last, horizon), index=future)
    if model == "ets":
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            m = ExponentialSmoothing(y.clip(lower=0.1), trend="add", damped_trend=True, seasonal="add",
                                     seasonal_periods=7, initialization_method="estimated").fit()
        return pd.Series(m.forecast(horizon).clip(lower=0).values, index=future)
    if model == "glm":
        t0 = y.index[0]
        m = sm.GLM(y, _design(y.index, t0), family=sm.families.Poisson()).fit(scale="X2")
        return pd.Series(m.predict(_design(future, t0)).values, index=future)
    raise ValueError(model)


def backtest(y: pd.Series, folds=8, horizon=28, models=("naive7", "ets", "glm")) -> pd.DataFrame:
    rows = []
    for f in range(folds, 0, -1):
        cut = len(y) - f * horizon
        train, test = y.iloc[:cut], y.iloc[cut:cut + horizon]
        for m in models:
            p = fit_predict(m, train, horizon).reindex(test.index)
            rows.append(pd.DataFrame({"model": m, "fold": folds - f + 1, "origin": train.index[-1],
                                      "date": test.index, "h": np.arange(1, len(test) + 1),
                                      "actual": test.values, "forecast": p.values}))
    return pd.concat(rows, ignore_index=True)


def score(bt: pd.DataFrame) -> pd.DataFrame:
    e = bt.assign(err=bt.forecast - bt.actual)
    g = e.groupby("model")
    out = pd.DataFrame({"MAE": g.err.apply(lambda x: x.abs().mean()),
                        "RMSE": g.err.apply(lambda x: np.sqrt((x ** 2).mean())),
                        "WAPE": g.apply(lambda d: d.err.abs().sum() / d.actual.sum()),
                        "bias_pct": g.apply(lambda d: d.err.sum() / d.actual.sum())})
    weekly = (e.assign(wk=(e.h - 1) // 7).groupby(["model", "fold", "wk"])[["actual", "forecast"]].sum())
    out["weekly_WAPE"] = weekly.groupby("model").apply(lambda d: (d.forecast - d.actual).abs().sum() / d.actual.sum())
    out["MAE_vs_naive"] = out.MAE / out.loc["naive7", "MAE"] - 1
    return out.sort_values("MAE")


def forecast_with_intervals(y: pd.Series, model: str, bt: pd.DataFrame, end="2024-12-31") -> pd.DataFrame:
    horizon = (pd.Timestamp(end) - y.index[-1]).days
    p = fit_predict(model, y, horizon)
    r = bt[bt.model == model].assign(ratio=lambda d: d.actual / d.forecast.clip(lower=1))
    lo, hi = r.ratio.quantile([0.1, 0.9])
    return pd.DataFrame({"date": p.index, "forecast": p.values, "p10": p.values * lo, "p90": p.values * hi})
