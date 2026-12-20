// adversarial-gate.cjs 상태 전이 테스트. 임시 디렉토리를 TMP 로 주어 실제 세션 상태와 섞이지 않게 한다.
// 실행: node tests/adversarial-gate-tests.cjs [훅 경로]
'use strict';
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const HOOK = process.argv[2] || path.join(__dirname, '..', 'claude', 'hooks', 'adversarial-gate.cjs');
const V = 'adversarial-verifier';
let fail = 0;
let seq = 0;

function session() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'advgate-'));
  const sid = `t${++seq}`;
  const raw = (mode, stdin) => spawnSync('node', [HOOK, mode], {
    input: stdin, encoding: 'utf8',
    env: { ...process.env, TMP: tmp, TEMP: tmp, TMPDIR: tmp, CLAUDE_HOOK_LOG: 'off', CLAUDE_ADV_GATE: '' },
  });
  const run = (mode, extra) => {
    const r = raw(mode, JSON.stringify({ session_id: sid, cwd: tmp, ...extra }));
    if (r.status !== 0) return `exit ${r.status}`;
    return /"decision":"block"/.test(r.stdout || '') ? 'block' : 'pass';
  };
  return {
    tmp, raw,
    prompt: () => run('prompt'),
    edit: (file = 'C:/repo/src/a.js') => run('edit', { tool_input: { file_path: file } }),
    // 포그라운드 완료: ms 는 검증자가 돈 시간(시작 시각 = 지금 - ms)
    fg: (ms = 0, type = V, status = 'completed', content) => run('dispatch', { tool_input: { subagent_type: type }, tool_response: { status, totalDurationMs: ms, content } }),
    state: () => path.join(tmp, `claude-verify-gate-adv-${sid}.json`),
    bg: id => run('dispatch', { tool_input: { subagent_type: V }, tool_response: { status: 'async_launched', agentId: id } }),
    // SubagentStop 의 session_id 가 부모 것이 아닐 수 있으므로 일부러 다른 값을 준다
    done: (id, type = V, msg = '### 깨진 것\n없음') => run('done', { session_id: 'child-session', agent_id: id, agent_type: type, last_assistant_message: msg }),
    stop: extra => run('stop', extra),
  };
}
function check(name, got, expect) {
  const ok = got === expect;
  if (!ok) fail++;
  console.log(`${ok ? 'PASS' : 'FAIL'}  [${name}] expected ${expect}, got ${got}`);
}
const tick = () => { const end = Date.now() + 15; while (Date.now() < end) { /* 시각 차이를 만든다 */ } };

let s = session();
check('편집 없는 세션은 통과', s.stop(), 'pass');

s = session(); s.edit();
check('편집 후 검증 없이 종료하면 차단', s.stop(), 'block');

s = session(); s.edit(); tick(); s.fg();
check('편집 뒤에 시작한 포그라운드 검증이 끝나면 통과', s.stop(), 'pass');
check('통과한 뒤 편집이 없으면 다음 종료도 통과', s.stop(), 'pass');

s = session(); s.edit(); tick(); s.fg(60000);
check('편집 전에 시작한 포그라운드 검증은 인정하지 않는다', s.stop(), 'block');

s = session(); s.edit(); tick(); s.fg(0, 'code-reviewer');
check('다른 에이전트는 검증으로 치지 않는다', s.stop(), 'block');

s = session(); s.edit(); tick(); s.fg(0, V, 'error');
check('오류로 끝난 디스패치는 검증으로 치지 않는다', s.stop(), 'block');

s = session(); s.edit(); tick(); s.bg('ag1');
check('백그라운드 검증이 도는 중에는 통과(대기)', s.stop(), 'pass');
tick(); s.edit('C:/repo/src/b.js'); tick(); s.done('ag1');
check('검증자가 시작한 뒤의 편집은 그 검증으로 덮이지 않는다', s.stop(), 'block');

s = session(); s.edit(); tick(); s.bg('ag2'); tick(); s.done('ag2');
check('백그라운드 검증 완료(agent_id 로 세션 복원) 후 통과', s.stop(), 'pass');

s = session(); s.edit(); tick(); s.bg('p1'); s.bg('p2'); s.bg('p3'); tick(); s.done('p1');
check('병렬 3개 중 하나만 끝났으면 아직 대기', s.stop(), 'pass');
tick(); s.edit();
check('나머지가 도는 중에 편집하면 차단', s.stop(), 'block');

s = session(); s.edit(); tick(); s.bg('q1'); s.bg('q2'); s.bg('q3'); tick(); s.done('q1'); s.done('q2'); s.done('q3');
s.stop(); tick(); s.edit();
check('병렬 3개는 한 라운드다 — 그 뒤의 수정은 재검증을 요구한다', s.stop(), 'block');

s = session(); s.edit(); tick(); s.bg('ag3'); tick(); s.done('ag3', 'Explore');
check('다른 타입의 SubagentStop 은 완료로 치지 않는다(계속 대기)', s.stop(), 'pass');
tick(); s.edit();
check('그 상태에서 편집하면 차단', s.stop(), 'block');

s = session(); s.edit(); tick(); s.fg(); s.stop(); tick(); s.edit(); tick(); s.fg(); s.stop(); tick(); s.edit();
check('한 지시 안에서 검증 2회를 마친 뒤의 후속 수정은 통과(반복 상한)', s.stop(), 'pass');
s.prompt(); s.edit();
check('새 사용자 지시가 오면 반복 상한이 리셋된다', s.stop(), 'block');

s = session(); s.edit(); tick(); s.fg(0, V, 'completed', [{ type: 'text', text: 'API Error: 529 overloaded' }]);
check('오류 본문으로 끝난 포그라운드 검증자는 검증으로 치지 않는다', s.stop(), 'block');

s = session(); s.edit(); tick(); s.fg(0, V, 'completed', 'Error handling in the hook is wrong: ...');
check('"Error" 로 시작하는 정상 보고는 검증으로 친다', s.stop(), 'pass');

s = session(); s.edit(); tick(); s.fg(); s.stop(); tick(); s.edit(); tick(); s.fg(); s.stop(); tick(); s.edit();
{ const st = JSON.parse(fs.readFileSync(s.state(), 'utf8')); st.verifiedAt -= 31 * 60 * 1000; fs.writeFileSync(s.state(), JSON.stringify(st)); }
check('마지막 검증에서 30분이 지나면 반복 상한을 다시 센다(프롬프트 없는 루프)', s.stop(), 'block');

s = session(); s.edit('C:\\r\\.CLAUDE\\Verify\\x.md');
check('제외 경로는 대소문자를 가리지 않는다', s.stop(), 'pass');

s = session(); s.edit();
check('연속 차단 1', s.stop(), 'block');
check('연속 차단 2(상한 — 미실행 보고 지시)', s.stop(), 'block');
check('상한 다음 종료는 통과', s.stop(), 'pass');

s = session(); s.edit(); s.stop(); tick(); s.edit(); s.stop(); tick(); s.edit();
check('편집이 끼면 연속 차단 카운터가 리셋된다(다른 Stop 게이트를 고치는 동안 소진되지 않는다)', s.stop(), 'block');

s = session();
s.edit('C:/repo/claudedocs/work_log.md'); s.edit('C:/repo/.claude/verify/ui-skip.md');
s.edit('C:/Users/x/.claude-cursor/projects/C--repo/memory/a.md');
check('작업 로그·검증 증거·프로필 메모리 편집은 추적하지 않는다', s.stop(), 'pass');

for (const p of ['C:/repo/src/memory/cache.ts', 'C:/repo/src/claudedocs/a.ts', 'C:\\repo\\memory\\a.js', 'C:/repo/.claude/plans/x.md']) {
  s = session(); s.edit(p);
  check(`일반 경로는 추적한다: ${p}`, s.stop(), 'block');
}

s = session(); s.edit(); tick();
fs.mkdirSync(path.join(s.tmp, '.claude', 'verify'), { recursive: true });
fs.writeFileSync(path.join(s.tmp, '.claude', 'verify', 'adv-skip.md'), '사용자 면제');
check('편집보다 새 adv-skip.md 가 있으면 통과', s.stop(), 'pass');

s = session(); s.edit(); tick(); s.bg('e1'); tick(); s.done('e1', V, 'API Error: 529 overloaded');
check('오류로 끝난 백그라운드 검증자는 검증으로 치지 않는다', s.stop(), 'block');

s = session(); s.edit(); tick();
fs.mkdirSync(path.join(s.tmp, '.claude', 'verify'), { recursive: true });
fs.writeFileSync(path.join(s.tmp, '.claude', 'verify', 'adv-skip.md'), '사용자 면제');
fs.mkdirSync(path.join(s.tmp, 'sub', 'dir'), { recursive: true });
check('adv-skip.md 는 cwd 의 상위 폴더에서도 찾는다', s.stop({ cwd: path.join(s.tmp, 'sub', 'dir') }), 'pass');

s = session(); s.edit('C:/repo/.claude/verify/../../src/app.js');
check('.. 로 제외 경로를 흉내 낸 편집은 추적한다', s.stop(), 'block');

s = session(); fs.writeFileSync(path.join(s.tmp, 'claude-verify-gate-adv-t' + seq + '.json'), '5');
check('손상된 상태파일(원시값)에서도 편집 기록은 죽지 않는다', s.edit(), 'pass');
check('그 뒤 종료는 차단', s.stop(), 'block');

s = session(); s.edit();
check('서브에이전트의 Stop 은 대상이 아니다', s.stop({ agent_id: 'sub1' }), 'pass');

s = session();
for (const mode of ['prompt', 'edit', 'dispatch', 'done', 'stop']) {
  for (const stdin of ['null', '[]', '"x"', '{}', 'not json', '']) {
    const r = s.raw(mode, stdin);
    if (r.status !== 0 || r.stdout) { fail++; console.log(`FAIL  [이상 입력 ${mode} ${JSON.stringify(stdin)}] exit ${r.status} ${r.stdout}`); }
  }
}
console.log('PASS  [이상 입력은 모든 모드에서 조용히 exit 0] (실패 시 위에 FAIL 줄)');
check('session_id 없는 입력은 상태파일을 만들지 않는다', String(fs.readdirSync(s.tmp).length), '0');

// 병렬로 띄운 검증자의 훅은 동시에 돈다 — 기록을 하나도 잃지 않아야 한다(공유 상태파일에 합쳐 쓰던 때 재현된 경쟁).
function together(s, mode, payloads) {
  return Promise.all(payloads.map(p => new Promise(resolve => {
    const c = spawn('node', [HOOK, mode], { env: { ...process.env, TMP: s.tmp, TEMP: s.tmp, TMPDIR: s.tmp, CLAUDE_HOOK_LOG: 'off', CLAUDE_ADV_GATE: '' } });
    c.on('close', resolve);
    c.stdin.end(JSON.stringify(p));
  })));
}
(async () => {
  let lost = 0;
  for (let i = 0; i < 10; i++) {
    const c = session(); c.edit(); tick();
    const ids = ['a', 'b', 'c'].map(x => x + i);
    await together(c, 'dispatch', ids.map(id => ({ session_id: 't' + seq, tool_input: { subagent_type: V }, tool_response: { status: 'async_launched', agentId: id } })));
    if (fs.readdirSync(c.tmp).filter(n => n.includes('-adv-agent-')).length !== 3) lost++; // 디스패치 기록 3개가 모두 있어야 한다
    await together(c, 'done', ids.slice(0, 2).map(id => ({ agent_id: id, agent_type: V, last_assistant_message: 'ok' })));
    if (c.stop() !== 'pass') lost++;          // 하나가 아직 도는 중 → 대기 통과
    c.edit(); if (c.stop() !== 'block') lost++; // 그 하나의 기록이 남아 있어도 새 편집은 막아야 한다
    await together(c, 'done', [{ agent_id: ids[2], agent_type: V, last_assistant_message: 'ok' }]);
    if (c.stop() !== 'block') lost++;          // 셋 다 편집 전에 시작했다 → 여전히 차단
  }
  check('동시 디스패치·완료 10회에서 기록 손실 없음', String(lost), '0');
  console.log(fail ? `${fail} FAILED` : 'ALL PASS');
  process.exit(fail ? 1 : 0);
})();
