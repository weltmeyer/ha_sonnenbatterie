# Energy dashboard
The integration provides the energy sensors (kWh) Home Assistant's energy
dashboard expects, so no Riemann sum (Integral) helpers are needed any more:

| Energy dashboard | Sensor |
|---|---|
| Electricity grid: Energy imported from grid | Grid import energy |
| Electricity grid: Energy exported to grid | Grid export energy |
| Solar panels: Solar production energy | meter production … kwh_imported |
| Home battery storage: Energy charged into the battery | Battery charge energy |
| Home battery storage: Energy discharged from the battery | Battery discharge energy |

Without a meter of its own, the energy dashboard calculates the home
consumption from these fields: grid import − grid export + solar production
\+ battery discharge − battery charge. So it's only correct with all five
fields set. If the home consumption always equals the solar production, the
grid and battery fields are empty or their sensors don't count.

Since Home Assistant 2026.11, the "Home consumption" section also takes a
meter that measures the whole home. On a battery with a single consumption
meter, that's usually the one: "meter consumption … kwh_imported" as "Home
energy", "Current consumption" as "Home power". It doesn't belong in any of
the fields above (e.g. solar production). Devices with their own meters (a
wallbox, a heat pump) go under "Individual electrical devices", as part of the
home consumption.

- Statistics start when a sensor is added to the dashboard; earlier values
  aren't filled in. To compare a day with the Sonnen app, compare a full day
  after the last change.
- The solar production comes from the production meter's own counter, so
  it's exact and keeps counting while Home Assistant isn't running. The
  consumption meter's counter (meter consumption … kwh_imported) is there
  as well.
- Each meter also gets a "meter … error" problem sensor (diagnostic). It
  turns on when the battery reports the meter as faulty. All of the meter's
  values and counters show as unknown meanwhile (a failed meter reports 0
  for everything), so it doesn't put a spike into the energy dashboard when
  it comes back.
- The battery has no counters for the grid and the battery itself. These
  four sensors add up the reported power over time (like the Integral helper
  with the "left" method), so they only count while Home Assistant is
  running, and short power peaks between two updates are missed. A shorter
  scan interval makes them more accurate. Short outages such as the nightly
  maintenance window are bridged with the last power read. Longer outages,
  and gaps of more than 5 minutes (or 3 scan intervals) while Home Assistant
  wasn't running, aren't counted.
- The few watts some batteries report in standby aren't counted as charging
  or discharging (unlike an Integral helper): up to 50 W only count while the
  battery also reports that it's charging or discharging.
- They start at 0. Switching the energy dashboard from your own helpers to
  these sensors starts a new history for those fields; the old one stays.
- In a cascade, these sensors are only created for the master: its values
  cover the whole cascade.

For the live power flow, the energy dashboard also takes power sensors (W).
It expects positive = from the grid / out of the battery:

| Energy dashboard | Sensor | Sign |
|---|---|---|
| Grid power | Grid in/out power, **inverted** | positive = feeding into the grid, negative = from the grid |
| Battery power | Battery charge/discharge power | positive = discharging, negative = charging |

Instead of one sensor, both fields also take two, one per direction: "Grid
in power" (from the grid) and "Grid out power" (into the grid), "Battery
discharge power" and "Battery charge power". These four are disabled by
default.

---
[← Back to the README](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/README.md)
