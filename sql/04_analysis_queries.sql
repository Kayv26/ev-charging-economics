-- =====================================================================================
-- EV charging network economics: analysis queries (MySQL 8.0)
-- Each query answers one business question. Techniques are listed so reviewers can find them.
-- Public chargers only unless stated (is_public = 1 excludes Boulder fleet depots).
-- =====================================================================================
USE ev_charging;
SET SESSION cte_max_recursion_depth = 10000;

-- Q01  How is demand trending month to month?            [CTE, LAG, MoM %]
WITH m AS (
    SELECT f.city_code, d.month_start, COUNT(*) AS sessions, SUM(f.energy_kwh) AS kwh,
           SUM(f.idle_hours) / SUM(f.total_hours) AS idle_share
    FROM fact_session f JOIN dim_date d USING (date_key)
    WHERE f.is_public = 1
    GROUP BY f.city_code, d.month_start
)
SELECT city_code, month_start, sessions, ROUND(kwh) AS kwh, ROUND(idle_share, 3) AS idle_share,
       ROUND(sessions / LAG(sessions) OVER w - 1, 3) AS sessions_mom,
       ROUND(kwh / LAG(kwh) OVER w - 1, 3)           AS kwh_mom
FROM m
WINDOW w AS (PARTITION BY city_code ORDER BY month_start)
ORDER BY city_code, month_start;

-- Q02  Year-over-year growth by month (Boulder)          [self-join on month - 1 year, YoY %]
WITH m AS (
    SELECT d.month_start, COUNT(*) AS sessions, SUM(f.energy_kwh) AS kwh
    FROM fact_session f JOIN dim_date d USING (date_key)
    WHERE f.city_code = 'BO' AND f.is_public = 1
    GROUP BY d.month_start
)
SELECT cur.month_start, cur.sessions, prev.sessions AS sessions_last_year,
       ROUND(cur.sessions / prev.sessions - 1, 3) AS sessions_yoy,
       ROUND(cur.kwh / prev.kwh - 1, 3)           AS kwh_yoy
FROM m cur
JOIN m prev ON prev.month_start = cur.month_start - INTERVAL 1 YEAR
ORDER BY cur.month_start;

-- Q03  Rolling 28-day demand on a gap-free calendar      [date spine, RANGE window with INTERVAL]
WITH daily AS (
    SELECT d.full_date, c.city_code, COUNT(f.session_id) AS sessions
    FROM dim_date d
    CROSS JOIN dim_city c
    LEFT JOIN fact_session f ON f.date_key = d.date_key AND f.city_code = c.city_code AND f.is_public = 1
    WHERE (c.city_code = 'PA' AND d.full_date BETWEEN '2011-07-29' AND '2020-12-31')
       OR (c.city_code = 'BO' AND d.full_date BETWEEN '2018-01-01' AND '2023-11-29')
    GROUP BY d.full_date, c.city_code
)
SELECT city_code, full_date, sessions,
       SUM(sessions) OVER (PARTITION BY city_code ORDER BY full_date
                           RANGE BETWEEN INTERVAL 27 DAY PRECEDING AND CURRENT ROW) AS sessions_28d,
       ROUND(AVG(sessions) OVER (PARTITION BY city_code ORDER BY full_date
                                 RANGE BETWEEN INTERVAL 27 DAY PRECEDING AND CURRENT ROW), 1) AS avg_28d
FROM daily
ORDER BY city_code, full_date;

-- Q04  Which sites carry each city, year by year?        [DENSE_RANK, share of partition total]
WITH y AS (
    SELECT f.city_code, f.site_key, YEAR(f.start_ts) AS yr, SUM(f.energy_kwh) AS kwh, COUNT(*) AS sessions
    FROM fact_session f WHERE f.is_public = 1
    GROUP BY f.city_code, f.site_key, YEAR(f.start_ts)
)
SELECT y.city_code, y.yr, y.site_key, s.site_name, ROUND(y.kwh) AS kwh, y.sessions,
       DENSE_RANK() OVER (PARTITION BY y.city_code, y.yr ORDER BY y.kwh DESC) AS kwh_rank,
       ROUND(y.kwh / SUM(y.kwh) OVER (PARTITION BY y.city_code, y.yr), 3) AS share_of_city
FROM y JOIN dim_site s USING (site_key)
ORDER BY y.city_code, y.yr, kwh_rank;

-- Q05  Station utilisation quartiles                     [NTILE, sessions per port-day]
WITH st AS (
    SELECT f.station_key, f.city_code, COUNT(*) AS sessions,
           DATEDIFF(MAX(f.start_ts), MIN(f.start_ts)) + 1 AS active_days
    FROM fact_session f WHERE f.is_public = 1
    GROUP BY f.station_key, f.city_code
)
SELECT st.city_code, st.station_key, ds.station_name, ds.ports, st.sessions, st.active_days,
       ROUND(st.sessions / (ds.ports * st.active_days), 3) AS sessions_per_port_day,
       NTILE(4) OVER (PARTITION BY st.city_code ORDER BY st.sessions / (ds.ports * st.active_days)) AS utilisation_quartile
FROM st JOIN dim_station ds USING (station_key)
ORDER BY st.city_code, sessions_per_port_day DESC;

-- Q06  When are chargers busy? weekday x hour occupancy   [fact_site_hour, conditional aggregation]
SELECT s.city_code, HOUR(h.hour_ts) AS hour_of_day,
       ROUND(SUM(CASE WHEN d.is_weekend = 0 THEN h.occupied_ph END) / SUM(CASE WHEN d.is_weekend = 0 THEN h.available_ph END), 3) AS weekday_occupancy,
       ROUND(SUM(CASE WHEN d.is_weekend = 1 THEN h.occupied_ph END) / SUM(CASE WHEN d.is_weekend = 1 THEN h.available_ph END), 3) AS weekend_occupancy,
       ROUND(SUM(h.blocked_h) / NULLIF(SUM(h.full_h), 0), 3) AS blocked_share_of_full
FROM fact_site_hour h JOIN dim_site s USING (site_key) JOIN dim_date d USING (date_key)
GROUP BY s.city_code, HOUR(h.hour_ts)
ORDER BY s.city_code, hour_of_day;

-- Q07  Where do drivers find every port taken, and why?  [ranking, blocked = full AND idle car present]
SELECT s.city_code, h.site_key, s.site_name,
       ROUND(SUM(h.full_h)) AS full_hours, ROUND(SUM(h.blocked_h)) AS blocked_hours,
       ROUND(SUM(h.blocked_h) / NULLIF(SUM(h.full_h), 0), 3) AS blocked_share_of_full,
       ROUND(SUM(h.occupied_ph) / SUM(h.available_ph), 3) AS occupancy,
       RANK() OVER (PARTITION BY s.city_code ORDER BY SUM(h.full_h) DESC) AS saturation_rank
FROM fact_site_hour h JOIN dim_site s USING (site_key)
GROUP BY s.city_code, h.site_key, s.site_name
ORDER BY s.city_code, saturation_rank;

-- Q08  Pareto: how concentrated is idle time by site?    [running SUM OVER, cumulative share]
WITH x AS (
    SELECT f.city_code, f.site_key, SUM(f.idle_hours) AS idle_h
    FROM fact_session f WHERE f.is_public = 1 GROUP BY f.city_code, f.site_key
)
SELECT city_code, site_key, ROUND(idle_h) AS idle_hours,
       ROUND(SUM(idle_h) OVER (PARTITION BY city_code ORDER BY idle_h DESC ROWS UNBOUNDED PRECEDING)
             / SUM(idle_h) OVER (PARTITION BY city_code), 3) AS cumulative_share,
       ROW_NUMBER() OVER (PARTITION BY city_code ORDER BY idle_h DESC) AS site_rank
FROM x ORDER BY city_code, site_rank;

-- Q09  The 2017 fee, site by site: 12 months before vs after   [pivot with CASE, before/after deltas]
WITH w AS (
    SELECT f.site_key, f.idle_hours, f.total_hours, f.energy_kwh,
           CASE WHEN f.start_ts < '2017-08-01' THEN 'before' ELSE 'after' END AS period
    FROM fact_session f
    WHERE f.city_code = 'PA' AND f.start_ts >= '2016-08-01' AND f.start_ts < '2018-08-01'
)
SELECT site_key,
       SUM(period = 'before') AS sessions_before, SUM(period = 'after') AS sessions_after,
       ROUND(SUM(period = 'after') / NULLIF(SUM(period = 'before'), 0) - 1, 3) AS sessions_change,
       ROUND(AVG(CASE WHEN period = 'before' THEN idle_hours END), 3) AS idle_h_before,
       ROUND(AVG(CASE WHEN period = 'after'  THEN idle_hours END), 3) AS idle_h_after,
       ROUND(AVG(CASE WHEN period = 'before' THEN idle_hours > 2 END), 3) AS long_idle_before,
       ROUND(AVG(CASE WHEN period = 'after'  THEN idle_hours > 2 END), 3) AS long_idle_after
FROM w GROUP BY site_key ORDER BY site_key;

-- Q10  Is the overstay fee actually billed everywhere?   [expected vs billed fee, residual analysis]
SELECT f.site_key, YEAR(f.start_ts) AS yr,
       COUNT(*) AS sessions_overstaying_1h,
       ROUND(AVG(f.fee_usd - 0.23 * f.energy_kwh > 0.5), 3) AS share_billed_for_overstay,
       ROUND(SUM(f.fee_usd - 0.23 * f.energy_kwh) / SUM(f.idle_hours - 1/3), 2) AS usd_per_overstay_hour
FROM fact_session f
WHERE f.policy_id = 'PA-PAID' AND f.energy_kwh > 0 AND f.idle_hours - 1/3 > 1
GROUP BY f.site_key, YEAR(f.start_ts)
ORDER BY f.site_key, yr;

-- Q11  Do new drivers keep coming back? monthly cohorts  [CTE chain, TIMESTAMPDIFF, retention curve]
WITH act AS (
    SELECT DISTINCT f.user_id, DATE_FORMAT(f.start_ts, '%Y-%m-01') AS active_month
    FROM fact_session f WHERE f.city_code = 'PA' AND f.user_id IS NOT NULL
), coh AS (
    SELECT a.user_id, dd.cohort_month, TIMESTAMPDIFF(MONTH, dd.cohort_month, a.active_month) AS k
    FROM act a JOIN dim_driver dd USING (user_id)
    WHERE dd.cohort_month BETWEEN '2016-01-01' AND '2019-02-01'
)
SELECT cohort_month,
       COUNT(DISTINCT CASE WHEN k = 0  THEN user_id END) AS new_drivers,
       ROUND(COUNT(DISTINCT CASE WHEN k = 1  THEN user_id END) / COUNT(DISTINCT CASE WHEN k = 0 THEN user_id END), 3) AS m1,
       ROUND(COUNT(DISTINCT CASE WHEN k = 3  THEN user_id END) / COUNT(DISTINCT CASE WHEN k = 0 THEN user_id END), 3) AS m3,
       ROUND(COUNT(DISTINCT CASE WHEN k = 6  THEN user_id END) / COUNT(DISTINCT CASE WHEN k = 0 THEN user_id END), 3) AS m6,
       ROUND(COUNT(DISTINCT CASE WHEN k = 12 THEN user_id END) / COUNT(DISTINCT CASE WHEN k = 0 THEN user_id END), 3) AS m12
FROM coh GROUP BY cohort_month ORDER BY cohort_month;

-- Q12  How often do regulars return? median gap between visits   [LAG per driver, median via ROW_NUMBER]
WITH g AS (
    SELECT f.user_id, TIMESTAMPDIFF(HOUR, LAG(f.start_ts) OVER (PARTITION BY f.user_id ORDER BY f.start_ts), f.start_ts) / 24 AS gap_days,
           CASE WHEN f.start_ts < '2017-08-01' THEN 'free' ELSE 'paid' END AS era
    FROM fact_session f WHERE f.city_code = 'PA' AND f.user_id IS NOT NULL AND f.start_ts < '2020-03-01'
), r AS (
    SELECT era, gap_days, ROW_NUMBER() OVER (PARTITION BY era ORDER BY gap_days) AS rn,
           COUNT(*) OVER (PARTITION BY era) AS n
    FROM g WHERE gap_days IS NOT NULL
)
SELECT era, MAX(n) AS repeat_visits, ROUND(AVG(gap_days), 2) AS median_gap_days
FROM r WHERE rn IN (FLOOR((n + 1) / 2), CEIL((n + 1) / 2))
GROUP BY era;

-- Q13  How much idle time comes from the heaviest 1% of drivers?   [NTILE(100), concentration]
WITH d AS (
    SELECT f.user_id, SUM(f.idle_hours) AS idle_h, COUNT(*) AS sessions
    FROM fact_session f
    WHERE f.city_code = 'PA' AND f.user_id IS NOT NULL AND f.policy_id = 'PA-PAID' AND f.start_ts < '2020-03-01'
    GROUP BY f.user_id
), p AS (
    SELECT d.*, NTILE(100) OVER (ORDER BY idle_h DESC) AS pct FROM d
)
SELECT CASE WHEN pct = 1 THEN 'top 1%' WHEN pct <= 10 THEN 'next 9%' ELSE 'other 90%' END AS driver_group,
       COUNT(*) AS drivers, SUM(sessions) AS sessions,
       ROUND(SUM(idle_h) / (SELECT SUM(idle_h) FROM d), 3) AS share_of_idle_hours,
       ROUND(SUM(sessions) / (SELECT SUM(sessions) FROM d), 3) AS share_of_sessions
FROM p GROUP BY driver_group ORDER BY share_of_idle_hours DESC;

-- Q14  Segment economics (segments from python K-means)  [dimension join, share-of-total windows]
SELECT dd.segment, COUNT(DISTINCT f.user_id) AS drivers, COUNT(*) AS sessions,
       ROUND(AVG(f.total_hours), 2) AS avg_plug_h, ROUND(AVG(f.idle_hours), 2) AS avg_idle_h,
       ROUND(SUM(f.fee_usd)) AS fees_usd,
       ROUND(SUM(f.idle_hours) / SUM(SUM(f.idle_hours)) OVER (), 3) AS share_idle_hours,
       ROUND(SUM(f.fee_usd) / SUM(SUM(f.fee_usd)) OVER (), 3) AS share_fees
FROM fact_session f JOIN dim_driver dd USING (user_id)
WHERE dd.segment IS NOT NULL AND f.policy_id = 'PA-PAID' AND f.start_ts < '2020-03-01'
GROUP BY dd.segment ORDER BY sessions DESC;

-- Q15  Dark streaks: consecutive zero-use days per station, built recursively   [WITH RECURSIVE, gaps and islands]
--      Cross-checks the python outage detector with a rule anyone can read: 7+ silent days in a row.
DROP TEMPORARY TABLE IF EXISTS tmp_zero_day;
CREATE TEMPORARY TABLE tmp_zero_day (station_key VARCHAR(8), full_date DATE, PRIMARY KEY (station_key, full_date))
SELECT st.station_key, d.full_date
FROM (SELECT station_key, MIN(DATE(start_ts)) AS first_day, MAX(DATE(start_ts)) AS last_day
      FROM fact_session WHERE is_public = 1 GROUP BY station_key) st
JOIN dim_date d ON d.full_date BETWEEN st.first_day AND st.last_day
LEFT JOIN (SELECT DISTINCT station_key, DATE(start_ts) AS day FROM fact_session) u
       ON u.station_key = st.station_key AND u.day = d.full_date
WHERE u.station_key IS NULL;
DROP TEMPORARY TABLE IF EXISTS tmp_zero_day2;
CREATE TEMPORARY TABLE tmp_zero_day2 (PRIMARY KEY (station_key, full_date)) SELECT * FROM tmp_zero_day;
DROP TEMPORARY TABLE IF EXISTS tmp_zero_day3;   -- MySQL cannot open one temporary table twice per statement
CREATE TEMPORARY TABLE tmp_zero_day3 (PRIMARY KEY (station_key, full_date)) SELECT * FROM tmp_zero_day;

WITH RECURSIVE streak (station_key, start_date, cur_date, len) AS (
    SELECT z.station_key, z.full_date, z.full_date, 1          -- anchor: first silent day of a streak
    FROM tmp_zero_day z
    LEFT JOIN tmp_zero_day2 p ON p.station_key = z.station_key AND p.full_date = z.full_date - INTERVAL 1 DAY
    WHERE p.station_key IS NULL
    UNION ALL
    SELECT s.station_key, s.start_date, n.full_date, s.len + 1 -- extend while the next day is also silent
    FROM streak s
    JOIN tmp_zero_day3 n ON n.station_key = s.station_key AND n.full_date = s.cur_date + INTERVAL 1 DAY
)
SELECT LEFT(station_key, 2) AS city_code, station_key, start_date, MAX(cur_date) AS end_date, MAX(len) AS silent_days,
       (SELECT COUNT(*) FROM fact_outage o WHERE o.station_key = streak.station_key
           AND o.start_date <= MAX(streak.cur_date) AND o.end_date >= streak.start_date) AS matched_python_outages
FROM streak
GROUP BY station_key, start_date
HAVING MAX(len) >= 7
ORDER BY silent_days DESC;

-- Q16  Which stations break most, and how often?         [LAG between events, MTBF, ranking]
WITH o AS (
    SELECT o.*, DATEDIFF(o.start_date, LAG(o.end_date) OVER (PARTITION BY o.station_key ORDER BY o.start_date)) AS days_since_last
    FROM fact_outage o
)
SELECT o.city_code, o.station_key, ds.station_name, COUNT(*) AS outages, SUM(o.days) AS outage_days,
       ROUND(SUM(o.lost_sessions)) AS lost_sessions, ROUND(AVG(o.days_since_last)) AS mean_days_between_outages,
       RANK() OVER (PARTITION BY o.city_code ORDER BY SUM(o.lost_sessions) DESC) AS rank_by_lost_sessions
FROM o JOIN dim_station ds USING (station_key)
GROUP BY o.city_code, o.station_key, ds.station_name
ORDER BY o.city_code, rank_by_lost_sessions
LIMIT 20;

-- Q17  Forecast accuracy by model and horizon week (rolling-origin backtest)   [MAE, WAPE, bias]
SELECT metric, model, FLOOR((h - 1) / 7) + 1 AS horizon_week,
       ROUND(AVG(ABS(forecast - actual)), 2) AS mae,
       ROUND(SUM(ABS(forecast - actual)) / SUM(actual), 3) AS wape,
       ROUND(SUM(forecast - actual) / SUM(actual), 3) AS bias
FROM fact_forecast_backtest
GROUP BY metric, model, horizon_week
ORDER BY metric, horizon_week, mae;

-- Q18  What does the planning forecast imply for 2024?   [actual vs forecast by quarter, implied YoY]
WITH q AS (
    SELECT metric, YEAR(full_date) AS yr, QUARTER(full_date) AS qtr,
           SUM(actual) AS actual, SUM(forecast) AS forecast, SUM(p10) AS p10, SUM(p90) AS p90,
           COUNT(actual) AS actual_days
    FROM fact_forecast_daily GROUP BY metric, YEAR(full_date), QUARTER(full_date)
)
SELECT cur.metric, cur.qtr, ROUND(prev.actual) AS actual_2023, ROUND(cur.forecast) AS forecast_2024,
       ROUND(cur.p10) AS p10_2024, ROUND(cur.p90) AS p90_2024,
       ROUND(cur.forecast / prev.actual - 1, 3) AS implied_yoy
FROM q cur JOIN q prev ON prev.metric = cur.metric AND prev.qtr = cur.qtr AND prev.yr = 2023
WHERE cur.yr = 2024 AND prev.actual_days >= 89
ORDER BY cur.metric, cur.qtr;

-- Q19  Which sites cover their costs? P&L and distance to break-even   [model table, ranking]
SELECT p.city_code, p.site_key, s.site_name, p.ports, p.sessions, ROUND(p.revenue) AS revenue,
       ROUND(p.energy_cost) AS energy_cost, ROUND(p.network_fees + p.maintenance) AS fixed_costs,
       ROUND(p.operating_margin) AS operating_margin, ROUND(p.occupancy, 3) AS occupancy,
       ROUND(p.breakeven_occupancy, 3) AS breakeven_occupancy,
       ROUND(p.occupancy - p.breakeven_occupancy, 3) AS gap_to_breakeven,
       RANK() OVER (PARTITION BY p.city_code ORDER BY p.margin_per_port DESC) AS margin_rank
FROM model_site_pnl p JOIN dim_site s USING (site_key)
ORDER BY p.city_code, margin_rank;

-- Q20  Scenario results with their key drivers           [JSON extraction]
SELECT scenario_id, scenario, city_code, ROUND(p10) AS p10_usd, ROUND(p50) AS p50_usd, ROUND(p90) AS p90_usd,
       detail ->> '$.idle_change_pct'       AS s1_idle_change,
       detail ->> '$.blocked_hours_after'   AS s1_blocked_hours_after,
       detail ->> '$.recovered_sessions'    AS s2_recovered_sessions,
       detail ->> '$.prob_positive'         AS s3_prob_positive
FROM model_scenario ORDER BY scenario_row;

-- Q21  Energy per session distribution                   [CUME_DIST percentiles]
WITH c AS (
    SELECT city_code, energy_kwh, CUME_DIST() OVER (PARTITION BY city_code ORDER BY energy_kwh) AS cd
    FROM fact_session WHERE is_public = 1 AND no_charge = 0
)
SELECT city_code,
       MIN(CASE WHEN cd >= 0.10 THEN energy_kwh END) AS p10_kwh,
       MIN(CASE WHEN cd >= 0.50 THEN energy_kwh END) AS p50_kwh,
       MIN(CASE WHEN cd >= 0.90 THEN energy_kwh END) AS p90_kwh,
       MIN(CASE WHEN cd >= 0.99 THEN energy_kwh END) AS p99_kwh
FROM c GROUP BY city_code;

-- Q22  Weekday vs weekend: median plug-in time           [median with ROW_NUMBER, CTE]
WITH r AS (
    SELECT f.city_code, d.is_weekend, f.total_hours,
           ROW_NUMBER() OVER (PARTITION BY f.city_code, d.is_weekend ORDER BY f.total_hours) AS rn,
           COUNT(*)     OVER (PARTITION BY f.city_code, d.is_weekend) AS n
    FROM fact_session f JOIN dim_date d USING (date_key) WHERE f.is_public = 1
)
SELECT city_code, IF(is_weekend, 'weekend', 'weekday') AS day_type, MAX(n) AS sessions,
       ROUND(AVG(total_hours), 2) AS median_plug_hours
FROM r WHERE rn IN (FLOOR((n + 1) / 2), CEIL((n + 1) / 2))
GROUP BY city_code, is_weekend ORDER BY city_code, is_weekend;

-- Q23  Hand-offs: how fast is a port reused after a car leaves?   [LEAD per station]
WITH n AS (
    SELECT f.city_code, f.station_key, f.end_ts,
           LEAD(f.start_ts) OVER (PARTITION BY f.station_key ORDER BY f.start_ts) AS next_start
    FROM fact_session f WHERE f.is_public = 1
)
SELECT city_code, COUNT(*) AS handoffs,
       ROUND(AVG(TIMESTAMPDIFF(MINUTE, end_ts, next_start) BETWEEN 0 AND 15), 3) AS share_reused_within_15_min,
       ROUND(AVG(TIMESTAMPDIFF(MINUTE, end_ts, next_start) < 0), 3) AS share_overlapping_two_port_station
FROM n WHERE next_start IS NOT NULL GROUP BY city_code;

-- Q24  Data-quality funnel from raw rows to clean facts   [staging audit, window share]
SELECT city_code, dq_status, COUNT(*) AS rows_,
       ROUND(COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY city_code), 4) AS share_of_raw
FROM stg_session_audit
GROUP BY city_code, dq_status
ORDER BY city_code, rows_ DESC;

-- Q25  Which assumptions move the answer most?          [assumption register, relative range]
SELECT assumption_id, value, low, high, unit, kind,
       ROUND((high - low) / NULLIF(value, 0), 2) AS relative_range, source
FROM model_assumption
WHERE kind = 'assumption'
ORDER BY relative_range DESC;
