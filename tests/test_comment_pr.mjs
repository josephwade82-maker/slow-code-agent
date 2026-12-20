import test from 'node:test'
import assert from 'node:assert/strict'
import http from 'node:http'
import { spawn, spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const SCRIPT = path.join(ROOT, '.agent', 'ci', 'comment-pr.mjs')
const SANITIZER = path.join(ROOT, '.agent', 'ci', 'sanitize-markdown.mjs')
const MARKER = '<!-- slow-code-agent:hotspots -->'

function buildReport({ rowCount = 5, newHotspots = '', regressions = [], gate = '', notes = '' } = {}) {
  const rows = Array.from({ length: rowCount }, (_, index) => {
    const rank = index + 1
    return (
      `| ${rank} | \`id${rank}\` | \`bench\` | \`func_rank_${rank}\` | \`bench.c:${rank}\` ` +
      '| 0.100 | 10.00% | 1 | new | open |'
    )
  }).join('\n')
  const sections = [
    '# Slow-code hotspots',
    '',
    '- Run: `run1` (ok) at 2026-01-01T00:00:00Z',
    '- Commit: `abc` on `main`',
    '- Total sampled self time: **1.00 s** across 1 target(s)',
    `- Tracked hotspots: **${rowCount}** total, **${rowCount}** seen in this run`,
    '',
    '## Slowest functions in this run',
    '',
    '| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |',
    '| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |',
    rows,
    '',
  ]
  if (newHotspots) sections.push(`New hotspots: ${newHotspots}`, '')
  if (regressions.length > 0) sections.push(...regressions, '')
  if (gate) sections.push(gate, '')
  sections.push('## Targets', '', '| Target | Status |', '| --- | --- |', '| `bench` | ok |', '')
  if (notes) sections.push('## Notes', '', notes, '')
  return sections.join('\n')
}

async function runComment(t, { report, config = {}, env = {}, args = [], existingComments = [], getStatus = 200 }) {
  const work = mkdtempSync(path.join(tmpdir(), 'comment-pr-test-'))
  t.after(() => rmSync(work, { recursive: true, force: true }))
  const reportPath = path.join(work, 'HOTSPOTS.md')
  const configPath = path.join(work, 'config.json')
  if (report !== null) writeFileSync(reportPath, report)
  writeFileSync(configPath, JSON.stringify(config))

  const requests = []
  const server = http.createServer((req, res) => {
    if (req.method === 'GET') {
      res.writeHead(getStatus, { 'Content-Type': 'application/json' })
      if (getStatus === 200) {
        res.end(JSON.stringify(existingComments))
      } else {
        res.end(JSON.stringify({ message: 'Resource not accessible by integration' }))
      }
      return
    }
    let raw = ''
    req.on('data', (chunk) => {
      raw += chunk
    })
    req.on('end', () => {
      const payload = raw ? JSON.parse(raw) : {}
      requests.push({ method: req.method, url: req.url, payload })
      res.writeHead(req.method === 'POST' ? 201 : 200, { 'Content-Type': 'application/json' })
      res.end(
        JSON.stringify({
          id: req.method === 'POST' ? 99 : 42,
          html_url: 'http://example.test/comment',
        }),
      )
    })
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  t.after(() => server.close())

  const child = spawn(process.execPath, [SCRIPT, ...args], {
    cwd: work,
    env: {
      ...process.env,
      TOKEN: 'test-token',
      REPOSITORY: 'owner/repo',
      PR_NUMBER: '1',
      REPORT: reportPath,
      CONFIG: configPath,
      GITHUB_STEP_SUMMARY: '',
      GITHUB_API_URL: `http://127.0.0.1:${server.address().port}`,
      ...env,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  let stdout = ''
  let stderr = ''
  child.stdout.on('data', (chunk) => {
    stdout += chunk
  })
  child.stderr.on('data', (chunk) => {
    stderr += chunk
  })
  const code = await new Promise((resolve) => child.on('close', resolve))
  return { code, stdout, stderr, requests }
}

test('creates a sticky comment when none exists', async (t) => {
  const result = await runComment(t, {
    report: buildReport({ rowCount: 4 }),
    config: { pr_comment_mode: 'full' },
  })
  assert.equal(result.code, 0, result.stderr)
  assert.deepEqual(
    result.requests.map((request) => request.method),
    ['POST'],
  )
  const created = result.requests[0]
  assert.match(created.url, /\/repos\/owner\/repo\/issues\/1\/comments$/)
  assert.ok(created.payload.body.startsWith(MARKER))
  assert.match(created.payload.body, /func_rank_4/)
  assert.match(result.stdout, /created sticky hotspot comment on PR #1/)
})

test('updates the existing sticky comment instead of adding another', async (t) => {
  const result = await runComment(t, {
    report: buildReport({ rowCount: 3 }),
    config: { pr_comment_mode: 'full' },
    existingComments: [
      { id: 7, body: 'another comment' },
      { id: 42, body: `${MARKER}\nold hotspot table` },
    ],
  })
  assert.equal(result.code, 0, result.stderr)
  assert.deepEqual(
    result.requests.map((request) => request.method),
    ['PATCH'],
  )
  const updated = result.requests[0]
  assert.match(updated.url, /\/repos\/owner\/repo\/issues\/comments\/42$/)
  assert.ok(updated.payload.body.startsWith(MARKER))
  assert.match(updated.payload.body, /func_rank_3/)
  assert.ok(!updated.payload.body.includes('old hotspot table'))
  assert.match(result.stdout, /updated sticky hotspot comment on PR #1/)
})

test('compact mode shows new hotspots, regressions and the top N rows only', async (t) => {
  const report = buildReport({
    rowCount: 12,
    newHotspots: '`id1`, `id2`',
    regressions: [
      '- Regression: `func_rank_1` (`id1`) is +40.0% versus the previous seen run.',
      '- Regression: `func_rank_2` (`id2`) is +25.0% versus the previous seen run.',
    ],
    gate: '## Regression gate\n\n**FAILED**: The regression gate is on.',
    notes: '- Warning: hidden in compact mode',
  })
  const result = await runComment(t, {
    report,
    config: { pr_comment_mode: 'compact', pr_comment_top_n: 3 },
  })
  assert.equal(result.code, 0, result.stderr)
  const body = result.requests[0].payload.body
  for (const text of [
    '## Slow-code hotspots (compact)',
    '### New hotspots',
    'New hotspots: `id1`, `id2`',
    '### Regressions',
    '- Regression: `func_rank_1`',
    '### Top 3 slowest rows',
    'func_rank_3',
    '_Showing the top 3 of 12 rows. See the full report for the complete table._',
    '## Regression gate',
    '**FAILED**',
    'Full report: `.agent/state/HOTSPOTS.md`.',
  ]) {
    assert.ok(body.includes(text), `missing ${text}\n${body}`)
  }
  for (const text of ['func_rank_4', 'func_rank_12', '## Targets', '## Notes', '- Run:']) {
    assert.ok(!body.includes(text), `unexpected ${text}\n${body}`)
  }
})

test('COMMENT_MODE and COMMENT_TOP_N override compact settings from config', async (t) => {
  const result = await runComment(t, {
    report: buildReport({ rowCount: 5, notes: '- Warning: hidden in compact mode' }),
    config: { pr_comment_mode: 'full', pr_comment_top_n: 10 },
    env: { COMMENT_MODE: 'compact', COMMENT_TOP_N: '2' },
  })
  assert.equal(result.code, 0, result.stderr)
  const body = result.requests[0].payload.body
  for (const text of [
    '## Slow-code hotspots (compact)',
    '### Top 2 slowest rows',
    'func_rank_2',
    '_Showing the top 2 of 5 rows. See the full report for the complete table._',
  ]) {
    assert.ok(body.includes(text), `missing ${text}\n${body}`)
  }
  for (const text of ['func_rank_3', '## Notes', '- Warning:', '## Targets']) {
    assert.ok(!body.includes(text), `unexpected ${text}\n${body}`)
  }
})

test('--mode and --top override config and environment settings', async (t) => {
  const result = await runComment(t, {
    report: buildReport({ rowCount: 6, notes: '- Warning: hidden in compact mode' }),
    config: { pr_comment_mode: 'full', pr_comment_top_n: 9 },
    env: { COMMENT_MODE: 'full', COMMENT_TOP_N: '8' },
    args: ['--mode', 'compact', '--top', '4'],
  })
  assert.equal(result.code, 0, result.stderr)
  const body = result.requests[0].payload.body
  for (const text of [
    '## Slow-code hotspots (compact)',
    '### Top 4 slowest rows',
    'func_rank_4',
    '_Showing the top 4 of 6 rows. See the full report for the complete table._',
  ]) {
    assert.ok(body.includes(text), `missing ${text}\n${body}`)
  }
  for (const text of ['func_rank_5', '## Notes', '- Warning:', '## Targets']) {
    assert.ok(!body.includes(text), `unexpected ${text}\n${body}`)
  }
})

test('compact mode shows all rows without a hidden-row note when rows fit', async (t) => {
  const result = await runComment(t, {
    report: buildReport({ rowCount: 3 }),
    config: { pr_comment_mode: 'compact', pr_comment_top_n: 10 },
  })
  assert.equal(result.code, 0, result.stderr)
  const body = result.requests[0].payload.body
  for (const text of [
    '### Top 3 slowest rows',
    'func_rank_3',
    '_Showing all 3 rows. See the full report for targets and notes._',
  ]) {
    assert.ok(body.includes(text), `missing ${text}\n${body}`)
  }
  assert.ok(!body.includes('Showing the top'), body)
})

test('rejects an unknown compact comment mode with a clear failure', async (t) => {
  const result = await runComment(t, {
    report: buildReport({ rowCount: 3 }),
    config: { pr_comment_mode: 'brief' },
  })
  assert.equal(result.code, 1)
  assert.match(
    result.stderr,
    /pr_comment_mode must be 'full' or 'compact', got 'brief'\./,
  )
  assert.deepEqual(result.requests, [])
})

test('rejects a non-positive compact row limit with a clear failure', async (t) => {
  for (const value of [0, -2, 'many']) {
    const result = await runComment(t, {
      report: buildReport({ rowCount: 3 }),
      config: { pr_comment_mode: 'compact', pr_comment_top_n: value },
    })
    assert.equal(result.code, 1, `value ${value}: ${result.stderr}`)
    assert.match(
      result.stderr,
      new RegExp(`pr_comment_top_n must be a positive integer, got '${value}'\\.`),
    )
    assert.deepEqual(result.requests, [], `value ${value}`)
  }
})

test('--preview prints a compact comment from config without calling the API', async (t) => {
  const result = await runComment(t, {
    report: buildReport({
      rowCount: 12,
      newHotspots: '`id1`, `id2`',
      regressions: ['- Regression: `func_rank_1` (`id1`) is +40.0% versus the previous seen run.'],
      notes: '- Warning: hidden in compact mode',
    }),
    config: { pr_comment_mode: 'compact', pr_comment_top_n: 3 },
    args: ['--preview'],
    env: { TOKEN: '', REPOSITORY: '', PR_NUMBER: '' },
  })
  assert.equal(result.code, 0, result.stderr)
  assert.deepEqual(result.requests, [])
  for (const text of [
    MARKER,
    '## Slow-code hotspots (compact)',
    'New hotspots: `id1`, `id2`',
    '- Regression: `func_rank_1`',
    '### Top 3 slowest rows',
    'func_rank_3',
    '_Showing the top 3 of 12 rows. See the full report for the complete table._',
    'Full report: `.agent/state/HOTSPOTS.md`.',
  ]) {
    assert.ok(result.stdout.includes(text), `missing ${text}\n${result.stdout}`)
  }
  for (const text of ['func_rank_4', 'func_rank_12', '## Notes', '- Warning:']) {
    assert.ok(!result.stdout.includes(text), `unexpected ${text}\n${result.stdout}`)
  }
  assert.ok(!result.stdout.includes('created sticky'), result.stdout)
})

test('--preview honors COMMENT_MODE and COMMENT_TOP_N environment overrides', async (t) => {
  const result = await runComment(t, {
    report: buildReport({ rowCount: 5, notes: '- Warning: hidden in compact mode' }),
    config: { pr_comment_mode: 'full', pr_comment_top_n: 10 },
    env: { COMMENT_MODE: 'compact', COMMENT_TOP_N: '2' },
    args: ['--preview'],
  })
  assert.equal(result.code, 0, result.stderr)
  assert.deepEqual(result.requests, [])
  for (const text of [
    '## Slow-code hotspots (compact)',
    '### Top 2 slowest rows',
    'func_rank_2',
    '_Showing the top 2 of 5 rows. See the full report for the complete table._',
  ]) {
    assert.ok(result.stdout.includes(text), `missing ${text}\n${result.stdout}`)
  }
  for (const text of ['func_rank_3', '## Notes', '- Warning:']) {
    assert.ok(!result.stdout.includes(text), `unexpected ${text}\n${result.stdout}`)
  }
})

test('--preview honors --mode and --top command-line overrides', async (t) => {
  const result = await runComment(t, {
    report: buildReport({ rowCount: 6, notes: '- Warning: hidden in compact mode' }),
    config: { pr_comment_mode: 'full', pr_comment_top_n: 9 },
    env: { COMMENT_MODE: 'full', COMMENT_TOP_N: '8' },
    args: ['--preview', '--mode', 'compact', '--top', '4'],
  })
  assert.equal(result.code, 0, result.stderr)
  assert.deepEqual(result.requests, [])
  for (const text of [
    '## Slow-code hotspots (compact)',
    '### Top 4 slowest rows',
    'func_rank_4',
    '_Showing the top 4 of 6 rows. See the full report for the complete table._',
  ]) {
    assert.ok(result.stdout.includes(text), `missing ${text}\n${result.stdout}`)
  }
  for (const text of ['func_rank_5', '## Notes', '- Warning:']) {
    assert.ok(!result.stdout.includes(text), `unexpected ${text}\n${result.stdout}`)
  }
})

test('--preview reports a clear error for a missing report without calling the API', async (t) => {
  const result = await runComment(t, {
    report: null,
    args: ['--preview', '--mode', 'compact'],
    env: { TOKEN: '', REPOSITORY: '', PR_NUMBER: '' },
  })
  assert.equal(result.code, 1)
  assert.equal(result.stdout, '')
  assert.match(result.stderr, /Hotspot report not found:/)
  assert.ok(!result.stderr.includes('unexpected error'))
  assert.deepEqual(result.requests, [])
})

test('--preview reports a clear error for an unreadable report', async (t) => {
  const result = await runComment(t, {
    report: null,
    args: ['--preview', '--mode', 'compact'],
    env: { REPORT: tmpdir() },
  })
  assert.equal(result.code, 1)
  assert.equal(result.stdout, '')
  assert.match(result.stderr, /Cannot read hotspot report /)
  assert.ok(!result.stderr.includes('unexpected error'))
  assert.deepEqual(result.requests, [])
})

test('--preview handles empty and malformed reports without crashing', async (t) => {
  for (const report of ['', '# Slow-code hotspots\n', '# Not a report\nno table here\n']) {
    const result = await runComment(t, {
      report,
      config: { pr_comment_mode: 'compact' },
      args: ['--preview'],
      env: { TOKEN: '', REPOSITORY: '', PR_NUMBER: '' },
    })
    assert.equal(result.code, 0, result.stderr)
    assert.deepEqual(result.requests, [])
    for (const text of [
      MARKER,
      '## Slow-code hotspots',
      '_No slowest-code table was produced for this run._',
      'Full report: `.agent/state/HOTSPOTS.md`.',
    ]) {
      assert.ok(result.stdout.includes(text), `missing ${text}\n${result.stdout}`)
    }
    assert.ok(!result.stdout.includes('(compact)'), result.stdout)
  }
})

test('--preview falls back to the full report when the compact table is malformed', async (t) => {
  const malformed = [
    '# Slow-code hotspots',
    '',
    '- Run: `run1` (ok) at 2026-01-01T00:00:00Z',
    '',
    '## Slowest functions in this run',
    '',
    '| only header |',
    '| --- |',
    '',
    '## Notes',
    '',
    '- Warning: keep this note',
    '',
  ].join('\n')
  const result = await runComment(t, {
    report: malformed,
    config: { pr_comment_mode: 'compact' },
    args: ['--preview'],
    env: { TOKEN: '', REPOSITORY: '', PR_NUMBER: '' },
  })
  assert.equal(result.code, 0, result.stderr)
  assert.deepEqual(result.requests, [])
  for (const text of [
    MARKER,
    '## Slow-code hotspots',
    '- Run: `run1` (ok) at 2026-01-01T00:00:00Z',
    '## Slowest functions in this run',
    '## Notes',
    '- Warning: keep this note',
  ]) {
    assert.ok(result.stdout.includes(text), `missing ${text}\n${result.stdout}`)
  }
  assert.ok(!result.stdout.includes('(compact)'), result.stdout)
})

test('sanitizes untrusted report text in comments', async (t) => {
  const result = await runComment(t, {
    report: buildReport({
      rowCount: 1,
      notes:
        '- Warning: <img src=x onerror=alert(1)> [click](https://evil.test) [ref][evil] [x]: https://evil.test/ref www.evil.test ftp://evil.test/file https://bare.test/path @user ![pic](https://evil.test/x.png) ![refpic][evil]',
    }),
    config: { pr_comment_mode: 'full' },
  })
  assert.equal(result.code, 0, result.stderr)
  const body = result.requests[0].payload.body
  assert.ok(!body.includes('<img'))
  assert.ok(body.includes('&lt;img'))
  assert.ok(!body.includes('](https://evil.test'))
  assert.ok(!body.includes('[ref][evil]'))
  assert.ok(!body.includes('[x]: https://evil.test'))
  assert.ok(!body.includes('www.evil.test'))
  assert.ok(body.includes('www[.]evil.test'))
  assert.ok(!body.includes('ftp://evil.test'))
  assert.ok(body.includes('ftp[:]//evil.test'))
  assert.ok(body.includes('https[:]//bare.test/path'))
  assert.ok(body.includes('@\u200buser'))
})

test('sanitizes report text for job summaries', (t) => {
  const work = mkdtempSync(path.join(tmpdir(), 'summary-markdown-test-'))
  t.after(() => rmSync(work, { recursive: true, force: true }))
  const reportPath = path.join(work, 'HOTSPOTS.md')
  writeFileSync(
    reportPath,
    '# Report\n<img src=x onerror=alert(1)> [click](https://evil.test) [ref][x] [x]: https://evil.test/ref www.evil.test https://bare.test @user ![pic](https://evil.test/x.png)\n',
  )
  const result = spawnSync(process.execPath, [SANITIZER, reportPath], { encoding: 'utf8' })
  assert.equal(result.status, 0, result.stderr)
  assert.match(result.stdout, /# Report/)
  assert.ok(!result.stdout.includes('<img'))
  assert.ok(result.stdout.includes('&lt;img'))
  assert.ok(!result.stdout.includes('](https://evil.test'))
  assert.ok(!result.stdout.includes('[ref][x]'))
  assert.ok(!result.stdout.includes('[x]: https://evil.test'))
  assert.ok(!result.stdout.includes('www.evil.test'))
  assert.ok(result.stdout.includes('www[.]evil.test'))
  assert.ok(result.stdout.includes('https[:]//bare.test'))
  assert.ok(result.stdout.includes('@\u200buser'))
})

test('replaces a stale sticky comment when no fresh report exists', async (t) => {
  const result = await runComment(t, {
    report: null,
    existingComments: [{ id: 42, body: `${MARKER}\nold hotspot table` }],
    args: ['--missing-report'],
    env: { RUN_URL: 'https://example.test/run/1' },
  })
  assert.equal(result.code, 0, result.stderr)
  assert.deepEqual(
    result.requests.map((request) => request.method),
    ['PATCH'],
  )
  const updated = result.requests[0]
  assert.match(updated.url, /\/repos\/owner\/repo\/issues\/comments\/42$/)
  assert.ok(updated.payload.body.startsWith(MARKER))
  assert.match(updated.payload.body, /No fresh benchmark report was produced for this run/)
  assert.match(updated.payload.body, /\[View workflow run\]\(https:\/\/example\.test\/run\/1\)/)
  assert.ok(!updated.payload.body.includes('old hotspot table'))
})

test('soft-fail skips the comment when the token is read-only', async (t) => {
  const result = await runComment(t, {
    report: buildReport({ rowCount: 1 }),
    config: { pr_comment_mode: 'full' },
    env: { SOFT_FAIL: 'true' },
    getStatus: 403,
  })
  assert.equal(result.code, 0, result.stderr)
  assert.deepEqual(result.requests, [])
  assert.match(result.stderr, /skipped the PR comment/)
})
