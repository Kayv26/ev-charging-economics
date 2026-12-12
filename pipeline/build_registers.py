"""Build the station and site registers (master data) from the raw session files.

The registers are the single mapping from the many raw spellings of a station to one
station_key, and from stations to physical sites. Excel Power Query, the Python reference
cleaner and the SQL load all read these two CSVs, so a mapping fix is made in one place.

Port counts: Palo Alto records a port number per session (1 or 2). Boulder does not, so a
station's port count is the highest number of its de-duplicated sessions that overlap in time.
"""
import numpy as np
import pandas as pd

from common import RAW, REF, FLEET_PATTERN, canonical_boulder, norm_address


def max_overlap(starts: pd.Series, ends: pd.Series) -> int:
    ev = np.r_[starts.values.astype("int64"), ends.values.astype("int64")]
    step = np.r_[np.ones(len(starts)), -np.ones(len(ends))]
    order = np.lexsort((step, ev))          # ends sort before starts at the same instant
    return int(np.cumsum(step[order]).max())


def palo_alto():
    d = pd.read_csv(RAW / "paloalto_sessions.csv", low_memory=False,
                    usecols=["Station Name", "Address 1", "Latitude", "Longitude", "Port Number",
                             "Port Type", "Model Number", "Start Date"])
    d["address"] = d["Address 1"].map(norm_address)
    g = d.groupby("Station Name")
    st = pd.DataFrame({
        "address": g["address"].agg(lambda s: s.mode()[0]),
        "ports": g["Port Number"].max(),
        "level": g["Port Type"].agg(lambda s: s.mode()[0]),
        "model": g["Model Number"].agg(lambda s: s.dropna().mode()[0] if s.notna().any() else "unknown"),
    }).reset_index().rename(columns={"Station Name": "raw_station_name"})
    # 'BRYANT # 1' and 'BRYANT #1' share a MAC address: one charger, two spellings.
    st["station_name"] = (st.raw_station_name.str.replace("PALO ALTO CA / ", "", regex=False)
                          .str.replace(r"#\s+", "#", regex=True).str.strip())
    # A site is a station family (HIGH #1..#4 -> HIGH). Street addresses are not used as the
    # site key because the same chargers were recorded under 2-3 addresses over the years.
    st["family"] = st.station_name.str.replace(r"\s*#?\s*\d+$", "", regex=True)
    d["family"] = d["Station Name"].str.replace("PALO ALTO CA / ", "", regex=False).str.replace(
        r"#\s+", "#", regex=True).str.replace(r"\s*#?\s*\d+$", "", regex=True)
    sites = (d.groupby("family").agg(lat=("Latitude", "median"), lon=("Longitude", "median"),
                                     address=("address", lambda s: s.mode()[0]))
             .reset_index().sort_values("family"))
    sites["site_key"] = [f"PA-S{i:02d}" for i in range(1, len(sites) + 1)]
    nice = {"MPL": "Mitchell Park Library", "RINCONADA LIB": "Rinconada Library",
            "TED THOMPSON": "Ted Thompson Garage"}
    sites["site_name"] = sites.family.map(lambda f: nice.get(f, f.title())) + " (" + sites.address + ")"
    st = st.drop(columns="address").merge(sites[["family", "site_key"]], on="family").drop(columns="family")
    sites = sites.drop(columns="family")
    st["city_code"], st["is_public"] = "PA", 1
    return st, sites.assign(city_code="PA")


def boulder():
    d = pd.read_csv(RAW / "boulder_sessions.csv", low_memory=False)
    keycols = [c for c in d.columns if not c.lower().startswith("objectid")]
    d = d.drop_duplicates(subset=keycols)
    d["station_name"] = d.Station_Name.map(canonical_boulder)
    d.loc[d.station_name == "JUNCTION ST1", "station_name"] = "JUNCTION ST1"
    d["address"] = d.Address.map(norm_address)
    d["s"] = pd.to_datetime(d.Start_Date___Time, format="mixed")
    d["e"] = pd.to_datetime(d.End_Date___Time, format="mixed")
    d = d.drop_duplicates(subset=["station_name", "s", "e", "Energy__kWh_"])
    ports = d.groupby("station_name").apply(lambda x: max_overlap(x.s, x.e), include_groups=False)
    st = (d.groupby("Station_Name").agg(station_name=("station_name", "first"),
                                        address=("address", lambda s: s.mode()[0]))
          .reset_index().rename(columns={"Station_Name": "raw_station_name"}))
    st["ports"] = st.station_name.map(ports).clip(upper=2)     # ChargePoint L2 heads have <= 2 ports
    st["level"], st["model"] = "Level 2", "unknown"
    st["is_public"] = (~st.raw_station_name.str.contains(FLEET_PATTERN)).astype(int)
    sites = pd.DataFrame({"address": sorted(st.address.unique())})
    sites["site_name"] = sites.address
    sites["lat"] = sites["lon"] = np.nan                       # Boulder file has no coordinates
    sites["site_key"] = [f"BO-S{i:02d}" for i in range(1, len(sites) + 1)]
    st = st.merge(sites[["address", "site_key"]], on="address")
    st["city_code"] = "BO"
    return st, sites.assign(city_code="BO")


def main():
    pa_st, pa_si = palo_alto()
    bo_st, bo_si = boulder()
    st = pd.concat([pa_st, bo_st], ignore_index=True)
    canon = (st[["city_code", "station_name"]].drop_duplicates().sort_values(["city_code", "station_name"])
             .reset_index(drop=True))
    canon["station_key"] = canon.city_code + "-" + (canon.groupby("city_code").cumcount() + 1).map("{:03d}".format)
    st = st.merge(canon, on=["city_code", "station_name"])
    cols = ["raw_station_name", "city_code", "station_key", "station_name", "site_key",
            "ports", "level", "model", "is_public"]
    st[cols].sort_values(["city_code", "station_key", "raw_station_name"]).to_csv(REF / "station_register.csv", index=False)
    si = pd.concat([pa_si, bo_si], ignore_index=True)
    si[["site_key", "city_code", "site_name", "address", "lat", "lon"]].to_csv(REF / "site_register.csv", index=False)
    print(st.groupby("city_code").agg(raw_names=("raw_station_name", "nunique"),
                                      stations=("station_key", "nunique"), sites=("site_key", "nunique"),
                                      public=("is_public", "sum")))


if __name__ == "__main__":
    main()
