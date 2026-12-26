"""Rejected logins, per battery address (#186).

After a few wrong passwords the battery blocks logins for a while, and every
further attempt during the block extends it (50 → 273 min in #186). The
library refuses to log in during a block it was told about, but only per
client: each setup retry or reload creates a new one and tried again.

So remember it here, for the whole Home Assistant run, shared by the
coordinators and the config flows:
- a block the battery reported: no login until it's over (plus a margin)
- rejected logins: after REJECTED_LIMIT in a row, stop logging in until the
  user enters the password again (reauthentication)
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from homeassistant.core import HomeAssistant

from sonnenbatterie import AsyncLoginError, LoginBlockedError

DATA_KEY = "sonnenbatterie_login_guard"
# HTTP status of a login the battery rejected (401: wrong password, 403: blocked)
REJECTED_STATUS = (401, 403)
# consecutive rejected logins before giving up (a block ends it at once)
REJECTED_LIMIT = 2
# added to the reported block time: don't hit the battery right at its end
BLOCK_MARGIN = 60


@dataclass
class _State:
    rejected: int = 0
    blocked_until: float = 0.0      # time.monotonic()


def _state(hass: HomeAssistant, host: str) -> _State:
    return hass.data.setdefault(DATA_KEY, {}).setdefault(host, _State())


def is_rejected_login(e: BaseException) -> bool:
    """The battery refused the login (not: unreachable, busy, timeout)."""
    if isinstance(e, LoginBlockedError):
        return True
    return isinstance(e, AsyncLoginError) and e.status in REJECTED_STATUS


def blocked_minutes(hass: HomeAssistant, host: str) -> int:
    """Minutes the battery still blocks logins (rounded up), 0 if not."""
    left = _state(hass, host).blocked_until - time.monotonic()
    return math.ceil(left / 60) if left > 0 else 0


def gave_up(hass: HomeAssistant, host: str) -> bool:
    """No more logins until the user enters the password again."""
    return blocked_minutes(hass, host) > 0 or _state(hass, host).rejected >= REJECTED_LIMIT


def note_rejected(hass: HomeAssistant, host: str, e: BaseException) -> None:
    state = _state(hass, host)
    state.rejected += 1
    if isinstance(e, LoginBlockedError):
        seconds = e.retry_after
    elif getattr(e, "block_time", None):
        seconds = e.block_time * 60     # the battery reports minutes
    else:
        return
    state.blocked_until = max(state.blocked_until, time.monotonic() + seconds + BLOCK_MARGIN)


def note_success(hass: HomeAssistant, host: str) -> None:
    hass.data.get(DATA_KEY, {}).pop(host, None)


def reason(hass: HomeAssistant, host: str) -> str:
    if minutes := blocked_minutes(hass, host):
        return (f"The battery at {host} blocks logins for another {minutes} min after "
                "too many failed attempts; please check the password")
    return f"The battery at {host} rejected the login; please check the password"
