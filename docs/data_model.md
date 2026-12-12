# Data model and data dictionary

The same star schema is used in MySQL (`sql/01_schema.sql`) and Power BI (`docs/powerbi_guide.md`).
Grain, keys and units are listed for every table.

## Diagram

```mermaid
erDiagram
    dim_city    ||--o{ dim_site          : "city_code"
    dim_site    ||--o{ dim_station       : "site_key"
    dim_station ||--o{ dim_station_alias : "station_key"
    dim_station ||--o{ fact_session      : "station_key"
    dim_date    ||--o{ fact_session      : "date_key"
    dim_pricing_policy ||--o{ fact_session : "policy_id"
    dim_driver  |o--o{ fact_session      : "user_id (PA only)"
    dim_site    ||--o{ fact_site_hour    : "site_key"
    dim_date    ||--o{ fact_site_hour    : "date_key"
    dim_station ||--o{ fact_outage       : "station_key"
    dim_date    ||--o{ fact_forecast_daily : "full_date"
    dim_site    ||--|| model_site_pnl    : "site_key"

    fact_session {
        varchar session_id PK
        varchar station_key FK
        int date_key FK
        varchar policy_id FK
        varchar user_id FK
        datetime start_ts
        datetime end_ts
        decimal total_hours
        decimal charging_hours
        decimal idle_hours
        decimal energy_kwh
        decimal fee_usd
    }
    fact_site_hour {
        varchar site_key FK
        datetime hour_ts
        decimal available_ph
        decimal occupied_ph
        decimal charging_ph
        decimal full_h
        decimal blocked_h
    }
    fact_outage {
        varchar outage_id PK
        varchar station_key FK
        date start_date
        date end_date
        decimal lost_sessions
    }
```


## Facts
| Table | Grain | Rows | Key columns and units |
|---|---|---:|---|
| `fact_session` | one car plugged into one port | 336,289 | `total_hours` plug-in time = `charging_hours` + `idle_hours` (h); `energy_kwh`; `fee_usd` (PA only); `no_charge` = 1 when 0 kWh drawn; `fee_flag` marks fees > $1/kWh |
| `fact_site_hour` | site × clock hour | 1,393,817 | `available_ph` port-hours that existed; `occupied_ph` with a car plugged in; `charging_ph` delivering energy; `full_h` share of the hour with every port occupied; `blocked_h` full **and** an idle car present |
| `fact_outage` | one silent outage | 613 | run of zero-use days with P(0 sessions) < 1%; `baseline_per_day` frozen pre-outage demand; `lost_sessions` = baseline × days |
| `fact_forecast_daily` | metric × day | 2,560 | Boulder actuals from Jul 2021 and the 2024 plan with `p10`/`p90` |
| `fact_forecast_backtest` | metric × model × fold × day | | 8 rolling origins, horizons 28 and 91 days |

## Dimensions
| Table | Grain | Rows | Notes |
|---|---|---:|---|
| `dim_city` | city | 2 | PA (America/Los_Angeles), BO (America/Denver); source URL |
| `dim_site` | physical location | 33 | PA 9, BO 24. Addresses conformed (e.g. three spellings of 528 High St) |
| `dim_station` | charging station | 87 | PA 46, BO 41. `ports` (PA from the city register, BO from max concurrent sessions, capped at 2); `raw_name_count` |
| `dim_station_alias` | raw spelling | 97 | maps every spelling in the source files to one station |
| `dim_date` | day | 4,933 | 2011-07-01 to 2024-12-31, built with a recursive CTE |
| `dim_pricing_policy` | tariff period | 3 | PA-FREE (to Jul 2017), PA-PAID ($0.23/kWh + overstay), BO-UNK (not published) |
| `dim_driver` | Palo Alto driver | | first session, cohort month, session count, K-means segment (10+ sessions) |

## Model outputs (written by `python/run_analysis.py`)
| Table / file | Content |
|---|---|
| `model_assumption` / `assumptions.csv` | every number not in the data: value, low, high, unit, kind (observed / published / assumption / policy), source |
| `model_scenario` / `scenario_results.csv` | P10 / P50 / P90 per scenario (10,000 Monte Carlo draws) |
| `model_site_pnl` / `site_pnl.csv` | per-site revenue, costs, margin, occupancy, break-even occupancy |
| `model_experiment` / `experiment_its.csv`, `experiment_did.csv` | pricing effects with confidence intervals and p-values |
| `driver_segment.csv`, `segment_profile.csv` | segment per driver and segment profiles |

## Definitions used everywhere
- **Idle hours** = plug-in time − charging time. The car is finished but still holds the port.
- **Occupancy** = occupied port-hours / available port-hours.
- **Full hour** = time when every port at a site is occupied. **Blocked hour** = full hour with at least one idle car.
- **Public station** = not a fleet depot (`is_public = 1`). All analysis uses public stations.
- Times are local wall-clock time as published by each city.
