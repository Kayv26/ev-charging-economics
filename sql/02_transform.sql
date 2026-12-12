-- =====================================================================================
-- Build dimensions and facts from staging. Re-runnable after a fresh load.
-- =====================================================================================
USE ev_charging;
SET SESSION cte_max_recursion_depth = 10000;

-- ---------- dim_city ----------
INSERT INTO dim_city VALUES
 ('PA', 'Palo Alto', 'CA', 'America/Los_Angeles', 'City of Palo Alto open data: EV charging station usage Jul 2011 - Dec 2020'),
 ('BO', 'Boulder',   'CO', 'America/Denver',      'City of Boulder open data: EV charging station sessions Jan 2018 - Nov 2023');

-- ---------- dim_site / dim_station / alias (conformed from the master-data registers) ----------
INSERT INTO dim_site (site_key, city_code, site_name, address)
SELECT site_key, city_code, site_name, address FROM stg_site_register;

INSERT INTO dim_station (station_key, site_key, city_code, station_name, ports, level, is_public, raw_name_count)
SELECT station_key,
       MIN(site_key), MIN(city_code), MIN(station_name), MAX(ports), MIN(level), MAX(is_public), COUNT(*)
FROM stg_station_register
GROUP BY station_key;

INSERT INTO dim_station_alias SELECT raw_station_name, station_key FROM stg_station_register;

-- ---------- dim_date: recursive CTE date spine, first session to end of forecast horizon ----------
INSERT INTO dim_date
WITH RECURSIVE spine (d) AS (
    SELECT DATE('2011-07-01')
    UNION ALL
    SELECT d + INTERVAL 1 DAY FROM spine WHERE d < '2024-12-31'
)
SELECT CAST(DATE_FORMAT(d, '%Y%m%d') AS UNSIGNED), d, YEAR(d), QUARTER(d), MONTH(d),
       DATE_FORMAT(d, '%b'), d - INTERVAL (DAY(d) - 1) DAY, WEEK(d, 3),
       WEEKDAY(d) + 1, WEEKDAY(d) >= 5
FROM spine;

-- ---------- dim_pricing_policy (published policy, verified against billed fees) ----------
INSERT INTO dim_pricing_policy VALUES
 ('PA-FREE', 'PA', '2011-07-01', '2017-07-31', 0.000, NULL, NULL, 'Free charging'),
 ('PA-PAID', 'PA', '2017-08-01', '2020-12-31', 0.230, 2.00, 20,
  '$0.23/kWh; $2/h overstay after 20 min, billed at 7 of 9 sites (none at Rinconada Library, Mitchell Park from Feb 2019)'),
 ('BO-UNK',  'BO', '2018-01-01', '2023-12-31', NULL, NULL, NULL, 'Fees not published in the session data');

-- ---------- fact_session: only rows Power Query marked OK ----------
INSERT INTO fact_session
SELECT a.session_id, a.city_code, a.station_key, a.site_key,
       CAST(DATE_FORMAT(a.start_ts, '%Y%m%d') AS UNSIGNED),
       p.policy_id, a.user_id, a.start_ts, a.end_ts, HOUR(a.start_ts),
       a.total_hours, a.charging_hours, a.idle_hours, a.energy_kwh, a.no_charge,
       a.fee_usd, NULLIF(a.fee_flag, ''), a.ended_by, a.driver_zip, a.is_public
FROM stg_session_audit a
LEFT JOIN dim_pricing_policy p
       ON p.city_code = a.city_code AND DATE(a.start_ts) BETWEEN p.valid_from AND p.valid_to
WHERE a.dq_status = 'OK';

-- ---------- dim_driver: Palo Alto driver ids, first-session cohort, segment from python ----------
INSERT INTO dim_driver (user_id, city_code, first_session_ts, cohort_month, sessions, segment)
SELECT f.user_id, 'PA', MIN(f.start_ts),
       DATE_FORMAT(MIN(f.start_ts), '%Y-%m-01'), COUNT(*), MAX(sg.segment)
FROM fact_session f
LEFT JOIN stg_driver_segment sg ON sg.user_id = f.user_id
WHERE f.city_code = 'PA' AND f.user_id IS NOT NULL
GROUP BY f.user_id;
