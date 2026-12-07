#!/usr/bin/env node
// Orca 의 Claude 에이전트 실행 명령을 감싸는 래퍼.
// Orca 에는 레포별 Claude 프로필 설정이 없다. 이 래퍼는 현재 폴더(작업 트리)의 orca.yaml 에 적힌
// CLAUDE_CONFIG_DIR 를 읽어, 에이전트 버튼으로 띄운 claude 도 그 프로필로 뜨게 한다.
// orca.yaml 이 없거나 프로필이 적혀 있지 않으면 아무것도 바꾸지 않고 claude 를 그대로 실행한다.
//
// 설치: Orca 설정 → 에이전트 → Claude 의 실행 명령(command override)에
//   node C:\Users\<사용자>\.claude\scripts\orca-claude.cjs
// 확인: node orca-claude.cjs --orca-profile-check   (고른 프로필만 출력하고 끝낸다)
'use strict';
const { spawn, execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

// orca.yaml 본문에서 프로필 경로를 뽑는다. 탭 명령의 `set CLAUDE_CONFIG_DIR=<경로>&& claude` 가 원천이다.
function profileFromOrcaYaml(text, env) {
  const m = /CLAUDE_CONFIG_DIR=([^&"'\r\n]+)/.exec(text);
  if (!m) return null;
  const expanded = m[1].trim().replace(/%([^%]+)%/g, (whole, name) => {
    const key = Object.keys(env).find((k) => k.toUpperCase() === name.toUpperCase());
    return key ? env[key] : whole;
  });
  return expanded.includes('%') ? null : expanded;
}

function gitOut(cwd, args) {
  try {
    return execFileSync('git', ['-C', cwd, ...args], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] });
  } catch {
    return '';
  }
}

// orca.yaml 을 찾는 순서: 작업 트리 → 본체 레포 → 원격 기본 브랜치.
// 뒤의 둘은 orca.yaml 이 들어오기 전에 만든 작업 트리와, 아직 main 을 당겨오지 않은 브랜치 때문이다.
function orcaYamlSources(cwd) {
  const sources = [];
  const top = gitOut(cwd, ['rev-parse', '--show-toplevel']).trim();
  if (top) sources.push({ label: path.join(top, 'orca.yaml'), read: () => fs.readFileSync(path.join(top, 'orca.yaml'), 'utf8') });
  const common = gitOut(cwd, ['rev-parse', '--path-format=absolute', '--git-common-dir']).trim();
  if (common && path.basename(common) === '.git') {
    const main = path.dirname(common);
    sources.push({ label: path.join(main, 'orca.yaml'), read: () => fs.readFileSync(path.join(main, 'orca.yaml'), 'utf8') });
  }
  if (top) {
    for (const ref of ['origin/main', 'origin/HEAD']) {
      sources.push({ label: `${ref}:orca.yaml`, read: () => gitOut(cwd, ['show', `${ref}:orca.yaml`]) });
    }
  }
  return sources;
}

function resolveProfile(cwd, env) {
  if (env.CLAUDE_CONFIG_DIR) return { dir: null, reason: '이미 CLAUDE_CONFIG_DIR 가 지정됨: ' + env.CLAUDE_CONFIG_DIR };
  for (const source of orcaYamlSources(cwd)) {
    let text;
    try {
      text = source.read();
    } catch {
      continue;
    }
    const dir = profileFromOrcaYaml(text, env);
    if (!dir) continue;
    if (!fs.existsSync(dir)) return { dir: null, reason: `${source.label} 의 프로필 폴더가 없음: ${dir}` };
    return { dir, reason: source.label };
  }
  return { dir: null, reason: 'orca.yaml 에 프로필 지정 없음 — 기본 프로필' };
}

function main() {
  const args = process.argv.slice(2);
  const picked = resolveProfile(process.cwd(), process.env);
  if (args[0] === '--orca-profile-check') {
    console.log(`${picked.dir || '(기본 프로필)'}  ← ${picked.reason}`);
    return;
  }
  const env = { ...process.env };
  if (picked.dir) env.CLAUDE_CONFIG_DIR = picked.dir;
  // Ctrl+C 는 같은 콘솔의 claude 가 직접 받는다. 래퍼가 먼저 죽으면 터미널이 claude 를 놓친다.
  process.on('SIGINT', () => {});
  process.on('SIGBREAK', () => {});
  const child = spawn(env.ORCA_CLAUDE_BIN || 'claude', args, { stdio: 'inherit', env, windowsHide: false });
  child.on('error', (err) => {
    console.error('orca-claude: claude 실행 실패 — ' + err.message);
    process.exit(127);
  });
  child.on('exit', (code, signal) => process.exit(signal ? 1 : code == null ? 1 : code));
}

if (require.main === module) main();
module.exports = { profileFromOrcaYaml, resolveProfile };
