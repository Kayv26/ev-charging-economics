"""Create the MySQL database and load it.

Credentials are never typed into this script: create a login path once in your own terminal
(it prompts for the password and stores it obfuscated in %APPDATA%\\MySQL\\.mylogin.cnf):
    mysql_config_editor set --login-path=evproj --host=localhost --user=root --password
Then:  python sql/load_mysql.py            (about 2 minutes)
"""
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"
MODEL = DATA / "model"
LOAD = DATA / "_load"                       # load-ready copies (\\N for NULL); not part of the deliverable
MYSQL = r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
LOGIN = sys.argv[1] if len(sys.argv) > 1 else "evproj"


def mysql(sql: str = None, file: Path = None, db="ev_charging"):
    # EV_MYSQL_ARGS lets a test server be used instead of the login path, e.g.
    # EV_MYSQL_ARGS="--host=127.0.0.1 --port=3307 --user=root" for a password-less throwaway instance
    conn = shlex.split(os.environ["EV_MYSQL_ARGS"]) if os.environ.get("EV_MYSQL_ARGS") else [f"--login-path={LOGIN}"]
    args = [MYSQL, *conn, "--local-infile=1", "--table"]
    if db:
        args.append(db)
    src = file.read_text(encoding="utf-8") if file else sql
    r = subprocess.run(args, input=src, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise SystemExit(f"MySQL error:\n{r.stderr}")
    return r.stdout


def prep(df: pd.DataFrame, name: str) -> str:
    LOAD.mkdir(exist_ok=True)
    p = LOAD / name
    df.to_csv(p, index=False, na_rep="\\N", lineterminator="\n")
    return p.as_posix()


def load(table: str, path: str, cols: list[str] | None = None, bom=False):
    col_sql = f"({', '.join(cols)})" if cols else ""
    return (f"LOAD DATA LOCAL INFILE '{path}' INTO TABLE {table} CHARACTER SET utf8mb4 "
            f"FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '\"' LINES TERMINATED BY '\\n' IGNORE 1 LINES {col_sql};\n")


def main():
    mysql("SET GLOBAL local_infile = 1;", db=None)
    mysql(file=HERE / "01_schema.sql", db=None)
    print("schema created")

    audit = pd.read_csv(DATA / "clean" / "sessions_audit_excel.csv", dtype=str, encoding="utf-8-sig",
                        keep_default_na=False).replace("", None)
    reg = pd.read_csv(DATA / "reference" / "station_register.csv")
    sites = pd.read_csv(DATA / "reference" / "site_register.csv")
    seg = pd.read_csv(MODEL / "driver_segment.csv", dtype={"user_id": str})[["user_id", "segment"]]
    stmts = load("stg_session_audit", prep(audit, "audit.csv"))
    stmts += load("stg_station_register", prep(reg, "station_register.csv"))
    stmts += load("stg_site_register", prep(sites, "site_register.csv"))
    stmts += load("stg_driver_segment", prep(seg, "driver_segment.csv"))
    mysql(stmts)
    print("staging loaded")
    mysql(file=HERE / "02_transform.sql")
    print("dimensions and fact_session built")

    h = pd.read_csv(MODEL / "site_hour.csv.gz", parse_dates=["hour_ts"])
    h.insert(2, "date_key", h.hour_ts.dt.strftime("%Y%m%d").astype(int))
    o = pd.read_csv(MODEL / "outage.csv")[["outage_id", "station_key", "city_code", "start", "end", "days", "baseline",
                                           "kwh_per_session", "lost_sessions", "lost_kwh", "p_value"]]
    f = pd.read_csv(MODEL / "forecast_daily.csv")[["metric", "date", "actual", "forecast", "p10", "p90", "model"]]
    f = f.groupby(["metric", "date"], as_index=False).first()     # history and forecast rows never overlap
    bt = pd.concat([pd.read_csv(MODEL / f"forecast_backtest_{m}.csv") for m in ("sessions", "kwh")])
    bt = bt[["metric", "model", "fold", "origin", "date", "h", "actual", "forecast"]]
    bt["origin"] = pd.to_datetime(bt.origin).dt.date
    a = pd.read_csv(MODEL / "assumptions.csv")
    sc = pd.read_csv(MODEL / "scenario_results.csv")
    pnl = pd.read_csv(MODEL / "site_pnl.csv")
    cols = ["site_key", "city_code", "sessions", "kwh", "revenue", "idle_h", "available_ph", "occupied_ph", "charging_ph",
            "full_h", "blocked_h", "ports", "energy_cost", "network_fees", "maintenance", "operating_margin",
            "margin_per_port", "occupancy", "charging_utilisation", "idle_share_of_occupied", "blocked_share_of_full",
            "contribution_per_occupied_h", "breakeven_occupancy"]
    ex = pd.read_csv(MODEL / "experiment_its.csv")[["test", "metric", "effect", "ci_low", "ci_high", "p_value", "scale",
                                                     "pre_12m_mean", "effect_pct", "ci_pct_low", "ci_pct_high"]]
    did = pd.read_csv(MODEL / "experiment_did.csv")
    did = pd.DataFrame({"test": did.test, "metric": did.metric, "effect": did["did"], "ci_low": did.ci_low,
                        "ci_high": did.ci_high, "p_value": did.p_value, "scale": "level", "pre_12m_mean": did.pre_treated_mean,
                        "effect_pct": did["did"] / did.pre_treated_mean, "ci_pct_low": did.ci_low / did.pre_treated_mean,
                        "ci_pct_high": did.ci_high / did.pre_treated_mean})
    stmts = load("fact_site_hour", prep(h, "site_hour.csv"))
    stmts += load("fact_outage", prep(o, "outage.csv"))
    stmts += load("fact_forecast_daily", prep(f, "forecast_daily.csv"))
    stmts += load("fact_forecast_backtest", prep(bt, "forecast_backtest.csv"))
    stmts += load("model_assumption", prep(a, "assumptions.csv"))
    stmts += load("model_scenario", prep(sc, "scenario.csv"), ["scenario_id", "scenario", "city_code", "metric", "p10", "p50", "p90", "detail"])
    stmts += load("model_site_pnl", prep(pnl[cols], "site_pnl.csv"))
    stmts += load("model_experiment", prep(pd.concat([ex, did]), "experiment.csv"))
    mysql(stmts)
    print("facts and model tables loaded")
    print(mysql(file=HERE / "03_checks.sql"))


if __name__ == "__main__":
    main()
