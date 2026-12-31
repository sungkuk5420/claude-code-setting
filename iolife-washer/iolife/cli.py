"""Command-line interface for the IoLIFE washer — for manual testing and as a shell Jarvis can call.

Credentials come from the environment (IOLIFE_ACCOUNT / IOLIFE_PASSWORD) or a prompt, so the
password stays out of argv and shell history.

    python -m iolife status            # read current status (JSON)
    python -m iolife watch 60          # one reading per minute for 60 minutes
    python -m iolife list              # list appliances on the account

Control commands change the real machine and are UNTESTED on hardware. They are refused unless
you pass --i-understand (and start/reserve also need --heating for anything but a plain wash):

    python -m iolife reserve 22:30 --i-understand --heating   # finish by 22:30 (예약)
    python -m iolife start  --i-understand --heating
    python -m iolife pause  --i-understand
    python -m iolife cancel --i-understand
    python -m iolife finish --i-understand
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import getpass
import json
import os
import sys

from . import api
from .washer import Washer, WasherError

CONTROL_CMDS = {"reserve", "start", "confirm", "cancel", "pause", "finish"}


def _creds() -> tuple[str, str]:
    email = os.environ.get("IOLIFE_ACCOUNT") or input("IoLIFE email: ").strip()
    password = os.environ.get("IOLIFE_PASSWORD") or getpass.getpass("IoLIFE password (hidden): ")
    return email, password


def _parse_hhmm(value: str) -> tuple[int, int]:
    """Parse 'HH:MM' with validation, raising WasherError so main() reports it cleanly."""
    try:
        hh_s, mm_s = value.split(":")
        hh, mm = int(hh_s), int(mm_s)
    except ValueError:
        raise WasherError(f"시각 형식이 잘못됨: {value!r} (HH:MM, 예: 22:30)") from None
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise WasherError(f"시각 범위 벗어남: {value!r} (00:00~23:59)")
    return hh, mm


async def _run(args: argparse.Namespace) -> int:
    email, password = _creds()
    want_control = args.cmd in CONTROL_CMDS
    async with Washer(email, password,
                      allow_control=want_control and args.i_understand,
                      allow_heating=want_control and args.i_understand and args.heating) as w:
        if args.cmd == "list":
            for a in await w.list_appliances():
                print(f"{a.type}  id={a.id}  {a.model or a.name}  "
                      f"plugin={a.plugin_type}  online={a.online}")
            return 0

        if args.cmd in ("status", "watch"):
            minutes = args.minutes if args.cmd == "watch" else 0
            end = dt.datetime.now() + dt.timedelta(minutes=minutes)
            while True:
                try:
                    print(json.dumps(await w.status(), ensure_ascii=False))
                except api.IoLifeError as err:
                    print(json.dumps({"error": str(err)}, ensure_ascii=False))
                if dt.datetime.now() >= end:
                    return 0
                await asyncio.sleep(60)

        # control commands
        if not args.i_understand:
            print("제어 명령은 실기기 미검증입니다. 기계 앞에서 확인하며 --i-understand 를 붙이세요.",
                  file=sys.stderr)
            return 2
        if args.cmd == "reserve":
            hh, mm = _parse_hhmm(args.time)
            await w.reserve(hh, mm)
            print(f"예약 전송: 종료 {hh:02d}:{mm:02d}")
        elif args.cmd == "start":
            await w.start_now()
            print("시작 명령 전송")
        elif args.cmd == "confirm":
            await w.confirm_reservation()
            print("예약 확정 명령 전송")
        elif args.cmd == "cancel":
            await w.cancel_reservation()
            print("예약 취소 명령 전송")
        elif args.cmd == "pause":
            await w.pause()
            print("일시정지 명령 전송")
        elif args.cmd == "finish":
            await w.finish()
            print("종료 명령 전송")
        try:  # 제어는 이미 전송됨 — 확인용 상태 읽기가 실패해도 명령 전체를 실패(exit 1)로 돌리지 않는다
            print(json.dumps(await w.status(), ensure_ascii=False))
        except api.IoLifeError as err:
            print(json.dumps({"sent": True, "status_error": str(err)}, ensure_ascii=False))
        return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="iolife", description="Toshiba IoLIFE 세탁기 제어")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="계정의 가전 목록")
    sub.add_parser("status", help="현재 상태(JSON)")
    w = sub.add_parser("watch", help="1분 간격으로 상태 출력")
    w.add_argument("minutes", type=int, nargs="?", default=60)
    r = sub.add_parser("reserve", help="예약 종료시각 설정 (HH:MM)")
    r.add_argument("time", help="종료 시각 HH:MM")
    for name in ("start", "confirm", "cancel", "pause", "finish"):
        sub.add_parser(name)
    # control flags on every control subparser
    for name, sp in list(sub.choices.items()):
        if name in CONTROL_CMDS:
            sp.add_argument("--i-understand", dest="i_understand", action="store_true",
                            help="실기기 미검증 제어를 보냄을 이해함")
            sp.add_argument("--heating", action="store_true",
                            help="세탁 외 모드(건조 포함) 시작/예약 허용")

    args = p.parse_args(argv)
    if not hasattr(args, "i_understand"):
        args.i_understand = False
    if not hasattr(args, "heating"):
        args.heating = False
    if args.cmd == "reserve":  # validate the time before logging in, so bad input fails fast
        try:
            _parse_hhmm(args.time)
        except WasherError as err:
            print(f"오류: {err}", file=sys.stderr)
            return 1
    try:
        return asyncio.run(_run(args))
    except (WasherError, api.IoLifeError) as err:
        print(f"오류: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
