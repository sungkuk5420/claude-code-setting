# iolife-washer — Jarvis용 Toshiba IoLIFE 세탁기 제어

도시바 드럼 세탁건조기(IoLIFE, 기기 타입 `0xDB`)를 **IoLIFE 클라우드 릴레이**로 읽고 제어하는
파이썬 모듈. 목표: Jarvis가 세탁기 상태를 읽고 **예약(종료시각)·시작·정지를 프로그래밍으로** 보내게
하는 것. (예약은 공식 IoLIFE 앱도 지원한다 — 단 앱코스 등록 + 본체 "スマホde操作" 전제가 있다,
[SETUP.md](SETUP.md) 참고. 이 프로젝트는 그 동작을 Jarvis가 자동으로 하게 만든다.)
Jarvis 연결 어댑터 자체는 아직 없다(Jarvis 스택 확인 후 추가) — 지금은 그 제어 계층(라이브러리+CLI)이다.

## 세 갈래, 결론

| 방법 | 가능? | 메모 |
|---|---|---|
| **WiFi 클라우드 릴레이** | ✅ 읽기 확인(건조 1사이클·1대) / 제어 구현(미검증) | 이 프로젝트가 쓰는 길. 집 안팎 어디서나. |
| WiFi LAN 직접제어 | ⚠️ 보고된 0xDB 사례에서 불가 | 토시바 클라우드가 LAN 토큰 미발급(에러 9999, midea-local#1145의 TW-127XP4L·XP2R 관측). 이 세탁기 모델은 미확인. 냉장고는 별도 프로젝트(hals5412)가 LAN 성공. |
| USB로 "세탁기 OS" 잡기 | ❌ 해당 개념 없음 | 가정용 세탁기는 보통 범용 OS가 아니라 MCU 펌웨어로 동작하고, USB 포트가 있어도 서비스/펌웨어용 독점 인터페이스라 프로그램을 실행·열람할 수 없다. 이 세탁기의 USB 유무·용도는 미확인. |

"USB로 OS를 캐치"는 세탁기에 해당 개념이 없다(위). 같은 목적(세탁기 속을 읽고 제어)은 **WiFi 클라우드
릴레이 프로토콜**로 달성된다. 그 프로토콜 분석은 아래 출처의 상류 프로젝트가 했고, 이 코드는 그 위에
Jarvis용 래퍼를 얹은 것이다.

## 상태 (정직하게)

- **상태 읽기**: 상류가 실기 1대(TW-127XP4L, 0xDB)의 **건조 사이클**에서 앱 표시와 대조해 확인한
  코드를 vendoring. 세탁·헹굼·탈수 등 다른 상태는 바이트 레이아웃은 같으나 앱 대조 확인은 제한적.
  0xDA(세로형)는 상류에서 experimental.
- **제어/예약**: IoLIFE 앱 디코더에서 역산한 프레임. **아직 실기기에서 확인 안 됨.** 이
  세탁기가 이걸 처음 검증하는 기기가 된다. 첫 테스트는 기계 앞에서(→ [SETUP.md](SETUP.md) 5절).

## 빠른 시작

```powershell
py -3.12 -m pip install -r requirements.txt
$env:IOLIFE_ACCOUNT = "you@example.com"; $env:IOLIFE_PASSWORD = "비번"
py -3.12 -m iolife list        # 세탁기 찾기
py -3.12 -m iolife status      # 현재 상태(JSON)
py -3.12 -m iolife reserve 22:30 --i-understand --heating   # 예약(종료 22:30)
```

전체 연결 절차·안전 주의·Jarvis 연동은 [SETUP.md](SETUP.md).

## 코드로 쓰기

```python
import asyncio
import os
from iolife import Washer

async def main():
    # 자격증명은 환경변수에서. 소스에 비번을 하드코딩하지 말 것(SETUP 3절).
    async with Washer(os.environ["IOLIFE_ACCOUNT"], os.environ["IOLIFE_PASSWORD"],
                      allow_control=True, allow_heating=True) as w:
        print(await w.status())
        await w.reserve(22, 30)   # 종료시각 22:30 예약

asyncio.run(main())
```

## 구조

```
iolife/
  api.py        # IoLIFE 클라우드 클라이언트 (vendored, MIT) — 로그인/서명/AES/프레임
  common.py     # 디코더 공용 헬퍼 (vendored, MIT)
  db.py         # 0xDB/0xDA 상태 디코더 + 제어 바디 빌더 (vendored, MIT)
  washer.py     # 고수준 래퍼 (이 프로젝트) — 한국어 라벨, Washer 클래스
  cli.py        # CLI (이 프로젝트)
tests/
  test_decode.py            # 실캡처로 디코더 검증 (오프라인, 고정 바이트)
  fixtures/*.csv            # 실기 캡처 데이터 (CC-BY-4.0)
```

## 안전·주의

- **원격 시작은 사람이 없는 세탁기를 돌린다.** 세탁건조기는 건조 시 화재 위험(린트)·누수 위험이
  있다. 처음 확인 전까지, 그리고 화재 위험 모드는 사람이 있을 때만.
- IoLIFE 클라우드를 스크립트로 쓰는 것은 IoLIFE 이용약관에 어긋날 수 있다. 본인 계정·본인 기기만.
- 계정당 1세션: 자동화 로그인 시 폰 앱 로그아웃. 보조 계정 권장([SETUP.md](SETUP.md) 1절).

## 출처

[NOTICE](NOTICE) 참조. 핵심 선행 작업: [Greatdane/toshiba-iolife-protocol](https://github.com/Greatdane/toshiba-iolife-protocol),
[Greatdane/ha-toshiba-iolife](https://github.com/Greatdane/ha-toshiba-iolife),
[meitetu/Custom_Iolife_controller](https://github.com/meitetu/Custom_Iolife_controller),
[midea-lan/midea-local](https://github.com/midea-lan/midea-local).
```
