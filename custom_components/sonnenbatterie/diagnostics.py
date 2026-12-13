"""Diagnostics: the battery's raw API data and the integration's state, for bug
reports. Serial numbers and IP addresses are replaced by placeholders
(serial_1, ip_1, …: the same value always gets the same placeholder, so a
cascade stays readable), secrets are removed."""

from __future__ import annotations

import dataclasses
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_IP_ADDRESS, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_AUTH_TOKEN, CONF_SERIAL_NUMBER
from .coordinator import SonnenbatterieConfigEntry

TO_REDACT = {CONF_PASSWORD, CONF_AUTH_TOKEN, "IN_LocalAPIToken", "mac_address"}
SERIAL_KEYS = {
    CONF_SERIAL_NUMBER, "DE_Ticket_Number", "serial", "serialnumber", "SerialNumber",
    "electricalserialnumber", "backup_box_serial", "protect_serial",
}
IP_KEYS = {CONF_IP_ADDRESS, "ip", "lanip", "wanip", "vpnip", "wlanip", "host"}


class _Pseudonymizer:
    """Replaces serial numbers and IP addresses by placeholders: as values of
    the keys above, as dict keys (cascade members are keyed by serial) and
    inside strings (entry title, entity ids)."""

    def __init__(self) -> None:
        self._known: dict[str, str] = {}

    def add(self, kind: str, value: Any) -> None:
        if value in (None, "") or isinstance(value, bool):
            return
        value = str(value)
        if value not in self._known:
            count = sum(p.startswith(kind) for p in self._known.values())
            self._known[value] = f"{kind}_{count + 1}"

    def collect(self, data: Any) -> None:
        if isinstance(data, dict):
            for key, value in data.items():
                if key in SERIAL_KEYS:
                    self.add("serial", value)
                elif key in IP_KEYS:
                    self.add("ip", value)
                self.collect(value)
        elif isinstance(data, list):
            for value in data:
                self.collect(value)

    def apply(self, data: Any) -> Any:
        if isinstance(data, dict):
            return {self._known.get(str(k), k): self.apply(v) for k, v in data.items()}
        if isinstance(data, list):
            return [self.apply(v) for v in data]
        if isinstance(data, str):
            return self._string(data)
        if isinstance(data, int) and not isinstance(data, bool) and str(data) in self._known:
            return self._known[str(data)]
        return data

    def _string(self, text: str) -> str:
        if text in self._known:
            return self._known[text]
        # longest first, so an IP isn't partly replaced by a shorter one
        for value in sorted(self._known, key=len, reverse=True):
            if len(value) >= 5 and value in text:
                text = text.replace(value, self._known[value])
        return text


def _plain(value: Any) -> Any:
    """JSON-friendly copy (the cascade info is a dataclass)."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _plain(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SonnenbatterieConfigEntry
) -> dict[str, Any]:
    runtime = entry.runtime_data
    coordinator = runtime.coordinator

    entities = []
    for reg in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        state = hass.states.get(reg.entity_id)
        entities.append({
            "entity_id": reg.entity_id,
            "unique_id": reg.unique_id,
            "disabled_by": reg.disabled_by,
            "state": state.state if state else None,
            "unit": state.attributes.get("unit_of_measurement") if state else None,
        })

    diagnostics = {
        "entry": {
            "title": entry.title,
            "unique_id": entry.unique_id,
            "version": f"{entry.version}.{entry.minor_version}",
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "coordinator": {
            **coordinator.diagnostics_state(),
            "inverter_max": runtime.inverter_max,
            "tou_max": runtime.tou_max,
        },
        "data": _plain(coordinator.latestData),
        "entities": entities,
    }

    names = _Pseudonymizer()
    # this battery first (always serial_1 / ip_1), then the cascade members
    names.add("serial", coordinator.serial)
    names.add("ip", entry.data.get(CONF_IP_ADDRESS))
    cascade = coordinator.latestData.get("cascade")
    for member in getattr(cascade, "members", []):
        names.add("serial", member.serial)
    names.collect(diagnostics)
    return async_redact_data(names.apply(diagnostics), TO_REDACT)
