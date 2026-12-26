"""Diagnostics download: raw data and state, without serials, IPs or secrets."""

import json

from homeassistant.helpers.json import JSONEncoder

from custom_components.sonnenbatterie.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .fake_battery import PASSWORD
from .helpers import coordinator, point_slaves_to, setup_battery

TOKEN = "secret-api-token"


async def diagnostics(hass, entry) -> tuple[dict, str]:
    result = await async_get_config_entry_diagnostics(hass, entry)
    return result, json.dumps(result, cls=JSONEncoder)


async def test_single(hass, make_battery):
    battery = await make_battery("single")
    battery.endpoints["json_api/json_api_configuration"]["data"]["IN_LocalAPIToken"] = TOKEN
    entry = await setup_battery(hass, battery)
    coordinator(hass, entry)._cycle_count = 0
    await coordinator(hass, entry).async_refresh()

    result, dumped = await diagnostics(hass, entry)
    for secret in ("100000", battery.address, PASSWORD, TOKEN):
        assert secret not in dumped, secret
    # module serials too
    assert "000000052" not in dumped

    assert result["entry"]["title"] == "ip_1 (serial_1)"
    assert result["entry"]["data"]["serial_number"] == "serial_1"
    assert result["entry"]["data"]["password"] == "**REDACTED**"
    assert result["data"]["system_data"]["DE_Ticket_Number"] == "serial_1"
    assert result["data"]["api_configuration"]["IN_LocalAPIToken"] == "**REDACTED**"
    assert result["coordinator"]["last_update_success"] is True
    assert result["coordinator"]["cascading_role"] == "none"
    assert result["coordinator"]["writes_via"] == "session"
    ids = [e["entity_id"] for e in result["entities"]]
    assert ids and all("100000" not in i for i in ids)
    assert any(e["state"] not in (None, "unavailable") for e in result["entities"])


async def test_cascade_master(hass, make_battery):
    """Slaves are keyed by serial in stacking_status: keys get placeholders
    too, the same serial always the same one."""
    battery = await make_battery("cascade_master")
    point_slaves_to(battery, {})
    entry = await setup_battery(hass, battery, username="Installer")

    result, dumped = await diagnostics(hass, entry)
    for secret in ("200001", "200002", "200003", "127.0.0.1"):
        assert secret not in dumped, secret
    assert result["coordinator"]["cascading_role"] == "master"
    cascade = result["data"]["cascade"]
    assert sorted(m["serial"] for m in cascade["members"]) == ["serial_1", "serial_2", "serial_3"]
    stacking = cascade["raw"]["stacking_status"]["data"]
    assert list(stacking["master"]) == ["serial_1"]
    assert sorted(stacking["slaves"]) == ["serial_2", "serial_3"]
