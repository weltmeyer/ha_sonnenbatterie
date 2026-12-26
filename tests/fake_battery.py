"""A fake sonnenBatterie: answers the local API like the real battery did,
according to an sb_info report (tests/fixtures), on 127.0.0.1."""

import copy
import hashlib
import hmac
import json
from pathlib import Path

from aiohttp import web

PASSWORD = "pw-good"
CHALLENGE = "c0ffee"
SALT = "5a1t"
TOKEN = "tok"
FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    """A scrubbed sb_info report from tests/fixtures."""
    return json.loads((FIXTURES / f"{name}.json").read_text())


def salted_response(password: str, challenge: str, salt: str) -> str:
    """The login response of current firmware: HMAC-SHA256 of the challenge,
    keyed with PBKDF2 of the password's SHA-512 and the user's salt."""
    pw_sha512 = hashlib.sha512(password.encode()).hexdigest()
    key = hashlib.pbkdf2_hmac("sha512", pw_sha512.encode(), salt.encode(), 7500, 64).hex()
    return hmac.new(key.encode(), challenge.encode(), hashlib.sha256).hexdigest()


def legacy_response(password: str, challenge: str) -> str:
    """The login response of older firmware (no salt)."""
    pw_sha512 = hashlib.sha512(password.encode()).hexdigest()
    return hashlib.pbkdf2_hmac("sha512", pw_sha512.encode(), challenge.encode(), 7500, 64).hex()


class FakeBattery:
    """Serves GET /api/<path> from the report's endpoints, logs in with
    PASSWORD (challenge/response like the battery), and handles the writes
    the integration makes (operating mode, reserve, setpoints).

    salted=True: the login of current firmware (salt per user, see
    salted_response); False: the older one without a salt."""

    def __init__(self, report: dict, salted: bool = True) -> None:
        self.endpoints = copy.deepcopy(report["endpoints"])
        self.salted = salted
        self.new_challenge_once = False     # answer the first login with a new challenge
        self.current_challenge = CHALLENGE
        self.port = None
        self.runner = None
        self.logins = 0
        self.failed_logins = 0
        self.login_attempts = 0     # every POST /api/session
        self.block_time = None      # minutes: logins blocked (403 with block_time, #186)
        self.requests: list[tuple[str, str]] = []
        self.puts: list[dict] = []
        # simulated failures
        self.refuse_modes = False   # mode changes answered with 403 (e.g. an active VPP)
        self.reject_next = 0        # next N writes answered with 401 (expired session)
        self.fail_5xx = 0           # next N writes answered with 500
        self.expire_session = False # next read answered with 401 (e.g. after a battery restart)

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.port}"

    @property
    def status(self) -> dict:
        return self.endpoints["v1/status"]["data"]

    @property
    def configurations(self) -> dict:
        return self.endpoints["v2/configurations"]["data"]

    def set_data(self, path: str, data) -> None:
        self.endpoints[path] = {"status": 200, "data": data}

    def set_error(self, path: str, status: int) -> None:
        self.endpoints[path] = {"status": status, "error": f"{status} error"}

    def set_write_access(self, enabled: bool) -> None:
        self.endpoints["json_api/json_api_configuration"]["data"]["IN_LocalAPIWriteActive"] = (
            "1" if enabled else "0")

    def set_mode(self, mode) -> None:
        self.configurations["EM_OperatingMode"] = str(mode)
        self.status["OperatingMode"] = str(mode)

    def posts(self) -> list[str]:
        return [path for method, path in self.requests if method == "POST"]

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/api/salt/{user}", self._salt)
        app.router.add_get("/api/challenge", self._challenge)
        app.router.add_post("/api/session", self._session)
        app.router.add_route("*", "/api/{path:.*}", self._api)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = self.runner.addresses[0][1]

    async def stop(self) -> None:
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None

    async def _salt(self, request):
        if not self.salted:
            return web.json_response({"error": "not found"}, status=404)
        return web.json_response({"salt": SALT})

    async def _challenge(self, request):
        self.current_challenge = CHALLENGE
        return web.json_response(CHALLENGE)

    async def _session(self, request):
        form = await request.post()
        self.login_attempts += 1
        if self.block_time is not None:
            self.failed_logins += 1
            return web.json_response({"error": "403 Forbidden", "block_time": self.block_time}, status=403)
        if form.get("challenge") != self.current_challenge:
            self.failed_logins += 1
            return web.json_response({"error": "401 Unauthorized"}, status=401)
        if self.salted:
            expected = salted_response(PASSWORD, self.current_challenge, SALT)
        else:
            expected = legacy_response(PASSWORD, self.current_challenge)
        if form.get("response") != expected:
            self.failed_logins += 1
            return web.json_response({"error": "401 Unauthorized"}, status=401)
        if self.salted and self.new_challenge_once:
            # the battery may ask for a second round with a new challenge
            self.new_challenge_once = False
            self.current_challenge = "n3wc0ffee"
            return web.json_response({"new_challenge": self.current_challenge})
        self.logins += 1
        return web.json_response({"authentication_token": TOKEN})

    async def _api(self, request):
        path = request.match_info["path"]
        self.requests.append((request.method, path))
        if request.headers.get("Auth-Token") != TOKEN:
            return web.json_response({"error": "401 Unauthorized"}, status=401)
        if request.method == "GET" and self.expire_session:
            self.expire_session = False
            return web.json_response({"error": "401 Unauthorized"}, status=401)
        if request.method in ("PUT", "POST"):
            if self.fail_5xx > 0:
                self.fail_5xx -= 1
                return web.json_response({"error": "500 Internal Server Error"}, status=500)
            if self.reject_next > 0:
                self.reject_next -= 1
                return web.json_response({"error": "401 Unauthorized"}, status=401)
        if request.method == "PUT" and path == "v2/configurations":
            return await self._put_configurations(request)
        if request.method == "POST":
            if path.startswith("v2/setpoint/"):
                # like the battery: one signed setpoint (positive = discharge,
                # negative = charge), shown in latestdata.SetPoint_W
                _, _, direction, watts = path.split("/")
                latest = self.endpoints.get("v2/latestdata", {}).get("data")
                if isinstance(latest, dict):
                    latest["SetPoint_W"] = int(watts) * (-1 if direction == "charge" else 1)
            return web.json_response({})
        if path.startswith("v2/configurations/"):
            item = path.rsplit("/", 1)[1]
            return web.json_response({item: self.configurations[item]})
        r = self.endpoints.get(path)
        if r is None:
            return web.json_response({"error": "not found"}, status=404)
        if r.get("status") != 200:
            return web.json_response({"error": r.get("error", "error")}, status=r.get("status") or 500)
        return web.json_response(r["data"])

    async def _put_configurations(self, request):
        body = json.loads(await request.text())
        self.puts.append(body)
        if "EM_USOC" in body:
            self.configurations["EM_USOC"] = str(body["EM_USOC"])
            return web.json_response({"EM_USOC": str(body["EM_USOC"])})
        mode = body.get("EM_OperatingMode")
        if mode is not None:
            # writable modes according to sonnen; the battery decides
            if self.refuse_modes or mode not in ("1", "2", "10", "11"):
                return web.json_response({"error": "403 Forbidden"}, status=403)
            self.set_mode(mode)
            return web.json_response({"EM_OperatingMode": mode})
        self.configurations.update({k: str(v) for k, v in body.items()})
        return web.json_response(body)
