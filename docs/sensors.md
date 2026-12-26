# Sensors
Right after installation the most relevant sensors are enabled. More are
available, disabled by default: open your Sonnenbatterie device, click on
"Entities" and enable the ones you're interested in.

Which sensors exist depends on the battery's software: a sensor whose value
the battery doesn't report isn't created.

For the energy sensors (kWh) and the energy dashboard, see
[Energy dashboard](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/docs/energy-dashboard.md).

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
the LED's color. Replace the entity id with the one of your "Status LED"
sensor:

```yaml
type: custom:mushroom-template-card
entity: sensor.sonnenbatterie_status_led
primary: Status LED
secondary: "{{ state_translated(entity) }}"
icon: "{{ 'mdi:led-off' if is_state(entity, 'off') else 'mdi:led-on' }}"
color: >-
  {{ {'white': 'white', 'green': 'green', 'orange': 'orange', 'red': 'red',
      'blue': 'blue', 'purple': 'purple', 'sonnengradient': 'amber'}
     .get(state_attr(entity, 'color'), 'disabled') }}
```

The card shows the animation as text ("Pulsing", "Blinking", …); it doesn't
animate the icon.

---
[← Back to the README](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/README.md)
