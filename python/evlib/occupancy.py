"""Exact port-occupancy replay.

For every site the sessions are turned into a timeline of events. Between two consecutive
events the number of occupied ports (O), charging ports (C) and available ports (P) is constant,
so each piece can be integrated exactly and split across clock hours.

Assumptions (stated in the report):
  * a car charges from the moment it plugs in until charging_hours later, then sits idle
    (true for Level 2 sessions without scheduled/managed charging);
  * a station's ports are available from its first session to its last session in the data.

Outputs per site-hour:
  available_ph   port-hours that existed
  occupied_ph    port-hours with a car plugged in
  charging_ph    port-hours delivering energy
  full_h         hours in which every port at the site was occupied (a new driver is turned away)
  blocked_h      hours in which the site was full AND at least one plugged-in car had finished
                 charging: capacity lost to idle cars, the operational cost this project studies
"""
import numpy as np
import pandas as pd

from .load import sessions, stations

H = np.timedelta64(1, "h")


def _site_events(s: pd.DataFrame, st: pd.DataFrame) -> pd.DataFrame:
    ev = [
        pd.DataFrame({"t": s.start_ts, "dO": 1, "dC": 1, "dP": 0}),
        pd.DataFrame({"t": s.charge_end_ts, "dO": 0, "dC": -1, "dP": 0}),
        pd.DataFrame({"t": s.end_ts, "dO": -1, "dC": 0, "dP": 0}),
    ]
    act = s.groupby("station_key").agg(first=("start_ts", "min"), last=("end_ts", "max")).join(
        st.set_index("station_key").ports)
    ev += [pd.DataFrame({"t": act["first"], "dO": 0, "dC": 0, "dP": act.ports}),
           pd.DataFrame({"t": act["last"], "dO": 0, "dC": 0, "dP": -act.ports})]
    e = pd.concat(ev, ignore_index=True).groupby("t", sort=True)[["dO", "dC", "dP"]].sum().reset_index()
    return e


def site_hours(site_key: str, s: pd.DataFrame, st: pd.DataFrame) -> pd.DataFrame:
    e = _site_events(s, st)
    O, C, P = e.dO.cumsum().values, e.dC.cumsum().values, e.dP.cumsum().values
    t = e.t.values
    t0, t1 = t[:-1], t[1:]
    O, C, P = O[:-1], np.maximum(C[:-1], 0), P[:-1]
    O = np.minimum(O, np.maximum(P, O))      # never more cars than recorded (overlap glitches kept)
    full = (O >= P) & (P > 0)
    blocked = full & ((O - C) >= 1)
    keep = t1 > t0
    t0, t1, O, C, P, full, blocked = (a[keep] for a in (t0, t1, O, C, P, full, blocked))
    # split pieces at hour boundaries
    h0 = t0.astype("datetime64[h]")
    nh = ((t1 - np.timedelta64(1, "ns")).astype("datetime64[h]") - h0).astype(int) + 1
    idx = np.repeat(np.arange(len(t0)), nh)
    k = np.arange(len(idx)) - np.repeat(np.cumsum(nh) - nh, nh)
    hour = h0[idx] + k * H
    a = np.maximum(t0[idx], hour)
    b = np.minimum(t1[idx], hour + H)
    dur = (b - a) / H
    df = pd.DataFrame({"hour_ts": hour, "available_ph": P[idx] * dur, "occupied_ph": O[idx] * dur,
                       "charging_ph": C[idx] * dur, "full_h": full[idx] * dur, "blocked_h": blocked[idx] * dur})
    out = df.groupby("hour_ts").sum().reset_index()
    out = out[out.available_ph > 0]
    out.insert(0, "site_key", site_key)
    return out


def all_site_hours() -> pd.DataFrame:
    s, st = sessions(), stations()
    s = s.merge(st[["station_key"]], on="station_key")
    return pd.concat([site_hours(k, g, st) for k, g in s.groupby("site_key")], ignore_index=True)
