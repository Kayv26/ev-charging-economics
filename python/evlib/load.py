"""Load the cleaned sessions (Excel/Power Query output, dq_status = OK) and the registers."""
from functools import lru_cache
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
MODEL = DATA / "model"
FIG = ROOT / "reports" / "figures"

FEE_START = pd.Timestamp("2017-08-01")       # Palo Alto 'charge for charging' start (city announcement)
PA_PRICE_PER_KWH = 0.23


@lru_cache(maxsize=1)
def sessions(public_only: bool = True) -> pd.DataFrame:
    d = pd.read_csv(DATA / "clean" / "sessions_audit_excel.csv", low_memory=False, encoding="utf-8-sig",
                    parse_dates=["start_ts", "end_ts", "start_month"])
    d = d[d.dq_status == "OK"].drop(columns=["dq_status"])
    if public_only:
        d = d[d.is_public == 1]
    d["charge_end_ts"] = d.start_ts + pd.to_timedelta((d.charging_hours * 3600).round(), unit="s")
    return d.reset_index(drop=True)


@lru_cache(maxsize=1)
def stations() -> pd.DataFrame:
    reg = pd.read_csv(DATA / "reference" / "station_register.csv")
    st = (reg.groupby("station_key").agg(city_code=("city_code", "first"), station_name=("station_name", "first"),
                                         site_key=("site_key", "first"), ports=("ports", "max"),
                                         level=("level", "first"), is_public=("is_public", "max"))
          .reset_index())
    return st


@lru_cache(maxsize=1)
def sites() -> pd.DataFrame:
    return pd.read_csv(DATA / "reference" / "site_register.csv")
