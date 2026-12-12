"""Unit economics and what-if scenarios.

Every number that is not measured in the session data is an *assumption* with a low/high range
and a source in ASSUMPTIONS. Scenario results are reported as P10/P50/P90 from a Monte Carlo over
those ranges (triangular distributions), so the uncertainty travels with the answer.
Reference years: Palo Alto calendar 2019 (last full paid year before COVID-19);
Boulder Dec 2022 - Nov 2023 (last 12 months published).
"""
import numpy as np
import pandas as pd

from .downtime import detect
from .experiment import did_weekly
from .load import sessions, stations
from .occupancy import site_hours

REF = {"PA": (pd.Timestamp("2019-01-01"), pd.Timestamp("2020-01-01")),
       "BO": (pd.Timestamp("2022-12-01"), pd.Timestamp("2023-12-01"))}

A = pd.DataFrame([
    # id, value, low, high, unit, kind, source
    ("pa_price_kwh", 0.23, 0.23, 0.23, "USD/kWh", "observed", "Median billed fee/kWh in the data from Aug 2017; matches the city's 2017 announcement"),
    ("overstay_fee_h", 2.00, 2.00, 2.00, "USD/h", "published", "City of Palo Alto 2017: $2/h after a 20-minute grace period"),
    ("overstay_grace_h", 1 / 3, 1 / 3, 1 / 3, "h", "published", "Same announcement: 20-minute grace period"),
    ("overstay_billed_share", 0.95, 0.60, 1.00, "share", "observed", "Share of >1 h overstays billed above the energy price: 0.94-0.99 at strict sites, 0.55-0.68 at lenient ones"),
    ("pa_energy_cost_kwh", 0.20, 0.15, 0.25, "USD/kWh", "assumption", "No 2019 tariff source found. High end = CPAU E-2 small commercial 2024 summer (0.149 commodity + 0.097 distribution + 0.005 public benefits); central/low assume lower 2019 and winter rates"),
    ("bo_energy_cost_kwh", 0.12, 0.10, 0.15, "USD/kWh", "assumption", "Xcel Energy Colorado commercial average (secondary source, undated); wide range on purpose"),
    ("network_fee_port_yr", 264, 200, 330, "USD/port/yr", "assumption", "ChargePoint Commercial Cloud plan, State of Iowa contract price list (5-yr $1,319/port, 2020)"),
    ("maintenance_port_yr", 400, 300, 550, "USD/port/yr", "assumption", "Industry estimates of $600-800/port/yr including network fees, minus the network fee"),
    ("port_capex", 8000, 5000, 15000, "USD/port", "assumption", "Installed Level 2 port incl. electrical work; varies widely by site - replace with vendor quotes"),
    ("capex_life_yr", 10, 8, 12, "years", "assumption", "Typical depreciation life for Level 2 equipment"),
    ("bo_tariff_first2h", 1.00, 1.00, 1.00, "USD/h", "published", "City of Boulder current Level 2 rate: $1/h for the first 2 h"),
    ("bo_tariff_after2h", 2.50, 2.50, 2.50, "USD/h", "published", "City of Boulder current Level 2 rate: $2.50/h after 2 h"),
    ("capture_share", 0.70, 0.40, 0.90, "share", "assumption", "Share of drivers turned away at a full site that an added port would serve"),
    ("sla_days", 2, 2, 2, "days", "policy", "Proposed repair SLA: outage fixed within 48 h of detection"),
], columns=["assumption_id", "value", "low", "high", "unit", "kind", "source"])


def a(name):
    return float(A.set_index("assumption_id").loc[name, "value"])


def draw(name, n, rng):
    r = A.set_index("assumption_id").loc[name]
    if r.low == r.high:
        return np.full(n, r.value)
    return rng.triangular(r.low, r.value, r.high, n)


def ref_sessions(city):
    s = sessions()
    lo, hi = REF[city]
    return s[(s.city_code == city) & (s.start_ts >= lo) & (s.start_ts < hi)].copy()


def occupancy(city, s=None):
    s = ref_sessions(city) if s is None else s
    st = stations()
    return pd.concat([site_hours(k, g, st) for k, g in s.groupby("site_key")], ignore_index=True)


def arrival_rate(s, h):
    """Arrivals per hour at each site when it is not full (daytime 08-20), used to price full hours."""
    hh = h[(h.hour_ts.dt.hour >= 8) & (h.hour_ts.dt.hour < 20)]
    open_h = (hh.assign(open_h=1 - hh.full_h).groupby("site_key").open_h.sum())
    arr = s[(s.start_ts.dt.hour >= 8) & (s.start_ts.dt.hour < 20)].groupby("site_key").size()
    return (arr / open_h).rename("arrivals_per_open_hour")


def site_pnl(city="PA") -> pd.DataFrame:
    s, h = ref_sessions(city), occupancy(city)
    st = stations()
    ports = st[st.station_key.isin(s.station_key.unique())].groupby("site_key").ports.sum()
    occ = h.groupby("site_key")[["available_ph", "occupied_ph", "charging_ph", "full_h", "blocked_h"]].sum()
    g = s.groupby("site_key").agg(sessions=("session_id", "size"), kwh=("energy_kwh", "sum"),
                                  revenue=("fee_usd", "sum"), idle_h=("idle_hours", "sum"))
    p = g.join(occ).join(ports)
    if city == "BO":   # no fee data: revenue at the city's published hourly tariff (assumption)
        hrs = s.total_hours
        s["rev"] = hrs.clip(upper=2) * a("bo_tariff_first2h") + (hrs - 2).clip(lower=0) * a("bo_tariff_after2h")
        p["revenue"] = s.groupby("site_key").rev.sum()
    cost_kwh = a("pa_energy_cost_kwh") if city == "PA" else a("bo_energy_cost_kwh")
    p["energy_cost"] = p.kwh * cost_kwh
    p["network_fees"] = p.ports * a("network_fee_port_yr")
    p["maintenance"] = p.ports * a("maintenance_port_yr")
    p["operating_margin"] = p.revenue - p.energy_cost - p.network_fees - p.maintenance
    p["margin_per_port"] = p.operating_margin / p.ports
    p["occupancy"] = p.occupied_ph / p.available_ph
    p["charging_utilisation"] = p.charging_ph / p.available_ph
    p["idle_share_of_occupied"] = 1 - p.charging_ph / p.occupied_ph
    p["blocked_share_of_full"] = p.blocked_h / p.full_h.replace(0, np.nan)
    # contribution per occupied port-hour -> occupancy needed to cover fixed costs
    contrib = (p.revenue - p.energy_cost) / p.occupied_ph
    p["contribution_per_occupied_h"] = contrib
    p["breakeven_occupancy"] = ((p.network_fees + p.maintenance) / contrib.where(contrib > 0) / p.available_ph)
    p.insert(0, "city_code", city)
    return p.reset_index()


# ---------------------------------------------------------------- scenarios
def scenario_idle_fee_boulder(n=10_000, seed=1):
    """S1 Boulder adds Palo Alto's overstay fee. Behaviour change comes from the Palo Alto
    difference-in-differences (idle time per session, overstay fee vs energy-fee-only site)."""
    did = did_weekly("idle_hours")
    rel = did["did"] / did["pre_treated_mean"]                           # relative idle change
    rel_lo, rel_hi = did["ci_low"] / did["pre_treated_mean"], did["ci_high"] / did["pre_treated_mean"]
    s = ref_sessions("BO")
    base = occupancy("BO", s)

    def with_idle_change(r):
        t = s.copy()
        t["idle_hours"] = t.idle_hours * (1 + r)
        t["total_hours"] = t.charging_hours + t.idle_hours
        t["end_ts"] = t.start_ts + pd.to_timedelta((t.total_hours * 3600).round(), unit="s")
        return t

    lam = arrival_rate(s, base)
    kwh_per_session = s.energy_kwh.mean()
    out = {}
    for label, r in (("central", rel), ("low_effect", rel_hi), ("high_effect", rel_lo)):
        t = with_idle_change(r)
        h = occupancy("BO", t)
        d_full = base.groupby("site_key").full_h.sum() - h.groupby("site_key").full_h.sum()
        served = (d_full * lam).sum()
        overstay_h = (t.idle_hours - a("overstay_grace_h")).clip(lower=0).sum()
        out[label] = {"idle_change_pct": r, "full_hours_avoided": d_full.sum(),
                      "blocked_hours_before": base.blocked_h.sum(), "blocked_hours_after": h.blocked_h.sum(),
                      "port_hours_freed": (s.idle_hours.sum() - t.idle_hours.sum()),
                      "extra_sessions_served": served, "overstay_hours_billable": overstay_h}
    rng = np.random.default_rng(seed)
    c = out["central"]
    billable = rng.triangular(min(out["high_effect"]["overstay_hours_billable"], out["low_effect"]["overstay_hours_billable"]),
                              c["overstay_hours_billable"],
                              max(out["high_effect"]["overstay_hours_billable"], out["low_effect"]["overstay_hours_billable"]), n)
    served = rng.triangular(out["low_effect"]["extra_sessions_served"], c["extra_sessions_served"],
                            out["high_effect"]["extra_sessions_served"], n)
    fee_rev = billable * a("overstay_fee_h") * draw("overstay_billed_share", n, rng)
    session_rev = served * (s.total_hours.clip(upper=2).mean() * a("bo_tariff_first2h"))
    energy_cost = served * kwh_per_session * draw("bo_energy_cost_kwh", n, rng)
    net = fee_rev + session_rev - energy_cost
    return out, pd.Series(net).quantile([0.1, 0.5, 0.9]).rename("annual_net_usd"), did


def scenario_outage_sla(n=10_000, seed=2):
    """S2 Detect silent outages from usage data and fix them within 48 h."""
    o, _ = detect()
    rng = np.random.default_rng(seed)
    res = {}
    for city in ("PA", "BO"):
        lo, hi = REF[city]
        x = o[(o.city_code == city) & (o.start >= lo) & (o.start < hi)].copy()
        rec_days = (x.days - a("sla_days")).clip(lower=0)
        x["recovered_sessions"] = x.baseline * rec_days
        x["recovered_kwh"] = x.recovered_sessions * x.kwh_per_session
        s = ref_sessions(city)
        if city == "PA":
            margin_kwh = a("pa_price_kwh") - draw("pa_energy_cost_kwh", n, rng)
            value = x.recovered_kwh.sum() * margin_kwh
        else:
            rev_per_session = (s.total_hours.clip(upper=2) * a("bo_tariff_first2h")
                               + (s.total_hours - 2).clip(lower=0) * a("bo_tariff_after2h")).mean()
            value = x.recovered_sessions.sum() * rev_per_session - x.recovered_kwh.sum() * draw("bo_energy_cost_kwh", n, rng)
        res[city] = {"outages": len(x), "outage_days": int(x.days.sum()), "lost_sessions": x.lost_sessions.sum(),
                     "recovered_sessions": x.recovered_sessions.sum(), "recovered_kwh": x.recovered_kwh.sum(),
                     "ref_sessions": len(s), "value_p10": np.quantile(value, 0.1),
                     "value_p50": np.quantile(value, 0.5), "value_p90": np.quantile(value, 0.9)}
    return pd.DataFrame(res).T


def scenario_ports(n=10_000, seed=3, add_sites=3, add_ports=2, remove_below_occ=0.08):
    """S3 Move capacity to where drivers are turned away: add ports at the sites with the most
    full hours (Palo Alto 2019), remove ports where occupancy is very low (Boulder)."""
    rng = np.random.default_rng(seed)
    rows = []
    s, h = ref_sessions("PA"), occupancy("PA")
    lam = arrival_rate(s, h)
    full = h.groupby("site_key").full_h.sum().sort_values(ascending=False)
    kwh = s.groupby("site_key").energy_kwh.mean()
    for site in full.index[:add_sites]:
        turned_away = full[site] * lam[site]
        served = turned_away * draw("capture_share", n, rng)
        margin = served * kwh[site] * (a("pa_price_kwh") - draw("pa_energy_cost_kwh", n, rng))
        annual_cost = add_ports * (draw("port_capex", n, rng) / draw("capex_life_yr", n, rng)
                                   + draw("network_fee_port_yr", n, rng) + draw("maintenance_port_yr", n, rng))
        net = margin - annual_cost
        rows.append({"action": f"add {add_ports} ports", "city_code": "PA", "site_key": site, "full_hours": full[site],
                     "turned_away_est": turned_away, "net_p10": np.quantile(net, .1), "net_p50": np.quantile(net, .5),
                     "net_p90": np.quantile(net, .9), "prob_positive": (net > 0).mean()})
    p = site_pnl("BO")
    for _, r in p[(p.occupancy < remove_below_occ) & (p.ports >= 2) & (p.full_h < 10)].iterrows():
        k = 1
        saving = k * (draw("network_fee_port_yr", n, rng) + draw("maintenance_port_yr", n, rng))
        rows.append({"action": f"remove {k} port", "city_code": "BO", "site_key": r.site_key, "full_hours": r.full_h,
                     "turned_away_est": 0.0, "net_p10": np.quantile(saving, .1), "net_p50": np.quantile(saving, .5),
                     "net_p90": np.quantile(saving, .9), "prob_positive": 1.0})
    return pd.DataFrame(rows)
