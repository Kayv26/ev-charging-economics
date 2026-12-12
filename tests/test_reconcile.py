"""Row-level reconciliation: Excel Power Query output == independent Python cleaner."""
from pathlib import Path

import pandas as pd
import pytest

CLEAN = Path(__file__).resolve().parents[1] / "data" / "clean"


@pytest.fixture(scope="module")
def frames():
    xl = pd.read_csv(CLEAN / "sessions_audit_excel.csv", low_memory=False, encoding="utf-8-sig")
    py = pd.read_csv(CLEAN / "sessions_clean_reference.csv", low_memory=False)
    xl = xl[xl.dq_status == "OK"].set_index("session_id").sort_index()
    return xl, py.set_index("session_id").sort_index()


def test_same_sessions(frames):
    xl, py = frames
    assert len(xl) == len(py) == 336_289
    assert xl.index.equals(py.index)


@pytest.mark.parametrize("col", ["total_hours", "charging_hours", "idle_hours", "energy_kwh", "fee_usd", "no_charge", "is_public"])
def test_numeric_columns_match(frames, col):
    xl, py = frames
    a, b = xl[col].astype(float), py[col].astype(float)
    both_nan = a.isna() & b.isna()
    assert ((a - b).abs().fillna(0)[~both_nan] <= 1.0001e-4).all()  # 4-dp display rounding (Excel rounds half up)
    assert (a.isna() == b.isna()).all()


@pytest.mark.parametrize("col", ["start_ts", "end_ts"])
def test_timestamps_match(frames, col):
    xl, py = frames
    assert (pd.to_datetime(xl[col]) == pd.to_datetime(py[col])).all()


@pytest.mark.parametrize("col", ["station_key", "site_key", "fee_flag", "user_id"])
def test_text_columns_match(frames, col):
    xl, py = frames
    assert (xl[col].fillna("").astype(str) == py[col].fillna("").astype(str)).all()


def test_every_raw_row_accounted_for(frames):
    xl = pd.read_csv(CLEAN / "sessions_audit_excel.csv", usecols=["city_code", "source_row"], encoding="utf-8-sig")
    counts = xl.groupby("city_code").source_row.agg(["count", "max", "nunique"])
    assert (counts["count"] == counts["max"]).all() and (counts["count"] == counts["nunique"]).all()
    assert counts.loc["PA", "count"] == 259_415 and counts.loc["BO", "count"] == 148_136
