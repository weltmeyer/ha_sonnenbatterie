"""Discharging blocked: status.dischargeNotAllowed, with the BMS's discharge
limits per module as attributes (#163)."""

from homeassistant.helpers import entity_registry as er

from custom_components.sonnenbatterie.const import DOMAIN

from .helpers import refresh, setup_battery

SERIAL = "100000"


def entity_id(hass) -> str | None:
    return er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"binary_sensor.sonnenbatterie_{SERIAL}_discharge_not_allowed")


async def test_discharge_blocked(hass, make_battery):
    battery = await make_battery("single")
    entry = await setup_battery(hass, battery)
    eid = entity_id(hass)
    assert eid
    state = hass.states.get(eid)
    assert state.state == "off"
    assert state.attributes["discharge_current_limit"] == 79.94
    assert len(state.attributes["modules"]) == 4

    # #163: one module's BMS allows no discharge, its weakest cell is low
    for key in ("v1/status", "v2/status"):
        battery.endpoints[key]["data"]["dischargeNotAllowed"] = True
    data = battery.endpoints["battery"]["data"]
    data["measurements"]["battery_status"].update(dischargecurrentlimit="0.000", minimumcellvoltage="2.913")
    data["module_log"]["1"]["Module_Status"].update(dischargecurrentlimit="0", minimumcellvoltage="2913")
    await refresh(hass, entry)

    state = hass.states.get(eid)
    assert state.state == "on"
    assert state.attributes["discharge_current_limit"] == 0
    assert state.attributes["minimum_cell_voltage"] == 2.913
    module = state.attributes["modules"][0]
    assert module["module"] == "1"
    assert module["discharge_current_limit"] == 0
    assert module["minimum_cell_voltage"] == 2.913
    assert state.attributes["modules"][1]["discharge_current_limit"] == 39.97


async def test_without_field(hass, make_battery):
    """Firmware without dischargeNotAllowed: no entity."""
    battery = await make_battery("single")
    for key in ("v1/status", "v2/status"):
        battery.endpoints[key]["data"].pop("dischargeNotAllowed")
    await setup_battery(hass, battery)
    assert entity_id(hass) is None
