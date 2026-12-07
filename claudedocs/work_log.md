# 작업 로그

## 2026-12-07 (월)

1. feat(scripts): orca-claude.cjs — Orca 에이전트 버튼으로 띄운 claude 도 레포의 orca.yaml 에 적힌 프로필로 뜨게 하는 래퍼
   - Orca v1.4.261 에는 레포별 CLAUDE_CONFIG_DIR 설정이 없다(전역 agentDefaultEnv·관리 계정뿐). 레포 목록을 따로 두지 않고 orca.yaml 의 탭 명령을 단일 원천으로 읽는다.
   - 버린 안: cmd 래퍼(%* 가 프롬프트의 따옴표·& 를 깨뜨림), Orca 의 profile-state.db 직접 수정(실행 중인 앱의 sqlite).
   - 미완: Orca 설정의 실행 명령 칸은 사용자가 직접 넣어야 한다. 넣은 뒤 Orca 의 상태 표시·세션 이어가기가 정상인지 미확인. 두 프로필 settings.json 의 Orca 훅은 레포에 없어 install 뒤 다시 넣어야 한다.
