"""Rejected logins (#186): no login while the battery blocks logins, also
across setup retries and reloads; after a block or two rejected logins the
integration stops and asks for the password (reauthentication)."""

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType

from custom_components.sonnenbatterie import login_guard
from custom_components.sonnenbatterie.const import DOMAIN

from .fake_battery import PASSWORD
from .helpers import coordinator, refresh, setup_battery


def reauth_flows(hass) -> list[dict]:
    return [f for f in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
            if f["context"]["source"] == SOURCE_REAUTH]


async def reload(hass, entry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


def end_block(hass, battery) -> None:
    """The block is over (on the battery and in the guard)."""
    battery.block_time = None
    login_guard._state(hass, battery.address).blocked_until = 0


async def test_block_at_setup_stops_logging_in(hass, make_battery):
    """#186: the battery blocks logins while the entry is set up (e.g. after
    a restart): one attempt, then no setup retries and no further logins,
    also not on reload."""
    battery = await make_battery("single")
    entry = await setup_battery(hass, battery)
    battery.block_time = 66.27
    battery.login_attempts = 0

    await reload(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert battery.login_attempts == 1
    assert len(reauth_flows(hass)) == 1
    assert login_guard.blocked_minutes(hass, battery.address) == 68   # 66.27 min + margin

    await reload(hass, entry)
    await reload(hass, entry)
    assert battery.login_attempts == 1


async def test_block_while_running(hass, make_battery):
    """A running entry whose session expired meets a block: polling stops."""
    battery = await make_battery("single")
    entry = await setup_battery(hass, battery)
    coord = coordinator(hass, entry)
    battery.block_time = 50
    battery.login_attempts = 0
    coord._last_login = 0       # e.g. the battery restarted: new login needed

    await refresh(hass, entry)
    assert not coord.last_update_success
    assert battery.login_attempts == 1
    assert len(reauth_flows(hass)) == 1

    await refresh(hass, entry)
    await refresh(hass, entry)
    assert battery.login_attempts == 1


async def test_two_rejected_logins(hass, make_battery):
    """A wrong password without a block: one setup retry, then reauth."""
    battery = await make_battery("single")
    entry = await setup_battery(hass, battery)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "password": "wrong"})
    battery.login_attempts = 0

    await reload(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not reauth_flows(hass)
    await reload(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert len(reauth_flows(hass)) == 1
    assert battery.login_attempts == 2

    await reload(hass, entry)
    assert battery.login_attempts == 2


async def test_reauth(hass, make_battery):
    """The reauth form: no login during the block, a wrong password is
    reported as such, the right one loads the entry again."""
    battery = await make_battery("single")
    entry = await setup_battery(hass, battery)
    battery.block_time = 30
    await reload(hass, entry)
    flow, = reauth_flows(hass)
    attempts = battery.login_attempts

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"username": "User", "password": PASSWORD})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "login_blocked"}
    assert result["description_placeholders"]["minutes"] == "31"   # 30 min + margin
    assert battery.login_attempts == attempts

    end_block(hass, battery)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"username": "User", "password": "wrong"})
    assert result["errors"] == {"base": "invalid_credentials"}

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"username": "User", "password": PASSWORD})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert not login_guard.gave_up(hass, battery.address)


async def test_new_setup_during_block(hass, make_battery):
    """Adding the battery while it blocks logins: one attempt, then the
    form refuses without sending another login."""
    battery = await make_battery("single")
    battery.block_time = 20
    for _ in range(2):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "login"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {
            "ip_address": battery.address, "username": "User", "password": PASSWORD,
            "auth_token": "", "scan_interval": 30, "sonnenbatterie_debug": False})
        assert result["errors"] == {"base": "login_blocked"}
    assert battery.login_attempts == 1


async def test_expired_session_logs_in_again(hass, make_battery):
    """A 401 on a data request is an expired session, not a rejected login:
    a new login on the next cycle, as before; no reauthentication."""
    battery = await make_battery("single")
    entry = await setup_battery(hass, battery)
    coord = coordinator(hass, entry)
    logins = battery.logins
    battery.expire_session = True

    await refresh(hass, entry)      # 401: within the grace period, old values kept
    await refresh(hass, entry)      # new login, data again
    assert battery.logins == logins + 1
    assert coord.last_update_success
    assert not reauth_flows(hass)
    assert not login_guard.gave_up(hass, battery.address)
