# Executive summary: the idle-port problem

**Question.** Public EV chargers in Palo Alto and Boulder are often "full". Should the cities add
ports, change prices, or fix operations?

**Data.** 407,551 raw charging sessions published by the two cities (2011-2023), cleaned to 336,289.
The raw files had real defects: in Boulder, 47% of rows were duplicates and a three-month block was
published twice in two date formats. Before/after data-quality score: Boulder 86.7% → 100%.

## Five findings
1. **Idle cars, not too few ports, cause most congestion.** When a Palo Alto site was full, a car
   that had *finished* charging was holding a port 53% of the time (Boulder 33%).
2. **The overstay fee works; the energy price mostly reduces use.** After Palo Alto's 2017 fees,
   sessions fell 43% and idle time per session 41%. A comparison with a site that never billed
   overstay shows the overstay fee itself cut idle time by 0.23 h per session (p = 0.002). It had
   no significant effect on energy bought.
3. **1% of drivers cause half of all idle time.** A small group of all-day parkers (10% of
   regular drivers) accounts for 32% of idle hours.
4. **Silent outages cost 2.4% of demand.** 613 periods when chargers stopped being used without
   anyone noticing. The longest Boulder outages ran 8-11 months.
5. **Boulder demand is growing about 45% a year.** A backtested forecast puts 2024 at about 40k
   sessions (80% range 30k-46k) vs 26k in the last 12 months.

## Recommendations (in priority order)
| # | Action | Value (P50, 80% range) | Confidence |
|---|---|---|---|
| 1 | Boulder: $2/h overstay fee after a 20-min grace period, enforced at every site | **$12.8k/yr** ($9.9k-$15.9k); blocked hours −40%; about 4,600 port-hours freed | Medium: effect transferred from Palo Alto |
| 2 | Both cities: automatic silent-outage detection with a 48-h repair SLA | $1.8k/yr Boulder, $0.1k/yr Palo Alto | High on detection, low on value. A service-quality fix. |
| 3 | Boulder: remove 1 port at each of 3 sites under 8% occupancy | $0.7k/yr each | High |
| 4 | Palo Alto: **do not** add ports at the current price | adding 2 ports loses $3.1k/yr per site | High: negative in every simulation |

Palo Alto's network ran at an estimated **−$17k operating margin in 2019**. Its $0.23/kWh price
roughly covers electricity, not the network and maintenance fees. Pricing for cost recovery, or an
explicit subsidy, is a policy decision the data can inform but not make.

**How to track it.** Blocked hours per site per month; share of long overstays actually billed;
outage-days per station; forecast error against the 80% interval.

**Limits.** Two cities, Level 2 chargers only. Electricity cost, network fees, maintenance and capex
are labelled assumptions with ranges (`data/model/assumptions.csv`). Part of the idle decline in
Palo Alto was an existing trend (a placebo test one year earlier shows −14%), which is why the
recommendation relies on the difference-in-differences estimate rather than the raw before/after.
