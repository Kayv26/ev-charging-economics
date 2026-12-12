# Business case: the idle-port problem in public EV charging

## The decision this project supports
A city (or a charge-point operator) runs a public Level 2 charging network. It has three levers:
**price** (per kWh, per hour, or a fee for staying plugged in after charging ends), **capacity**
(add or remove ports), and **operations** (how fast broken chargers get fixed). Each costs money or
goodwill. The project answers: *which lever buys the most usable charging per dollar, and how do
we know?*

## Why it matters
- A port is only useful while it is free. A car that has finished charging but stays plugged in
  ("idle") blocks the next driver exactly as much as a car that is charging.
- Operators usually report *energy sold*. They rarely measure *capacity lost to idle cars* or
  *demand lost to silent outages*, the two things drivers complain about most.
- Adding ports is the default response to "we are full". It costs a lot of capital and does not
  fix the cause if the ports are full of idle cars.

## Data (real, public, no synthetic rows)
| Source | Rows | Period | Fields used |
|---|---|---|---|
| City of Palo Alto open data, EV charging station usage | 259,415 | Jul 2011 - Dec 2020 | station, start/end, plug-in and charging time, kWh, fee, driver id, postcode |
| City of Boulder open data, EV charging station sessions | 148,136 | Jan 2018 - Nov 2023 | station, address, start/end, plug-in and charging time, kWh |

Palo Alto started charging for charging on **1 Aug 2017** ($0.23/kWh plus an overstay fee at most
sites). That change is a natural experiment inside the data.

## Questions
1. How much charger capacity is lost to idle cars, and where? (occupancy replay)
2. Did pricing change behaviour, and which part of the price did it? (interrupted time series,
   within-driver test, difference-in-differences)
3. Who causes the idle time? (driver segmentation, concentration)
4. How much demand is lost to chargers that silently stop working? (anomaly detection)
5. How much demand should Boulder plan for? (forecast with backtest)
6. What is each lever worth in dollars, with honest uncertainty? (unit economics, Monte Carlo scenarios)

## Success measures
- Blocked hours: hours when every port at a site is occupied *and* at least one car is idle.
- Idle hours per session and share of sessions idling more than 2 h.
- Sessions lost to outages as a share of demand.
- Operating margin per port after energy, network and maintenance costs.

## Scope limits (stated up front)
- Level 2 public chargers in two US cities; no DC fast charging.
- Boulder publishes no fees or driver ids, so pricing effects are measured in Palo Alto and
  *transferred* to Boulder as a scenario, with the uncertainty carried through.
- Costs that the data does not contain (electricity tariff, network fees, maintenance, capex) are
  assumptions with ranges and sources (`data/model/assumptions.csv`).
