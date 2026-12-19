import test from 'node:test'
import assert from 'node:assert/strict'
import http from 'node:http'
import { spawn } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const SCRIPT = path.join(ROOT, '.agent', 'ci', 'open-pr.mjs')

async function runOpenPr(
  t,
  { args = [], env = {}, status = 201, reply = { html_url: 'https://example.test/pr/1' }, bodyFile = null } = {},
) {
  const work = mkdtempSync(path.join(tmpdir(), 'open-pr-test-'))
  t.after(() => rmSync(work, { recursive: true, force: true }))

  const finalArgs = [...args]
  if (bodyFile !== null) {
    const bodyPath = path.join(work, 'summary.md')
    writeFileSync(bodyPath, bodyFile, 'utf8')
    finalArgs.push('--body-file', bodyPath)
  }

  const requests = []
  const server = http.createServer((req, res) => {
    let raw = ''
    req.on('data', (chunk) => {
      raw += chunk
    })
    req.on('end', () => {
      let payload = null
      try {
        payload = raw ? JSON.parse(raw) : null
      } catch {
        payload = null
      }
      requests.push({
        method: req.method,
        url: req.url,
        authorization: req.headers.authorization || '',
        payload,
      })
      res.writeHead(status, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify(reply))
    })
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  t.after(() => server.close())

  const apiBase = `http://127.0.0.1:${server.address().port}`
  const child = spawn(process.execPath, [SCRIPT, ...finalArgs], {
    cwd: work,
    env: {
      ...process.env,
      TOKEN: 'test-token',
      GITHUB_TOKEN: '',
      FORGEJO_TOKEN: '',
      REPOSITORY: 'owner/repo',
      GITHUB_REPOSITORY: '',
      FORGEJO_REPOSITORY: '',
      GITHUB_API_URL: apiBase,
      FORGEJO_API_URL: apiBase,
      GITHUB_STEP_SUMMARY: '',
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

test('opens a GitHub pull request with the body file', async (t) => {
  const result = await runOpenPr(t, {
    args: [
      '--provider',
      'github',
      '--base',
      'main',
      '--head',
      'agent/rust-convert-1',
      '--title',
      'Convert slow code to Rust: top',
    ],
    bodyFile: '# Conversion summary\n\nTests passed.\n',
  })

  assert.equal(result.code, 0, result.stderr)
  assert.equal(result.requests.length, 1)
  const request = result.requests[0]
  assert.equal(request.method, 'POST')
  assert.equal(request.url, '/repos/owner/repo/pulls')
  assert.equal(request.authorization, 'Bearer test-token')
  assert.deepEqual(request.payload, {
    title: 'Convert slow code to Rust: top',
    head: 'agent/rust-convert-1',
    base: 'main',
    body: '# Conversion summary\n\nTests passed.\n',
  })
  assert.match(result.stdout, /opened pull request https:\/\/example\.test\/pr\/1/)
})

test('opens a Forgejo pull request with the default body when no body file is given', async (t) => {
  const result = await runOpenPr(t, {
    args: ['--provider', 'forgejo', '--base', 'main', '--head', 'agent/rust-convert-1', '--title', 'Convert slow code'],
    reply: { url: 'https://forgejo.test/owner/repo/pulls/3' },
  })

  assert.equal(result.code, 0, result.stderr)
  assert.equal(result.requests.length, 1)
  const request = result.requests[0]
  assert.equal(request.url, '/repos/owner/repo/pulls')
  assert.equal(request.authorization, 'token test-token')
  assert.equal(request.payload.title, 'Convert slow code')
  assert.equal(request.payload.head, 'agent/rust-convert-1')
  assert.equal(request.payload.base, 'main')
  assert.match(request.payload.body, /Automated Rust conversion by the slow-code agent\./)
  assert.match(request.payload.body, /Request: Convert slow code/)
  assert.match(result.stdout, /opened pull request https:\/\/forgejo\.test\/owner\/repo\/pulls\/3/)
})

test('treats a GitHub 422 response for an existing pull request as success', async (t) => {
  const result = await runOpenPr(t, {
    args: ['--provider', 'github', '--base', 'main', '--head', 'agent/rust-convert-1', '--title', 'Convert slow code'],
    status: 422,
    reply: {
      message: 'Validation Failed',
      errors: [
        {
          resource: 'PullRequest',
          code: 'custom',
          field: 'head',
          message: 'A pull request already exists for owner:agent/rust-convert-1.',
        },
      ],
    },
  })

  assert.equal(result.code, 0, result.stderr)
  assert.equal(result.requests.length, 1)
  assert.match(result.stdout, /pull request already exists for agent\/rust-convert-1 -> main/)
})

test('prints the permission hint when GitHub blocks pull request creation', async (t) => {
  const result = await runOpenPr(t, {
    args: ['--provider', 'github', '--base', 'main', '--head', 'agent/rust-convert-1', '--title', 'Convert slow code'],
    status: 403,
    reply: { message: 'GitHub Actions is not permitted to create or approve pull requests.' },
  })

  assert.equal(result.code, 1)
  assert.match(result.stderr, /Pull request creation failed \(HTTP 403\)/)
  assert.match(result.stderr, /Allow GitHub Actions to create and approve pull requests/)
  assert.equal(result.requests.length, 1)
})

test('fails before calling the API when arguments or the token are missing', async (t) => {
  const missingBranch = await runOpenPr(t, {
    args: ['--provider', 'github', '--base', 'main'],
  })
  assert.equal(missingBranch.code, 1)
  assert.match(missingBranch.stderr, /--base and --head are required/)
  assert.deepEqual(missingBranch.requests, [])

  const missingToken = await runOpenPr(t, {
    args: ['--provider', 'github', '--base', 'main', '--head', 'agent/rust-convert-1'],
    env: { TOKEN: '' },
  })
  assert.equal(missingToken.code, 1)
  assert.match(missingToken.stderr, /Missing API token/)
  assert.deepEqual(missingToken.requests, [])
})
