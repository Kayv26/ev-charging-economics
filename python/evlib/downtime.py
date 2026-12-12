"""Silent-outage detection: chargers that stop being used when they normally are busy.

For each station, expected sessions on a day = trailing 28-day mean of its daily sessions
(computed only from days before, so the test never sees the outage itself).
A run of consecutive zero-session days is flagged when P(no sessions | expected) < 1%,
i.e. sum(expected over the run) >= ln(100) = 4.6, under a Poisson arrival assumption.
Excluded: runs that touch the station's first or last day (installation/removal), COVID-19
closures (16 Mar - 30 Jun 2020), and days on which the whole city recorded nothing (export gaps).
Lost demand = pre-outage daily baseline x outage days.
"""
import numpy as np
import pandas as pd

from .load import sessions

COVID = (pd.Timestamp("2020-03-16"), pd.Timestamp("2020-06-30"))
THRESH = np.log(100)


def station_daily() -> pd.DataFrame:
    s = sessions()
    s = s.assign(date=s.start_ts.dt.normalize())
    d = s.groupby(["station_key", "date"]).agg(n=("session_id", "size"), kwh=("energy_kwh", "sum")).reset_index()
    frames = []
    for k, g in d.groupby("station_key"):
        idx = pd.date_range(g.date.min(), g.date.max(), freq="D")
        frames.append(g.drop(columns="station_key").set_index("date").reindex(idx, fill_value=0).assign(station_key=k)
                      .rename_axis("date").reset_index())
    out = pd.concat(frames, ignore_index=True)
    out["city_code"] = out.station_key.str[:2]
    city_day = s.groupby([s.station_key.str[:2].rename("city_code"), "date"]).size().rename("city_n")
    out = out.merge(city_day.reset_index(), on=["city_code", "date"], how="left").fillna({"city_n": 0})
    return out


def detect(min_expected=THRESH) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = station_daily().sort_values(["station_key", "date"])
    g = d.groupby("station_key")
    d["expected"] = g.n.transform(lambda x: x.shift(1).rolling(28, min_periods=21).mean())
    d["exp_kwh_per_session"] = g.kwh.transform(lambda x: x.shift(1).rolling(90, min_periods=30).sum()) / \
        g.n.transform(lambda x: x.shift(1).rolling(90, min_periods=30).sum())
    d["zero"] = d.n == 0
    d["run_id"] = (d.zero != g.zero.shift()).cumsum()
    runs = (d[d.zero].groupby(["station_key", "run_id"])
            .agg(city_code=("city_code", "first"), start=("date", "min"), end=("date", "max"), days=("date", "size"),
                 baseline=("expected", "first"), kwh_per_session=("exp_kwh_per_session", "first"),
                 city_dark_days=("city_n", lambda x: (x == 0).sum()))
            .reset_index())
    first_last = d.groupby("station_key").date.agg(["min", "max"])
    runs = runs.join(first_last, on="station_key")
    # the baseline is frozen at its pre-outage level: the trailing mean would otherwise fall
    # as the outage's own zero days enter the window and understate long outages
    runs["lost_sessions"] = runs.baseline * runs.days
    keep = ((runs.lost_sessions >= min_expected) & (runs.start > runs["min"]) & (runs.end < runs["max"])
            & ~((runs.start <= COVID[1]) & (runs.end >= COVID[0])) & (runs.city_dark_days == 0))
    out = runs[keep].drop(columns=["min", "max", "run_id", "city_dark_days"]).copy()
    out["lost_kwh"] = out.lost_sessions * out.kwh_per_session
    out["p_value"] = np.exp(-out.lost_sessions)
    out = out.sort_values("lost_sessions", ascending=False).reset_index(drop=True)
    out.insert(0, "outage_id", [f"OUT-{i + 1:04d}" for i in range(len(out))])
    return out, d
