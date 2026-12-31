# 연결 방법 (SETUP)

Toshiba IoLIFE 세탁기를 Jarvis가 제어하도록 붙이는 순서. 전부 **클라우드 릴레이** 방식이다
(집 안/밖 어디서나 됨, VPN 무관). LAN 직접제어는 세탁기(0xDB)에서 토시바 클라우드가 토큰을
안 줘서 현재 불가 — 이 문서는 되는 길만 다룬다.

## 0. 준비물

- IoLIFE(일본) 계정 — 세탁기가 등록된 그 계정.
- Python 3.12, 의존성: `py -3.12 -m pip install -r requirements.txt`

## 1. (권장) 자동화용 보조 계정 만들기

IoLIFE는 **계정당 1세션**이다. 스크립트가 로그인하면 폰 앱이 로그아웃된다(그 반대도).
폰 앱을 계속 쓰려면:

1. IoLIFE 앱에서 **두 번째 계정**(다른 이메일)을 만든다.
2. 세탁기를 그 계정에 **공유(招待/공유)** 한다.
3. 자동화에는 이 보조 계정을 쓴다. 폰 앱은 기존 계정으로 그대로 사용.

> "폰 로그아웃 돼도 된다"면 이 단계는 건너뛰고 본 계정을 그대로 써도 된다.

## 2. 세탁기 본체에서 원격 허용 켜기 (예약·제어의 전제)

일본 IoLIFE 사양상 **외출 중 조작/예약은 세탁기 본체에서 먼저 "スマホde操作 / 외부예약"을
눌러 둬야** 열린다. 또 공식 앱 예약은 **앱코스가 등록돼 있어야** 설정된다(미등록이면 "予約" 비활성).
이걸 안 켜면 예약/시작 명령이 거부될 수 있다(상태 읽기는 보통 됨 — 버튼 안 누른 채 `status`를 돌려
확인 가능). 제어/예약 테스트 전엔 먼저 본체에서 이 버튼을 누른다.

> **가장 빠른 길 먼저:** 공식 IoLIFE 앱도 종료시각 예약(運転終了予定時刻)을 지원한다. 앱코스를
> 등록하고 본체 버튼을 누른 뒤 앱의 "予約"이 뜨는지부터 확인하는 게 제일 빠르다. 그게 안 되거나
> Jarvis 자동화가 목적이면 아래로 간다(모델별 차이 있을 수 있음).

## 3. 자격증명은 환경변수로 (파일/argv에 비번 넣지 말 것)

PowerShell:

```powershell
$env:IOLIFE_ACCOUNT = "you@example.com"
$env:IOLIFE_PASSWORD = "비밀번호"
```

`.env`·평문 파일에 넣지 않는다(`.gitignore`가 막지만 커밋 위험 원천 차단). 비번은 프롬프트
입력도 된다(환경변수 없으면 물어봄, 입력은 가려짐).

## 4. 연결 확인 (읽기 — 안전; 상류가 건조 사이클·1대에서 앱과 대조 확인)

프로젝트 폴더에서:

```powershell
py -3.12 -m iolife list       # 계정의 가전 목록 (세탁기 id·모델·pluginType·online)
py -3.12 -m iolife status     # 현재 상태 JSON (상태/남은시간/종료시각/코스/문열림/에러)
py -3.12 -m iolife watch 60   # 1분 간격 60분 모니터링
```

`list`에 `0xDB ... online=True`가 보이면 연결 성공. 세탁기가 꺼져 있으면 `status`는
`{"state":"off", "online":false}`를 준다(에러 아님 — 세탁기는 사이클 후 스스로 전원을 끈다).

## 5. 제어·예약 (실기기 미검증 — 기계 앞에서 테스트)

제어 명령은 IoLIFE 앱 디코더에서 역산한 것으로 **아직 실기기에서 확인된 바 없다.** 처음 몇 번은
**세탁기 앞에서** 반응을 보며 보낸다. `--i-understand` 없이는 전송되지 않는다.

```powershell
# 예약: 종료(완료) 시각을 22:30으로 (reservation_set)
py -3.12 -m iolife reserve 22:30 --i-understand --heating

py -3.12 -m iolife confirm  --i-understand --heating   # 예약 확정(reservation_fix)
py -3.12 -m iolife start    --i-understand --heating   # 지금 시작
py -3.12 -m iolife pause    --i-understand              # 일시정지
py -3.12 -m iolife cancel   --i-understand              # 예약 취소
py -3.12 -m iolife finish   --i-understand              # 종료/잠금해제
```

- `--heating`: 세탁 외 모드(건조 포함) 시작/예약에 필요. 순수 "세탁"만이면 없어도 되지만,
  세탁건조기 기본 모드가 세탁+건조면 필요하다.
- 예약/제어는 **현재 상태를 먼저 읽어 거기에 변경을 병합**해 보낸다. 그래서 세탁기가 켜져 있고
  (2단계) 설정 접수 상태여야 한다.
- **예약이 실제로 걸렸는지 확인**: `reserve` 후 `status`의 `last_command`(`reservation_set`)와
  `finish_at`, 그리고 **본체 표시**를 본다. 안 걸렸으면 `confirm`(reservation_fix)을 한 번 더 시도.
  `reserve`만으로 확정되는지, 확정에 `confirm`이 필요한지는 아직 미확인이라 실기로 가린다.
- `reserve`는 기기가 허용하는 예약 가능 시간창(최소/최대)을 **검사하지 않는다.** 범위 밖 시각이면
  기기가 조용히 무시·거부할 수 있다. 실기 테스트로 범위를 파악한다.

## 6. Jarvis에 붙이기

Jarvis가 소스 있는 사용자 앱이므로 선택지는 둘:

- **Jarvis가 파이썬을 돌릴 수 있으면**: `iolife` 패키지를 직접 import 해서
  `Washer(email, pw, allow_control=True, allow_heating=True)` 의 `status()` / `reserve()` /
  `start_now()` 등을 호출.
- **Jarvis가 안드로이드 앱이고 파이썬을 못 돌리면**: 이 모듈을 작은 HTTP 서비스로 띄워(PC/라즈베리파이/
  홈서버) Jarvis가 `GET /status` · `POST /reserve` 로 호출. (HTTP 래퍼는 Jarvis 스택 확인 후 추가 예정.)
  - **그 서비스는 반드시 인증을 건다.** 인증 없는 `POST /reserve`는 같은 망 누구나 건조 포함 사이클을
    쏠 수 있게 된다(화재·누수). 최소한 `127.0.0.1`에만 바인드하거나 토큰/Tailscale 뒤에 둔다.
  - `allow_control`/`allow_heating`을 상시 켜 두지 말고, 실제 제어 요청이 올 때만 켠 클라이언트로 보낸다.

Jarvis가 어떤 언어/런타임인지 알려주면 그에 맞는 어댑터를 만든다.
```
