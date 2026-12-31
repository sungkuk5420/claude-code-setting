# 작업 로그

## 2026-12-30 (수)

1. feat(iolife-washer): Toshiba IoLIFE 세탁기를 Jarvis가 제어하는 모듈 착수 — 클라우드 릴레이 경로 (`iolife-washer/`, 커밋 미실행)
   - 조사 확정: 세탁기 앱은 Toshiba IoLIFE(=Midea 계열, 일본). LAN 직접제어는 세탁기(0xDB)에서 토시바 클라우드가 LAN 토큰 미발급(에러 9999)이라 불가. USB로 "OS 캐치"는 구조상 불가(MCU 펌웨어). → 클라우드 릴레이가 유일한 길. 핵심 선행 저장소: Greatdane/toshiba-iolife-protocol, Greatdane/ha-toshiba-iolife.
   - 재사용: ha-toshiba-iolife(MIT)의 api.py·common.py·db.py를 출처 헤더+NOTICE로 vendoring, 그 위에 washer.py(한국어 라벨 래퍼)·cli.py 작성. 상태 읽기는 실기(TW-127XP4L) 검증된 상류 코드. 제어·예약(`set_timer`=reservation_set, 바이트4·5)은 앱 디코더 역산이라 **실기 미검증** — 첫 테스트는 기계 앞에서.
   - **2026-12-30 실연결 확인**: 사용자 실계정으로 `iolife list` 엔드투엔드 성공. 세탁기 = `TW-127XP1L(T)`, 0xDB(레퍼런스 TW-127XP4L과 같은 시리즈). 평소 전원 off라 상태/예약 테스트는 본체 on + 외부예약 버튼 선행 필요. IoLIFE 일본앱은 한국 Play 지역제한으로 설치 불가 → 클라우드 모듈이 정답임이 확정.
   - 미완: 실연결은 사용자 IoLIFE 계정 필요(1세션 제약 → 보조 계정+세탁기 공유 권장; 폰 로그아웃 수용함). 세탁기 본체 "외부예약/スマホde操作" 선행 필요. Jarvis(소스 있는 사용자 앱) 스택 미확인 → import 직결 vs HTTP 래퍼 결정 대기. 디코드 pytest는 auto-mode 분류기가 "Undermining Oversight"로 차단, py_compile만 통과. 공개 레포라 프로젝트 이전 권장.

## 2026-12-22 (화)

1. chore(skills): 스킬 재검토 권고 적용 — 스킬 10개와 SessionStart 주입 훅 제거, brainstorming 명시 호출 전용, 「스킬·에이전트 운용」 절 교체, 「테스트 파일 규칙」 절을 커서·레포에 반영 (dbac7a5·5fcc463·d1295b9, 두 프로필에도 적용)
   - 근거: PW-11 「스킬·규칙의 반감기」와 2026-12-21 재검토(석 달 호출 0~1회 또는 전역 규칙과 충돌). 사용자 지시 "권고대로 다 수정".
   - 버린 안: 실제 삭제(→ 각 프로필 `backup-skills-20261222/` 로 이동, 커서는 정션만 해제), superpowers 포크본을 레포에 두기(→ 매니페스트를 7개로 좁히고 설치본 수정 3건은 매니페스트 주석에 기록. `npx skills update` 뒤 재적용 필요).
   - 미완: 유통(no1)·설비 레포의 규칙 파일은 손대지 않음(제거한 스킬을 부르는 줄이 없고, 무엇을 고칠지 사용자 확인 필요). `.claude-vscode` 프로필 미적용. 주입을 뗀 뒤 systematic-debugging 발동 빈도 미측정.

2. docs(rules): 적대적 검증 정책을 유통·설비 규칙 파일에 반영, 설비 전용 레포의 작업 브랜치 기준을 main 으로 (이 레포 변경 없음 — 다른 레포·두 프로필 작업 기록)
   - 유통 `no1`: `david-claude.md` PW-13 + 에이전트 정의의 역할 문장 제거(david 브랜치 3f0ca64·5601315). 설비 3계층(web-seolbi f396c0e9, openapi-seolbi ff0a564, onsite-api-seolbi 20e9360): `origin/main` 에서 딴 `chore/adversarial-verification-rule` 에 같은 `.claude/rules/adversarial-verification.md`.
   - 사용자 지시(2026-12-22): "설비는 앞으로 메인 브랜치 기준" → 두 프로필 전역 규칙의 설비 블록 수정, 커서 프로필에 없던 블록 추가. 레포 `claude/CLAUDE.md` 에는 회사 브랜치 규칙을 넣지 않았다(기존에도 없음).
   - 미완: 설비 세 브랜치의 main 머지(PR)는 사용자 몫. main 기준 변경을 development·stage 에 넣는 경로는 미정. `seolbi-admin` 미적용.

## 2026-12-21 (월)

1. feat(rules): PW-11 채점은 바깥에서 — 적대적 검증 게이트(`adversarial-gate.cjs`) + `adversarial-verifier`·`verification-judge` 에이전트 + `/distill-feedback` (브랜치 `클로드개선` 48f951d, 두 프로필에 설치)
   - 근거: 펠릭스 리제버그 인터뷰(https://www.youtube.com/watch?v=D-SVFneJ_Nk)의 사용법 8가지 중 7가지 반영, "데스크톱 앱부터"는 설정으로 옮길 것이 없어 제외. 사용자 지시: 적대적 검증은 무조건, 한 세션에서 지시해도 검토는 알아서 별도 컨텍스트로.
   - 버린 안: 검증자에 `reviewer-readonly.cjs` 재사용(node·python 이 막혀 재현을 못 한다 → Edit/Write 만 빼고 지시로 제한), 검증자 기록을 세션 상태파일에 합치기(병렬 훅의 무잠금 덮어쓰기로 기록 손실이 재현됨 → 검증자마다 파일 하나), install.ps1 재실행(프로필 고유 내용·Orca 훅을 덮어씀 → 해당 파일만 복사·덧붙임, 백업은 각 프로필 `backup-pw11-20261221/`).
   - 미완: 스킬 재검토 결과(제거 권고 9개 + SessionStart 주입 제거)는 사용자 확인 대기. 훅은 셸·스크립트로 바꾼 파일을 못 본다. `guard-tests` 2건은 `Documents` 체크아웃이 main 이 아니라서 실패(이번 변경과 무관). 레포 ↔ 글로벌 설치본 드리프트(새 PW-6·테스트 파일 규칙·설비 규칙) 미해소.

## 2026-12-16 (수)

1. docs(review): context-mode 플러그인(mksglu/context-mode v2.2.20) 검토 — 두 프로필 모두 미적용
   - 버린 이유: PreToolUse 가 WebFetch·curl·빌드 명령·16KB 초과 Read 를 가로채고 4KB 넘는 출력을 색인으로 바꿔 PW-8(실행 출력 근거)·PW-3(원본 대조)와 충돌. Windows 훅 타임아웃(#1536)·Read 잘림(#1526) 이슈가 열려 있다(제목만 확인, 본문 미확인).
   - 이득이 나는 조건(브라우저·MCP 로 큰 외부 자료를 자주 읽음)이 현재 작업 패턴과 다르다. 컨텍스트 절약은 이미 Explore 위임(PW-1)과 지연 로드 MCP 로 처리 중. 재검토 조건: 외부 자료 조사 비중이 커지거나 위 이슈가 닫힐 때.
2. chore(model): 기본 모델 Opus, Fable 은 `claude --model fable` 세션에서만 — 레포와 두 프로필(`~/.claude`, `~/.claude-cursor`)
   - `~/.claude` 가 `model: fable` 이라 모든 세션과 모델 미지정 서브에이전트가 Fable 을 썼다. `model: opus` + `env.CLAUDE_CODE_SUBAGENT_MODEL=opus`(frontmatter 가 우선이라 worktree-worker 의 sonnet 은 유지), PW-5 에 모델 배분 규칙 추가.
   - 버린 안: `opusplan`(실행이 Sonnet 으로 내려감, Fable 판 별칭 없음), 에이전트별 frontmatter 지정(general-purpose·Plan 을 못 덮음). 한도 도달 시 자동 전환 설정은 문서에 없다.
   - 미확인: 새 세션에서 실제로 Opus 로 뜨는지(설정 JSON 파싱만 확인). `/model fable` 은 사용자 설정에 저장돼 기본값을 되돌린다.

## 2026-12-08 (화)

1. feat(rules): PW-10 외부 도구 — Graphify·Ponytail·DESIGN.md 를 전역 규칙으로 (커밋은 이 브랜치 `feat/graphify-ponytail-design-md`)
   - Graphify 는 연계 프로젝트 구성(`~/.claude/graphify-links.json`)이 없으면 반드시 사용자에게 묻게 했다(사용자 지시). 구성 파일은 빈 채로 만들었고 그룹은 사용자 답으로만 채운다.
   - 버린 안: Ponytail 플러그인 설치(훅·상태줄 자동 업데이트 + 셸 bare allow) → 스킬 4개만 manifest 로. install.ps1 재실행(두 프로필 settings.json 의 Orca 훅·model·statusLine 과 `~/.claude/CLAUDE.md` 의 11월 규칙이 레포에 없어 덮어쓰면 사라진다) → 세 CLAUDE.md 에 PW-10 절만 덧붙임.
   - 미완: Ponytail 스킬 설치(`npx skills add` 가 auto 모드 분류기에 거부됨 — 사용자가 직접 실행). 레포 ↔ 설치본 드리프트(CLAUDE.md 63줄, settings.json) 미해소.

## 2026-12-07 (월)

1. feat(scripts): orca-claude.cjs — Orca 에이전트 버튼으로 띄운 claude 도 레포의 orca.yaml 에 적힌 프로필로 뜨게 하는 래퍼
   - Orca v1.4.261 에는 레포별 CLAUDE_CONFIG_DIR 설정이 없다(전역 agentDefaultEnv·관리 계정뿐). 레포 목록을 따로 두지 않고 orca.yaml 의 탭 명령을 단일 원천으로 읽는다.
   - 버린 안: cmd 래퍼(%* 가 프롬프트의 따옴표·& 를 깨뜨림), Orca 의 profile-state.db 직접 수정(실행 중인 앱의 sqlite).
   - Orca 설정은 런타임 RPC `settings.mutateAgentLaunch`(type command)로 넣음 — CLI 에는 설정 명령이 없다. lingcod 에서 에이전트를 띄워 cursor 프로필·상태 인식 확인.
   - 미완: 오버라이드를 쓰면 Orca 가 `--plugin-dir …orca-agent-view`(사이드바 서브에이전트 보기)를 붙이지 않는 것으로 보임(원인 미확인). 세션 이어가기 미확인. 두 프로필 settings.json 의 Orca 훅은 레포에 없어 install 뒤 다시 넣어야 한다.
