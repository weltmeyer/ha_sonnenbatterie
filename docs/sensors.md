# Sensors and controls
Right after installation the most relevant sensors are enabled. The others
are disabled by default (marked "off" below): open your Sonnenbatterie
device, click on "Entities" and enable the ones you're interested in.

Which entities exist depends on the battery: a sensor whose value the battery
doesn't report isn't created. In a cascade, the sensors marked "master" only
exist on the master (see
[Cascades](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/docs/cascades.md)).

For the energy sensors (kWh) and the energy dashboard, see
[Energy dashboard](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/docs/energy-dashboard.md).

## Overview

### Live values
| Sensor | Default | Meaning |
|---|---|---|
| Sonnenbatterie | on | Charging, discharging or standby |
| Current consumption | on | The home's consumption (W), master |
| Average consumption | off | The battery's running average of the consumption (W), master |
| Current production | on | Solar production (W), master |
| Grid in/out power | on | Positive = feeding into the grid, negative = taken from the grid (W), master |
| Grid in power, Grid out power | off | The same split into two positive values (W), master |
| Battery charge/discharge power | on | Positive = discharging, negative = charging (W) |
| Battery charge power, Battery discharge power | off | The same split into two positive values (W) |
| Battery percentage (user) | on | State of charge as the sonnen app shows it (USOC) |
| Battery percentage (real) | off | State of charge including the part the battery keeps for itself (RSOC) |
| Net frequency | on | Grid frequency (Hz) |
| System Status | on | The battery's system status, e.g. `OnGrid` |
| Operating Mode | on | The current operating mode (manual, automatic, time of use, …) |

### Battery
| Sensor | Default | Meaning |
|---|---|---|
| Battery cycles | on | Charge cycles |
| Battery health | on | State of health (%) |
| Minimum cell temperature, Maximum cell temperature | on | Coldest and warmest cell (°C) |
| Battery total installed capacity, Battery usable installed capacity | off | Capacity of all modules (Wh); usable: without the part the battery keeps for itself |
| Battery total remaining capacity, Battery usable remaining capacity | off | Energy stored right now (Wh), total and usable |
| Battery capacity per module, Battery module count | off | The modules (Wh each, number) |
| Max. charge/discharge power | on | The inverter's maximum power (W); on a cascade master the whole cascade's, master |

### Solar (PV) and inverter
| Sensor | Default | Meaning |
|---|---|---|
| PV string N current, power, voltage | off | Per PV string: DC current (A), power (W) and voltage (V); one set per string the battery reports |
| Inverter IPV 1/2, Inverter hybrid solar power 1/2, Inverter UPV 1/2 | off | PV inputs 1 and 2 of a hybrid inverter: current (A), power (W), voltage (V) |
| Battery system IPV, PPV, UPV | off | PV current (A), power (W) and voltage (V) as reported by the battery system |
| Battery system max temperature | off | The inverter's highest temperature (°C) |

### Power meters
Every power meter of the battery (production and consumption, master)
gets its own sensors, named after the meter, e.g. "meter production 1 …":

| Sensor | Default | Meaning |
|---|---|---|
| meter … kwh_imported | on | The meter's own energy counter (kWh), usable in the energy dashboard |
| meter … kwh_exported | off | The counter in the other direction (kWh) |
| meter … w_total, w_l1 … w_l3 | off | Power in total and per phase (W) |
| meter … a_l1 … a_l3 | off | Current per phase (A) |
| meter … v_l1_n …, v_l1_l2 … | off | Voltage per phase and between phases (V) |
| meter … error | on | Problem sensor: on while the battery reports the meter as faulty |

### Settings and status
| Sensor | Default | Meaning |
|---|---|---|
| Backup buffer | on | The battery reserve (%), set with "Set battery reserve" below |
| JSON-API read access, JSON-API write access | on | Whether the battery's local API allows reading and writing (set in the battery's web interface); the controls below need write access |
| ToU max power consumption | on | The maximum power from the grid the battery allows in time-of-use schedules (W), master |
| Cascading role | off | Master, slave or no cascade |
| Cascade members | on | Number of batteries in the cascade, with their serial numbers and status as attributes, master |
| Battery care active | on | See [below](#battery-care) |
| Status LED, Status LED brightness | on, off | See [below](#status-led) |

### Problems (binary sensors)
| Sensor | Default | Meaning |
|---|---|---|
| Discharging blocked | on | See [below](#discharging-blocked) |
| Inverter over temperature | off | The inverter shut down because of its temperature |
| Critical BMS alarm | off | The battery management reports a critical alarm |
| Hardware shutdown | off | The battery was shut down by its hardware |
| Grid abnormal | off | The battery considers the grid abnormal |
| Grid detached | off | The battery is disconnected from the grid (e.g. backup operation) |

## Controls
The controls write to the battery. They only exist if the battery's local
JSON API allows writing ("JSON-API write access", enabled in the battery's
web interface) and not on a cascade's slaves, which the master controls. The
same functions are available as
[actions](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/docs/actions.md).

| Control | Meaning |
|---|---|
| Operating mode | `manual`, `automatic` (self-consumption), `timeofuse`, `optimizing` |
| Force charge (W) | Charge the battery with this power (from solar or the grid); 0 = off |
| Force discharge (W) | Discharge the battery with this power (into the home, the rest into the grid); 0 = off |
| Set battery reserve (%) | The share the battery keeps for backup (same value as "Backup buffer") |
| Reset forced charge, Reset forced discharge, Reset charge/discharge | Set the forced charge, the forced discharge or both back to 0 |

- Force charge and force discharge only have an effect in the `manual` or
  `automatic` operating mode, see
  [`charge_battery`](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/docs/actions.md#charge_batterypowerpower)
  for the details.
- Both share one setpoint on the battery: setting one sets the other to 0.
- The battery can't report the setpoint back: the sliders show the last
  value set from Home Assistant (also by the buttons and actions), 0 after
  a restart.
- The maximum is the battery's maximum power (on a cascade master the
  whole cascade's).

## Discharging blocked
"Discharging blocked" is on while the battery doesn't allow discharging,
typically when its battery management (BMS) considers it empty. This can
happen while the charge level still shows a few percent: the battery's own
dashboard then shows 0 %, Home Assistant the battery's estimate.

Its attributes show the BMS's discharge current limit and the lowest cell
voltage, for the whole battery and per module (`modules`): the module with a
limit of 0 A is the one that blocks. These attributes change with every
update and aren't stored in the history.

## Battery care
"Battery care active" is on while the battery does a full charge for
maintenance (e.g. after weeks without one). Its attributes show the reason,
the LED status and the time since the last full charge.

## Status LED
"Status LED" shows what the LED ring on the battery's front is doing, e.g.
"Pulsing white" or "Blinking purple" (software update), or "Off". Its
attributes have the parts separately, e.g. for a dashboard card:

| Attribute | Example |
|---|---|
| `animation` | `pulsing`, `blinking`, `solid`, `rotating`, `off` |
| `color` | `white`, `green`, `orange`, `red`, `blue`, `purple`, `sonnengradient` |
| `brightness` | `100` (%) |
| `status` | `0x01 - ONGRID_READY` |

"Status LED brightness" has the brightness as a sensor of its own (disabled
by default).

The LED values are read every few minutes (with the default update interval
every 3 minutes), so a short change may show up late or not at all.

### A card for the status LED
Without any custom cards, a Tile card with the "Status LED" sensor shows its
state, e.g. "Pulsing white".

With the [Mushroom](https://github.com/piitaya/lovelace-mushroom) template
card (Mushroom 5.5 needs Home Assistant 2026.9 or newer), the icon also takes
the LED's color, shown as a ring like the one on the battery. Replace the entity id with the one of your "Status LED"
sensor:

```yaml
type: custom:mushroom-template-card
entity: sensor.sonnenbatterie_status_led
primary: Status LED
secondary: "{{ state_translated(entity) }}"
icon: >-
  {{ 'mdi:circle-off-outline' if is_state(entity, 'off')
     else 'mdi:loading' if states(entity).startswith('rotating_')
     else 'mdi:circle-outline' }}
color: >-
  {{ {'white': 'grey', 'green': 'green', 'orange': 'orange', 'red': 'red',
      'blue': 'blue', 'purple': 'purple', 'sonnengradient': 'amber'}
     .get(states(entity).split('_')[-1], 'disabled') }}
```

The card shows the animation as text ("Pulsing", "Blinking", …); it doesn't
animate the icon.

With [button-card](https://github.com/custom-cards/button-card) (7.x), the
icon also pulses, blinks or rotates like the ring:

```yaml
type: custom:button-card
entity: sensor.sonnenbatterie_status_led
name: Status LED
show_state: true
state_display: "[[[ return helpers.localize(entity) ]]]"
icon: |
  [[[
    if (entity.state === 'off') return 'mdi:circle-off-outline';
    if (entity.state.startsWith('rotating_')) return 'mdi:loading';
    return 'mdi:circle-outline';
  ]]]
extra_styles: |
  @keyframes sb-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.25; } }
  @keyframes sb-blink { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }
  @keyframes sb-rotate { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
styles:
  icon:
    - color: |
        [[[
          const colors = {white: 'var(--grey-color)', green: '#43a047',
                          orange: '#fb8c00', red: '#e53935', blue: '#1e88e5',
                          purple: '#8e24aa', sonnengradient: '#f4a100'};
          const color = entity.state.split('_').pop();
          return colors[color] || 'var(--disabled-text-color)';
        ]]]
    - animation: |
        [[[
          const animation = entity.state.split('_')[0];
          if (animation === 'pulsing') return 'sb-pulse 2s ease-in-out infinite';
          if (animation === 'blinking') return 'sb-blink 1s infinite';
          if (animation === 'rotating') return 'sb-rotate 2s linear infinite';
          return 'none';
        ]]]
```

The speeds are approximations; the battery doesn't report how fast the ring
pulses or blinks. "Rotating sonnen gradient" shows as a rotating orange arc,
a white LED as a grey icon so it stays visible on a light theme. Both cards
take the color and animation from the state (`pulsing_white` etc.), so you
can try them out by setting the state in Developer tools → States.

The [sonnenBatterie Eclipse Card](https://github.com/TableByteStudio/sonnenbatterie-eclipse-card)
(a community card made for this integration) draws the whole ring, with its
color and animation, plus the charge level and power. It finds the battery's
sensors through the device, so you only pick the battery in the card's
editor. Install it in _Settings → Marketplace_ as a custom repository of type
"Dashboard" (`https://github.com/TableByteStudio/sonnenbatterie-eclipse-card`),
then add it like this (the device id is filled in by the editor):

```yaml
type: custom:sonnenbatterie-eclipse-card
device_id: 0123456789abcdef
style: realistic
```

Without the "Status LED" sensor (before version 2026.12.4) it guesses the
ring from the system status and battery care. See its README for all
options.

---
[← Back to the README](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/README.md)
