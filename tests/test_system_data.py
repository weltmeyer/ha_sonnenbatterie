"""/api/system_data is optional: batteries that answer it with a server error
(or not at all) still load, with the values from the other endpoints (#180)."""

import logging

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr

from custom_components.sonnenbatterie.coordinator import system_data_unavailable

from .fake_battery import PASSWORD
from .helpers import (
    coordinator,
    point_slaves_to,
    refresh,
    sensor_id,
    setup_battery,
    state,
)

SERIAL = "100000"
MASTER = "200001"


def model(hass, entry) -> str:
    device, = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return device.model


def unavailable_messages(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if "system_data not available" in r.getMessage()]


async def test_setup_without_system_data(hass, make_battery, caplog):
    """Set up while system_data answers 500: serial and model from
    battery_system, every slow endpoint still read, entities available."""
    battery = await make_battery("single")
    model_name = battery.endpoints["battery_system"]["data"]["battery_system"]["system"]["model_name"]
    battery.set_error("system_data", 500)
    with caplog.at_level(logging.INFO):
        entry = await setup_battery(hass, battery)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["serial_number"] == SERIAL
    assert model(hass, entry) == model_name
    coord = coordinator(hass, entry)
    assert "system_data" not in coord.latestData
    for key in ("configurations", "api_configuration", "latestdata", "commissioning_settings"):
        assert key in coord.latestData, key
    assert state(hass, sensor_id(hass, SERIAL, "state_battery_inout")) not in (None, "unavailable")

    await refresh(hass, entry, slow=True)
    assert coord.last_update_success
    # logged once (config flow, coordinator), not on every slow cycle
    assert len(unavailable_messages(caplog)) == 2


async def test_cascade_role_without_system_data(hass, make_battery):
    """The cascade role then comes from v2/configurations (primary)."""
    battery = await make_battery("cascade_master")
    point_slaves_to(battery, {})
    battery.set_error("system_data", 500)
    entry = await setup_battery(hass, battery, username="Installer")
    coord = coordinator(hass, entry)
    assert coord.cascading_role == "master"
    assert state(hass, sensor_id(hass, MASTER, "state_grid_inout")) not in (None, "unavailable")


async def test_existing_entry_reloaded(hass, make_battery):
    """#180: an entry set up before; the battery now answers system_data
    with 500. Reloading (or restarting Home Assistant) used to fail with
    KeyError 'system_data' in device_info."""
    battery = await make_battery("single")
    entry = await setup_battery(hass, battery)
    battery.set_error("system_data", 500)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert state(hass, sensor_id(hass, SERIAL, "state_battery_inout")) not in (None, "unavailable")


async def test_system_data_fails_later(hass, make_battery, caplog):
    """A battery that stops answering system_data keeps its last values; the
    update succeeds. Logged when it fails and when it's back."""
    battery = await make_battery("single")
    entry = await setup_battery(hass, battery)
    coord = coordinator(hass, entry)
    before = model(hass, entry)
    good = battery.endpoints["system_data"]

    battery.set_error("system_data", 503)
    with caplog.at_level(logging.INFO):
        await refresh(hass, entry, slow=True)
        await refresh(hass, entry, slow=True)
    assert coord.last_update_success
    assert coord.latestData["system_data"] == good["data"]
    assert model(hass, entry) == before
    assert len(unavailable_messages(caplog)) == 1

    battery.endpoints["system_data"] = good
    with caplog.at_level(logging.INFO):
        await refresh(hass, entry, slow=True)
    assert any("system_data available again" in r.getMessage() for r in caplog.records)


async def test_other_system_data_errors_still_fail(hass, make_battery):
    """Only a server error or no answer counts as "not available": e.g. a 404
    still fails the setup, as before."""
    battery = await make_battery("single")
    battery.set_error("system_data", 404)
    result = await hass.config_entries.flow.async_init("sonnenbatterie", context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "login"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "ip_address": battery.address, "username": "User", "password": PASSWORD,
        "auth_token": "", "scan_interval": 30, "sonnenbatterie_debug": False})
    assert result["errors"]


@pytest.mark.parametrize(("error", "expected"), [
    (TimeoutError(), True),
    (aiohttp.ClientResponseError(None, (), status=500), True),
    (aiohttp.ClientResponseError(None, (), status=401), False),
    (aiohttp.ClientConnectorError(None, OSError("refused")), False),
])
def test_system_data_unavailable(error, expected):
    assert system_data_unavailable(error) is expected
