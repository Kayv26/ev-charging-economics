-- =====================================================================================
-- Load checks: every line must say PASS. Run by load_mysql.py after every load.
-- =====================================================================================
USE ev_charging;
SELECT check_name, expected, actual, IF(expected = actual, 'PASS', 'FAIL') AS result
FROM (
    SELECT 'raw rows in staging (PA 259,415 + BO 148,136)' AS check_name, 407551 AS expected,
           (SELECT COUNT(*) FROM stg_session_audit) AS actual
    UNION ALL SELECT 'staging OK rows = fact_session rows',
           (SELECT COUNT(*) FROM stg_session_audit WHERE dq_status = 'OK'), (SELECT COUNT(*) FROM fact_session)
    UNION ALL SELECT 'fact_session rows = python reference (336,289)', 336289, (SELECT COUNT(*) FROM fact_session)
    UNION ALL SELECT 'sessions without a station in dim_station', 0,
           (SELECT COUNT(*) FROM fact_session f LEFT JOIN dim_station s USING (station_key) WHERE s.station_key IS NULL)
    UNION ALL SELECT 'sessions whose site differs from the station''s site', 0,
           (SELECT COUNT(*) FROM fact_session f JOIN dim_station s USING (station_key) WHERE s.site_key <> f.site_key)
    UNION ALL SELECT 'Palo Alto sessions without a pricing policy', 0,
           (SELECT COUNT(*) FROM fact_session WHERE city_code = 'PA' AND policy_id IS NULL)
    UNION ALL SELECT 'duplicate natural keys (station, start, end, kWh)', 0,
           (SELECT COUNT(*) FROM (SELECT 1 FROM fact_session GROUP BY station_key, start_ts, end_ts, energy_kwh HAVING COUNT(*) > 1) d)
    UNION ALL SELECT 'energy kWh within 0.5 kWh of python (2,860,860.2)', 1,
           (SELECT ABS(SUM(energy_kwh) - 2860860.2) < 0.5 FROM fact_session)
    UNION ALL SELECT 'every calendar day present in dim_date', DATEDIFF('2024-12-31', '2011-07-01') + 1,
           (SELECT COUNT(*) FROM dim_date)
    UNION ALL SELECT 'site-hours loaded = python replay rows', 1393817, (SELECT COUNT(*) FROM fact_site_hour)
) c;
