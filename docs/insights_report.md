# Insights report

Each finding follows the same structure: **observation → diagnosis → impact → recommendation →
expected outcome → how to measure it**. Numbers come from `data/model/*.csv`, the notebooks and
the SQL queries (Qnn = `sql/04_analysis_queries.sql`).

---

## 1. One in two "no free charger" hours is caused by a car that has already finished charging
**Observation.** In Palo Alto, sites were completely full for 52.6% of the time with at least one
idle car present (blocked hours / full hours). In Boulder the figure is 32.8%. Idle time is 22% of all
plug-in time in Palo Alto and 24% in Boulder (occupancy replay, Q07).

**Diagnosis.** Drivers park for their errand or workday, not for their charge. The median charge takes
1.8 h in Palo Alto and 1.4 h in Boulder, but the car stays for the length of the stay. Capacity problems at
busy sites are mostly a *turnover* problem, not a *port count* problem.

**Impact.** At Webster St (Palo Alto's busiest site) 229 of 448 full hours in 2019 were blocked.
Across the Boulder network, 1,994 blocked hours in the last 12 months.

**Recommendation.** Manage turnover before adding hardware: an overstay fee after a short grace
period, plus a "charging complete, please move" notification.

**Expected outcome.** See finding 2 for the measured effect and scenario S1 for Boulder.

**Measure.** Blocked hours per site per month; share of sessions idle > 2 h.

---

## 2. The overstay fee, not the energy price, cleared the ports
**Observation.** After Palo Alto introduced fees on 1 Aug 2017, on a fixed panel of 17 stations
(trend, season and autocorrelation controlled):

| Metric | Effect | 95% CI |
|---|---:|---|
| Sessions per station | -42.7% | -46.4% to -38.8% |
| Idle hours per session | -41.3% | -50.5% to -32.1% |
| Sessions idle > 2 h | -53.7% | -63.9% to -43.5% |
| Plug-in hours per session | -19.9% | -22.8% to -17.0% |

A placebo break one year earlier shows no session effect (-0.6%, p = 0.95). It does show a smaller
idle drift (-13.6%, p = 0.03), so part of the idle drop is a continuing trend. Two stronger designs
isolate the fee:
- **Within driver:** 907 drivers active both years idled 0.45 h → 0.25 h per session; 62% idled less
  (Wilcoxon p < 1e-16).
- **Difference-in-differences:** one site (Rinconada Library) charged for energy but never billed
  overstay. Idle time fell 0.15 h there and **0.23 h more** at the overstay sites (95% CI 0.09-0.37 h,
  p = 0.002). Energy per session did not change significantly (p = 0.09).

**Diagnosis.** Drivers respond to the part of the price that is tied to the behaviour.
An energy price mostly reduces *how often* people charge (sessions −43%). An overstay fee reduces
*how long they block the port*. The billed amounts confirm the mechanism: fee ≈ $0.231 per kWh +
$0.88 per overstay hour. Billing is uneven: 94-99% of long overstays are billed at strict sites,
55-75% at Bryant and Hamilton, none at Rinconada, and Mitchell Park only from Feb 2019 (Q10).

**Impact.** The energy price cost Palo Alto 43% of its sessions, which is demand it may have wanted
to keep for climate goals. Most of the congestion benefit came from the overstay component.

**Recommendation.** Keep the energy price near cost. Put the price signal on overstay, and enforce
it consistently at every site.

**Expected outcome.** Idle time down about 0.23 h per session with little effect on energy sold.

**Measure.** Share of >1 h overstays actually billed, per site per month (Q10); idle hours per session.

---

## 3. 1% of drivers create half of all idle time
**Observation.** In the paid era, the top 1% of Palo Alto drivers by idle hours (149 people) caused
**50.0% of all idle hours** while taking 22% of sessions (Q13). K-means segmentation (1,879 drivers
with 10+ sessions) finds "All-day parkers" are 10% of drivers but 32% of idle hours. Their median
plug-in time is 4.0 h, and 43% of their sessions last over 4 h.

**Diagnosis.** Idle time is a habit of a small, identifiable group, mostly weekday commuters
who use public chargers as all-day parking.

**Impact.** Policy aimed at everyone (higher energy prices) hits the 90% who cause 12% of the problem.

**Recommendation.** Target the few: overstay billing, a monthly "idle hours" email to account holders
above a threshold, and steering all-day parkers to low-power or workplace chargers.

**Measure.** Idle-hour share of the top 1% (Q13), tracked monthly.

---

## 4. Silent outages cost 2.4% of demand and are invisible in standard reports
**Observation.** 613 outages: runs of zero-use days that are very unlikely (p < 1%) given the
station's normal demand. Together 7,053 station-days and about **8,163 lost sessions (2.4% of
demand)**. The longest Boulder outages lasted 8-11 months (BO-004, BO-036). A plain recursive-SQL
check for 7+ silent days (Q15) finds the same long outages.

**Diagnosis.** Nobody watches usage per station. A charger that stops reporting looks like a quiet
charger.

**Impact.** Small in money: recovering outages after 48 h is worth about $1.8k/yr in Boulder and $0.1k/yr in
Palo Alto (scenario S2). Large in trust: the driver who finds a dead charger for months is the one who
writes to the council.

**Recommendation.** Run the outage detector daily and open a ticket automatically. Make the repair
SLA a contract term with the network provider.

**Measure.** Outage-days per station per quarter; median days from detection to repair.

---

## 5. Boulder demand is growing about 40-50% a year; plan capacity on a backtested forecast
**Observation.** Boulder public sessions grew 45% year on year (26.4k in Dec 2022-Nov 2023 vs
18.2k the year before). ETS (Holt-Winters)
beats the naive same-weekday benchmark by 24% MAE on a 4-week horizon (WAPE 12.4%, 8 rolling folds).
For 13-month planning, a Poisson model with yearly seasonality wins the 91-day backtest (MAE −16% vs
naive). It projects **39.7k sessions in 2024** (80% interval 29.6k-45.7k) vs 26.3k in the last 12 months.

**Diagnosis.** EV adoption is still compounding. The planning model extrapolates the trend, and its
91-day backtest shows a +7% bias, so the central case is optimistic.

**Impact.** At this growth, Boulder's busiest sites (3172 Broadway, 5660 Sioux Dr, 600 Baseline Rd,
occupancy 27-37%) approach Palo Alto's congestion levels within about a year.

**Recommendation.** Introduce turnover management (finding 2) *before* the busy sites saturate.
Re-run the forecast quarterly and add ports only where blocked hours keep rising *after* overstay
billing.

**Measure.** Forecast error each quarter vs the 80% interval; blocked hours at the top 5 sites.

---

## 6. At $0.23/kWh, Palo Alto charging does not cover its running costs, and new ports would deepen the loss
**Observation.** 2019 Palo Alto P&L (8 sites, 60 ports): revenue $110k, energy $88k (at an assumed
$0.20/kWh), network fees $16k, maintenance $24k → **operating margin −$17k**. Break-even occupancy is
30-64% against actual 13-31% (Q19).

**Diagnosis.** The price is set to recover electricity, not the per-port fixed costs, and the
overstay revenue is too small to close the gap.

**Impact.** Every added port adds about $660/yr in fixed cost plus about $800/yr of capital.

**Recommendation.** Treat the network as a public service with an explicit subsidy, or price for
cost recovery (energy + fixed cost per session). Do not add ports where blocked hours, not full
hours, are the problem.

---

## Scenarios (Monte Carlo, 10,000 draws; ranges in `assumptions.csv`)
| ID | Scenario | P10 | P50 | P90 | Key assumptions |
|---|---|---:|---:|---:|---|
| S1 | Boulder adds a $2/h overstay fee after 20 min | $9.9k | **$12.8k** | $15.9k | idle −33% (Palo Alto DiD, CI −12% to −53%); 95% of overstays billed (range 60-100%); Boulder tariff for extra sessions |
| S2 | Fix silent outages within 48 h, Boulder | $1.6k | $1.8k | $1.8k | recovered sessions valued at the published hourly tariff |
| S2 | Same, Palo Alto | $0.0k | $0.1k | $0.2k | energy margin only ($0.23 price − $0.15-0.25 cost) |
| S3 | Add 2 ports at each of the 3 most-saturated Palo Alto sites | −$3.8k | **−$3.1k** each | −$2.5k | capex $5-15k/port over 8-12 yrs; 40-90% of turned-away drivers captured; P(positive) = 0 |
| S3 | Remove 1 port at each of 3 Boulder sites under 8% occupancy | $0.6k | $0.7k each | $0.8k | network + maintenance saved; fewer than 10 full hours a year now |

S1 also cuts Boulder blocked hours from 1,994 to about 1,197 (−40%) and frees about 4,600 port-hours a
year, roughly 370 extra sessions served without new hardware.

**Priority:** (1) enforce and extend overstay billing (S1), (2) automate outage detection (S2) for
service quality, (3) consolidate the three idle Boulder ports (S3 remove), (4) do **not** add Palo
Alto ports at the current price (S3 add).
