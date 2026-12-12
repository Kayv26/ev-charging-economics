"""Shared paths and cleaning rules. The same rules are implemented in Excel Power Query
(excel/EV_Data_Cleaning.xlsx); tests/test_reconcile.py checks the two produce identical output."""
from pathlib import Path
import re
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW, REF, CLEAN, MODEL = (ROOT / "data" / d for d in ("raw", "reference", "clean", "model"))

MAX_SESSION_HOURS = 24.0      # longer sessions are stuck/never-closed sessions -> excluded
CHARGE_TOLERANCE_H = 1 / 60   # charging time may exceed plug-in time by rounding only
FLEET_PATTERN = re.compile(r"FLT MNT|MSC E|OSMP FLEET")   # city fleet depots, not public chargers


def hms_to_hours(s: pd.Series) -> pd.Series:
    """'h:mm:ss' strings (hours can exceed 24) -> float hours."""
    parts = s.astype(str).str.strip().str.split(":", expand=True).astype(float)
    return parts[0] + parts[1] / 60 + parts[2] / 3600


def norm_address(a: str) -> str:
    a = re.sub(r"\s+", " ", str(a)).strip().rstrip(".")
    return " ".join(w.capitalize() if not w[0].isdigit() else w for w in a.split(" "))


def canonical_boulder(name: str) -> str:
    """'COMM VITALITY / 1100WALNUT1' and 'MUNICIPAL SC / 1100WALNUT1' are the same charger
    under two owner-org labels; keep the part after the slash."""
    return re.sub(r"\s+", " ", name.split("/", 1)[-1]).strip().upper()
