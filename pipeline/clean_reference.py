"""Reference cleaner (pandas). Independent of the Excel Power Query cleaner; both must give the
same rows and totals (tests/test_reconcile.py). Every rule logs how many rows it touched.

Rules, applied in this order per city:
  R1  exact duplicate rows                      -> keep the first occurrence
  R2  parse start/end timestamps (two text formats in Boulder; Excel serial numbers in Palo Alto)
  R2b missing end timestamp                    -> imputed as start + plug-in duration
  R3  map raw station name -> station_key via station_register.csv (unmapped = integrity failure)
  R4  same charger under two owner-org names    -> drop the later copy (Boulder)
  R5  Boulder Jun-Aug 2023: same session republished with ISO dates -> drop the ISO copy
  R6  charging time longer than plug-in time    -> invalid, dropped
  R7  plug-in time over 24 h                    -> stuck session, dropped
  R8  zero duration or negative energy          -> invalid, dropped
  R8b zero energy                               -> kept, flagged no_charge (the port was still occupied)
  R9  missing user id / postcode                -> kept, left blank (sessions are still real usage)
  R10 fee above $1/kWh                          -> kept, flagged (possible overstay or billing error)
"""
import numpy as np
import pandas as pd

from common import (CHARGE_TOLERANCE_H, CLEAN, MAX_SESSION_HOURS, RAW, REF, hms_to_hours)

OUT_COLS = ["session_id", "city_code", "station_key", "site_key", "is_public", "user_id", "start_ts",
            "end_ts", "total_hours", "charging_hours", "idle_hours", "energy_kwh", "no_charge", "fee_usd",
            "fee_flag", "ended_by", "driver_zip"]


def log(rows, city, rule, n, action):
    rows.append({"city_code": city, "rule": rule, "rows_affected": int(n), "action": action})


def common_rules(d, city, rows):
    reg = pd.read_csv(REF / "station_register.csv")
    d = d.merge(reg[["raw_station_name", "station_key", "site_key", "is_public"]],
                left_on="raw_station", right_on="raw_station_name", how="left")
    log(rows, city, "R3 station not in register", d.station_key.isna().sum(), "dropped")
    d = d[d.station_key.notna()]
    before = len(d)
    d = d.sort_values("source_row").drop_duplicates(subset=["station_key", "start_ts", "end_ts", "energy_kwh"])
    log(rows, city, "R4 same session under two station names", before - len(d), "dropped later copy")
    d["total_hours"] = hms_to_hours(d.total_raw)
    d["charging_hours"] = hms_to_hours(d.charging_raw)
    # R5 from June to August 2023 Boulder published every session twice: once with minute-precision
    # text dates, once with second-precision ISO dates. Start times differ by seconds, so R1/R4 miss it.
    # The ISO copy is dropped when a text row has the same station, energy and plug-in duration and
    # starts within 5 minutes.
    d["total_s"] = (d.total_hours * 3600).round()
    keys = ["station_key", "energy_kwh", "total_s"]
    pairs = d[d.is_iso][keys + ["source_row", "start_ts"]].merge(
        d[~d.is_iso][keys + ["start_ts"]], on=keys, suffixes=("", "_txt"))
    near = pairs[(pairs.start_ts - pairs.start_ts_txt).abs() <= pd.Timedelta(minutes=5)]
    rep = d.source_row.isin(near.source_row)
    log(rows, city, "R5 session republished with ISO dates", rep.sum(), "dropped ISO copy")
    d = d[~rep]
    bad = d.charging_hours > d.total_hours + CHARGE_TOLERANCE_H
    log(rows, city, "R6 charging time > plug-in time", bad.sum(), "dropped")
    d = d[~bad]
    stuck = d.total_hours > MAX_SESSION_HOURS
    log(rows, city, "R7 plug-in time > 24 h", stuck.sum(), "dropped")
    d = d[~stuck]
    bad_dur = (d.total_hours <= 0) | (d.energy_kwh < 0)
    log(rows, city, "R8 zero duration or negative energy", bad_dur.sum(), "dropped")
    d = d[~bad_dur].copy()
    # A plugged-in car that drew no energy still occupied the port, so it stays in occupancy
    # metrics; it is flagged so energy and price metrics can exclude it.
    d["no_charge"] = (d.energy_kwh == 0).astype(int)
    log(rows, city, "R8b zero-energy session (port occupied, no charge)", d.no_charge.sum(), "kept, flagged")
    d["charging_hours"] = d[["charging_hours", "total_hours"]].min(axis=1)
    d["idle_hours"] = d.total_hours - d.charging_hours
    log(rows, city, "R9 missing user id", d.user_id.isna().sum(), "kept, blank")
    d["fee_flag"] = np.where((d.energy_kwh > 0) & (d.fee_usd > d.energy_kwh * 1.0), "fee_above_1_usd_per_kwh", "")
    log(rows, city, "R10 fee above $1/kWh", (d.fee_flag != "").sum(), "kept, flagged")
    d["session_id"] = city + "-" + d.source_row.map("{:06d}".format)
    d["city_code"] = city
    for c in ("total_hours", "charging_hours", "idle_hours"):
        d[c] = d[c].round(4)
    d["energy_kwh"] = d.energy_kwh.round(4)
    return d


def palo_alto(rows):
    d = pd.read_csv(RAW / "paloalto_sessions.csv", low_memory=False, dtype=str)
    d.insert(0, "source_row", np.arange(1, len(d) + 1))
    n0 = len(d)
    d = d.drop_duplicates(subset=[c for c in d.columns if c != "source_row"])
    log(rows, "PA", "R1 exact duplicate rows", n0 - len(d), "dropped")
    d = d.rename(columns={"Station Name": "raw_station", "Total Duration (hh:mm:ss)": "total_raw",
                          "Charging Time (hh:mm:ss)": "charging_raw", "User ID": "user_id",
                          "Ended By": "ended_by", "Driver Postal Code": "driver_zip"})
    d["start_ts"] = pd.to_datetime(d["Start Date"], format="%m/%d/%Y %H:%M")
    serial = d["End Date"].str.match(r"^\d+(\.\d+)?$")
    d["end_ts"] = pd.to_datetime(d["End Date"].where(~serial), format="%m/%d/%Y %H:%M")
    # 40 end dates were exported as Excel serial numbers (days since 1899-12-30)
    d.loc[serial, "end_ts"] = (pd.Timestamp("1899-12-30")
                               + pd.to_timedelta(d.loc[serial, "End Date"].astype(float), unit="D")).dt.round("min")
    log(rows, "PA", "R2 end date stored as Excel serial number", serial.sum(), "converted")
    d["energy_kwh"] = d["Energy (kWh)"].astype(float)
    d["fee_usd"] = d["Fee"].astype(float)
    d["driver_zip"] = d.driver_zip.str.extract(r"^(\d{5})")[0]
    d["is_iso"] = False
    return common_rules(d, "PA", rows)


def boulder(rows):
    d = pd.read_csv(RAW / "boulder_sessions.csv", low_memory=False, dtype=str)
    d.insert(0, "source_row", np.arange(1, len(d) + 1))
    n0 = len(d)
    d = d.drop_duplicates(subset=[c for c in d.columns if c != "source_row" and not c.lower().startswith("objectid")])
    log(rows, "BO", "R1 exact duplicate rows (ignoring record ids)", n0 - len(d), "dropped")
    d = d.rename(columns={"Station_Name": "raw_station", "Total_Duration__hh_mm_ss_": "total_raw",
                          "Charging_Time__hh_mm_ss_": "charging_raw"})
    iso = d.Start_Date___Time.str.match(r"^\d{4}-")
    d["is_iso"] = iso
    log(rows, "BO", "R2 timestamps in ISO format (rest m/d/yyyy h:mm)", iso.sum(), "converted")
    for src, dst in (("Start_Date___Time", "start_ts"), ("End_Date___Time", "end_ts")):
        d[dst] = pd.to_datetime(d[src].where(~d[src].str.match(r"^\d{4}-")), format="%m/%d/%Y %H:%M")
        d[dst] = d[dst].fillna(pd.to_datetime(d[src].where(d[src].str.match(r"^\d{4}-")), format="%Y-%m-%d %H:%M:%S"))
    # 4 rows have no end timestamp; it is recoverable exactly as start + plug-in duration
    miss = d.end_ts.isna()
    secs = (hms_to_hours(d.loc[miss, "total_raw"]) * 3600).round()
    d.loc[miss, "end_ts"] = d.loc[miss, "start_ts"] + pd.to_timedelta(secs, unit="s")
    log(rows, "BO", "R2b missing end timestamp (start + duration)", miss.sum(), "imputed")
    d["energy_kwh"] = d["Energy__kWh_"].astype(float)
    d["fee_usd"] = np.nan
    d["user_id"] = d["ended_by"] = d["driver_zip"] = np.nan
    return common_rules(d, "BO", rows)


def main():
    rows = []
    out = pd.concat([palo_alto(rows), boulder(rows)], ignore_index=True)[OUT_COLS]
    out = out.sort_values(["city_code", "start_ts", "session_id"])
    for c in ("start_ts", "end_ts"):
        out[c] = out[c].dt.strftime("%Y-%m-%d %H:%M:%S")
    out.to_csv(CLEAN / "sessions_clean_reference.csv", index=False)
    pd.DataFrame(rows).to_csv(CLEAN / "dq_log_reference.csv", index=False)
    print(pd.DataFrame(rows).to_string())
    print(out.groupby("city_code").agg(sessions=("session_id", "size"), kwh=("energy_kwh", "sum"),
                                       fee=("fee_usd", "sum"), public=("is_public", "sum")).round(1))


if __name__ == "__main__":
    main()
