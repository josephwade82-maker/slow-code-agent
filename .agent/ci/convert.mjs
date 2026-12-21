#!/usr/bin/env node
/**
 * Headless conversion runner for the slow-code agent.
 *
 * It resolves the requested hotspots from the registry, runs the custom
 * Freebuff agent, validates the result with a fresh benchmark, and marks only
 * verified conversions. It does not commit, push, or open pull requests; the CI
 * workflow does that after this script exits successfully.
 */

import { spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import {
  appendFileSync,
  copyFileSync,
  existsSync,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readlinkSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import process from 'node:process'
import { isDeepStrictEqual } from 'node:util'

const SENSITIVE_ENV_KEYS = [
  'CODEBUFF_API_KEY',
  'FREEBUFF_API_KEY',
  'GITHUB_TOKEN',
  'FORGEJO_TOKEN',
  'GH_TOKEN',
  'ACTIONS_RUNTIME_TOKEN',
  'ACTIONS_ID_TOKEN_REQUEST_TOKEN',
  'ACTIONS_ID_TOKEN_REQUEST_URL',
]
const BUILD_WIRING_TARGET_KEYS = new Set([
  'sources',
  'build',
  'binary',
  'compiler',
  'cflags',
  'ldflags',
  'include_dirs',
])

let trustedTempDir = ''
process.on('exit', () => {
  if (!trustedTempDir) return
  try {
    rmSync(trustedTempDir, { recursive: true, force: true })
  } catch {
    // Best-effort cleanup only.
  }
})

function parseArgs(argv) {
  const args = { _: [] }
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i]
    if (!arg.startsWith('--')) {
      args._.push(arg)
      continue
    }
    const key = arg.slice(2)
    if (key === 'dry-run') {
      const next = argv[i + 1]
      if (next !== undefined && /^(true|false|1|0|yes|no|on|off)$/i.test(next)) {
        args[key] = next
        i += 1
      } else {
        args[key] = true
      }
      continue
    }
    if (key.startsWith('dry-run=')) {
      args['dry-run'] = key.slice('dry-run='.length)
      continue
    }
    const next = argv[i + 1]
    if (next === undefined || next.startsWith('--')) {
      args[key] = true
    } else {
      args[key] = next
      i += 1
    }
  }
  return args
}

function fail(message) {
  console.error(`convert.mjs: ${message}`)
  process.exit(1)
}

function runCapture(command, args, cwd, extraEnv = {}) {
  const result = spawnSync(command, args, {
    cwd,
    env: { ...process.env, ...extraEnv },
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  })
  return result
}

function untrustedEnv() {
  const env = { ...process.env }
  for (const key of SENSITIVE_ENV_KEYS) delete env[key]
  return env
}

function snapshotRepoFiles(root) {
  const listed = runCapture('git', ['ls-files', '-z', '--cached', '--others', '--exclude-standard'], root)
  if (listed.error) fail(`git ls-files failed: ${listed.error.message}`)
  if (listed.status !== 0) fail(`git ls-files failed:\n${commandError(listed)}`)
  const snapshot = new Map()
  for (const file of listed.stdout.split('\0').filter(Boolean)) {
    const full = path.join(root, file)
    try {
      const stat = lstatSync(full)
      if (stat.isSymbolicLink()) {
        snapshot.set(file, `link:${readlinkSync(full)}`)
      } else if (stat.isFile()) {
        snapshot.set(file, `sha256:${createHash('sha256').update(readFileSync(full)).digest('hex')}`)
      }
    } catch {
      snapshot.set(file, 'missing')
    }
  }
  return snapshot
}

function snapshotChanges(before, after) {
  const changed = []
  for (const file of new Set([...before.keys(), ...after.keys()])) {
    if (before.get(file) !== after.get(file)) changed.push(file)
  }
  return changed.sort()
}

function validateConfigBoundary(baselineRaw, configPath, baselineRunTargets) {
  let baseline = {}
  if (baselineRaw !== null) {
    try {
      baseline = JSON.parse(baselineRaw)
    } catch (error) {
      fail(`Cannot read baseline .agent/config.json: ${error.message}`)
    }
  }
  let current = {}
  if (existsSync(configPath)) {
    try {
      current = JSON.parse(readFileSync(configPath, 'utf8'))
    } catch (error) {
      fail(`The agent left .agent/config.json with invalid JSON: ${error.message}`)
    }
  }
  if (!baseline || typeof baseline !== 'object' || Array.isArray(baseline)) {
    fail('The baseline .agent/config.json must contain a JSON object.')
  }
  if (!current || typeof current !== 'object' || Array.isArray(current)) {
    fail('The agent changed .agent/config.json so its top-level value is not an object.')
  }
  for (const key of new Set([...Object.keys(baseline), ...Object.keys(current)])) {
    if (key === 'targets') continue
    if (!isDeepStrictEqual(baseline[key], current[key])) {
      fail(
        `The agent changed .agent/config.json setting '${key}'. Only target build wiring may change ` +
          'during a conversion. No hotspots were marked converted.',
      )
    }
  }
  const baselineTargets = Array.isArray(baseline.targets) ? baseline.targets : []
  const currentTargets = Array.isArray(current.targets) ? current.targets : []
  if (baselineTargets.length === 0) {
    if (currentTargets.length === 0) return
    const baselineAutoTargets = (Array.isArray(baselineRunTargets) ? baselineRunTargets : []).filter(
      (target) =>
        target && typeof target === 'object' && target.auto === true && typeof target.name === 'string',
    )
    if (baselineAutoTargets.length === 0) {
      fail(
        'The agent added explicit targets to .agent/config.json during a conversion, but the ' +
          'baseline run has no auto-discovered target details to compare. Configure explicit ' +
          'targets before conversion. No hotspots were marked converted.',
      )
    }
    if (currentTargets.length !== baselineAutoTargets.length) {
      fail(
        'The agent added or removed targets in .agent/config.json during a conversion. ' +
          'Auto-discovered targets may become explicit targets only with the same names and ' +
          'count. No hotspots were marked converted.',
      )
    }
    const autoByName = new Map(baselineAutoTargets.map((target) => [target.name, target]))
    const seen = new Set()
    for (const currentTarget of currentTargets) {
      if (!currentTarget || typeof currentTarget !== 'object' || Array.isArray(currentTarget)) {
        fail('Targets in .agent/config.json must remain objects. No hotspots were marked converted.')
      }
      const name = currentTarget.name
      const baselineTarget = typeof name === 'string' ? autoByName.get(name) : undefined
      if (!baselineTarget) {
        fail(
          `The agent added or renamed target '${String(name ?? '')}' in .agent/config.json during ` +
            'a conversion. Auto-discovered targets may become explicit targets only with the same ' +
            'names. No hotspots were marked converted.',
        )
      }
      if (seen.has(name)) {
        fail(`The agent duplicated target '${name}' in .agent/config.json during a conversion.`)
      }
      seen.add(name)
      for (const key of Object.keys(currentTarget)) {
        if (key === 'name' || key === 'language' || key === 'runs' || BUILD_WIRING_TARGET_KEYS.has(key)) {
          continue
        }
        fail(
          `The agent added target '${name}' setting '${key}' in .agent/config.json. Keep the ` +
            'same run and workload fields; only sources, build, binary, compiler, cflags, ldflags ' +
            'and include_dirs may change to wire the build. No hotspots were marked converted.',
        )
      }
      if (currentTarget.language !== undefined && currentTarget.language !== baselineTarget.language) {
        fail(
          `The agent changed target '${name}' language in .agent/config.json. Keep the same ` +
            'language when an auto-discovered target becomes explicit. No hotspots were marked converted.',
        )
      }
      if (
        currentTarget.runs !== undefined &&
        (baselineTarget.runs === undefined || !isDeepStrictEqual(currentTarget.runs, baselineTarget.runs))
      ) {
        fail(
          `The agent changed target '${name}' runs in .agent/config.json. Keep the same workload ` +
            'when an auto-discovered target becomes explicit. No hotspots were marked converted.',
        )
      }
    }
    return
  }
  if (currentTargets.length !== baselineTargets.length) {
    fail(
      'The agent added or removed targets in .agent/config.json. Target names and count must stay ' +
        'the same during a conversion. No hotspots were marked converted.',
    )
  }
  for (let index = 0; index < baselineTargets.length; index += 1) {
    const baselineTarget = baselineTargets[index]
    const currentTarget = currentTargets[index]
    if (
      !baselineTarget ||
      typeof baselineTarget !== 'object' ||
      Array.isArray(baselineTarget) ||
      !currentTarget ||
      typeof currentTarget !== 'object' ||
      Array.isArray(currentTarget)
    ) {
      fail(`Target ${index + 1} in .agent/config.json must remain an object. No hotspots were marked converted.`)
    }
    for (const key of new Set([...Object.keys(baselineTarget), ...Object.keys(currentTarget)])) {
      if (BUILD_WIRING_TARGET_KEYS.has(key)) continue
      if (!isDeepStrictEqual(baselineTarget[key], currentTarget[key])) {
        fail(
          `The agent changed target '${baselineTarget.name || index + 1}' setting '${key}' in ` +
            '.agent/config.json. Only sources, build, binary, compiler, cflags, ldflags and include_dirs ' +
            'may change to wire the build. No hotspots were marked converted.',
        )
      }
    }
  }
}

function commandError(result) {
  if (result.error) return result.error.message
  return (result.stderr || result.stdout || '').trim()
}

function isProtectedAutomationFile(file) {
  return (
    file.startsWith('.github/') ||
    file.startsWith('.forgejo/') ||
    (file.startsWith('.agent/') && file !== '.agent/config.json')
  )
}

function listChangedFiles(root) {
  const result = runCapture('git', ['status', '--porcelain=v1', '-z', '--untracked-files=all'], root)
  if (result.error) fail(`git status failed: ${result.error.message}`)
  if (result.status !== 0) fail(`git status failed:\n${commandError(result)}`)
  const entries = result.stdout.split('\0')
  const files = []
  for (let i = 0; i < entries.length; i += 1) {
    const entry = entries[i]
    if (!entry) continue
    const code = entry.slice(0, 2)
    const file = entry.slice(3)
    if (!file) continue
    files.push(file)
    if (code.includes('R') || code.includes('C')) {
      const original = entries[i + 1]
      if (original) files.push(original)
      i += 1
    }
  }
  return files
}

function runTestCommands(commands, root) {
  for (const command of commands) {
    console.log(`convert.mjs: running test command: ${command}`)
    const result = spawnSync(command, {
      cwd: root,
      shell: true,
      env: untrustedEnv(),
      encoding: 'utf8',
      maxBuffer: 64 * 1024 * 1024,
      timeout: 30 * 60 * 1000,
    })
    if (result.error) fail(`Test command could not run (${command}): ${result.error.message}`)
    if (result.status !== 0) {
      const output = `${result.stdout || ''}${result.stderr || ''}`.trim()
      if (output) console.error(output.slice(-4000))
      fail(`Test command failed (exit ${result.status}): ${command}. No hotspots were marked converted.`)
    }
    console.log(`convert.mjs: test command passed: ${command}`)
  }
}

function extractText(output) {
  if (!output) return ''
  if (output.type === 'structuredOutput') {
    return JSON.stringify(output.value, null, 2)
  }
  if (output.type === 'lastMessage' || output.type === 'allMessages') {
    const messages = Array.isArray(output.value) ? output.value : []
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const message = messages[i]
      if (!message || message.role !== 'assistant') continue
      const content = message.content
      if (typeof content === 'string' && content.trim()) return content.trim()
      if (Array.isArray(content)) {
        const text = content
          .filter((block) => block && block.type === 'text' && typeof block.text === 'string')
          .map((block) => block.text)
          .join('\n')
          .trim()
        if (text) return text
      }
    }
  }
  return JSON.stringify(output, null, 2)
}

function eventRecord(event) {
  const record = { at: new Date().toISOString(), type: event?.type ?? 'unknown' }
  for (const key of ['agentId', 'message', 'toolName', 'tool_name', 'path', 'text', 'error']) {
    const value = event?.[key]
    if (typeof value === 'string') record[key] = value.slice(0, 500)
  }
  return record
}

function markdownSection(markdown, heading) {
  const start = markdown.indexOf(heading)
  if (start === -1) return ''
  const next = markdown.indexOf('\n## ', start + heading.length)
  return (next === -1 ? markdown.slice(start) : markdown.slice(start, next)).trim()
}

function parseConvertedFile(filePath, allowedIds) {
  if (!existsSync(filePath)) {
    fail(
      'The agent did not write .agent/out/converted.json. No hotspots were marked converted ' +
        'and no pull request should be opened.',
    )
  }
  let data
  try {
    data = JSON.parse(readFileSync(filePath, 'utf8'))
  } catch (error) {
    fail(`.agent/out/converted.json is not valid JSON: ${error.message}`)
  }
  const rawIds = Array.isArray(data?.hotspot_ids) ? data.hotspot_ids : []
  const ids = [...new Set(rawIds.filter((id) => typeof id === 'string' && allowedIds.has(id)))]
  const rejected = rawIds.filter((id) => typeof id !== 'string' || !allowedIds.has(id))
  if (rejected.length > 0) {
    fail(
      `The agent reported hotspot IDs that were not selected or are not open: ${JSON.stringify(rejected)}. ` +
        'No hotspots were marked converted.',
    )
  }
  if (ids.length === 0) {
    fail(
      'The agent reported no verified conversions in .agent/out/converted.json. ' +
        'No hotspots were marked converted.',
    )
  }
  const tests = (Array.isArray(data?.tests) ? data.tests : [])
    .filter((item) => typeof item === 'string' && item.trim())
    .map((item) => item.trim())
  if (tests.length === 0) {
    fail(
      'The agent did not report any test command in .agent/out/converted.json. ' +
        'At least one passing test command is required. No hotspots were marked converted.',
    )
  }
  return { data, ids, tests }
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  const root = path.resolve(args['repo-root'] || process.cwd())
  const request = String(args.request || process.env.CONVERT_REQUEST || '').trim()
  const agentId = String(args.agent || 'cpp-rust-benchmarker')
  const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3')

  if (!request) {
    fail('No conversion request was given. Use --request "<selector or request>".')
  }
  const dryRunRaw = args['dry-run']
  let dryRun = false
  if (dryRunRaw !== undefined && dryRunRaw !== false) {
    if (dryRunRaw === true) {
      dryRun = true
    } else {
      const value = String(dryRunRaw).trim().toLowerCase()
      if (!['1', 'true', 'yes', 'on', '0', 'false', 'no', 'off'].includes(value)) {
        fail(`--dry-run must be true or false, got '${dryRunRaw}'.`)
      }
      dryRun = ['1', 'true', 'yes', 'on'].includes(value)
    }
  }
  const apiKey = process.env.CODEBUFF_API_KEY || process.env.FREEBUFF_API_KEY || ''
  if (!dryRun && !apiKey.trim()) {
    fail(
      'Missing API key. Set the CODEBUFF_API_KEY secret (or environment variable) for the ' +
        'Freebuff/Codebuff SDK.',
    )
  }

  const agentDir = path.join(root, '.agent')
  const benchScript = path.join(agentDir, 'scripts', 'bench.py')
  const configPath = path.join(agentDir, 'config.json')
  const baselineConfig = existsSync(configPath) ? readFileSync(configPath, 'utf8') : null
  const statePath = path.join(agentDir, 'state', 'hotspots.json')
  const reportPath = path.join(agentDir, 'state', 'HOTSPOTS.md')
  const outDir = path.join(agentDir, 'out')
  const convertedPath = path.join(outDir, 'converted.json')
  const eventsPath = path.join(outDir, 'agent-events.jsonl')
  const outputPath = path.join(outDir, 'agent-output.md')
  const summaryPath = path.join(outDir, 'convert-summary.md')
  const resultPath = path.join(outDir, 'convert-result.json')

  if (!existsSync(benchScript)) fail(`benchmark script not found: ${benchScript}`)
  if (!existsSync(statePath)) {
    fail('No hotspot registry was found at .agent/state/hotspots.json. Run the benchmark workflow first.')
  }

  let baseSha = ''
  let trustedBench = benchScript
  let protectedSnapshot = ''
  let protectedFiles = []
  let stateSnapshot = ''
  let savedStateFiles = []
  if (!dryRun) {
    const baseHead = runCapture('git', ['rev-parse', 'HEAD'], root)
    if (baseHead.error) fail(`Cannot read git HEAD: ${baseHead.error.message}`)
    if (baseHead.status !== 0) fail(`Cannot read git HEAD:\n${commandError(baseHead)}`)
    baseSha = baseHead.stdout.trim()

    // Keep a trusted copy outside the repository so the agent cannot edit the
    // script that validates its own work.
    trustedTempDir = mkdtempSync(path.join(tmpdir(), 'slow-code-trusted-'))
    trustedBench = path.join(trustedTempDir, 'bench.py')
    copyFileSync(benchScript, trustedBench)
    protectedSnapshot = path.join(trustedTempDir, 'protected')
    for (const rel of [
      '.agent/scripts/bench.py',
      '.agent/ci/convert.mjs',
      '.agent/ci/open-pr.mjs',
      '.agent/ci/comment-pr.mjs',
      '.agent/ci/sanitize-markdown.mjs',
      '.agent/ci/publish-conversion.sh',
      '.agent/ci/package.json',
      '.agent/ci/package-lock.json',
      '.agent/scripts/measure-baseline.py',
      '.agent/agents/cpp-rust-benchmarker.ts',
      '.agent/README.md',
      '.agent/.gitignore',
      '.agent/setup.sh',
      '.github/workflows/slow-code-agent.yml',
      '.github/workflows/slow-code-agent-comment.yml',
      '.forgejo/workflows/slow-code-agent.yml',
    ]) {
      const full = path.join(root, rel)
      if (!existsSync(full)) continue
      const dest = path.join(protectedSnapshot, rel)
      mkdirSync(path.dirname(dest), { recursive: true })
      copyFileSync(full, dest)
      protectedFiles.push(rel)
    }
    stateSnapshot = path.join(trustedTempDir, 'state')
    const stateFiles = ['.agent/state/hotspots.json', '.agent/state/HOTSPOTS.md']
    for (const rel of stateFiles) {
      const full = path.join(root, rel)
      if (!existsSync(full)) continue
      const dest = path.join(stateSnapshot, rel)
      mkdirSync(path.dirname(dest), { recursive: true })
      copyFileSync(full, dest)
      savedStateFiles.push(rel)
    }
  }

  let state
  try {
    state = JSON.parse(readFileSync(statePath, 'utf8'))
  } catch (error) {
    fail(`Cannot read .agent/state/hotspots.json: ${error.message}`)
  }
  const lastRunId = state?.last_run?.id
  const current = (Array.isArray(state?.hotspots) ? state.hotspots : [])
    .filter((h) => h && h.last_run_id === lastRunId && Number.isInteger(h.last_rank))
    .sort((a, b) => a.last_rank - b.last_rank)
  if (current.length === 0) {
    fail('The latest benchmark run has no hotspots. Run the benchmark workflow before requesting a conversion.')
  }
  const openCurrent = current.filter((h) => !h.status || h.status === 'open')
  if (openCurrent.length === 0) {
    fail(
      'All hotspots in the latest benchmark run are already converted or ignored. ' +
        'Reopen a hotspot or run a new benchmark before requesting a conversion.',
    )
  }
  const validIds = new Set(openCurrent.map((h) => h.id))

  // Resolve selector-like requests with the same logic as bench.py. A natural
  // language request returns [] here and is resolved by the agent from the list.
  const selectResult = runCapture(
    python,
    [trustedBench, 'select', '--repo-root', root, '--request', request, '--json', '--allow-empty'],
    root,
  )
  if (selectResult.error) fail(`Could not run Python (${python}): ${selectResult.error.message}`)
  if (selectResult.status !== 0) {
    fail(`Could not resolve conversion request:\n${commandError(selectResult)}`)
  }
  let selected = []
  try {
    selected = JSON.parse(selectResult.stdout)
  } catch (error) {
    fail(`bench.py select returned invalid JSON: ${error.message}`)
  }
  if (selected.length > 0) {
    const closed = selected.filter((h) => !validIds.has(h.id))
    if (closed.length > 0) {
      fail(
        'Selected hotspot(s) are not open: ' +
          closed.map((h) => `${h.id} (${h.function || 'unknown'}, status ${h.status || 'unknown'})`).join(', ') +
          '. Reopen them or choose another hotspot.',
      )
    }
    console.log(
      'convert.mjs: request resolved to ' +
        selected.map((h) => `#${h.rank} ${h.id} ${h.function}`).join(', '),
    )
    if (dryRun) {
      const byId = new Map(current.map((h) => [h.id, h]))
      for (const h of selected) {
        const full = byId.get(h.id) || {}
        const rank = h.rank ?? full.last_rank ?? '?'
        const target = h.target ?? full.target ?? 'unknown'
        const fn = h.function ?? full.function ?? 'unknown'
        const location = full.file
          ? `${full.file}${full.line ? `:${full.line}` : ''}`
          : 'unresolved (use code_search)'
        const status = h.status || full.status || 'open'
        console.log(
          `convert.mjs: dry run: selected #${rank} ${h.id} ${fn} in ${target} at ${location} (${status})`,
        )
      }
      console.log('convert.mjs: dry run: no API call and no files changed.')
      return
    }
  } else {
    console.log('convert.mjs: natural-language request; the agent will choose from the open hotspots.')
    if (dryRun) {
      for (const h of openCurrent) {
        const location = h.file
          ? `${h.file}${h.line ? `:${h.line}` : ''}`
          : 'unresolved (use code_search)'
        console.log(
          `convert.mjs: dry run: open hotspot #${h.last_rank} ${h.id} ${h.function} in ${h.target} at ${location} (${h.status || 'open'})`,
        )
      }
      console.log('convert.mjs: dry run: no API call and no files changed.')
      return
    }
  }
  const allowedIds = selected.length > 0 ? new Set(selected.map((h) => h.id)) : validIds

  mkdirSync(outDir, { recursive: true })
  for (const stale of [convertedPath, eventsPath, outputPath, summaryPath, resultPath]) {
    rmSync(stale, { force: true })
  }

  let sdk
  try {
    sdk = await import('@codebuff/sdk')
  } catch (error) {
    fail(
      'Cannot load @codebuff/sdk. Install the conversion dependencies with ' +
        `npm ci --prefix .agent/ci --omit=dev --no-audit --no-fund: ${error.message}`,
    )
  }
  let loaded
  try {
    loaded = await sdk.loadLocalAgents({ agentsPath: path.join(agentDir, 'agents'), validate: true, verbose: true })
  } catch (error) {
    fail(`Cannot load the custom agent from .agent/agents: ${error.message}`)
  }
  if (Array.isArray(loaded.validationErrors) && loaded.validationErrors.length > 0) {
    fail(
      'Custom agent validation failed: ' +
        loaded.validationErrors.map((e) => `${e.agentId}: ${e.message}`).join('; '),
    )
  }
  const loadedAgents = Object.values(loaded.agents || {})
  const found = loadedAgents.find((a) => a.id === agentId)
  if (!found) {
    fail(`Agent '${agentId}' was not found in .agent/agents. Loaded: ${loadedAgents.map((a) => a.id).join(', ') || 'none'}`)
  }
  const model = (process.env.FREEBUFF_MODEL || '').trim() || found.model
  const agentDefinition = { ...found, model }
  const agentDefinitions = loadedAgents.map((a) => (a.id === agentId ? agentDefinition : a))
  const maxAgentSteps = Number.parseInt(process.env.FREEBUFF_MAX_STEPS || '80', 10)
  if (!Number.isFinite(maxAgentSteps) || maxAgentSteps < 1 || maxAgentSteps > 500) {
    fail('FREEBUFF_MAX_STEPS must be an integer between 1 and 500.')
  }

  const hotspotLines = openCurrent
    .map((h) => {
      const loc = h.file ? `${h.file}${h.line ? `:${h.line}` : ''}` : 'unresolved (use code_search)'
      return (
        `#${h.last_rank} id=${h.id} target=${h.target} function=${h.function} ` +
        `location=${loc} self_seconds=${h.self_seconds} percent=${h.percent}% status=${h.status}`
      )
    })
    .join('\n')
  const selectedText =
    selected.length > 0
      ? JSON.stringify(selected, null, 2)
      : '(No selector matched exactly. Treat the request as natural language and choose the best matching hotspot(s) from the latest-run list below.)'

  const prompt = `A Rust conversion request was triggered from CI/CD for this repository.

USER REQUEST
${request}

HOTSPOTS RESOLVED FROM THE REQUEST
${selectedText}

OPEN LATEST-RUN HOTSPOTS (ranked by self time)
${hotspotLines}

INSTRUCTIONS FOR THIS RUN
1. Read .agent/README.md, .agent/config.json and .agent/state/hotspots.json before editing. Follow the repository's own instructions (AGENTS.md, CLAUDE.md, README) when they do not conflict with this task.
2. Convert only the open hotspot(s) selected for this request. Do not add extra hotspots. If the request is natural language, choose only from the OPEN list above and explain briefly which hotspot(s) you chose and why.
3. Preserve behaviour, public API and the C ABI. Keep the existing C/C++/Objective-C/Objective-C++ build and tests working. Use the smallest Rust FFI boundary that is safe. Do not refactor unrelated code.
4. Verify with focused equivalence tests and the existing test suite. Then run:
   python3 .agent/scripts/bench.py run --repo-root .
   The benchmark must still build and run. Compare the converted hotspot's self time with the baseline. CI reruns the test commands you list and fails if any command fails.
5. If the conversion cannot be completed correctly, revert your product source edits and report the blocker. Do not claim a conversion that did not pass.
6. On verified success, write .agent/out/converted.json with this exact shape:
   {"hotspot_ids": ["<id>"], "summary": "one paragraph", "tests": ["command that passed"], "benchmark": "short before/after result"}
   List only the selected open hotspot IDs that were converted and verified. Include at least one real test command in "tests"; CI runs every command again and fails if any command fails or the list is empty. Do not write other files under .agent/out.
7. Do not edit .agent scripts, CI helpers, agents, workflows, setup files, or .agent/state manually. You may update .agent/config.json only to wire the Rust build: keep top-level settings, target names and count, and run/workload fields unchanged. If the baseline used auto-discovered targets, you may replace them with explicit targets only when the names, count, language and workload settings stay the same and the change only adds build wiring. Do not commit, push, open a pull request, or touch secrets. The CI workflow does that after your run.

Finish with a short report of what changed, tests and benchmark results, and any remaining risk.`

  const client = new sdk.CodebuffClient({ apiKey, cwd: root })
  let eventCount = 0
  const handleEvent = (event) => {
    eventCount += 1
    try {
      appendFileSync(eventsPath, JSON.stringify(eventRecord(event)) + '\n')
    } catch {
      // Event tracing must never break the run.
    }
    if (event?.type === 'error') {
      const message = typeof event.message === 'string' ? event.message : 'agent event reported an error'
      console.error(`[freebuff] ${message.slice(0, 1000)}`)
    }
  }

  console.log(`convert.mjs: starting Freebuff agent '${agentId}' with model '${model}'`)
  let runState
  try {
    runState = await client.run({
      agent: agentId,
      prompt,
      agentDefinitions,
      maxAgentSteps,
      handleEvent,
    })
  } catch (error) {
    fail(`Freebuff run failed: ${error?.message || String(error)}`)
  }
  if (!runState || runState.output?.type === 'error') {
    fail(
      `Freebuff agent failed: ${runState?.output?.message || 'unknown error'} ` +
        `(events: ${eventCount}, trace: .agent/out/agent-events.jsonl)`,
    )
  }
  const agentText = extractText(runState.output)
  writeFileSync(outputPath, agentText + '\n', 'utf8')
  console.log(`convert.mjs: agent finished (${eventCount} events); checking its changes`)

  const headAfter = runCapture('git', ['rev-parse', 'HEAD'], root)
  if (headAfter.error || headAfter.status !== 0) {
    fail(`Cannot read git HEAD after the agent: ${commandError(headAfter)}`)
  }
  if (headAfter.stdout.trim() !== baseSha) {
    fail(
      'The agent created or changed git commits during the run. Revert those commits and run the ' +
        'request again. No hotspots were marked converted.',
    )
  }

  // The agent may run bench.py while checking its work, and untrusted edits
  // could also touch the registry. Always restore the baseline state before
  // the trusted benchmark checks and marks the result.
  for (const rel of savedStateFiles) {
    const dest = path.join(root, rel)
    mkdirSync(path.dirname(dest), { recursive: true })
    copyFileSync(path.join(stateSnapshot, rel), dest)
  }

  const alteredProtected = protectedFiles.filter((rel) => {
    const current = path.join(root, rel)
    if (!existsSync(current)) return true
    try {
      return !readFileSync(current).equals(readFileSync(path.join(protectedSnapshot, rel)))
    } catch {
      return true
    }
  })
  const allChangedFiles = listChangedFiles(root)
  const protectedChanges = [
    ...new Set([...alteredProtected, ...allChangedFiles.filter(isProtectedAutomationFile)]),
  ]
  if (protectedChanges.length > 0) {
    fail(
      'The agent changed agent or workflow files that must stay untouched: ' +
        protectedChanges.join(', ') +
        '. Revert those changes and run the request again. No hotspots were marked converted.',
    )
  }
  validateConfigBoundary(baselineConfig, configPath, state?.last_run?.targets)
  const changedFiles = allChangedFiles.filter(
    (file) => !file.startsWith('.agent/') || file === '.agent/config.json',
  )
  if (changedFiles.length === 0) {
    fail('The agent finished but did not change any product or build files. Nothing was marked converted.')
  }
  const rustChanges = changedFiles.filter(
    (file) => file.endsWith('.rs') || path.basename(file) === 'Cargo.toml',
  )
  if (rustChanges.length === 0) {
    fail(
      'The agent finished but did not add or change any Rust source (.rs) or Cargo.toml. ' +
        'Nothing was marked converted.',
    )
  }

  console.log('convert.mjs: validating with a fresh benchmark')
  const bench = runCapture(python, [trustedBench, 'run', '--repo-root', root], root)
  if (bench.stdout) process.stdout.write(bench.stdout)
  if (bench.stderr) process.stderr.write(bench.stderr)
  if (bench.error) fail(`Could not run the benchmark after the agent: ${bench.error.message}`)
  if (bench.status !== 0) {
    fail(
      'The benchmark failed after the agent finished. The conversion was not marked as converted ' +
        'and no pull request should be opened. Fix the build or rerun the request.',
    )
  }

  const alteredProtectedAfterBench = protectedFiles.filter((rel) => {
    const current = path.join(root, rel)
    if (!existsSync(current)) return true
    try {
      return !readFileSync(current).equals(readFileSync(path.join(protectedSnapshot, rel)))
    } catch {
      return true
    }
  })
  const benchmarkOutputFiles = new Set(['.agent/state/hotspots.json', '.agent/state/HOTSPOTS.md'])
  const benchmarkOutputPrefixes = ['.agent/build/', '.agent/out/', '.agent/download/']
  const automationChangesAfterBench = listChangedFiles(root).filter((file) => {
    if (!isProtectedAutomationFile(file)) return false
    if (benchmarkOutputFiles.has(file)) return false
    if (benchmarkOutputPrefixes.some((prefix) => file.startsWith(prefix))) return false
    return true
  })
  const protectedAfterBench = [...new Set([...alteredProtectedAfterBench, ...automationChangesAfterBench])]
  if (protectedAfterBench.length > 0) {
    fail(
      'The verification benchmark changed agent or workflow files that must stay untouched: ' +
        protectedAfterBench.join(', ') +
        '. No hotspots were marked converted.',
    )
  }
  validateConfigBoundary(baselineConfig, configPath, state?.last_run?.targets)
  const headAfterBench = runCapture('git', ['rev-parse', 'HEAD'], root)
  if (headAfterBench.error || headAfterBench.status !== 0) {
    fail(`Cannot read git HEAD after the verification benchmark: ${commandError(headAfterBench)}`)
  }
  if (headAfterBench.stdout.trim() !== baseSha) {
    fail(
      'The verification benchmark created or changed git commits during the run. No hotspots were marked converted.',
    )
  }

  let afterState
  try {
    afterState = JSON.parse(readFileSync(statePath, 'utf8'))
  } catch (error) {
    fail(`Cannot read .agent/state/hotspots.json after the benchmark: ${error.message}`)
  }
  const lastRun = afterState?.last_run
  const runTargets = Array.isArray(lastRun?.targets) ? lastRun.targets : []
  if (runTargets.length === 0) {
    fail('The benchmark after the agent did not run any target. Nothing was marked converted.')
  }
  const unfinished = runTargets.filter((t) => t?.status !== 'ok')
  if (unfinished.length > 0) {
    fail(
      'Every benchmark target must build and run after a conversion. Failed or skipped target(s): ' +
        unfinished
          .map((t) => `${t?.name || 'unknown'} (${t?.status || 'unknown'}: ${t?.message || 'no detail'})`)
          .join('; ') +
        '. Nothing was marked converted.',
    )
  }
  const okTargets = new Set(runTargets.map((t) => t.name))
  const baselineTargets = (Array.isArray(state?.last_run?.targets) ? state.last_run.targets : [])
    .filter((t) => t?.status === 'ok' && typeof t?.name === 'string')
    .map((t) => t.name)
  const missingBaseline = baselineTargets.filter((name) => !okTargets.has(name))
  if (missingBaseline.length > 0) {
    fail(
      'The benchmark after the agent did not run all baseline targets: ' +
        missingBaseline.join(', ') +
        '. Keep target names in .agent/config.json and run the request again. Nothing was marked converted.',
    )
  }

  const { data: convertedData, ids, tests } = parseConvertedFile(convertedPath, allowedIds)
  if (selected.length > 0) {
    const selectedIds = new Set(selected.map((h) => h.id))
    const missing = [...selectedIds].filter((id) => !ids.includes(id))
    if (missing.length > 0) {
      fail(
        'The conversion did not cover every selected hotspot. Missing: ' +
          missing.join(', ') +
          '. Selected: ' +
          [...selectedIds].join(', ') +
          '. Reported: ' +
          ids.join(', ') +
          '.',
      )
    }
  }

  const byId = new Map(current.map((h) => [h.id, h]))
  const inactiveTargets = ids
    .map((id) => byId.get(id)?.target)
    .filter((target) => target && !okTargets.has(target))
  if (inactiveTargets.length > 0) {
    fail(
      'The converted hotspot target(s) did not run successfully in the verification benchmark: ' +
        [...new Set(inactiveTargets)].join(', '),
    )
  }

  const filesBeforeTests = snapshotRepoFiles(root)
  runTestCommands(tests, root)
  const filesChangedByTests = snapshotChanges(filesBeforeTests, snapshotRepoFiles(root))
  if (filesChangedByTests.length > 0) {
    fail(
      'Test commands changed repository files after the verification benchmark: ' +
        filesChangedByTests.join(', ') +
        '. Tests must not modify tracked or untracked repository files. No hotspots were marked converted.',
    )
  }
  const headAfterTests = runCapture('git', ['rev-parse', 'HEAD'], root)
  if (headAfterTests.error || headAfterTests.status !== 0) {
    fail(`Cannot read git HEAD after the test commands: ${commandError(headAfterTests)}`)
  }
  if (headAfterTests.stdout.trim() !== baseSha) {
    fail(
      'Test commands created or changed git commits during the run. No hotspots were marked converted.',
    )
  }

  const note = `Converted by Freebuff on request: ${request}`.replace(/\s+/g, ' ').slice(0, 500)
  const markArgs = [
    trustedBench,
    'mark',
    '--repo-root',
    root,
    '--status',
    'converted',
    '--note',
    note,
  ]
  for (const id of ids) markArgs.push('--id', id)
  const mark = runCapture(python, markArgs, root)
  if (mark.error) fail(`Could not mark hotspots converted: ${mark.error.message}`)
  if (mark.status !== 0) fail(`Could not mark hotspots converted:\n${commandError(mark)}`)

  let markedState
  try {
    markedState = JSON.parse(readFileSync(statePath, 'utf8'))
  } catch (error) {
    fail(`Cannot read .agent/state/hotspots.json after marking: ${error.message}`)
  }
  const tracked = new Map(
    (Array.isArray(markedState?.hotspots) ? markedState.hotspots : []).map((h) => [h?.id, h]),
  )
  const notMarked = ids.filter((id) => tracked.get(id)?.status !== 'converted')
  if (notMarked.length > 0) {
    fail('The registry did not record these hotspots as converted: ' + notMarked.join(', '))
  }

  const convertedLines = ids
    .map((id) => {
      const h = byId.get(id)
      return `- ${h ? `#${h.last_rank} ` : ''}\`${id}\` \`${h?.function || 'unknown'}\` in \`${h?.target || 'unknown'}\``
    })
    .join('\n')
  const changedLines = changedFiles.map((file) => `- \`${file}\``).join('\n')
  const conversionSummary =
    typeof convertedData.summary === 'string' && convertedData.summary.trim()
      ? `## Conversion summary\n\n${convertedData.summary.trim()}\n\n`
      : ''
  const markdown = `# Convert slow code to Rust

- Request: ${request}
- Agent: \`${agentId}\` on model \`${model}\`
- Converted hotspots:
${convertedLines}

## Changed files

${changedLines}

${conversionSummary}## Tests run

${tests.map((command) => `- \`${command}\``).join('\n')}

## Agent report

${agentText.trim()}

## Benchmark after conversion

${markdownSection(bench.stdout, '## Slowest functions in this run') || 'The benchmark passed. See the workflow logs for the full report.'}
`
  writeFileSync(summaryPath, markdown, 'utf8')
  writeFileSync(
    resultPath,
    JSON.stringify(
      {
        request,
        agent_id: agentId,
        model,
        hotspot_ids: ids,
        changed_files: changedFiles,
        agent_summary: typeof convertedData.summary === 'string' ? convertedData.summary : '',
        agent_tests: tests,
        agent_benchmark: typeof convertedData.benchmark === 'string' ? convertedData.benchmark : '',
        benchmark_passed: true,
      },
      null,
      2,
    ) + '\n',
    'utf8',
  )
  console.log(`convert.mjs: verified and marked converted: ${ids.join(', ')}`)
  console.log(`convert.mjs: summary written to ${path.relative(root, summaryPath)}`)
}

main().catch((error) => {
  console.error(`convert.mjs: unexpected error: ${error?.stack || error}`)
  process.exit(1)
})
