"""Driver segmentation (Palo Alto, the only city with driver ids).

Window: Aug 2017 - Feb 2020 (paid era, before COVID-19). Drivers with >= 10 sessions.
Features describe *how* a driver uses a public charger, the levers that pricing and policy act on.
K-means on standardised features; k chosen by silhouette over 3..7 with a minimum segment size,
then segments are named from their centroids by fixed rules (no hand labelling).
"""
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from .load import FEE_START, sessions

FEATURES = ["sessions_per_month", "mean_arrival_hour", "weekday_share", "mean_plug_h", "idle_share",
            "mean_kwh", "long_stay_share", "sites_used"]


def driver_features(min_sessions=10) -> pd.DataFrame:
    s = sessions()
    s = s[(s.city_code == "PA") & s.user_id.notna() & (s.start_ts >= FEE_START) & (s.start_ts < "2020-03-01")]
    s = s.assign(arr=s.start_ts.dt.hour + s.start_ts.dt.minute / 60, wd=s.start_ts.dt.dayofweek < 5,
                 month=s.start_ts.dt.to_period("M"))
    g = s.groupby("user_id")
    f = pd.DataFrame({
        "sessions": g.size(),
        "active_months": g.month.nunique(),
        "mean_arrival_hour": g.arr.mean(),
        "weekday_share": g.wd.mean(),
        "mean_plug_h": g.total_hours.mean(),
        "idle_share": g.idle_hours.sum() / g.total_hours.sum(),
        "mean_kwh": g.energy_kwh.mean(),
        "long_stay_share": g.total_hours.apply(lambda x: (x > 4).mean()),
        "sites_used": g.site_key.nunique(),
        "idle_hours_total": g.idle_hours.sum(),
        "plug_hours_total": g.total_hours.sum(),
        "kwh_total": g.energy_kwh.sum(),
        "fees_total": g.fee_usd.sum(),
        "home_zip": g.driver_zip.agg(lambda z: z.mode().iat[0] if z.notna().any() else np.nan),
    })
    f["sessions_per_month"] = f.sessions / f.active_months
    return f[f.sessions >= min_sessions]


def choose_k(X, ks=range(3, 8), min_share=0.05, seed=7):
    res = []
    for k in ks:
        km = KMeans(k, n_init=20, random_state=seed).fit(X)
        share = np.bincount(km.labels_) / len(X)
        res.append({"k": k, "silhouette": silhouette_score(X, km.labels_, sample_size=min(5000, len(X)), random_state=seed),
                    "smallest_share": share.min(), "inertia": km.inertia_})
    r = pd.DataFrame(res)
    ok = r[r.smallest_share >= min_share]
    return r, int(ok.loc[ok.silhouette.idxmax(), "k"])


def name_segment(c: pd.Series, overall: pd.Series) -> str:
    if c.mean_plug_h > overall.mean_plug_h * 1.4 and c.idle_share > overall.idle_share:
        return "All-day parkers"
    if c.mean_arrival_hour < 10.5 and c.weekday_share > 0.85:
        return "Weekday commuters"
    if c.mean_plug_h < overall.mean_plug_h * 0.7:
        return "Quick top-up"
    if c.weekday_share < 0.6 or c.mean_arrival_hour > 15:
        return "Evening and weekend visitors"
    if c.sessions_per_month > overall.sessions_per_month * 1.4:
        return "Frequent regulars"
    return "Occasional daytime users"


def segment(seed=7):
    f = driver_features()
    X = StandardScaler().fit_transform(f[FEATURES].assign(sites_used=np.log1p(f.sites_used),
                                                          sessions_per_month=np.log1p(f.sessions_per_month)))
    diag, k = choose_k(X, seed=seed)
    km = KMeans(k, n_init=20, random_state=seed).fit(X)
    f["cluster"] = km.labels_
    overall = f[FEATURES].median()
    cent = f.groupby("cluster")[FEATURES].median()
    names = {c: name_segment(cent.loc[c], overall) for c in cent.index}
    # make names unique if two clusters land on the same rule
    seen = {}
    for c in sorted(names, key=lambda c: -len(f[f.cluster == c])):
        n = names[c]
        seen[n] = seen.get(n, 0) + 1
        if seen[n] > 1:
            names[c] = f"{n} ({seen[n]})"
    f["segment"] = f.cluster.map(names)
    prof = f.groupby("segment").agg(drivers=("sessions", "size"), sessions=("sessions", "sum"),
                                    **{x: (x, "median") for x in FEATURES},
                                    idle_hours=("idle_hours_total", "sum"), kwh=("kwh_total", "sum"),
                                    fees=("fees_total", "sum"))
    for c in ("drivers", "sessions", "idle_hours", "kwh", "fees"):
        prof[f"{c}_share"] = prof[c] / prof[c].sum()
    return f, prof.sort_values("sessions", ascending=False), diag, k
