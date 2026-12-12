# Data-quality report: raw extracts vs cleaned dataset

Every defect below was **found in the real files**. None were injected. Two independent cleaners
apply the same rules: Excel Power Query (`excel/powerquery/*.pq`) and pandas
(`pipeline/clean_reference.py`). They are reconciled row by row (`tests/test_reconcile.py`: same
336,289 session ids, every numeric column within 0.0001, timestamps identical). The workbook's
Reconciliation sheet repeats the totals check with SUMIFS/COUNTIFS and shows PASS on all 14 lines.

## Rules and rows affected
| Rule | Check | Palo Alto | Boulder | Action |
|---|---|---:|---:|---|
| R1 | Exact duplicate rows (Boulder: ignoring the two record-id columns) | 4 | 56,046 | dropped, first kept |
| R2 | End date stored as an Excel serial number (e.g. `42845.81`) | 40 | - | converted |
| R2 | Timestamps switch from `m/d/yyyy h:mm` to ISO `yyyy-mm-dd hh:mm:ss` (Jun 2023) | - | 7,816 | converted |
| R2b | End timestamp blank | - | 3 | imputed = start + plug-in duration (exact) |
| R3 | Station not in the master register | 0 | 0 | would be dropped |
| R4 | Same session under two spellings of one station (`BRYANT # 1` / `BRYANT #1`, same MAC address; `COMM VITALITY / X` / `MUNICIPAL SC / X`) | 1 | 6,448 | later copy dropped |
| R5 | Jun-Aug 2023: same session published twice, minute-precision text dates and second-precision ISO dates | - | 7,799 | ISO copy dropped |
| R6 | Charging time longer than plug-in time | 40 | 0 | dropped |
| R7 | Plug-in time over 24 h (session never closed) | 22 | 897 | dropped |
| R8 | Zero plug-in time or negative energy | 0 | 5 | dropped |
| R8b | Zero energy (car plugged in, drew nothing) | 0 | 8,661 | kept, `no_charge = 1` (the port was still blocked) |
| R9 | Missing driver id | 7,674 | all | kept, blank (excluded from driver analyses only) |
| R10 | Fee above $1/kWh against a $0.23 tariff | 1,512 | - | kept, flagged (overstay charges, see insights) |

Raw rows: PA 259,415 + BO 148,136 = **407,551**. Clean sessions: PA 259,348 + BO 76,941 = **336,289**.

## Master-data problems fixed in the registers
- 47 raw Palo Alto station names → 46 stations at 9 sites. 50 Boulder names → 41 stations at 24 sites.
- MAC addresses in two formats (`000D6F0000A20D9E` vs `000D:6F00:00A2:0D9E`).
- One address written three ways (`528 High St`, `528 High St.`, `528 high st`). Sites recorded under
  2-3 addresses over time (Webster 500-532 / 520 / 532).
- Boulder fleet depots (`FLT MNT`, `MSC E`, `OSMP FLEET`) flagged `is_public = 0`.

## Scorecard (Excel DQ_Scorecard sheet, live formulas)
| Dimension | PA before | PA after | BO before | BO after |
|---|---:|---:|---:|---:|
| Uniqueness | 100.0% | 100% | **52.6%** | 100% |
| Validity | 99.98% | 100% | 99.4% | 100% |
| Consistency (timestamp format) | 99.98% | 100% | 94.7% | 100% |
| Integrity (station in register) | 100% | 100% | 100% | 100% |
| Completeness (driver id) | 97.0% | 97.0% | n/a | n/a |
| **Overall** | **99.4%** | **99.4%** | **86.7%** | **100%** |

PA completeness does not change because sessions without a driver id are real usage and are kept.

## How the R5 defect was found
It was not caught by the first version of the rules. The forecasting step showed Boulder volume
doubling in June 2023 and falling back in September. Checking the rows showed 7,715 of 7,730 ISO-dated
rows had a text-dated twin with the same station, energy and duration, starting seconds apart. The
rule was added to both cleaners and the reconciliation re-run. Without it, the 2023 demand trend (and
any forecast) would have been overstated by roughly 2x for those three months.

## Residual issues (accepted, documented)
- 15 ISO-dated Boulder rows have no exact text twin (mostly zero-energy). Kept.
- Boulder has no coordinates, fees, driver ids or port numbers. Port counts come from the maximum
  number of overlapping sessions (capped at 2).
- Ports are assumed available from a station's first to last session. Stations that were installed
  but never used are invisible.
