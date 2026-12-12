"""Hand-checked cases for the occupancy replay."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))
from evlib.occupancy import site_hours  # noqa: E402


def sess(rows):
    d = pd.DataFrame(rows, columns=["station_key", "start", "charge_h", "total_h"])
    d["start_ts"] = pd.to_datetime(d.start)
    d["charge_end_ts"] = d.start_ts + pd.to_timedelta(d.charge_h, unit="h")
    d["end_ts"] = d.start_ts + pd.to_timedelta(d.total_h, unit="h")
    return d


ST = pd.DataFrame({"station_key": ["A"], "ports": [2]})


def test_two_ports_one_car():
    # one car 10:00-12:00, charging the first hour; station active 10:00-12:00 with 2 ports
    h = site_hours("S", sess([["A", "2024-01-01 10:00", 1, 2]]), ST)
    assert h.available_ph.sum() == pytest.approx(4)
    assert h.occupied_ph.sum() == pytest.approx(2)
    assert h.charging_ph.sum() == pytest.approx(1)
    assert h.full_h.sum() == 0 and h.blocked_h.sum() == 0


def test_full_and_blocked():
    # car1 10:00-13:00 charges 1 h (idle from 11:00); car2 10:30-12:00 charges whole time.
    # Station active 10:00-13:00, 2 ports. Full 10:30-12:00 = 1.5 h.
    # Blocked = full AND an idle car: 11:00-12:00 = 1 h.
    s = sess([["A", "2024-01-01 10:00", 1, 3], ["A", "2024-01-01 10:30", 1.5, 1.5]])
    h = site_hours("S", s, ST)
    assert h.full_h.sum() == pytest.approx(1.5)
    assert h.blocked_h.sum() == pytest.approx(1.0)
    assert h.occupied_ph.sum() == pytest.approx(4.5)
    by_hour = h.set_index(h.hour_ts.dt.hour)
    assert by_hour.loc[10, "full_h"] == pytest.approx(0.5)
    assert by_hour.loc[11, "blocked_h"] == pytest.approx(1.0)


def test_session_spanning_midnight_is_split_by_hour():
    h = site_hours("S", sess([["A", "2024-01-01 23:30", 0.5, 1]]), ST)
    assert len(h) == 2
    assert h.occupied_ph.tolist() == pytest.approx([0.5, 0.5])
    assert h.charging_ph.tolist() == pytest.approx([0.5, 0.0])
