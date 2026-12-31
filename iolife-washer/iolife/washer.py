"""High-level Toshiba IoLIFE washer control for Jarvis.

Thin wrapper over the vendored cloud client (api.py) and the 0xDB/0xDA decoder/control
builder (db.py). Reads status and, when control is explicitly enabled, sends cycle commands
including the reservation (finish-time). The point is programmatic control from Jarvis:
the official IoLIFE app can also set a finish-time reservation, but only after an app-course
is registered and スマホde操作 is enabled on the unit — see SETUP.md.

Honest status (2026-12): status READS are confirmed on ONE real TW-127XP4L (0xDB); 0xDA is
experimental upstream. Control commands, including the reservation, are built from the IoLIFE
app's own decoders but have NOT been confirmed on real hardware. Treat the first control runs
as a test, with someone at the machine.

Protocol: https://github.com/Greatdane/toshiba-iolife-protocol
"""

from __future__ import annotations

import datetime as dt

import aiohttp

from . import api, db

# --- Korean labels for the fields Jarvis actually reads back ---------------------------------

STATE_KO = {
    "off": "꺼짐", "before_start": "시작 전", "washing": "세탁 중", "rinsing": "헹굼 중",
    "spinning": "탈수 중", "drying": "건조 중", "soft_keep": "구김방지 중", "finished": "완료",
    "standby": "대기", "accepting_settings": "설정 접수 중", "mould_protect": "곰팡이방지 운전",
    "tub_clean": "통세척 운전", "paused": "일시정지", "other": "기타",
}
MODE_KO = {
    "none": "없음", "wash_dry": "세탁+건조", "wash": "세탁", "dry": "건조",
    "clean_care": "클린케어", "care": "케어",
}
PROGRAM_KO = {
    "none": "없음", "standard": "표준", "tub_clean": "통세척", "fast": "스피드", "careful": "꼼꼼",
    "sixty_wash": "60℃ 세탁", "blanket": "담요", "delicate": "섬세", "tub_clean_dry": "통세척+건조",
    "memory": "메모리", "sterilization": "제균", "mute": "저소음", "soft": "소프트",
    "delicate_dryer": "섬세 건조",
}

# Commands exposed to Jarvis -> db.command / db.set_timer. Names are the washer's own command
# codes (see db.COMMAND); the comments are the best current understanding, not confirmed.
#   reservation_set    : schedule a cycle to finish at a given time (used by reserve())
#   reservation_start  : start a cycle now
#   reservation_fix    : confirm/commit a scheduled reservation
#   reservation_cancel : cancel a scheduled reservation
#   temporary_stop     : pause
#   finish             : end / unlock


def _type_int(type_str: str | None) -> int | None:
    """Parse a cloud appliance type like "0xDB" to its byte, or None if it does not parse."""
    try:
        return int(str(type_str), 16)
    except (TypeError, ValueError):
        return None


class WasherError(Exception):
    """Something the caller should see: not connected, no washer, offline, control disabled."""


class Washer:
    """One IoLIFE account's washer, over the cloud relay.

    Use as an async context manager:

        async with Washer(email, pw) as w:
            print(await w.status())

    Control is off unless you pass allow_control=True (and allow_heating=True to start or
    schedule a cycle in any mode other than plain wash, because those run the dryer).
    """

    def __init__(self, email: str, password: str, *, allow_control: bool = False,
                 allow_heating: bool = False) -> None:
        self._email = email
        self._password = password
        self._allow_control = allow_control
        self._allow_heating = allow_heating
        self._http: aiohttp.ClientSession | None = None
        self._client: api.IoLifeClient | None = None
        self._appliance: api.Appliance | None = None
        self._device_type: int = 0xDB

    async def __aenter__(self) -> "Washer":
        await self.connect()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def connect(self) -> api.Appliance:
        """Log in and pick the washer (drum 0xDB preferred, else top-load 0xDA)."""
        self._http = aiohttp.ClientSession()
        self._client = api.IoLifeClient(
            self._http, self._email, self._password,
            allow_control=self._allow_control, allow_heating=self._allow_heating)
        await self._client.login()
        # Match by parsed type (0xDB / 0xDA), tolerant of how the cloud spells the string.
        washers = [a for a in await self._client.appliances()
                   if _type_int(a.type) in (0xDB, 0xDA)]
        # Prefer the drum washer-dryer (0xDB, the tested type) over a top-load (0xDA).
        washers.sort(key=lambda a: 0 if _type_int(a.type) == 0xDB else 1)
        if not washers:
            raise WasherError("이 계정에 세탁기(0xDB/0xDA)가 없습니다. 보조 계정이면 세탁기 공유를 확인하세요.")
        self._appliance = washers[0]
        self._device_type = _type_int(self._appliance.type) or 0xDB
        return self._appliance

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None

    @property
    def appliance(self) -> api.Appliance:
        if self._appliance is None:
            raise WasherError("먼저 connect() 하세요.")
        return self._appliance

    async def list_appliances(self) -> list[api.Appliance]:
        if self._client is None:
            raise WasherError("먼저 connect() 하세요.")
        return await self._client.appliances()

    async def _status_obj(self) -> db.WasherStatus:
        a = self.appliance
        body = await self._client.status_body(a.id, self._device_type)  # type: ignore[union-attr]
        return db.decode(body)

    async def status(self) -> dict:
        """Friendly status for Jarvis. When the washer is off it returns {'state': 'off', ...}."""
        a = self.appliance
        base = {"model": a.model or a.name, "appliance_id": a.id, "type": a.type}
        try:
            s = await self._status_obj()
        except api.IoLifeOffline:
            return {**base, "online": False, "state": "off", "state_ko": STATE_KO["off"],
                    "running": False}
        # Remaining time and finish time only mean something while a cycle is running: the
        # washer keeps a stale estimate in these bytes before start, which the app does not show.
        remaining_min = s.remaining_s // 60 if (s.running and s.remaining_s is not None) else None
        finish_at = (f"{s.finish_hour:02d}:{s.finish_minute:02d}"
                     if s.running and s.finish_hour is not None and s.finish_minute is not None
                     else None)
        # 0xDA (top-load) has its own, longer course table; db.decode's `program` uses the 0xDB
        # table, so map the raw code with the right table per type.
        if self._device_type == 0xDA:
            course = db.DA_PROGRAM.get(s.program_raw, "other")
        else:
            course = s.program
        return {
            **base, "online": True,
            "state": s.state, "state_ko": STATE_KO.get(s.state, s.state),
            "running": s.running,
            "remaining_min": remaining_min,
            "finish_at": finish_at,
            "mode": s.mode, "mode_ko": MODE_KO.get(s.mode, s.mode),
            "course": course, "course_ko": PROGRAM_KO.get(course, course),
            "course_code": s.program_raw,
            "door_open": s.door_open,
            "error": s.error,
            "last_command": s.command,
            "drain_filter_clean": s.drain_filter_clean,
        }

    # --- control (opt-in, UNTESTED on hardware) ----------------------------------------------

    async def _send(self, cmd) -> None:
        if self._client is None:
            raise WasherError("먼저 connect() 하세요.")
        if not self._allow_control:
            raise WasherError("제어가 꺼져 있습니다. allow_control=True 로 생성하세요.")
        a = self.appliance
        await self._client.send_control(a.id, self._device_type, cmd.body, heating=cmd.heating)

    async def reserve(self, finish_hour: int, finish_minute: int) -> None:
        """예약: set the cycle's finish (end) time. The washer must be ON and in a state that
        accepts settings (press the machine's 외부예약/スマホde操作 first), or the status read fails.
        """
        status = await self._status_obj()
        cmd = db.set_timer(status, finish_hour, finish_minute, self._device_type)
        await self._send(cmd)

    async def _command(self, name: str) -> None:
        status = await self._status_obj()
        cmd = db.command(status, name, self._device_type)
        await self._send(cmd)

    async def start_now(self) -> None:
        await self._command("reservation_start")

    async def confirm_reservation(self) -> None:
        await self._command("reservation_fix")

    async def cancel_reservation(self) -> None:
        await self._command("reservation_cancel")

    async def pause(self) -> None:
        await self._command("temporary_stop")

    async def finish(self) -> None:
        await self._command("finish")
