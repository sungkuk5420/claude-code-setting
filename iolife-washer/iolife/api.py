# Vendored from https://github.com/Greatdane/ha-toshiba-iolife
#   custom_components/toshiba_iolife/api.py  (MIT License, (c) 2026 contributors)
# Unmodified except this provenance header. See ../NOTICE for attribution.

"""Client for the Toshiba IoLIFE cloud relay (read-only by default).

Protocol: https://github.com/Greatdane/toshiba-iolife-protocol (docs/cloud-api.md).
This module has no Home Assistant imports so it can be reused elsewhere.

READ-ONLY BY DEFAULT: status queries are message type 0x0003. Control frames (message type
0x0002) are built only by IoLifeClient.send_control, which raises unless the client was created
with allow_control=True; commands that start or schedule heating also need allow_heating=True.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
from dataclasses import dataclass, field

import aiohttp
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

HOST = "https://app.iolife.toshiba-lifestyle.com"
# Toshiba IoLIFE app key, as already published in midea-lan/midea-local (midealocal/cloud.py).
APP_KEY = "09c4d09f0da1513bb62dc7b6b0af9c11"
APP_ID, APP_SRC, FUN_ID, APP_VERSION = "1203", "203", "0008", "3.4.0"
QUERY = 0x0003
CONTROL = 0x0002
TIMEOUT = aiohttp.ClientTimeout(total=30)

ERR_OFFLINE = "1307"
ERR_SESSION = ("3106", "3107")
# Login error codes that mean "try again later", not "wrong password".
ERR_TRANSIENT = ("9999",)
MSG_MAX = 120


class IoLifeError(Exception):
    """Cloud or transport error (usually temporary)."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


class IoLifeAuthError(IoLifeError):
    """Login rejected."""


class IoLifeSessionExpired(IoLifeError):
    """Session no longer valid (e.g. the account logged in elsewhere)."""


class IoLifeOffline(IoLifeError):
    """The appliance is off or not connected (errorCode 1307)."""


class IoLifeControlDisabled(IoLifeError):
    """A control command was refused locally: control (or heating) is not enabled."""


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _md5(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest()  # noqa: S324 - required by the protocol


def _cipher(key: str, iv: str | None) -> Cipher:
    mode = modes.CBC(iv.encode()) if iv else modes.ECB()  # noqa: S305 - required by the protocol
    return Cipher(algorithms.AES(key.encode()), mode)


def aes_decrypt(hexstr: str, key: str, iv: str | None = None) -> bytes:
    dec = _cipher(key, iv).decryptor()
    data = dec.update(bytes.fromhex(hexstr)) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(data) + unpadder.finalize()


def aes_encrypt(plain: bytes, key: str, iv: str | None = None) -> str:
    padder = padding.PKCS7(128).padder()
    data = padder.update(plain) + padder.finalize()
    enc = _cipher(key, iv).encryptor()
    return (enc.update(data) + enc.finalize()).hex()


def crc16_ccitt(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def _frame(device_type: int, body: bytes, msg_type: int) -> bytes:
    n = len(body) + 0x10 + 2
    msg = bytearray(n)
    msg[0:4] = b"\x55\xAA\xCC\x33"
    msg[4:6] = (n - 4).to_bytes(2, "little")
    msg[6], msg[7] = 0x01, device_type
    msg[14:16] = msg_type.to_bytes(2, "little")
    msg[16:16 + len(body)] = body
    msg[n - 2:n] = crc16_ccitt(bytes(msg[: n - 2])).to_bytes(2, "little")
    return bytes(msg)


def query_frame(device_type: int, body: bytes = b"\x00") -> bytes:
    """Build a `55 AA CC 33` status query (message type 0x0003)."""
    return _frame(device_type, body, QUERY)


def is_heating_command(device_type: int, body: bytes) -> bool:
    """Independent check of a control body: does it start or schedule heating?

    Used on top of the caller's own flag, so a mislabelled command is still refused when heating
    is not allowed. Conservative: anything not known to be a pure setting counts as heating.
    """
    if device_type == 0xBF:
        # Oven: a body that carries a cooking program (any of bytes 1-13 not "no change").
        return len(body) < 14 or any(b != 0xFF for b in body[1:14])
    if device_type == 0xEA:
        # Rice cooker: only the water hardness setting (set mode 0x11) is not heating.
        return len(body) < 2 or body[1] != 0x11
    if device_type in (0xDB, 0xDA):
        # Washer-dryer: byte 1 is the command, byte 2 the mode. Anything but the commands known not
        # to start a cycle counts as a start, and only plain wash (mode 2) is known not to dry.
        return len(body) < 3 or (body[1] not in _WASHER_NOT_A_START and body[2] != 0x02)
    return False


# Washer commands that do not start or schedule a cycle: none, pause, cancel timer, finish,
# auto-dosing setting, and 0xFF ("no change").
_WASHER_NOT_A_START = (0x00, 0x01, 0x03, 0x06, 0x07, 0xFF)


_counter = itertools.count(1)


def datagram(frame: bytes, appliance_id: str, now: dt.datetime | None = None) -> bytes:
    now = now or dt.datetime.now()
    ts = bytes([(now.microsecond // 1000) & 0xFF, now.second, now.minute, now.hour % 12,
                now.day, now.month - 1, now.year % 100, now.year // 100])
    length = len(frame) + 56
    pkt = bytearray(b"\x5A\x5A\x01\x00") + length.to_bytes(2, "little") + (32).to_bytes(2, "little")
    pkt += (next(_counter) & 0xFFFFFFFF).to_bytes(4, "little") + ts
    pkt += int(appliance_id).to_bytes(8, "little")[:6] + bytes(14) + frame + bytes(16)
    return bytes(pkt)


def to_csv(b: bytes) -> bytes:
    return ",".join(str(x - 256 if x > 127 else x) for x in b).encode()


def from_csv(s: bytes) -> bytes:
    return bytes((int(p) + 256) % 256 for p in s.decode().split(",") if p.strip())


REPLY = 0x8003
CONTROL_REPLY = 0x8002


def body_from_reply(raw: bytes, device_type: int | None = None, expected: int = REPLY) -> bytes | None:
    """Extract the UART body (frame without 16-byte header and CRC) from a reply datagram.

    Returns None unless the frame is a well-formed reply of the expected type (status 0x8003 by
    default), with a valid CRC and matching device type.
    """
    frame_len = int.from_bytes(raw[4:6], "little") - 56
    if frame_len <= 18 or len(raw) < 40 + frame_len:
        return None
    frame = raw[40:40 + frame_len]
    if frame[:4] != b"\x55\xAA\xCC\x33" or int.from_bytes(frame[4:6], "little") != len(frame) - 4:
        return None
    if crc16_ccitt(frame[:-2]).to_bytes(2, "little") != frame[-2:]:
        return None
    if int.from_bytes(frame[14:16], "little") != expected:
        return None
    if device_type is not None and frame[7] != device_type:
        return None
    return frame[16:-2]


def _msg(res: dict) -> str:
    return str(res.get("msg") or res.get("message") or "")[:MSG_MAX]


@dataclass
class Appliance:
    id: str
    type: str
    name: str
    model: str | None
    plugin_type: str | None
    online: bool
    raw: dict = field(repr=False, default_factory=dict)


class IoLifeClient:
    """Minimal async client: login, list appliances, status query, and opt-in control.

    Control is fixed when the client is created: with the defaults it can only send status
    queries, and send_control always raises.
    """

    def __init__(self, http: aiohttp.ClientSession, email: str, password: str, *,
                 allow_control: bool = False, allow_heating: bool = False) -> None:
        self._http = http
        self._email = email
        self._password = password
        self._session_id: str | None = None
        self._key: str | None = None
        self._iv: str | None = None
        self._allow_control = bool(allow_control)
        self._allow_heating = bool(allow_control and allow_heating)

    @property
    def allow_control(self) -> bool:
        return self._allow_control

    @property
    def allow_heating(self) -> bool:
        return self._allow_heating

    @property
    def logged_in(self) -> bool:
        return self._session_id is not None

    def _base(self) -> dict[str, str]:
        p = {"format": "2", "stamp": dt.datetime.now().strftime("%Y%m%d%H%M%S"),
             "language": "ja_JP", "appId": APP_ID, "src": APP_SRC}
        if self._session_id:
            p["sessionId"] = self._session_id
        return p

    async def _post(self, endpoint: str, params: dict[str, str]) -> dict:
        path = f"/v1/{endpoint}"
        query = "&".join(f"{k}={v}" for k, v in sorted((k, str(v)) for k, v in params.items()))
        data = {**params, "sign": _sha256(path + query + APP_KEY)}
        try:
            async with self._http.post(HOST + path, data=data, timeout=TIMEOUT) as resp:
                text = await resp.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise IoLifeError(f"{endpoint}: {type(err).__name__}: {err}") from err
        try:
            res = json.loads(text)
        except ValueError:
            raise IoLifeError(f"{endpoint}: non-JSON reply: {text.strip()[:MSG_MAX]}") from None
        if not isinstance(res, dict):
            raise IoLifeError(f"{endpoint}: unexpected reply")
        code = str(res.get("errorCode", "")).strip()
        if code in ERR_SESSION or "invalidSession" in (res.get("message"), res.get("msg")):
            self._session_id = None
            raise IoLifeSessionExpired(f"{endpoint}: session expired ({code})", code)
        if code == ERR_OFFLINE:
            raise IoLifeOffline(_msg(res) or "appliance offline", code)
        if code not in ("0", ""):
            raise IoLifeError(f"{endpoint}: errorCode={code} msg={_msg(res)}", code)
        return res

    async def login(self) -> None:
        self._session_id = None
        try:
            res = await self._post("user/login/id/get",
                                   self._base() | {"clientType": "1", "loginAccount": self._email})
            login_id = (res.get("result") or {}).get("loginId")
            if not login_id:
                raise IoLifeAuthError("account not found")
            res = await self._post("user/login", self._base() | {
                "clientType": "1", "loginAccount": self._email,
                "password": _sha256(login_id + _sha256(self._password) + APP_KEY),
                "iampwd": _sha256(login_id + _md5(_md5(self._password)) + APP_KEY),
                "pushType": "4", "pushToken": "false",
            })
        except IoLifeAuthError:
            raise
        except IoLifeError as err:
            # A cloud error code on login usually means bad credentials; transport errors and
            # known "busy" codes do not.
            if err.code and err.code not in ERR_TRANSIENT and not isinstance(err, IoLifeSessionExpired):
                raise IoLifeAuthError(str(err), err.code) from err
            raise
        result = res.get("result")
        if not isinstance(result, dict) or not result.get("accessToken"):
            raise IoLifeError("unexpected login reply")
        app_crypto = _md5(APP_KEY)[:16]
        try:
            key = aes_decrypt(str(result["accessToken"]), app_crypto).decode()
            iv = aes_decrypt(str(result["randomData"]), app_crypto).decode() if result.get("randomData") else None
            session_id = str(result["sessionId"])
        except (ValueError, KeyError, TypeError, UnicodeDecodeError) as err:
            raise IoLifeError("unexpected login reply") from err
        if len(key) != 16 or (iv is not None and len(iv) != 16):
            raise IoLifeError("unexpected login reply")
        self._key, self._iv, self._session_id = key, iv, session_id

    def _require_login(self) -> None:
        if not self.logged_in:
            raise IoLifeSessionExpired("not logged in")

    async def appliances(self) -> list[Appliance]:
        self._require_login()
        res = await self._post("appliance/user/home/page/list/info",
                               self._base() | {"appVersion": APP_VERSION, "clientType": "1"})
        items = res.get("result")
        if not isinstance(items, list):
            raise IoLifeError("unexpected appliance list")
        out = []
        for a in items:
            if not isinstance(a, dict) or not str(a.get("id", "")).isdigit() or int(a["id"]) >= 1 << 64:
                continue
            out.append(Appliance(
                id=str(a["id"]), type=str(a.get("type", "")), name=str(a.get("name") or a.get("modelName") or a["id"]),
                model=a.get("modelName"), plugin_type=a.get("pluginType"),
                online=str(a.get("onlineStatus", "1")) == "1", raw=a))
        return out

    async def status_body(self, appliance_id: str, device_type: int, query_body: bytes = b"\x00") -> bytes:
        """Send one status query and return the reply body. Raises IoLifeOffline when off.

        `query_body` is the type's status query body; it is always sent as message type 0x0003.
        """
        self._require_login()
        raw = await self._send(appliance_id, query_frame(device_type, query_body))
        body = body_from_reply(raw, device_type)
        if body is None:
            # Include the frame so owners of untested types can report it.
            raise IoLifeError(f"unexpected reply frame {raw[40:].hex()[:400]}")
        return body

    async def send_control(self, appliance_id: str, device_type: int, body: bytes, *,
                           heating: bool = False) -> bytes | None:
        """Send one control frame (message type 0x0002). Returns the acknowledgement body if any.

        Raises IoLifeControlDisabled unless the client was created with allow_control=True, and
        for heating commands (flagged by the caller or by is_heating_command) unless it was also
        created with allow_heating=True.
        """
        if not self._allow_control:
            raise IoLifeControlDisabled("control is not enabled (read-only mode)")
        if (heating or is_heating_command(device_type, body)) and not self._allow_heating:
            raise IoLifeControlDisabled("heating commands are not enabled")
        self._require_login()
        # The cloud accepted the frame once _post returns; the acknowledgement itself is optional.
        raw = await self._send(appliance_id, _frame(device_type, body, CONTROL), need_reply=False)
        return body_from_reply(raw, device_type, CONTROL_REPLY) if raw else None

    async def _send(self, appliance_id: str, frame: bytes, *, need_reply: bool = True) -> bytes:
        try:
            order = aes_encrypt(to_csv(datagram(frame, appliance_id)), self._key, self._iv)
        except (ValueError, OverflowError, TypeError) as err:
            raise IoLifeError(f"could not build frame: {err}") from err
        res = await self._post("appliance/transparent/send", self._base() | {
            "applianceId": appliance_id, "funId": FUN_ID, "order": order})
        result = res.get("result")
        reply = result.get("reply") if isinstance(result, dict) else None
        if not reply or not isinstance(reply, str):
            if not need_reply:
                return b""
            raise IoLifeError("empty reply")
        try:
            return from_csv(aes_decrypt(reply, self._key, self._iv))
        except (ValueError, TypeError, UnicodeDecodeError) as err:
            if not need_reply:
                return b""
            raise IoLifeError(f"could not decrypt reply: {type(err).__name__}") from err
