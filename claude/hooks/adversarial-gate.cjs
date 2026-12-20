#!/usr/bin/env node
// 적대적 검증 게이트(전역 규칙 PW-11) — 파일을 편집한 턴은, 그 편집 "이후에 시작한" adversarial-verifier 가 전부
// 끝난 뒤에만 완료를 허용한다. 채점을 작업한 세션 스스로 하지 않게 하는 장치다.
// 인자 하나로 역할을 고른다(settings.json 에서 이벤트별로 등록):
//   prompt   UserPromptSubmit — 새 사용자 지시가 오면 반복·차단 카운터를 0 으로(카운터는 한 지시 안에서만 센다)
//   edit     PostToolUse(Edit|Write|MultiEdit|NotebookEdit) — 마지막 편집 시각을 기록
//   dispatch PostToolUse(Agent, subagent_type adversarial-verifier) — 검증자마다 파일 하나를 만든다.
//            백그라운드(status async_launched)면 {sid, startedAt}, 포그라운드(status completed)면 시작 시각을
//            now - totalDurationMs 로 되짚어 {sid, startedAt, doneAt}. 그 밖의 status(오류 등)는 기록하지 않는다.
//   done     SubagentStop(adversarial-verifier) — 그 검증자의 파일에 doneAt 을 적는다. 마지막 메시지가 비었거나
//            "API Error" 로 시작하면 실패로 보고 파일을 지운다(검증으로 치지 않는다).
//            (SubagentStop 의 session_id 가 부모 것인지 문서에 없어서 agent_id 로만 찾는다.)
//   stop     Stop — 판정. 이 세션의 검증자 파일들을 모아서 본다.
// 검증자 기록을 세션 상태파일에 합치지 않고 파일로 나눈 이유: 병렬로 띄운 검증자의 훅들이 동시에 돌아
//   한 파일을 읽고-고쳐-쓰면 기록을 잃는다(재현됨). 검증자 파일은 쓰는 쪽이 항상 하나다.
//
// stop 판정(위에서부터):
//   편집 없음 → 통과
//   마지막 편집 이후에 시작한 검증자가 아직 도는 중 → 통과(상태 유지. 완료 알림이 메인을 다시 깨운다).
//     시작한 지 PENDING_TTL 이 지난 것은 죽은 것으로 보고 기다리지 않는다(뒤늦게 끝나면 그때 인정된다).
//   끝난 검증자의 시작 시각 >= 마지막 편집 → 통과, rounds+1
//   이 지시 안에서 검증을 MAX_ROUNDS 회 마친 뒤의 후속 수정 → 통과(지적 반영 → 재검증의 무한 반복 방지).
//     마지막 검증 통과에서 ROUND_WINDOW 가 지나면 다시 센다 — 사용자 프롬프트 없이 오래 도는 루프(/goal, claude -p)에서
//     두 번 검증한 뒤의 모든 편집이 무검증으로 빠지지 않게. 검증 없이 통과시킬 때는 화면에 systemMessage 를 남긴다.
//   cwd 또는 그 상위의 .claude/verify/adv-skip.md 가 마지막 편집보다 새것 → 통과(사용자가 이번 작업의 검증을 면제했을 때만)
//   그 외 → block. 차단 횟수는 편집 없이 연속으로 막힌 횟수다. MAX_BLOCKS 번째 차단은 "더 시도하지 말고 미실행을
//     보고에 명시하고 끝내라" 이고 그 다음 Stop 은 통과한다(Agent 도구가 없는 환경에서 갇히지 않게).
// 추적 제외: 작업 로그(claudedocs/work_log.md)·.claude/verify/·.claude/loop-contract.md·프로필의 projects/*/memory/·
//   임시 디렉토리. 산출물이 아니라 기록이다.
// 한계: Bash·PowerShell·스크립트로 파일을 바꾼 것은 이 훅이 보지 못한다(PW-11 은 그 경우도 같은 절차를 요구한다).
//   검증자가 "틀렸다"고 보고했는지는 보지 않는다 — 돌았는지만 본다. 지적을 반영하는 것은 PW-11 의 규율이다.
// 상태파일: os.tmpdir()/claude-verify-gate-adv-<session_id>.json, 검증자 파일: …-adv-agent-<id>.json
//   (접두어를 맞춰 session-end-cleanup 의 7일 스윕에 걸린다).
// 환경변수: CLAUDE_ADV_GATE=off 비활성, CLAUDE_ADV_MAX_BLOCKS(기본 2), CLAUDE_ADV_MAX_ROUNDS(기본 2), CLAUDE_HOOK_LOG=off.
'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const log = require('./hook-log.cjs');

const VERIFIER = 'adversarial-verifier';
const PREFIX = 'claude-verify-gate-adv-';
const AGENT_PREFIX = PREFIX + 'agent-';
const MAX_BLOCKS = Math.max(1, parseInt(process.env.CLAUDE_ADV_MAX_BLOCKS || '2', 10) || 2);
const MAX_ROUNDS = Math.max(1, parseInt(process.env.CLAUDE_ADV_MAX_ROUNDS || '2', 10) || 2);
const PENDING_TTL = 30 * 60 * 1000;
const ROUND_WINDOW = 30 * 60 * 1000;
const SKIP_PATH = /(^|\/)claudedocs\/work_log\.md$|\/\.claude\/(verify\/|loop-contract\.md$)|\/\.claude[^/]*\/projects\/[^/]+\/memory\//i; // Windows 경로는 대소문자를 가리지 않는다

if ((process.env.CLAUDE_ADV_GATE || '').toLowerCase() === 'off') process.exit(0);
const mode = process.argv[2];
let input;
try { input = JSON.parse(fs.readFileSync(0, 'utf8').replace(/^\uFEFF/, '')); } catch { process.exit(0); } // 입력을 못 읽으면 게이트 미발동
if (!input || typeof input !== 'object') process.exit(0);

const tmp = os.tmpdir();
const clean = s => String(s).replace(/[^\w.-]/g, '_');
const agentFile = id => path.join(tmp, `${AGENT_PREFIX}${clean(id)}.json`);
const read = f => { try { const v = JSON.parse(fs.readFileSync(f, 'utf8')); return v && typeof v === 'object' ? v : null; } catch { return null; } };
const write = (f, st) => { try { fs.writeFileSync(f, JSON.stringify(st)); } catch { /* 기록 실패는 치명적 아님 */ } };
const norm = p => path.posix.normalize(String(p).replace(/\\/g, '/'));
const now = Date.now();
// 하네스가 남기는 "API Error: …" 로 시작하는 메시지는 검증자가 돌지 못한 것이다("Error" 로 시작하는 정상 보고와 구분한다)
const apiError = msg => /^api error/i.test(String(msg || '').trim());

if (mode === 'done') { // session_id 를 쓰지 않는 유일한 모드
  if (input.agent_type !== VERIFIER || !input.agent_id) process.exit(0);
  const af = agentFile(input.agent_id);
  const rec = read(af);
  if (!rec || rec.doneAt) process.exit(0);
  if (!String(input.last_assistant_message || '').trim() || apiError(input.last_assistant_message)) { try { fs.unlinkSync(af); } catch { /* 이미 없음 */ } process.exit(0); }
  write(af, { ...rec, doneAt: now });
  process.exit(0);
}

if (!input.session_id) process.exit(0); // 세션을 모르면 상태를 섞지 않는다
const sid = clean(input.session_id);
const f = path.join(tmp, `${PREFIX}${sid}.json`);
const st = read(f);

if (mode === 'prompt') {
  if (st) write(f, { ...st, rounds: 0, blocks: 0, final: false });
  process.exit(0);
}

if (mode === 'edit') {
  const raw = input.tool_input && (input.tool_input.file_path || input.tool_input.notebook_path);
  if (typeof raw !== 'string' || !raw) process.exit(0);
  const file = norm(raw);
  if (SKIP_PATH.test(file) || file.toLowerCase().startsWith(norm(tmp).toLowerCase() + '/')) process.exit(0);
  const next = st || { rounds: 0 };
  next.lastEdit = now;
  next.blocks = 0; next.final = false; // 편집은 진전이다 — 다른 Stop 게이트의 실패를 고치는 동안 차단 상한이 소진되지 않게
  next.files = [...new Set([...(next.files || []), file])].slice(-20);
  write(f, next);
  process.exit(0);
}

if (mode === 'dispatch') {
  if (!st || !input.tool_input || input.tool_input.subagent_type !== VERIFIER) process.exit(0); // 편집 기록이 없으면 자발적 검증
  const res = input.tool_response && typeof input.tool_response === 'object' ? input.tool_response : {};
  if (res.status === 'async_launched' && res.agentId) write(agentFile(res.agentId), { sid, startedAt: now });
  else if (res.status === 'completed') {
    // 포그라운드 응답의 본문(content)이 있으면 오류 여부를 본다. 필드가 없으면 status 만 믿는다.
    const c = res.content;
    const text = typeof c === 'string' ? c : Array.isArray(c) ? c.map(x => (x && x.text) || '').join('') : null;
    if (text !== null && apiError(text)) process.exit(0);
    const id = res.agentId || input.tool_use_id || `${now}-${process.pid}`;
    write(agentFile(`fg-${id}`), { sid, startedAt: now - (Number(res.totalDurationMs) || 0), doneAt: now });
  }
  process.exit(0);
}

if (mode !== 'stop' || input.agent_id) process.exit(0); // 서브에이전트의 종료는 대상이 아니다
if (!st || !st.lastEdit) process.exit(0);

// 이 세션의 검증자 파일을 모은다
let waiting = false;
let verifiedFrom = 0;
const mine = [];
try {
  for (const n of fs.readdirSync(tmp)) {
    if (!n.startsWith(AGENT_PREFIX) || !n.endsWith('.json')) continue;
    const p = path.join(tmp, n);
    const rec = read(p);
    if (!rec || rec.sid !== sid || typeof rec.startedAt !== 'number') continue;
    mine.push(p);
    if (rec.doneAt) verifiedFrom = Math.max(verifiedFrom, rec.startedAt);
    else if (rec.startedAt >= st.lastEdit && now - rec.startedAt < PENDING_TTL) waiting = true;
  }
} catch { /* 목록을 못 읽으면 검증 기록이 없는 것으로 본다 */ }

const pass = (result, patch) => { // 통과. patch 가 있으면 한 주기가 끝난 것: 상태를 고쳐 남기고 이 세션의 검증자 파일을 치운다
  if (patch) {
    write(f, { ...st, lastEdit: 0, files: [], blocks: 0, final: false, ...patch });
    for (const p of mine) { try { fs.unlinkSync(p); } catch { /* 이미 없음 */ } }
  }
  log('adv-gate', { session_id: sid, result, rounds: st.rounds || 0, blocks: st.blocks || 0 });
  if (result === 'round-cap' || result === 'block-cap') process.stdout.write(JSON.stringify({ systemMessage: `[adv-gate] 마지막 편집은 적대적 검증 없이 통과했다(${result}).` }));
  process.exit(0);
};
function skipFile() { // cwd 에서 위로 올라가며 면제 파일을 찾는다(세션 cwd 가 레포 하위 폴더일 수 있다)
  let dir = path.resolve(typeof input.cwd === 'string' && input.cwd ? input.cwd : process.cwd());
  for (let i = 0; i < 30; i++) {
    try { if (fs.statSync(path.join(dir, '.claude', 'verify', 'adv-skip.md')).mtimeMs >= st.lastEdit) return true; } catch { /* 없음 */ }
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return false;
}

if (waiting) pass('pending');
const rounds = now - (st.verifiedAt || 0) < ROUND_WINDOW ? (st.rounds || 0) : 0;
if (verifiedFrom >= st.lastEdit) pass('verified', { rounds: rounds + 1, verifiedAt: now });
if (rounds >= MAX_ROUNDS) pass('round-cap', {});
if (skipFile()) pass('skip-file', {});
if (st.final) pass('block-cap', {});

st.blocks = (st.blocks || 0) + 1;
st.final = st.blocks >= MAX_BLOCKS;
write(f, st);
const again = rounds > 0;
const reason = st.final
  ? `적대적 검증이 여전히 없다(전역 규칙 PW-11, 시도 ${st.blocks}/${MAX_BLOCKS} — 상한). 검증자를 띄울 수 있으면 지금 띄우고, ` +
    `띄울 수 없으면 더 시도하지 말고 최종 보고에 "적대적 검증 미실행"과 그 사유를 명시하고 끝내라. 다음 종료는 막지 않는다.`
  : `적대적 검증이 없다(전역 규칙 PW-11, 시도 ${st.blocks}/${MAX_BLOCKS}) — 이 세션이 파일을 편집했는데 ` +
    `${again ? '마지막 검증이 시작된 뒤에 다시 편집했다' : '그 편집 뒤에 시작해서 끝난 adversarial-verifier 가 없다'}.\n` +
    `편집한 파일: ${(st.files || []).slice(-8).join(', ')}\n` +
    `지금 할 일: Agent 도구로 subagent_type "adversarial-verifier" 를 띄운다. 프롬프트에는 ① 사용자의 원 요청 원문 ` +
    `② 검증 범위(git diff 범위 또는 파일 경로) ③ 공격 렌즈 하나만 넣고, 네 요약·결론·"확인했다"는 말은 넣지 않는다. ` +
    `변경이 작으면 1개, 보통이면 렌즈를 달리해 3개를 한 메시지에서 병렬로 띄우고 verification-judge 로 지적을 거른다. ` +
    `편집을 모두 마친 뒤에 띄워야 한다(검증자가 시작한 뒤의 편집은 검증된 것으로 치지 않는다). ` +
    `결과가 오면 유효한 지적을 고치고, 최종 보고에 검증 결과(깨진 것·기각한 것·남은 불확실성)를 적는다.` +
    (again ? ' 방금 한 수정이 지적을 반영한 것이면 그 수정분만 범위로 좁혀 1개를 다시 띄운다.' : '');
log('adv-gate', { session_id: sid, result: st.final ? 'cap' : 'block', blocks: st.blocks, rounds: st.rounds || 0 });
process.stdout.write(JSON.stringify({ decision: 'block', reason }));
