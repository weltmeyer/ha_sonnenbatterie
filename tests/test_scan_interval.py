"""Update intervals down to 1 s (#184), with the slow endpoints still at most
every 180 s."""

from homeassistant.data_entry_flow import FlowResultType

from custom_components.sonnenbatterie.const import DOMAIN

from .fake_battery import PASSWORD
from .helpers import coordinator


async def setup_with_interval(hass, battery, interval: int):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "login"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "ip_address": battery.address, "username": "User", "password": PASSWORD,
        "auth_token": "", "scan_interval": interval, "sonnenbatterie_debug": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    return result["result"]


async def test_one_second(hass, make_battery):
    battery = await make_battery("single")
    entry = await setup_with_interval(hass, battery, 1)
    coord = coordinator(hass, entry)
    assert entry.data["scan_interval"] == 1
    assert coord.update_interval.total_seconds() == 1
    assert coord._slow_every == 180


async def test_default_slow_cadence_unchanged(hass, make_battery):
    """30 s (default) and longer: every 6th cycle, as before."""
    battery = await make_battery("single")
    entry = await setup_with_interval(hass, battery, 30)
    assert coordinator(hass, entry)._slow_every == 6


async def test_zero_rejected(hass, make_battery):
    battery = await make_battery("single")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "login"})
    try:
        await hass.config_entries.flow.async_configure(result["flow_id"], {
            "ip_address": battery.address, "username": "User", "password": PASSWORD,
            "auth_token": "", "scan_interval": 0, "sonnenbatterie_debug": False})
    except Exception as e:  # noqa: BLE001 - schema errors differ between HA versions
        assert "scan_interval" in str(e)
    else:
        raise AssertionError("0 s accepted")


async def test_reconfigure_keeps_short_interval(hass, make_battery):
    """#184: reconfigure used to raise a stored 3 s to 10 s."""
    battery = await make_battery("single")
    entry = await setup_with_interval(hass, battery, 3)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_login"})
    defaults = {str(k): k.default() for k in result["data_schema"].schema if callable(getattr(k, "default", None))}
    assert defaults["scan_interval"] == 3
