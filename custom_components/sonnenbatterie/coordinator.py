import asyncio
import math
import sys
import traceback
from dataclasses import dataclass
from datetime import timedelta
from time import time
from typing import ClassVar

import aiohttp
from homeassistant.config_entries import SOURCE_INTEGRATION_DISCOVERY, ConfigEntry
from homeassistant.const import (
    CONF_IP_ADDRESS,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import discovery_flow
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

try:
    # logged at info instead of error level (Home Assistant 2026.12+)
    from homeassistant.helpers.update_coordinator import UpdateFailedUnreachable
except ImportError:  # older Home Assistant
    UpdateFailedUnreachable = UpdateFailed

from sonnenbatterie import AsyncSonnenBatterie

from . import login_guard
from .const import (
    ATTR_SONNEN_DEBUG,
    CASCADE_ROLES,
    CONF_AUTH_TOKEN,
    CONF_MASTER_ENTRY_ID,
    CONF_SERIAL_NUMBER,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    MIN_SCAN_INTERVAL,
    ROLE_MASTER,
    ROLE_NONE,
    ROLE_SLAVE,
)
from .token_client import TokenSonnenBatterie


def system_data_unavailable(e: Exception) -> bool:
    """/api/system_data is optional: some batteries answer it with a server
    error or not at all while every other endpoint works (#180, firmware
    1.40.5). Its values (serial, model, cascade role) are also in
    battery_system and v2/configurations."""
    return ((isinstance(e, aiohttp.ClientResponseError) and e.status >= 500)
            or isinstance(e, TimeoutError))


async def read_serial(sb: AsyncSonnenBatterie) -> str | None:
    """The battery's serial number: system_data's DE_Ticket_Number, or the
    same value from battery_system if system_data isn't available."""
    try:
        if serial := (await sb.get_systemdata()).get("DE_Ticket_Number"):
            return str(serial)
    except Exception as e:  # re-raised unless system_data is the problem
        if not system_data_unavailable(e):
            raise
        LOGGER.info(f"Sonnenbatterie: /api/system_data not available ({type(e).__name__}: {e}), "
                    "serial number taken from battery_system instead")
    serial = (await sb.get_batterysystem()).get("battery_system", {}).get("system", {}).get("serial")
    return str(serial) if serial else None


def _v2_write_class():
    """The v2 (Auth-Token) WRITE-client class, obtained WITHOUT declaring a new
    dependency. It already ships with the `sonnenbatterie` package that provides
    the session client (whose ``sb2`` IS an AsyncSonnenBatterieV2), so reach it
    through that package's own module namespace. Only fall back to the
    (transitively present) sub-package if the library's layout differs. A static
    token from the battery dashboard never expires, so writes configured with one
    don't hit the session-token 401s."""
    mod = sys.modules.get(AsyncSonnenBatterie.__module__)
    cls = getattr(mod, "AsyncSonnenBatterieV2", None)
    if cls is None:
        try:  # pragma: no cover - layout fallback
            from sonnenbatterie2.sonnenbatterie2 import AsyncSonnenBatterieV2 as cls
        except ImportError:
            cls = None
    return cls


class SonnenbatterieCoordinator(DataUpdateCoordinator):
    """Class to manage fetching Sonnenbatteries data."""

    # The system/config endpoints change rarely — poll them only every Nth cycle
    # so the battery's small embedded webserver isn't saturated with static reads.
    SLOW_POLL_EVERY = 6
    # ... and not more often than this, also with short update intervals (the
    # default 30 s interval gives exactly this)
    SLOW_POLL_MIN_SECONDS = 180

    # After a setpoint write the inverter needs a moment (observed: applied
    # somewhere within 5 s) before latestdata.SetPoint_W shows the new value.
    SETTLE_DELAY = 6.0

    # The lib defaults to sock_read=6 s / total=10 s. The battery's embedded server
    # regularly needs LONGER than 6 s to answer (busy with EM cycles / cloud sync);
    # every such answer became "Timeout on reading data from socket" although the
    # command was usually applied. Relaxed timeouts turn those into successes.
    TIMEOUT_CONNECT = 6
    TIMEOUT_READ = 30
    TIMEOUT_TOTAL = 40

    # The battery is unreachable for a few minutes every day (nightly
    # maintenance / restart). Failures within this window keep the last known
    # values; only longer outages mark the entities unavailable.
    MAINTENANCE_GRACE = 180
    # While the battery is failing, poll less often (doubling per failed cycle,
    # capped) instead of hammering its webserver with logins and requests.
    MAX_BACKOFF_INTERVAL = 300

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry, serial: str) -> None:
        # Never log secrets (password / Auth-Token) in clear text.
        self.safe_config = {k: ("***" if k in (CONF_PASSWORD, CONF_AUTH_TOKEN) else v)
                             for k, v in config_entry.data.items()}
        LOGGER.info(f"Initializing SonnenbatterieCoordinator: {self.safe_config}")

        """ private attributes """
        self._batt_reserved_factor = 7.0    # fixed value, reseved percentage of total installed power for internal use
        self._config_entry = config_entry
        self._fullLogsAlreadySent = False
        self._last_error = None
        self._failures = 0      # consecutive failed update cycles
        self._last_login = 0
        self._cycle_count = 0   # schedules the rarely-changing endpoints
        self._discovered = {}   # cascade master: slave serial -> IP a discovery was started for
        self._v2_inverter_supported = True
        self._system_data_failed = False
        self._base_interval = timedelta(seconds=max(
            MIN_SCAN_INTERVAL,
            config_entry.data.get(CONF_SCAN_INTERVAL) or DEFAULT_SCAN_INTERVAL))
        self._write_seq = 0     # counts setpoint writes, see after_write()
        self._settling = False
        self._settle_task = None
        self._slow_every = max(self.SLOW_POLL_EVERY, math.ceil(
            self.SLOW_POLL_MIN_SECONDS / self._base_interval.total_seconds()))

        """ public attributes """
        # Serializes ALL device I/O (poll bursts, entity writes, services): the
        # battery's small embedded webserver handles requests one at a time —
        # concurrent requests queue up and run into read timeouts
        # ("Timeout on reading data from socket").
        self.io_lock = asyncio.Lock()
        self.latestData = {}
        # last charge/discharge setpoint written (the battery has no read-back
        # for it): charge and discharge share one signed setpoint, so writing
        # one direction zeroes the other
        self.setpoints = {"number_charge": 0, "number_discharge": 0}
        self.name = config_entry.title
        self.serial = serial

        username = self._config_entry.data.get(CONF_USERNAME)
        password = self._config_entry.data.get(CONF_PASSWORD)
        token = self._config_entry.data.get(CONF_AUTH_TOKEN)
        ipaddress = self._config_entry.data[CONF_IP_ADDRESS]

        # No username/password configured -> run entirely off the static
        # Auth-Token (dashboard -> Software-Integration). No login, no
        # session-token expiry, so both reads and writes go through it.
        self._token_only = bool(token) and not (username and password)

        self._write_v2 = None
        if self._token_only:
            self.sbconn = TokenSonnenBatterie(ipaddress, token)
            self._relax_timeouts(self.sbconn, self.sbconn.sb2)
            self._write_v2 = self.sbconn.sb2
            LOGGER.info("sonnenbatterie: running token-only (no login)")
        else:
            self.sbconn = AsyncSonnenBatterie(username=username,
                                              password=password,
                                              ipaddress=ipaddress)

            # Optional dedicated write client via a static Auth-Token (no login, no
            # session-token expiry). Used for all writes and on-demand reads when configured;
            # otherwise they go through the v1 session client (sbconn.sb2).
            v2_cls = _v2_write_class() if token else None
            if token and v2_cls is not None:
                try:
                    self._write_v2 = v2_cls(ipaddress, token)
                    self._relax_timeouts(self._write_v2)
                    LOGGER.info("sonnenbatterie: using static Auth-Token for writes")
                except Exception:  # noqa: BLE001 - fall back to the session client
                    LOGGER.warning("sonnenbatterie: Auth-Token write client init failed", exc_info=True)
                    self._write_v2 = None

        super().__init__(hass,
                         LOGGER,
                         name=DOMAIN,
                         update_interval=self._base_interval)

    @property
    def device_info(self) -> DeviceInfo:
        # battery_system/system_data are v1-only - unavailable in token-only
        # mode (the static Auth-Token isn't accepted there), so fall back to
        # "unknown" instead of crashing.
        system_data = self.latestData.get("battery_system", {}).get("battery_system", {})
        system_info = self.latestData.get("system_data") or {}
        configurations = self.latestData.get("configurations", {})

        software_version = system_data.get('software', {}).get('software_version') or configurations.get('DE_Software', 'unknown')
        firmware_version = system_data.get('software', {}).get('firmware_version', 'unknown')

        # noinspection HttpUrlsUsage
        return DeviceInfo(
            identifiers={(DOMAIN, self._config_entry.entry_id)},
            configuration_url=f"http://{self._config_entry.data[CONF_IP_ADDRESS]}/",
            manufacturer="Sonnen",
            model=(system_info.get("ERP_ArticleName")
                   or system_data.get("system", {}).get("model_name") or "unknown"),
            name=f"{DOMAIN} {self.serial}",
            serial_number=f"{self.serial}",
            sw_version=f"{software_version} ({firmware_version})",
            hw_version=f"{system_data.get('system', {}).get('hardware_version', 'unknown')}",
        )

    @property
    def cascading_role(self) -> str:
        """master, slave or none (also for firmware without the field)."""
        raw = (self.latestData.get("system_data", {}).get("CN_CascadingRole")
               or self.latestData.get("configurations", {}).get("CN_CascadingRole")
               or ROLE_NONE)
        return CASCADE_ROLES.get(str(raw).lower(), ROLE_NONE)

    @property
    def is_slave(self) -> bool:
        """A cascade's slave: only reports its own unit (no meters) and is
        controlled by the master, so its entry is read-only."""
        return self.cascading_role == ROLE_SLAVE

    def diagnostics_state(self) -> dict:
        """The coordinator's state for the diagnostics download."""
        return {
            "last_update_success": self.last_update_success,
            "last_exception": repr(self.last_exception) if self.last_exception else None,
            "update_interval": self.update_interval.total_seconds() if self.update_interval else None,
            "consecutive_failures": self._failures,
            "cascading_role": self.cascading_role,
            "system_data_available": not self._system_data_failed,
            "v2_inverter_supported": self._v2_inverter_supported,
            "writes_via": "auth_token" if self._write_v2 else "session",
            "setpoints": dict(self.setpoints),
        }

    def populate_battery_info(self):
        """ some manually calculated values """
        # battery_system is v1-only and empty in token-only mode - the last
        # alternative in each chain below is the (marketing/nominal) value from
        # "configurations", which is always available via v2.
        configurations = self.latestData.get("configurations", {})
        battery_system = self.latestData.get("battery_system", {})
        system = battery_system.get("battery_system", {}).get("system", {})
        batt_module_capacity = int(
            system.get("storage_capacity_per_module")
            or configurations.get("CM_MarketingModuleCapacity")
            or 0
        )

        # In a cascade (several batteries acting as one system) the master's
        # battery_system also describes the whole cascade: stack_modules (all
        # modules) and stack_capacity (summed inverter power, W), while
        # modules / inverter_capacity only cover the master itself. Both stack
        # values are 0 on a single battery.
        batt_module_count = (
            int(battery_system.get("stack_modules") or 0)
            or int(battery_system.get("modules") or 0)
            or int(configurations.get("IC_BatteryModules") or 0)
        )
        max_power = (
            int(battery_system.get("stack_capacity") or 0)
            or int(system.get("inverter_capacity") or 0)
            or int(configurations.get("IC_InverterMaxPower_w") or 0)
        )

        if self.latestData["status"]["BatteryCharging"]:
            battery_current_state = "charging"
        elif self.latestData["status"]["BatteryDischarging"]:
            battery_current_state = "discharging"
        else:
            battery_current_state = "standby"

        self.latestData["battery_info"] = {}
        self.latestData["battery_info"]["current_state"] = battery_current_state
        self.latestData["battery_info"]["cascading_role"] = self.cascading_role
        self.latestData["battery_info"]["module_count"] = batt_module_count
        self.latestData["battery_info"]["max_power"] = max_power
        self.latestData["battery_info"][
            "total_installed_capacity"
        ] = total_installed_capacity = int(batt_module_count * batt_module_capacity)
        self.latestData["battery_info"]["reserved_capacity"] = reserved_capacity = int(
            total_installed_capacity * (self._batt_reserved_factor / 100.0)
        )
        self.latestData["battery_info"]["remaining_capacity"] = remaining_capacity = (
            int(total_installed_capacity * self.latestData["status"]["RSOC"]) / 100.0
        )
        self.latestData["battery_info"]["remaining_capacity_usable"] = max(
            0, int(remaining_capacity - reserved_capacity)
        )

    def _relax_timeouts(self, *clients):
        """Apply relaxed timeouts to the given async client(s). The v1 client
        RE-CREATES its v2 sub-client (sbconn.sb2) on every login, so this must run
        after each login. The lib classes expose no public setters yet."""
        for client in clients:
            if client is None:
                continue
            try:
                client._timeout_total = self.TIMEOUT_TOTAL
                client._timeout_connect = self.TIMEOUT_CONNECT
                client._timeout_read = self.TIMEOUT_READ
                client._timeout = client._set_timeouts()
            except Exception:  # noqa: BLE001 - best effort, keep defaults on failure
                LOGGER.debug("relax_timeouts: client has no timeout attrs", exc_info=True)

    async def _ensure_login(self):
        """Login lazily and after failures only.

        The previous unconditional logout()+login() every 60 s raced writes on
        the SAME connection (their session died mid-request) and added two
        requests per minute. The session is only renewed after an auth error
        (self._last_login reset to 0) or a failed login — not after plain
        connection errors, which would turn every failed cycle during the
        battery's maintenance window into a full login salvo.

        Some of the lib's login requests run without a timeout (aiohttp
        default: 5 min), so bound the whole login to not block io_lock for long.
        """
        if self._token_only:
            return  # static token never expires - nothing to log in

        if self._last_login == 0 or getattr(self.sbconn, "sb2", None) is None:
            # After a rejected login, every further attempt may extend the
            # battery's login block: stop and ask for the password (#186).
            # Remembered per address, also across setup retries and reloads.
            host = self._config_entry.data[CONF_IP_ADDRESS]
            if login_guard.gave_up(self.hass, host):
                raise ConfigEntryAuthFailed(login_guard.reason(self.hass, host))
            try:
                async with asyncio.timeout(self.TIMEOUT_TOTAL):
                    # not a bare except: that would also swallow the cancellation
                    # asyncio.timeout() uses, and login() would run unbounded
                    try:
                        await self.sbconn.logout()
                    except Exception as e:  # noqa: BLE001 - the old session may be gone already
                        LOGGER.debug(f"logout before login failed: {type(e).__name__}: {e}")
                    await self.sbconn.login()
            except Exception as e:
                if login_guard.is_rejected_login(e):
                    login_guard.note_rejected(self.hass, host, e)
                    if login_guard.gave_up(self.hass, host):
                        raise ConfigEntryAuthFailed(login_guard.reason(self.hass, host)) from e
                raise
            login_guard.note_success(self.hass, host)
            self._relax_timeouts(self.sbconn, getattr(self.sbconn, "sb2", None))
            self._last_login = time()

    async def _safe_fetch(self, coro):
        """Await an optional/legacy endpoint fetch without letting it take
        down the rest of the update cycle."""
        try:
            return await coro
        except Exception:  # noqa: BLE001 - best effort, degrade to empty
            LOGGER.debug("sonnenbatterie: optional endpoint fetch failed", exc_info=True)
            return {}

    @staticmethod
    def _is_auth_error(e: Exception) -> bool:
        """The session token is no longer valid (e.g. after a battery restart)."""
        return isinstance(e, aiohttp.ClientResponseError) and e.status in (401, 403)

    @property
    def has_fresh_data(self) -> bool:
        """The last update actually read the battery. False after a failed
        update, also while the last known values are kept during the
        maintenance window (see _handle_update_error)."""
        return self.last_update_success and self._last_error is None

    def _has_data(self) -> bool:
        """Data needed by populate_battery_info() / device_info is present."""
        return "status" in self.latestData and "battery_system" in self.latestData

    def _handle_update_success(self):
        if self._last_error is not None:
            LOGGER.info(f"Sonnenbatterie at {self._config_entry.data[CONF_IP_ADDRESS]} "
                        f"is reachable again after {int(time() - self._last_error)} seconds")
        self._last_error = None
        self._failures = 0
        self.update_interval = self._base_interval

    @staticmethod
    def _is_unreachable(e: Exception) -> bool:
        """No answer at all: connection refused or reset, no route, timeout.
        Not an HTTP error status, which is an answer."""
        return isinstance(e, (aiohttp.ClientConnectionError, TimeoutError, OSError))

    async def _update_system_data(self):
        """system_data is optional (#180): if the battery answers it with a
        server error or not at all, keep the last values, if any, and go on
        with the other endpoints."""
        try:
            self.latestData["system_data"] = await self.sbconn.get_systemdata()
        except Exception as e:  # re-raised unless system_data is the problem
            if not system_data_unavailable(e):
                raise
            if not self._system_data_failed:
                LOGGER.info(f"Sonnenbatterie at {self._config_entry.data[CONF_IP_ADDRESS]}: "
                            f"/api/system_data not available ({type(e).__name__}: {e}), "
                            "model and cascade role are taken from the other endpoints")
            self._system_data_failed = True
        else:
            if self._system_data_failed:
                LOGGER.info(f"Sonnenbatterie at {self._config_entry.data[CONF_IP_ADDRESS]}: "
                            "/api/system_data available again")
            self._system_data_failed = False

    def _handle_update_error(self, e: Exception):
        """Tolerate the battery's daily maintenance window: keep the last known
        values for up to MAINTENANCE_GRACE seconds, back off polling meanwhile,
        and raise UpdateFailed (entities unavailable, logged once by the
        coordinator) for longer outages or if there's no data to fall back to.
        If the battery can't be reached at all (switched off, network down),
        UpdateFailedUnreachable: logged at info level, not as an error."""
        LOGGER.debug(traceback.format_exc())
        if self._is_auth_error(e):
            self._last_login = 0    # session token invalid -> fresh login next try

        # not repr(e): for aiohttp errors that includes the request headers,
        # i.e. the Auth-Token
        reason = f"{type(e).__name__}: {e}"
        now = time()
        if self._last_error is None:
            self._last_error = now
            LOGGER.info(f"Sonnenbatterie at {self._config_entry.data[CONF_IP_ADDRESS]} not responding, "
                        f"might be maintenance window: {reason}")

        # Cap the exponent, not just the result: during long outages
        # base * 2**n would overflow timedelta (failure #43 at 30 s). 2**8
        # times the minimum scan interval already exceeds MAX_BACKOFF_INTERVAL.
        self._failures += 1
        self.update_interval = min(
            self._base_interval * 2 ** min(self._failures - 1, 8),
            max(self._base_interval, timedelta(seconds=self.MAX_BACKOFF_INTERVAL)))

        elapsed = now - self._last_error
        if elapsed > self.MAINTENANCE_GRACE or not self._has_data():
            failed = UpdateFailedUnreachable if self._is_unreachable(e) else UpdateFailed
            raise failed(
                f"Unable to connect to Sonnenbatterie at {self._config_entry.data[CONF_IP_ADDRESS]} "
                f"for {int(elapsed)} seconds: {reason}") from e

    async def _get_v2_inverter(self) -> dict:
        """Live PV/grid values from /api/v2/inverter: the same fields as
        battery_system's grid_information (which is only polled every
        SLOW_POLL_EVERY cycles), as numbers, in a ~3x cheaper request.

        Not every system/firmware may offer it: if the battery says the
        endpoint doesn't exist or isn't permitted, stop asking and let the
        sensors fall back to grid_information. A 401 or 403 counts as not
        permitted: /api/v2/status just succeeded with the same token, so it
        isn't an expired session (treating it as one meant a re-login and a
        failed update every cycle, and the entry never loaded, #171: some
        systems answer 401 here). Other errors (timeouts, 5xx) are handled
        like any other failed request, so the maintenance window logic
        applies.

        Without a login (API-key mode) there is no battery_system to fall back
        on: the PV/inverter sensors then have no value, the rest keeps working.
        A wrong token is still caught: the endpoints fetched before this one
        answer 401 too."""
        try:
            data = await self.sbconn.sb2.get_inverter_data()
        except aiohttp.ClientResponseError as e:
            if e.status not in (400, 401, 403, 404, 405, 501):
                raise
            data = None
        if isinstance(data, dict):
            return data
        if self._token_only:
            LOGGER.info("Sonnenbatterie: /api/v2/inverter not available, "
                        "the inverter and PV sensors have no values (API-key mode has no fallback)")
        else:
            LOGGER.info("Sonnenbatterie: /api/v2/inverter not available, "
                        "PV values are taken from battery_system instead")
        self._v2_inverter_supported = False
        return {}

    async def _async_update_data(self):
        """Populate self.latestdata"""
        async with self.io_lock:
            await self._update_locked()
        self._handle_cascade()

    async def _update_cascade(self):
        """Cascade master: read the members (serials, status, IPs) the
        battery's dashboard shows."""
        try:
            self.latestData["cascade"] = await self.sbconn.get_cascade_info()
        except Exception as e:  # optional data, keep the rest of the update
            if self._is_auth_error(e):
                raise
            LOGGER.debug(f"cascade info not available: {type(e).__name__}: {e}")

    @callback
    def _handle_cascade(self) -> None:
        """Cascade master: offer each slave as a discovered device (or update
        its IP, see the config flow), and show configured slaves as connected
        via the master's device."""
        info = self.latestData.get("cascade")
        if info is None or self.cascading_role != ROLE_MASTER:
            return
        slaves = {m.serial: m.raw.get("ip") for m in info.members
                  if m.role == ROLE_SLAVE and m.serial}
        for serial, ip in slaves.items():
            if not ip or self._discovered.get(serial) == ip:
                continue
            self._discovered[serial] = ip
            discovery_flow.async_create_flow(
                self.hass, DOMAIN,
                context={"source": SOURCE_INTEGRATION_DISCOVERY},
                data={CONF_IP_ADDRESS: ip, CONF_SERIAL_NUMBER: serial,
                      CONF_MASTER_ENTRY_ID: self._config_entry.entry_id})
        self._link_slave_devices(set(slaves))

    @staticmethod
    def _entry_device(dev_reg: dr.DeviceRegistry, entry_id: str) -> dr.DeviceEntry | None:
        """The device of one of our config entries (identifier: the entry id).
        Not dev_reg.async_get_device(): deprecated since HA 2026.11 (breaks in
        2027.8), and its replacement doesn't exist in older versions."""
        return next((device for device in dr.async_entries_for_config_entry(dev_reg, entry_id)
                     if (DOMAIN, entry_id) in device.identifiers), None)

    @callback
    def _link_slave_devices(self, serials: set) -> None:
        dev_reg = dr.async_get(self.hass)
        master = self._entry_device(dev_reg, self._config_entry.entry_id)
        if master is None:      # entities (and so the device) not set up yet
            return
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_SERIAL_NUMBER) not in serials:
                continue
            device = self._entry_device(dev_reg, entry.entry_id)
            if device is not None and device.via_device_id != master.id:
                dev_reg.async_update_device(device.id, via_device_id=master.id)

    async def _update_locked(self):
        LOGGER.debug(f"COORDINATOR - async_update_data: {self.safe_config}")
        slow_due = (not self.latestData
                    or self._cycle_count % self._slow_every == 0)
        self._cycle_count += 1
        try:
            await self._ensure_login()
            self.latestData["battery"] = await self.sbconn.get_battery()
            if self._token_only:
                # get_inverter() is /api/v2/inverter in this mode: ask once, with
                # the same guard as below, so a battery that refuses the endpoint
                # (#171) doesn't fail every update
                if self._v2_inverter_supported:
                    self.latestData["v2_inverter"] = await self._get_v2_inverter()
                self.latestData["inverter"] = self.latestData.get("v2_inverter", {})
            else:
                self.latestData["inverter"] = await self.sbconn.get_inverter()
            self.latestData["powermeter"] = await self.sbconn.get_powermeter()
            self.latestData["status"] = await self.sbconn.get_status()
            self.latestData["v2_status"] = await self.sbconn.sb2.get_status()
            if not self._token_only and self._v2_inverter_supported:
                self.latestData["v2_inverter"] = await self._get_v2_inverter()

            if slow_due:
                # battery_system, system_data and api_configuration only exist with a
                # login; in API-key mode the client returns empty values for them
                # instead of raising
                self.latestData["battery_system"] = await self.sbconn.get_batterysystem()
                await self._update_system_data()
                self.latestData["configurations"] = await self.sbconn.sb2.get_configurations()
                self.latestData["api_configuration"] = await self.sbconn.get_api_configuration()
                # fault flags rarely change; the ~3.3KB payload is the largest of any
                # endpoint we poll, so keep it on the slow cadence with the other
                # diagnostic/config data rather than fetching it every cycle
                self.latestData["latestdata"] = await self.sbconn.sb2.get_latest_data()
                # digital inputs/outputs (/api/v2/io). Optional, and a failed fetch
                # keeps the last known pin states instead of wiping them.
                if io_data := await self._safe_fetch(self.sbconn.sb2.get_io_data()):
                    self.latestData["io"] = io_data

                # commissioning_settings is v1-only and only read by tou_max_power
                # (which is never created in token-only mode) and the TOU limit
                # default in __init__ - skip the request there, it just loads the
                # battery's webserver for data nothing uses.
                if not self._token_only:
                    self.latestData["commissioning_settings"] = await self._safe_fetch(self.sbconn.get_commissioning_settings())

                # cascade members come from a v1 (login-only) endpoint
                if self.cascading_role == ROLE_MASTER and not self._token_only:
                    await self._update_cascade()

        except ConfigEntryAuthFailed:
            raise   # stops polling, Home Assistant asks for the password
        except Exception as e:  # noqa: BLE001 - every failed update is handled alike
            # raises UpdateFailed unless within the maintenance grace period,
            # in which case the last known values are served below
            self._handle_update_error(e)
        else:
            self._handle_update_success()

        # Fixup for older models
        if isinstance(self.latestData.get("powermeter"), dict):
            # noinspection PyBroadException
            try:
                # some new firmware of sonnenbatterie seems to send a dictionary, but we work with a list, so reformat :)
                new_powermeters = []
                for index, dictIndex in enumerate(self.latestData["powermeter"]):
                    new_powermeters.append(self.latestData["powermeter"][dictIndex])
                self.latestData["powermeter"] = new_powermeters
            except Exception:  # noqa: BLE001 - keep the update, log the odd format
                LOGGER.error(traceback.format_exc())

        if self._config_entry.data.get(ATTR_SONNEN_DEBUG, False):
            self.send_all_data_to_log()

        self.populate_battery_info()

    SETPOINT_METHODS: ClassVar[dict[str, str]] = {
        "number_charge": "charge_battery",
        "number_discharge": "discharge_battery",
        "battery_reserve": "set_battery_reserve",
    }

    @classmethod
    def _retryable(cls, e: Exception) -> bool:
        """Worth one more try: a dropped session, a server error, a timeout or
        a lost connection. Not a request the battery rejected (e.g. 400)."""
        if login_guard.is_rejected_login(e):
            return False    # a second login would only count as another wrong password
        if isinstance(e, aiohttp.ClientResponseError):
            return cls._is_auth_error(e) or e.status >= 500
        return isinstance(e, (aiohttp.ClientError, TimeoutError, RuntimeError))

    async def async_call(self, method: str, *args, write: bool = True, refresh: bool = True):
        """Call a method of the battery's v2 client: for every write and every
        on-demand read (entities, buttons, actions).

        The battery's local API occasionally drops the session (token expiry ->
        401) or answers slowly (socket timeout), and the v1 session client's v2
        sub-client (sbconn.sb2) is None until the first login — calling it
        directly crashed with ``'NoneType' object has no attribute ...`` and a
        single 401 kept failing.

        Serialized with the polls (io_lock). When a static Auth-Token is
        configured, the dedicated v2 client is used (no login, no session
        expiry); otherwise the session client, logged in if needed. One retry
        on a transient failure (after a re-login on an auth error). A write is
        followed by a light refresh, unless refresh=False (e.g. the first of
        two writes)."""
        async with self.io_lock:
            for attempt in (1, 2):
                try:
                    if self._write_v2 is not None:
                        client = self._write_v2
                    else:
                        await self._ensure_login()
                        client = getattr(self.sbconn, "sb2", None)
                        if client is None:
                            raise RuntimeError("sonnenbatterie session not established (sb2 is None)")
                    result = await getattr(client, method)(*args)
                    break
                except Exception as e:
                    if attempt == 2 or not self._retryable(e):
                        raise
                    if self._is_auth_error(e) and self._write_v2 is None:
                        self._last_login = 0    # session invalid -> fresh login on retry
                    LOGGER.debug(f"{method} failed, retry: {e}")
        if write and refresh:
            await self.refresh_after_write()
        return result

    async def async_write_setpoint(self, key: str, value, refresh: bool = True):
        """Write a charge/discharge setpoint or the battery reserve."""
        if (method := self.SETPOINT_METHODS.get(key)) is None:
            raise ValueError(f"unknown setpoint key {key!r}")
        value = int(value)
        result = await self.async_call(method, value, refresh=False)
        if key in self.setpoints:
            # only after a successful write, so a failing one never fakes a value
            self.setpoints = {k: (value if k == key else 0) for k in self.setpoints}
            self.async_update_listeners()
        if refresh:
            # charge/discharge: the read-back (latestdata.SetPoint_W) lags the
            # write, so also refresh once more after the settle delay
            if key in self.setpoints:
                await self.after_write()
            else:
                await self.refresh_after_write()
        return result

    @property
    def setpoint_settling(self) -> bool:
        """True from a setpoint write until the read-back has had time to
        catch up - entities show the value that was just written meanwhile."""
        return self._settling

    async def after_write(self) -> None:
        """Refresh right after a setpoint write, and once more when the
        inverter has had time to apply it (latestdata.SetPoint_W lags the
        write by up to a few seconds, so the first read can still return the
        old value). The second refresh runs in the background and is shared by
        writes that arrive in quick succession (external controllers write
        every few seconds), so they don't pile up extra requests."""
        self._write_seq += 1
        self._settling = True
        await self.refresh_after_write()
        if self._settle_task is None or self._settle_task.done():
            self._settle_task = self.hass.async_create_task(self._refresh_after_settle())

    async def _refresh_after_settle(self) -> None:
        try:
            while True:
                seen = self._write_seq
                await asyncio.sleep(self.SETTLE_DELAY)
                if self._write_seq == seen:
                    # last write of a burst: entities switch to the read-back
                    # value in the update this refresh publishes
                    self._settling = False
                await self.refresh_after_write()
                if self._write_seq == seen:
                    return
        finally:
            self._settling = False

    async def refresh_after_write(self):
        """Light refresh after a setpoint/mode write: a few targeted reads instead
        of the full poll salvo that async_request_refresh() triggers — writers
        (external controllers) may set values every few seconds, and a full
        request burst per write saturates the battery's webserver."""
        try:
            async with self.io_lock:
                await self._ensure_login()
                self.latestData["status"] = await self.sbconn.get_status()
                self.latestData["v2_status"] = await self.sbconn.sb2.get_status()
                self.latestData["configurations"] = await self.sbconn.sb2.get_configurations()
                # SetPoint_W is the read-back of the charge/discharge setpoint
                self.latestData["latestdata"] = await self.sbconn.sb2.get_latest_data()
        except Exception as e:  # noqa: BLE001
            LOGGER.debug(traceback.format_exc())
            if self._is_auth_error(e):
                self._last_login = 0
            return
        self.populate_battery_info()
        self.async_set_updated_data(self.latestData)

    async def fetch_sonnenbatterie_on_startup(self):
        """Fetch all config items from Sonnenbatterie."""
        LOGGER.debug("Fetching Sonnenbatteries on startup")
        await self._async_update_data()

    async def aclose(self):
        """Close every open aiohttp session (main client + write client, if
        separate). Called on config entry unload/reload - without this the
        underlying ClientSession is only closed by garbage collection, which
        aiohttp warns about as an "Unclosed client session"."""
        if self._settle_task is not None and not self._settle_task.done():
            self._settle_task.cancel()
        try:
            await self.sbconn.logout()
        except Exception:  # noqa: BLE001 - best effort, we're tearing down anyway
            LOGGER.debug("sonnenbatterie: error closing main session", exc_info=True)

        # In login mode with a separate static-token write client, sbconn.sb2
        # is a DIFFERENT AsyncSonnenBatterieV2 instance and needs its own
        # close. In token-only mode self._write_v2 IS sbconn.sb2, already
        # closed above.
        if self._write_v2 is not None and self._write_v2 is not getattr(self.sbconn, "sb2", None):
            try:
                await self._write_v2.logout()
            except Exception:  # noqa: BLE001
                LOGGER.debug("sonnenbatterie: error closing write session", exc_info=True)

    def send_all_data_to_log(self):
        """
        Since we're in "debug" mode, send all data to the log, so we don't have to search for the
        variable we're looking for if it's not where we expect it to be
        """
        if not self._fullLogsAlreadySent:
            LOGGER.warning(f"Powermeter data:\n{self.latestData['powermeter']}")
            LOGGER.warning(f"Battery system data:\n{self.latestData['battery_system']}")
            LOGGER.warning(f"Inverted:\n{self.latestData['inverter']}")
            LOGGER.warning(f"System data:\n{self.latestData.get('system_data')}")
            LOGGER.warning(f"Status:\n{self.latestData['status']}")
            LOGGER.warning(f"Battery:\n{self.latestData['battery']}")
            api_config = {k: ("***" if k == "IN_LocalAPIToken" else v)
                          for k, v in (self.latestData.get("api_configuration") or {}).items()}
            LOGGER.warning(f"API-Config:\n{api_config}")
            self._fullLogsAlreadySent = True


@dataclass
class SonnenbatterieData:
    """What a set-up entry keeps (config_entry.runtime_data)."""

    coordinator: SonnenbatterieCoordinator
    # max. power of the inverter (the whole cascade's on a cascade master)
    inverter_max: int
    # the battery's limit for time-of-use schedules
    tou_max: int


type SonnenbatterieConfigEntry = ConfigEntry[SonnenbatterieData]
