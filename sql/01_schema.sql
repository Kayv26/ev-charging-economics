-- =====================================================================================
-- EV charging network economics: MySQL 8.0 star schema
-- Grain of the main fact: one charging session (one car plugged into one port).
-- Staging tables hold files exactly as exported; dimensions/facts are built in 02_transform.sql
-- =====================================================================================
DROP DATABASE IF EXISTS ev_charging;
CREATE DATABASE ev_charging CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE ev_charging;

-- ---------- staging (loaded as-is by load_mysql.py) ----------
CREATE TABLE stg_session_audit (            -- every raw row, with the Excel/Power Query verdict
    session_id        VARCHAR(12)  NOT NULL PRIMARY KEY,
    city_code         CHAR(2)      NOT NULL,
    source_row        INT          NOT NULL,
    dq_status         VARCHAR(60)  NOT NULL,
    raw_station_name  VARCHAR(80),
    station_key       VARCHAR(8),
    site_key          VARCHAR(8),
    is_public         TINYINT,
    user_id           VARCHAR(20),
    start_ts          DATETIME,
    end_ts            DATETIME,
    date_format       VARCHAR(16),
    total_hours       DECIMAL(9,4),
    charging_hours    DECIMAL(9,4),
    idle_hours        DECIMAL(9,4),
    energy_kwh        DECIMAL(10,4),
    no_charge         TINYINT,
    fee_usd           DECIMAL(9,2),
    fee_flag          VARCHAR(40),
    ended_by          VARCHAR(40),
    driver_zip        CHAR(5),
    start_month       DATE,
    UNIQUE KEY uq_source (city_code, source_row)
);

CREATE TABLE stg_station_register (
    raw_station_name  VARCHAR(80) NOT NULL PRIMARY KEY,
    city_code         CHAR(2)     NOT NULL,
    station_key       VARCHAR(8)  NOT NULL,
    station_name      VARCHAR(80) NOT NULL,
    site_key          VARCHAR(8)  NOT NULL,
    ports             TINYINT     NOT NULL,
    level             VARCHAR(10),
    model             VARCHAR(40),
    is_public         TINYINT     NOT NULL
);

CREATE TABLE stg_site_register (
    site_key   VARCHAR(8)   NOT NULL PRIMARY KEY,
    city_code  CHAR(2)      NOT NULL,
    site_name  VARCHAR(80)  NOT NULL,
    address    VARCHAR(120),
    lat        DECIMAL(9,6),
    lon        DECIMAL(9,6)
);

CREATE TABLE stg_driver_segment (           -- python/evlib/segments.py output
    user_id  VARCHAR(20) NOT NULL PRIMARY KEY,
    segment  VARCHAR(40) NOT NULL
);

-- ---------- dimensions ----------
CREATE TABLE dim_city (
    city_code   CHAR(2)      NOT NULL PRIMARY KEY,
    city_name   VARCHAR(40)  NOT NULL,
    state       CHAR(2)      NOT NULL,
    time_zone   VARCHAR(40)  NOT NULL,
    source      VARCHAR(200) NOT NULL
);

CREATE TABLE dim_site (
    site_key   VARCHAR(8)   NOT NULL PRIMARY KEY,
    city_code  CHAR(2)      NOT NULL,
    site_name  VARCHAR(80)  NOT NULL,
    address    VARCHAR(120),
    CONSTRAINT fk_site_city FOREIGN KEY (city_code) REFERENCES dim_city (city_code)
);

CREATE TABLE dim_station (
    station_key    VARCHAR(8)   NOT NULL PRIMARY KEY,
    site_key       VARCHAR(8)   NOT NULL,
    city_code      CHAR(2)      NOT NULL,
    station_name   VARCHAR(80)  NOT NULL,
    ports          TINYINT      NOT NULL,
    level          VARCHAR(10),
    is_public      TINYINT      NOT NULL,
    raw_name_count TINYINT      NOT NULL,      -- how many spellings the source used for it
    CONSTRAINT fk_station_site FOREIGN KEY (site_key) REFERENCES dim_site (site_key)
);

CREATE TABLE dim_station_alias (             -- raw spelling -> conformed station
    raw_station_name VARCHAR(80) NOT NULL PRIMARY KEY,
    station_key      VARCHAR(8)  NOT NULL,
    CONSTRAINT fk_alias_station FOREIGN KEY (station_key) REFERENCES dim_station (station_key)
);

CREATE TABLE dim_date (                      -- filled by a recursive CTE in 02_transform.sql
    date_key     INT         NOT NULL PRIMARY KEY,   -- yyyymmdd
    full_date    DATE        NOT NULL UNIQUE,
    year         SMALLINT    NOT NULL,
    quarter      TINYINT     NOT NULL,
    month        TINYINT     NOT NULL,
    month_name   CHAR(3)     NOT NULL,
    month_start  DATE        NOT NULL,
    iso_week     TINYINT     NOT NULL,
    day_of_week  TINYINT     NOT NULL,           -- 1 = Monday
    is_weekend   TINYINT     NOT NULL
);

CREATE TABLE dim_pricing_policy (
    policy_id         VARCHAR(12)  NOT NULL PRIMARY KEY,
    city_code         CHAR(2)      NOT NULL,
    valid_from        DATE         NOT NULL,
    valid_to          DATE         NOT NULL,
    energy_usd_kwh    DECIMAL(6,3),
    overstay_usd_h    DECIMAL(6,2),
    grace_minutes     SMALLINT,
    description       VARCHAR(200) NOT NULL,
    CONSTRAINT fk_policy_city FOREIGN KEY (city_code) REFERENCES dim_city (city_code)
);

CREATE TABLE dim_driver (                    -- Palo Alto only (Boulder publishes no driver id)
    user_id           VARCHAR(20) NOT NULL PRIMARY KEY,
    city_code         CHAR(2)     NOT NULL,
    first_session_ts  DATETIME    NOT NULL,
    cohort_month      DATE        NOT NULL,
    sessions          INT         NOT NULL,
    segment           VARCHAR(40)             -- NULL = fewer than 10 paid-era sessions
);

-- ---------- facts ----------
CREATE TABLE fact_session (
    session_id      VARCHAR(12)  NOT NULL PRIMARY KEY,
    city_code       CHAR(2)      NOT NULL,
    station_key     VARCHAR(8)   NOT NULL,
    site_key        VARCHAR(8)   NOT NULL,
    date_key        INT          NOT NULL,
    policy_id       VARCHAR(12),
    user_id         VARCHAR(20),
    start_ts        DATETIME     NOT NULL,
    end_ts          DATETIME     NOT NULL,
    start_hour      TINYINT      NOT NULL,
    total_hours     DECIMAL(9,4) NOT NULL,
    charging_hours  DECIMAL(9,4) NOT NULL,
    idle_hours      DECIMAL(9,4) NOT NULL,
    energy_kwh      DECIMAL(10,4) NOT NULL,
    no_charge       TINYINT      NOT NULL,
    fee_usd         DECIMAL(9,2),
    fee_flag        VARCHAR(40),
    ended_by        VARCHAR(40),
    driver_zip      CHAR(5),
    is_public       TINYINT      NOT NULL,
    CONSTRAINT fk_fs_station FOREIGN KEY (station_key) REFERENCES dim_station (station_key),
    CONSTRAINT fk_fs_date    FOREIGN KEY (date_key)    REFERENCES dim_date (date_key),
    CONSTRAINT fk_fs_policy  FOREIGN KEY (policy_id)   REFERENCES dim_pricing_policy (policy_id),
    CONSTRAINT chk_hours CHECK (charging_hours <= total_hours AND total_hours > 0 AND total_hours <= 24),
    INDEX ix_fs_station_time (station_key, start_ts),
    INDEX ix_fs_city_date (city_code, date_key),
    INDEX ix_fs_user (user_id, start_ts)
);

CREATE TABLE fact_site_hour (                -- exact occupancy replay (python/evlib/occupancy.py)
    site_key      VARCHAR(8)    NOT NULL,
    hour_ts       DATETIME      NOT NULL,
    date_key      INT           NOT NULL,
    available_ph  DECIMAL(10,4) NOT NULL,     -- port-hours that existed
    occupied_ph   DECIMAL(10,4) NOT NULL,     -- port-hours with a car plugged in
    charging_ph   DECIMAL(10,4) NOT NULL,     -- port-hours delivering energy
    full_h        DECIMAL(7,4)  NOT NULL,     -- hours with every port occupied
    blocked_h     DECIMAL(7,4)  NOT NULL,     -- full AND an idle car present
    PRIMARY KEY (site_key, hour_ts),
    CONSTRAINT fk_sh_site FOREIGN KEY (site_key) REFERENCES dim_site (site_key),
    CONSTRAINT fk_sh_date FOREIGN KEY (date_key) REFERENCES dim_date (date_key)
);

CREATE TABLE fact_outage (
    outage_id        VARCHAR(10)  NOT NULL PRIMARY KEY,
    station_key      VARCHAR(8)   NOT NULL,
    city_code        CHAR(2)      NOT NULL,
    start_date       DATE         NOT NULL,
    end_date         DATE         NOT NULL,
    days             SMALLINT     NOT NULL,
    baseline_per_day DECIMAL(8,4) NOT NULL,
    kwh_per_session  DECIMAL(8,4),
    lost_sessions    DECIMAL(10,3) NOT NULL,
    lost_kwh         DECIMAL(12,3),
    p_value          DOUBLE,
    CONSTRAINT fk_out_station FOREIGN KEY (station_key) REFERENCES dim_station (station_key)
);

CREATE TABLE fact_forecast_daily (
    metric     VARCHAR(10) NOT NULL,
    full_date  DATE        NOT NULL,
    actual     DECIMAL(12,3),
    forecast   DECIMAL(12,3),
    p10        DECIMAL(12,3),
    p90        DECIMAL(12,3),
    model      VARCHAR(10),
    PRIMARY KEY (metric, full_date)
);

CREATE TABLE fact_forecast_backtest (
    metric    VARCHAR(10) NOT NULL,
    model     VARCHAR(10) NOT NULL,
    fold      TINYINT     NOT NULL,
    origin    DATE        NOT NULL,
    full_date DATE        NOT NULL,
    h         SMALLINT    NOT NULL,
    actual    DECIMAL(12,3) NOT NULL,
    forecast  DECIMAL(12,3) NOT NULL,
    PRIMARY KEY (metric, model, fold, full_date)
);

-- ---------- model outputs ----------
CREATE TABLE model_assumption (
    assumption_id VARCHAR(30) NOT NULL PRIMARY KEY,
    value  DOUBLE NOT NULL, low DOUBLE NOT NULL, high DOUBLE NOT NULL,
    unit   VARCHAR(20) NOT NULL,
    kind   VARCHAR(12) NOT NULL,                -- observed | published | assumption | policy
    source VARCHAR(300) NOT NULL
);

CREATE TABLE model_scenario (
    scenario_row INT AUTO_INCREMENT PRIMARY KEY,
    scenario_id  VARCHAR(4)   NOT NULL,
    scenario     VARCHAR(80)  NOT NULL,
    city_code    CHAR(2)      NOT NULL,
    metric       VARCHAR(30)  NOT NULL,
    p10 DOUBLE, p50 DOUBLE, p90 DOUBLE,
    detail       JSON
);

CREATE TABLE model_site_pnl (
    site_key VARCHAR(8) NOT NULL PRIMARY KEY,
    city_code CHAR(2) NOT NULL,
    sessions INT, kwh DOUBLE, revenue DOUBLE, idle_h DOUBLE,
    available_ph DOUBLE, occupied_ph DOUBLE, charging_ph DOUBLE, full_h DOUBLE, blocked_h DOUBLE,
    ports INT, energy_cost DOUBLE, network_fees DOUBLE, maintenance DOUBLE, operating_margin DOUBLE,
    margin_per_port DOUBLE, occupancy DOUBLE, charging_utilisation DOUBLE, idle_share_of_occupied DOUBLE,
    blocked_share_of_full DOUBLE, contribution_per_occupied_h DOUBLE, breakeven_occupancy DOUBLE
);

CREATE TABLE model_experiment (
    test VARCHAR(40) NOT NULL, metric VARCHAR(30) NOT NULL,
    effect DOUBLE, ci_low DOUBLE, ci_high DOUBLE, p_value DOUBLE, scale VARCHAR(20),
    pre_12m_mean DOUBLE, effect_pct DOUBLE, ci_pct_low DOUBLE, ci_pct_high DOUBLE,
    PRIMARY KEY (test, metric)
);
