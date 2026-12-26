"""API-key-only mode (fork feature): no user name/password, only the static Auth-Token."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.sonnenbatterie.const import DOMAIN
from custom_components.sonnenbatterie.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .fake_battery import TOKEN
from .helpers import control_id, coordinator, refresh, sensor_id, state
from .test_writes import SERIAL, press, set_slider, sliders


async def add_with_api_key(hass, battery):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.MENU
    assert set(result["menu_options"]) == {"login", "api_key"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "api_key"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "ip_address": battery.address, "auth_token": TOKEN,
        "scan_interval": 30, "sonnenbatterie_debug": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    return result["result"]


async def test_setup_without_login(hass, make_battery):
    battery = await make_battery("single", write_access=True)
    entry = await add_with_api_key(hass, battery)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["username"] == "" and entry.data["password"] == ""
    assert coordinator(hass, entry)._token_only
    assert battery.logins == 0
    # the v1-only sensors are not created without a login
    assert sensor_id(hass, SERIAL, "tou_max_power") is None
    assert sensor_id(hass, SERIAL, "battery_system_health") is None
    assert state(hass, sensor_id(hass, SERIAL, "state_setpoint")) is not None


async def test_writes_and_read_back(hass, make_battery):
    """Sliders write with the token and show the battery's read-back (latestdata.SetPoint_W)."""
    battery = await make_battery("single", write_access=True)
    entry = await add_with_api_key(hass, battery)
    assert control_id(hass, "number", SERIAL, "number_charge") is not None
    await set_slider(hass, "number_charge", 1000)
    assert battery.posts()[-1] == "v2/setpoint/charge/1000"
    assert sliders(hass) == ("1000", "0")
    await set_slider(hass, "number_discharge", 500)
    assert sliders(hass) == ("0", "500")
    assert state(hass, sensor_id(hass, SERIAL, "state_setpoint")) == "500"
    await press(hass, "button_reset_all")
    assert sliders(hass) == ("0", "0")
    assert battery.logins == 0
    assert entry.state is ConfigEntryState.LOADED


async def test_inverter_endpoint_refused(hass, make_battery):
    """#171 without a login: a 401 on /api/v2/inverter must not fail every
    update. The endpoint is asked for once, then left alone; everything else keeps working."""
    battery = await make_battery("single", write_access=True)
    battery.set_error("v2/inverter", 401)
    entry = await add_with_api_key(hass, battery)
    assert entry.state is ConfigEntryState.LOADED
    coord = coordinator(hass, entry)
    for _ in range(coord.SLOW_POLL_EVERY + 1):
        await refresh(hass, entry)
    assert coord.last_update_success
    assert not coord._v2_inverter_supported
    assert battery.requests.count(("GET", "v2/inverter")) == 1
    assert coord.latestData["inverter"] == {}
    assert state(hass, sensor_id(hass, SERIAL, "state_setpoint")) is not None
    assert battery.logins == 0


async def test_wrong_token_still_fails(hass, make_battery):
    """The inverter guard must not hide a wrong token: the other endpoints answer 401 too."""
    battery = await make_battery("single", write_access=True)
    entry = await add_with_api_key(hass, battery)
    coord = coordinator(hass, entry)
    assert coord.has_fresh_data
    coord.sbconn.sb2._api_token = "wrong"      # noqa: SLF001 - what a revoked token looks like
    await refresh(hass, entry)
    # the last known values are kept for a while (maintenance window logic), but they are not fresh
    assert not coord.has_fresh_data
    assert coord._v2_inverter_supported


async def test_without_the_login_only_endpoints(hass, make_battery):
    """Like the real battery: the static token is refused on the v1-only endpoints.
    The setup, the discharge sensor and the diagnostics download still work."""
    battery = await make_battery("single", write_access=True)
    for path in ("battery_system", "system_data", "json_api/json_api_configuration"):
        battery.set_error(path, 401)
    entry = await add_with_api_key(hass, battery)
    assert entry.state is ConfigEntryState.LOADED
    await refresh(hass, entry, slow=True)
    coord = coordinator(hass, entry)
    assert coord.last_update_success
    blocked = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"binary_sensor.sonnenbatterie_{coord.serial}_discharge_not_allowed")
    assert state(hass, blocked) == "off"

    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["entry"]["data"]["auth_token"] == "**REDACTED**"
    assert result["coordinator"]["writes_via"] == "auth_token"
    assert battery.address not in str(result)
    assert battery.logins == 0


async def test_read_back_follows_a_change_made_elsewhere(hass, make_battery):
    """A setpoint set by someone else (app, controller) shows up after the next poll."""
    battery = await make_battery("single", write_access=True)
    entry = await add_with_api_key(hass, battery)
    battery.endpoints["v2/latestdata"]["data"]["SetPoint_W"] = -800     # negative = charging
    await refresh(hass, entry, slow=True)
    assert sliders(hass) == ("800", "0")
