import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const CONVERT_SRC = path.join(ROOT, '.agent', 'ci', 'convert.mjs')
const HOTSPOT_ID = 'abc123def456'
const PYTHON = process.env.PYTHON || 'python3'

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
    if (scenario === 'modify-state') {
      write('.agent/state/hotspots.json', '{"tampered": true}\\n')
      write('.agent/state/HOTSPOTS.md', '# tampered report\\n')
    }

    write('bench/bench_c.c', '/* converted by fake agent */\\n')
    write('bench/rust/lib.rs', 'pub fn converted() {}\\n')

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

function makeFixture(t, { baselineTargets = [{ name: 'bench', status: 'ok' }] } = {}) {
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
  write(repo, '.agent/scripts/bench.py', BENCH_STUB)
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

function runConvert(fixture, { env = {} } = {}) {
  const result = spawnSync(
    process.execPath,
    [fixture.convertPath, '--repo-root', fixture.repo, '--request', 'slow_c'],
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
