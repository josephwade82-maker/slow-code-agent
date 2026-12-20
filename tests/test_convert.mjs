import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const CONVERT_SRC = path.join(ROOT, '.agent', 'ci', 'convert.mjs')
const BENCH_REAL_SRC = path.join(ROOT, '.agent', 'scripts', 'bench.py')
const HOTSPOT_ID = 'abc123def456'
const PYTHON = process.env.PYTHON || 'python3'
const REAL_BENCH_C = `#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#if defined(__GNUC__) || defined(__clang__)
#define DEMO_NOINLINE __attribute__((noinline))
#else
#define DEMO_NOINLINE
#endif

DEMO_NOINLINE
uint64_t slow_c(uint32_t n) {
    uint64_t acc = 0x9e3779b97f4a7c15ULL;
    for (uint32_t i = 1; i <= n; ++i) {
        uint64_t x = (uint64_t)i * 0xbf58476d1ce4e5b9ULL;
        x ^= x >> 30;
        x *= 0xbf58476d1ce4e5b9ULL;
        x ^= x >> 27;
        x *= 0x94d049bb133111ebULL;
        x ^= x >> 31;
        acc += x ^ ((uint64_t)i * 0x100000001b3ULL);
    }
    return acc;
}

int main(void) {
    printf("%llu\\n", (unsigned long long)slow_c(300000000u));
    return 0;
}
`

function toolWorks(command) {
  const result = spawnSync(command, ['--version'], { encoding: 'utf8' })
  return !result.error && result.status === 0
}

const HAS_REAL_BENCH_TOOLS = toolWorks('gcc') && toolWorks('gprof')

const BENCH_STUB = `#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path


def repo_root():
    argv = sys.argv[1:]
    if "--repo-root" in argv:
        return Path(argv[argv.index("--repo-root") + 1]).resolve()
    return Path.cwd()


def arg_value(name):
    argv = sys.argv[1:]
    if name in argv:
        return argv[argv.index(name) + 1]
    return None


def arg_values(name):
    argv = sys.argv[1:]
    return [argv[i + 1] for i, item in enumerate(argv) if item == name and i + 1 < len(argv)]


root = repo_root()
command = sys.argv[1]
log_path = os.environ.get("CONVERT_TEST_BENCH_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "command": command,
            "script": str(Path(__file__).resolve()),
            "argv": sys.argv[1:],
        }) + "\\n")

state_path = root / ".agent/state/hotspots.json"
state = json.loads(state_path.read_text(encoding="utf-8"))

if command == "run":
    mutate = os.environ.get("CONVERT_TEST_BENCH_MUTATE")
    if mutate == "protected":
        (root / ".agent/scripts/bench.py").write_text("# changed by verification benchmark\\n", encoding="utf-8")
    elif mutate == "config":
        (root / ".agent/config.json").write_text('{"pr_comment_mode": "compact"}\\n', encoding="utf-8")

if command == "select":
    request = arg_value("--request") or ""
    run_id = (state.get("last_run") or {}).get("id")
    selected = []
    for hotspot in state.get("hotspots", []):
        if hotspot.get("last_run_id") != run_id or not isinstance(hotspot.get("last_rank"), int):
            continue
        if request in (hotspot.get("id"), hotspot.get("function")) or request == "top":
            selected.append({
                "id": hotspot.get("id"),
                "rank": hotspot.get("last_rank"),
                "target": hotspot.get("target"),
                "function": hotspot.get("function"),
                "status": hotspot.get("status"),
            })
    print(json.dumps(selected))
elif command == "run":
    raw = os.environ.get("CONVERT_TEST_RUN_TARGETS")
    if raw:
        targets = json.loads(raw)
    else:
        targets = [
            {"name": target.get("name"), "status": "ok"}
            for target in state.get("last_run", {}).get("targets", [])
        ]
    state.setdefault("last_run", {})["id"] = "run-after"
    state["last_run"]["targets"] = targets
    state_path.write_text(json.dumps(state, indent=2) + "\\n", encoding="utf-8")
elif command == "mark":
    status = arg_value("--status") or "converted"
    note = arg_value("--note") or ""
    ids = set(arg_values("--id"))
    for hotspot in state.get("hotspots", []):
        if hotspot.get("id") in ids:
            hotspot["status"] = status
            hotspot["converted"] = {
                "at": "2026-01-01T00:00:00Z",
                "note": note,
                "pr": None,
                "commit": None,
            }
    state_path.write_text(json.dumps(state, indent=2) + "\\n", encoding="utf-8")
else:
    raise SystemExit(f"unexpected command: {command}")
`

const SDK_STUB = `import { mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import process from 'node:process'

export async function loadLocalAgents() {
  return {
    validationErrors: [],
    agents: {
      'cpp-rust-benchmarker': {
        id: 'cpp-rust-benchmarker',
        model: 'test-model',
      },
    },
  }
}

export class CodebuffClient {
  constructor(options) {
    this.cwd = options.cwd
  }

  async run({ handleEvent }) {
    if (handleEvent) handleEvent({ type: 'test-event', message: 'fake agent' })
    const scenario = process.env.CONVERT_TEST_AGENT_SCENARIO || 'success'
    const write = (rel, text) => {
      const file = path.join(this.cwd, rel)
      mkdirSync(path.dirname(file), { recursive: true })
      writeFileSync(file, text, 'utf8')
    }

    if (scenario === 'modify-bench') {
      write('.agent/scripts/bench.py', '# changed by fake agent\\n')
    }
    if (scenario === 'modify-workflow') {
      write('.github/workflows/slow-code-agent.yml', '# changed by fake agent\\n')
    }
    if (scenario === 'rename-protected') {
      const { renameSync } = await import('node:fs')
      renameSync(
        path.join(this.cwd, '.agent/ci/publish-conversion.sh'),
        path.join(this.cwd, 'publish-conversion.sh'),
      )
    }
    if (scenario === 'modify-state') {
      write('.agent/state/hotspots.json', '{"tampered": true}\\n')
      write('.agent/state/HOTSPOTS.md', '# tampered report\\n')
    }
    if (scenario === 'modify-config' && process.env.CONVERT_TEST_AGENT_CONFIG) {
      write('.agent/config.json', process.env.CONVERT_TEST_AGENT_CONFIG)
    }

    if (scenario === 'real-bench') {
      write('bench/bench_c.c', process.env.CONVERT_TEST_CONVERTED_C || '')
      write('rust/slow_c.rs', 'pub fn slow_c(n: u32) -> u64 { n as u64 }\\n')
    } else {
      write('bench/bench_c.c', '/* converted by fake agent */\\n')
      write('bench/rust/lib.rs', 'pub fn converted() {}\\n')
    }

    if (scenario !== 'skip-converted') {
      const raw = process.env.CONVERT_TEST_CONVERTED_JSON
      if (raw) {
        write('.agent/out/converted.json', raw)
      } else {
        write(
          '.agent/out/converted.json',
          JSON.stringify(
            {
              hotspot_ids: [process.env.CONVERT_TEST_HOTSPOT_ID],
              summary: 'fake conversion',
              tests: ['sh tests/run_tests.sh'],
              benchmark: '0.2 -> 0.1',
            },
            null,
            2,
          ),
        )
      }
    }

    if (scenario === 'commit') {
      const { execFileSync } = await import('node:child_process')
      execFileSync('git', ['add', '-A'], { cwd: this.cwd })
      execFileSync('git', ['commit', '--quiet', '-m', 'agent commit'], { cwd: this.cwd })
    }

    return {
      output: {
        type: 'lastMessage',
        value: [{ role: 'assistant', content: 'fake conversion done' }],
      },
    }
  }
}
`

const TEST_SCRIPT = `#!/bin/sh
if [ "\${CONVERT_TEST_TESTS_FAIL:-0}" = "1" ]; then
  echo "simulated test failure" >&2
  exit 1
fi
if [ "\${CONVERT_TEST_EXPECT_NO_SECRETS:-0}" = "1" ]; then
  for name in CODEBUFF_API_KEY FREEBUFF_API_KEY GITHUB_TOKEN FORGEJO_TOKEN GH_TOKEN; do
    if [ -n "$(printenv "$name")" ]; then
      echo "secret leaked to test command: $name" >&2
      exit 1
    fi
  done
fi
if [ "\${CONVERT_TEST_MUTATE_AFTER_BENCH:-0}" = "1" ]; then
  echo "/* changed after benchmark */" >> bench/bench_c.c
fi
if [ "\${CONVERT_TEST_TESTS_COMMIT:-0}" = "1" ]; then
  git add -A
  git commit --quiet -m "test commit"
fi
echo "tests passed"
`

function write(root, rel, text) {
  const file = path.join(root, rel)
  mkdirSync(path.dirname(file), { recursive: true })
  writeFileSync(file, text, 'utf8')
}

function git(repo, args) {
  execFileSync('git', args, { cwd: repo, stdio: 'pipe' })
}

function gitStatus(repo) {
  return execFileSync('git', ['status', '--porcelain=v1', '--untracked-files=all'], {
    cwd: repo,
    encoding: 'utf8',
  })
}

function makeFixture(
  t,
  { baselineTargets = [{ name: 'bench', status: 'ok' }], config = null, withSdk = true } = {},
) {
  const work = mkdtempSync(path.join(tmpdir(), 'convert-test-'))
  t.after(() => rmSync(work, { recursive: true, force: true }))
  const repo = path.resolve(work, 'repo')
  mkdirSync(repo, { recursive: true })

  const state = {
    schema_version: 1,
    updated_at: '2026-01-01T00:00:00Z',
    last_run: {
      id: 'run-1',
      at: '2026-01-01T00:00:00Z',
      commit: 'abc123',
      branch: 'main',
      status: 'ok',
      warnings: [],
      errors: [],
      targets: baselineTargets,
    },
    hotspots: [
      {
        id: HOTSPOT_ID,
        target: 'bench',
        function: 'slow_c',
        language: 'c',
        file: 'bench/bench_c.c',
        line: 1,
        file_source: 'gprof-line',
        self_seconds: 0.2,
        percent: 100.0,
        calls: 1,
        first_seen: '2026-01-01T00:00:00Z',
        last_seen: '2026-01-01T00:00:00Z',
        runs_seen: 1,
        last_run_id: 'run-1',
        last_rank: 1,
        history: [{ run_id: 'run-1', at: '2026-01-01T00:00:00Z', self_seconds: 0.2 }],
        status: 'open',
        converted: null,
      },
    ],
  }

  write(repo, '.agent/state/hotspots.json', JSON.stringify(state, null, 2) + '\n')
  write(repo, '.agent/state/HOTSPOTS.md', '# Slow-code hotspots\n')
  write(repo, '.agent/.gitignore', 'build/\nout/\nnode_modules/\n')
  if (config !== null) write(repo, '.agent/config.json', JSON.stringify(config, null, 2) + '\n')
  write(repo, '.agent/scripts/bench.py', BENCH_STUB)
  write(repo, '.agent/scripts/measure-baseline.py', '# fake baseline helper\n')
  mkdirSync(path.join(repo, '.agent/ci'), { recursive: true })
  copyFileSync(CONVERT_SRC, path.join(repo, '.agent/ci/convert.mjs'))
  write(repo, '.agent/ci/publish-conversion.sh', '#!/bin/sh\\nexit 0\\n')
  if (withSdk) {
    write(
      repo,
      '.agent/ci/node_modules/@codebuff/sdk/package.json',
      JSON.stringify({ name: '@codebuff/sdk', version: '0.0.0', type: 'module', main: 'index.js' }) + '\n',
    )
    write(repo, '.agent/ci/node_modules/@codebuff/sdk/index.js', SDK_STUB)
  }
  write(repo, '.agent/agents/cpp-rust-benchmarker.ts', '// fake agent definition\n')
  write(repo, '.github/workflows/slow-code-agent.yml', 'name: test workflow\n')
  write(repo, 'bench/bench_c.c', 'int main(void) { return 0; }\n')
  write(repo, 'tests/run_tests.sh', TEST_SCRIPT)

  git(repo, ['init', '--quiet', '--initial-branch=main'])
  git(repo, ['config', 'user.name', 'Convert test'])
  git(repo, ['config', 'user.email', 'convert-test@example.invalid'])
  git(repo, ['add', '.'])
  git(repo, ['commit', '--quiet', '-m', 'baseline'])

  return {
    repo,
    convertPath: path.join(repo, '.agent/ci/convert.mjs'),
    benchPath: path.join(repo, '.agent/scripts/bench.py'),
    statePath: path.join(repo, '.agent/state/hotspots.json'),
    logPath: path.join(work, 'bench-log.jsonl'),
  }
}

function makeRealBenchFixture(t) {
  const work = mkdtempSync(path.join(tmpdir(), 'convert-real-bench-'))
  t.after(() => rmSync(work, { recursive: true, force: true }))
  const repo = path.resolve(work, 'repo')
  mkdirSync(repo, { recursive: true })

  write(repo, '.agent/.gitignore', 'build/\nout/\nnode_modules/\n')
  write(
    repo,
    '.agent/config.json',
    JSON.stringify(
      {
        schema_version: 1,
        auto_discover: false,
        targets: [{ name: 'bench', sources: ['bench/bench_c.c'], runs: 1 }],
        regression_gate: false,
      },
      null,
      2,
    ) + '\n',
  )
  mkdirSync(path.join(repo, '.agent/scripts'), { recursive: true })
  copyFileSync(BENCH_REAL_SRC, path.join(repo, '.agent/scripts/bench.py'))
  write(repo, '.agent/scripts/measure-baseline.py', '# fake baseline helper\n')
  mkdirSync(path.join(repo, '.agent/ci'), { recursive: true })
  copyFileSync(CONVERT_SRC, path.join(repo, '.agent/ci/convert.mjs'))
  write(
    repo,
    '.agent/ci/node_modules/@codebuff/sdk/package.json',
    JSON.stringify({ name: '@codebuff/sdk', version: '0.0.0', type: 'module', main: 'index.js' }) + '\n',
  )
  write(repo, '.agent/ci/node_modules/@codebuff/sdk/index.js', SDK_STUB)
  write(repo, '.agent/agents/cpp-rust-benchmarker.ts', '// fake agent definition\n')
  write(repo, '.github/workflows/slow-code-agent.yml', 'name: test workflow\n')
  write(repo, 'bench/bench_c.c', REAL_BENCH_C)
  write(repo, 'tests/run_tests.sh', TEST_SCRIPT)

  git(repo, ['init', '--quiet', '--initial-branch=main'])
  git(repo, ['config', 'user.name', 'Convert test'])
  git(repo, ['config', 'user.email', 'convert-test@example.invalid'])
  git(repo, ['add', '.'])
  git(repo, ['commit', '--quiet', '-m', 'baseline files'])

  const baseline = spawnSync(PYTHON, ['.agent/scripts/bench.py', 'run', '--repo-root', '.'], {
    cwd: repo,
    encoding: 'utf8',
    timeout: 60000,
  })
  assert.equal(baseline.status, 0, `baseline bench.py failed: ${baseline.stdout}${baseline.stderr}`)
  git(repo, ['add', '.agent/state'])
  git(repo, ['commit', '--quiet', '-m', 'baseline benchmark'])

  const statePath = path.join(repo, '.agent/state/hotspots.json')
  const state = JSON.parse(readFileSync(statePath, 'utf8'))
  const hotspot = state.hotspots.find((item) => item.function === 'slow_c')
  assert.ok(hotspot, `real bench.py did not record slow_c: ${baseline.stdout}`)

  return {
    repo,
    convertPath: path.join(repo, '.agent/ci/convert.mjs'),
    statePath,
    logPath: path.join(work, 'bench-log.jsonl'),
    hotspotId: hotspot.id,
  }
}

function runConvert(
  fixture,
  { env = {}, request = 'slow_c', local = false, dryRun = false, extraArgs = [] } = {},
) {
  const args = local
    ? ['.agent/ci/convert.mjs', '--request', request, '--repo-root', '.']
    : [fixture.convertPath, '--repo-root', fixture.repo, '--request', request]
  if (dryRun) args.push('--dry-run')
  args.push(...extraArgs)
  const result = spawnSync(
    process.execPath,
    args,
    {
      cwd: fixture.repo,
      env: {
        ...process.env,
        CODEBUFF_API_KEY: 'test-key',
        PYTHON,
        CONVERT_TEST_HOTSPOT_ID: HOTSPOT_ID,
        CONVERT_TEST_BENCH_LOG: fixture.logPath,
        ...env,
      },
      encoding: 'utf8',
      timeout: 30000,
    },
  )

  const log = existsSync(fixture.logPath)
    ? readFileSync(fixture.logPath, 'utf8')
        .trim()
        .split('\n')
        .filter(Boolean)
        .map((line) => JSON.parse(line))
    : []
  const state = JSON.parse(readFileSync(fixture.statePath, 'utf8'))
  return { ...result, code: result.status, log, state }
}

function assertNotMarked(result, fixture) {
  assert.ok(!result.log.some((entry) => entry.command === 'mark'), JSON.stringify(result.log))
  assert.equal(result.state.hotspots[0].status, 'open')
  assert.equal(result.state.hotspots[0].converted, null)
  assert.ok(!existsSync(path.join(fixture.repo, '.agent/out/convert-summary.md')))
}

test('local top request works with FREEBUFF_API_KEY and no CI environment', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    local: true,
    request: 'top',
    env: {
      CODEBUFF_API_KEY: '',
      FREEBUFF_API_KEY: 'local-test-key',
      CONVERT_REQUEST: '',
      GITHUB_ACTIONS: '',
      GITHUB_TOKEN: '',
      FORGEJO_TOKEN: '',
      GH_TOKEN: '',
    },
  })

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.match(result.stdout, /request resolved to #1 abc123def456 slow_c/)
  assert.match(result.stdout, new RegExp(`verified and marked converted: ${HOTSPOT_ID}`))
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select', 'run', 'mark'],
  )
  assert.equal(result.log[0].argv[result.log[0].argv.indexOf('--request') + 1], 'top')
  assert.equal(result.state.hotspots[0].status, 'converted')
  const summary = readFileSync(path.join(fixture.repo, '.agent/out/convert-summary.md'), 'utf8')
  assert.match(summary, /- Request: top/)
  assert.match(summary, /tests\/run_tests\.sh/)
})

test('local natural-language request lets the agent choose an open hotspot', async (t) => {
  const fixture = makeFixture(t)
  const request = 'convert the slowest function to Rust'
  const result = runConvert(fixture, { local: true, request })

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.match(result.stdout, /natural-language request; the agent will choose from the open hotspots/)
  assert.match(result.stdout, new RegExp(`verified and marked converted: ${HOTSPOT_ID}`))
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select', 'run', 'mark'],
  )
  assert.equal(result.log[0].argv[result.log[0].argv.indexOf('--request') + 1], request)
  assert.equal(result.state.hotspots[0].status, 'converted')
})

test('local request fails before work when the API key is missing', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    local: true,
    request: 'top',
    env: {
      CODEBUFF_API_KEY: '',
      FREEBUFF_API_KEY: '',
    },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /Missing API key/)
  assert.deepEqual(result.log, [])
  assertNotMarked(result, fixture)
  assert.ok(!existsSync(path.join(fixture.repo, '.agent/out')))
})

test('--dry-run resolves a selector and shows the selected hotspot without API or file changes', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    local: true,
    request: 'top',
    dryRun: true,
    env: {
      CODEBUFF_API_KEY: '',
      FREEBUFF_API_KEY: '',
    },
  })

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.match(result.stdout, /request resolved to #1 abc123def456 slow_c/)
  assert.match(
    result.stdout,
    /dry run: selected #1 abc123def456 slow_c in bench at bench\/bench_c\.c:1 \(open\)/,
  )
  assert.match(result.stdout, /dry run: no API call and no files changed\./)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select'],
  )
  assertNotMarked(result, fixture)
  assert.ok(!existsSync(path.join(fixture.repo, '.agent/out')))
  assert.equal(gitStatus(fixture.repo), '')
})

test('--dry-run works without installed SDK dependencies and leaves the repository clean', async (t) => {
  const fixture = makeFixture(t, { withSdk: false })
  const beforeState = readFileSync(fixture.statePath, 'utf8')
  const result = runConvert(fixture, {
    local: true,
    request: 'top',
    dryRun: true,
    env: {
      CODEBUFF_API_KEY: '',
      FREEBUFF_API_KEY: '',
    },
  })

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.match(result.stdout, /request resolved to #1 abc123def456 slow_c/)
  assert.match(result.stdout, /dry run: no API call and no files changed\./)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select'],
  )
  assertNotMarked(result, fixture)
  assert.equal(readFileSync(fixture.statePath, 'utf8'), beforeState)
  assert.equal(gitStatus(fixture.repo), '')
  assert.ok(!existsSync(path.join(fixture.repo, '.agent/out')))
})

test('--dry-run accepts an explicit boolean value and rejects an unknown value', async (t) => {
  const fixture = makeFixture(t, { withSdk: false })
  const enabled = runConvert(fixture, {
    local: true,
    request: 'top',
    env: { CODEBUFF_API_KEY: '', FREEBUFF_API_KEY: '' },
    extraArgs: ['--dry-run=true'],
  })
  assert.equal(enabled.code, 0, enabled.stdout + enabled.stderr)
  assert.match(enabled.stdout, /dry run: selected #1 abc123def456 slow_c/)
  assert.equal(gitStatus(fixture.repo), '')

  const invalid = runConvert(fixture, {
    local: true,
    request: 'top',
    env: { CODEBUFF_API_KEY: '', FREEBUFF_API_KEY: '' },
    extraArgs: ['--dry-run=maybe'],
  })
  assert.equal(invalid.code, 1)
  assert.match(invalid.stderr, /--dry-run must be true or false, got 'maybe'\./)
  assert.equal(gitStatus(fixture.repo), '')
})

test('--dry-run shows the open hotspots for a natural-language request', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    local: true,
    request: 'convert the slowest function to Rust',
    dryRun: true,
    env: {
      CODEBUFF_API_KEY: '',
      FREEBUFF_API_KEY: '',
    },
  })

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.match(result.stdout, /natural-language request; the agent will choose from the open hotspots/)
  assert.match(
    result.stdout,
    /dry run: open hotspot #1 abc123def456 slow_c in bench at bench\/bench_c\.c:1 \(open\)/,
  )
  assert.match(result.stdout, /dry run: no API call and no files changed\./)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select'],
  )
  assertNotMarked(result, fixture)
  assert.ok(!existsSync(path.join(fixture.repo, '.agent/out')))
  assert.equal(gitStatus(fixture.repo), '')
})

test('successful conversion uses trusted bench.py copies outside the repository', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture)

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.match(result.stdout, new RegExp(`verified and marked converted: ${HOTSPOT_ID}`))
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select', 'run', 'mark'],
  )
  for (const entry of result.log) {
    assert.ok(
      !entry.script.startsWith(fixture.repo + path.sep),
      `bench.py copy should stay outside the repository: ${entry.script}`,
    )
    assert.notEqual(entry.script, fixture.benchPath)
  }
  assert.equal(result.state.hotspots[0].status, 'converted')
})

test('rejects protected agent files changed by the verification benchmark', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_BENCH_MUTATE: 'protected' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /verification benchmark changed agent or workflow files/)
  assert.match(result.stderr, /\.agent\/scripts\/bench\.py/)
  assertNotMarked(result, fixture)
})

test('rejects config changes made by the verification benchmark', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_BENCH_MUTATE: 'config' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /changed \.agent\/config\.json setting 'pr_comment_mode'/)
  assertNotMarked(result, fixture)
})

test('allows auto-discovered targets to become explicit targets with build wiring', async (t) => {
  const fixture = makeFixture(t, {
    baselineTargets: [
      {
        name: 'bench',
        status: 'ok',
        auto: true,
        language: 'c',
        sources: ['bench/bench_c.c'],
        runs: 1,
      },
    ],
  })
  const result = runConvert(fixture, {
    env: {
      CONVERT_TEST_AGENT_SCENARIO: 'modify-config',
      CONVERT_TEST_AGENT_CONFIG: JSON.stringify({
        targets: [
          {
            name: 'bench',
            language: 'c',
            sources: ['bench/bench_c.c'],
            runs: 1,
            build: 'cargo build --release',
            binary: '.agent/build/bench/bench',
          },
        ],
      }),
    },
  })

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select', 'run', 'mark'],
  )
  assert.equal(result.state.hotspots[0].status, 'converted')
})

test('rejects renamed auto-discovered targets during conversion', async (t) => {
  const fixture = makeFixture(t, {
    baselineTargets: [
      {
        name: 'bench',
        status: 'ok',
        auto: true,
        language: 'c',
        sources: ['bench/bench_c.c'],
        runs: 1,
      },
    ],
  })
  const result = runConvert(fixture, {
    env: {
      CONVERT_TEST_AGENT_SCENARIO: 'modify-config',
      CONVERT_TEST_AGENT_CONFIG: JSON.stringify({
        targets: [
          {
            name: 'renamed-bench',
            language: 'c',
            sources: ['bench/bench_c.c'],
            runs: 1,
            build: 'cargo build --release',
            binary: '.agent/build/bench/bench',
          },
        ],
      }),
    },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /added or renamed target 'renamed-bench'/)
  assertNotMarked(result, fixture)
})

test('rejects workload changes when auto-discovered targets become explicit', async (t) => {
  const fixture = makeFixture(t, {
    baselineTargets: [
      {
        name: 'bench',
        status: 'ok',
        auto: true,
        language: 'c',
        sources: ['bench/bench_c.c'],
        runs: 1,
      },
    ],
  })
  const result = runConvert(fixture, {
    env: {
      CONVERT_TEST_AGENT_SCENARIO: 'modify-config',
      CONVERT_TEST_AGENT_CONFIG: JSON.stringify({
        targets: [
          {
            name: 'bench',
            language: 'c',
            sources: ['bench/bench_c.c'],
            runs: 9,
            build: 'cargo build --release',
            binary: '.agent/build/bench/bench',
          },
        ],
      }),
    },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /changed target 'bench' runs/)
  assertNotMarked(result, fixture)
})

test('rejects changes to protected agent scripts', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_AGENT_SCENARIO: 'modify-bench' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /must stay untouched/)
  assert.match(result.stderr, /\.agent\/scripts\/bench\.py/)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select'],
  )
  assertNotMarked(result, fixture)
})

test('rejects changes to protected workflow files', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_AGENT_SCENARIO: 'modify-workflow' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /must stay untouched/)
  assert.match(result.stderr, /\.github\/workflows\/slow-code-agent\.yml/)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select'],
  )
  assertNotMarked(result, fixture)
})

test('rejects a renamed protected agent script', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_AGENT_SCENARIO: 'rename-protected' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /must stay untouched/)
  assert.match(result.stderr, /\.agent\/ci\/publish-conversion\.sh/)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select'],
  )
  assertNotMarked(result, fixture)
})

test('restores registry state changed by the agent before validation', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_AGENT_SCENARIO: 'modify-state' },
  })

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select', 'run', 'mark'],
  )
  assert.equal(result.state.hotspots[0].status, 'converted')
  assert.ok(result.state.hotspots[0].converted.note !== undefined)
  assert.ok(!('tampered' in result.state))
  assert.doesNotMatch(readFileSync(path.join(fixture.repo, '.agent/state/HOTSPOTS.md'), 'utf8'), /tampered/)
})

test('rejects converted.json with a hotspot that was not selected', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: {
      CONVERT_TEST_CONVERTED_JSON: JSON.stringify({
        hotspot_ids: ['ffffffffffff'],
        summary: 'wrong hotspot',
        tests: ['sh tests/run_tests.sh'],
      }),
    },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /hotspot IDs that were not selected or are not open/)
  assert.match(result.stderr, /ffffffffffff/)
  assert.ok(result.log.some((entry) => entry.command === 'run'))
  assertNotMarked(result, fixture)
})

test('requires converted.json from the agent', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_AGENT_SCENARIO: 'skip-converted' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /did not write \.agent\/out\/converted\.json/)
  assert.ok(result.log.some((entry) => entry.command === 'run'))
  assertNotMarked(result, fixture)
})

test('requires at least one test command in converted.json', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: {
      CONVERT_TEST_CONVERTED_JSON: JSON.stringify({
        hotspot_ids: [HOTSPOT_ID],
        summary: 'missing tests',
        tests: [],
      }),
    },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /did not report any test command/)
  assert.ok(result.log.some((entry) => entry.command === 'run'))
  assertNotMarked(result, fixture)
})

test('rejects commits created by the agent', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_AGENT_SCENARIO: 'commit' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /The agent created or changed git commits during the run/)
  assertNotMarked(result, fixture)
})

test('rejects a commit created by a required test command', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_TESTS_COMMIT: '1' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /Test commands created or changed git commits/)
  assertNotMarked(result, fixture)
})

test('rejects a selected hotspot that is already converted', async (t) => {
  const fixture = makeFixture(t)
  const state = JSON.parse(readFileSync(fixture.statePath, 'utf8'))
  state.hotspots.push({
    ...state.hotspots[0],
    id: 'def456abc123',
    function: 'helper_c',
    last_rank: 2,
    status: 'converted',
    converted: {
      at: '2026-01-01T00:00:00Z',
      note: 'earlier conversion',
      pr: null,
      commit: null,
    },
  })
  writeFileSync(fixture.statePath, JSON.stringify(state, null, 2) + '\n', 'utf8')
  const result = runConvert(fixture, { request: 'helper_c' })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /Selected hotspot\(s\) are not open/)
  assert.match(result.stderr, /def456abc123/)
  assertNotMarked(result, fixture)
})

test('rejects a failing required test command', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_TESTS_FAIL: '1' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /Test command failed/)
  assert.match(result.stderr, /No hotspots were marked converted/)
  assert.ok(result.log.some((entry) => entry.command === 'run'))
  assertNotMarked(result, fixture)
})

test('rejects a failed benchmark target after conversion', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: {
      CONVERT_TEST_RUN_TARGETS: JSON.stringify([
        { name: 'bench', status: 'failed', message: 'boom' },
      ]),
    },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /Every benchmark target must build and run/)
  assert.match(result.stderr, /bench \(failed: boom\)/)
  assert.ok(result.log.some((entry) => entry.command === 'run'))
  assertNotMarked(result, fixture)
})

test('rejects a missing baseline target after conversion', async (t) => {
  const fixture = makeFixture(t, {
    baselineTargets: [
      { name: 'bench', status: 'ok' },
      { name: 'other', status: 'ok' },
    ],
  })
  const result = runConvert(fixture, {
    env: {
      CONVERT_TEST_RUN_TARGETS: JSON.stringify([{ name: 'bench', status: 'ok' }]),
    },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /did not run all baseline targets: other/)
  assert.ok(result.log.some((entry) => entry.command === 'run'))
  assertNotMarked(result, fixture)
})

test('rejects a converted hotspot whose target did not run successfully', async (t) => {
  const fixture = makeFixture(t, {
    baselineTargets: [{ name: 'other', status: 'ok' }],
  })
  const result = runConvert(fixture)

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /did not run successfully in the verification benchmark: bench/)
  assert.ok(result.log.some((entry) => entry.command === 'run'))
  assertNotMarked(result, fixture)
})

test('strips conversion secrets from agent test commands', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: {
      GITHUB_TOKEN: 'secret-github-token',
      FORGEJO_TOKEN: 'secret-forgejo-token',
      CONVERT_TEST_EXPECT_NO_SECRETS: '1',
    },
  })

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.match(result.stdout, /test command passed: sh tests\/run_tests\.sh/)
  assert.equal(result.state.hotspots[0].status, 'converted')
})

test('rejects changes to the benchmark workload in config.json', async (t) => {
  const fixture = makeFixture(t, {
    config: {
      targets: [{ name: 'bench', sources: ['bench/bench_c.c'], run: './bench' }],
    },
  })
  const result = runConvert(fixture, {
    env: {
      CONVERT_TEST_AGENT_SCENARIO: 'modify-config',
      CONVERT_TEST_AGENT_CONFIG: JSON.stringify({
        targets: [{ name: 'bench', sources: ['bench/bench_c.c'], run: 'true' }],
      }),
    },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /changed target 'bench' setting 'run'/)
  assert.match(result.stderr, /No hotspots were marked converted/)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select'],
  )
  assertNotMarked(result, fixture)
})

test('allows config changes that only wire the target build', async (t) => {
  const fixture = makeFixture(t, {
    config: {
      targets: [{ name: 'bench', sources: ['bench/bench_c.c'], run: './bench' }],
    },
  })
  const result = runConvert(fixture, {
    env: {
      CONVERT_TEST_AGENT_SCENARIO: 'modify-config',
      CONVERT_TEST_AGENT_CONFIG: JSON.stringify({
        targets: [
          {
            name: 'bench',
            sources: ['bench/bench_c.c'],
            build: 'cargo build --release',
            binary: '.agent/build/bench/bench',
            run: './bench',
          },
        ],
      }),
    },
  })

  assert.equal(result.code, 0, result.stdout + result.stderr)
  assert.deepEqual(
    result.log.map((entry) => entry.command),
    ['select', 'run', 'mark'],
  )
  assert.equal(result.state.hotspots[0].status, 'converted')
})

test('rejects repository files changed by test commands after the benchmark', async (t) => {
  const fixture = makeFixture(t)
  const result = runConvert(fixture, {
    env: { CONVERT_TEST_MUTATE_AFTER_BENCH: '1' },
  })

  assert.notEqual(result.code, 0, result.stdout)
  assert.match(result.stderr, /changed repository files after the verification benchmark/)
  assert.match(result.stderr, /bench\/bench_c\.c/)
  assert.match(result.stderr, /No hotspots were marked converted/)
  assertNotMarked(result, fixture)
})

test(
  'conversion validates with the real bench.py instead of a stub',
  { skip: HAS_REAL_BENCH_TOOLS ? false : 'needs gcc and gprof for the real bench.py run' },
  async (t) => {
    const fixture = makeRealBenchFixture(t)
    const result = runConvert(fixture, {
      env: {
        CONVERT_TEST_AGENT_SCENARIO: 'real-bench',
        CONVERT_TEST_CONVERTED_C: REAL_BENCH_C + '\n/* converted by fake agent */\n',
        CONVERT_TEST_HOTSPOT_ID: fixture.hotspotId,
      },
    })

    assert.equal(result.code, 0, result.stdout + result.stderr)
    assert.match(result.stdout, /validating with a fresh benchmark/)
    assert.match(result.stdout, new RegExp(`verified and marked converted: ${fixture.hotspotId}`))
    const hotspot = result.state.hotspots.find((item) => item.id === fixture.hotspotId)
    assert.equal(hotspot.status, 'converted')
    assert.ok(existsSync(path.join(fixture.repo, '.agent/build/bench/compile.log')))
    assert.ok(existsSync(path.join(fixture.repo, '.agent/build/bench/run.log')))
    const summary = readFileSync(path.join(fixture.repo, '.agent/out/convert-summary.md'), 'utf8')
    assert.match(summary, /## Benchmark after conversion/)
    assert.match(summary, /## Slowest functions in this run/)
    assert.match(summary, /slow_c/)
    const report = readFileSync(path.join(fixture.repo, '.agent/state/HOTSPOTS.md'), 'utf8')
    assert.match(report, /slow_c/)
  },
)
