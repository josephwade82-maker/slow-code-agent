#!/usr/bin/env node
/**
 * Open a pull request on GitHub or Forgejo after the conversion branch has
 * been committed and pushed. Uses only Node's built-in fetch.
 *
 * Required environment:
 *   TOKEN             API token with pull-request write access
 *   REPOSITORY        owner/repo (GITHUB_REPOSITORY is used as a fallback)
 *
 * Provider:
 *   --provider github  uses GITHUB_API_URL (default https://api.github.com)
 *   --provider forgejo uses FORGEJO_API_URL (falls back to GITHUB_API_URL)
 */

import { existsSync, readFileSync } from 'node:fs'
import process from 'node:process'

function parseArgs(argv) {
  const args = { _: [] }
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i]
    if (!arg.startsWith('--')) {
      args._.push(arg)
      continue
    }
    const key = arg.slice(2)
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
  console.error(`open-pr.mjs: ${message}`)
  process.exit(1)
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  const provider = String(args.provider || 'github').toLowerCase()
  if (!['github', 'forgejo'].includes(provider)) {
    fail('--provider must be github or forgejo')
  }
  const base = String(args.base || '').trim()
  const head = String(args.head || '').trim()
  const title = String(args.title || 'Convert slow code to Rust').trim()
  if (!base || !head) fail('--base and --head are required')
  if (base === head) fail('base and head branches must differ')

  const token = process.env.TOKEN || process.env.GITHUB_TOKEN || process.env.FORGEJO_TOKEN || ''
  if (!token.trim()) fail('Missing API token in TOKEN (map github.token / secrets.GITHUB_TOKEN)')
  const repository = process.env.REPOSITORY || process.env.GITHUB_REPOSITORY || process.env.FORGEJO_REPOSITORY || ''
  if (!repository.includes('/')) fail('Missing or invalid REPOSITORY (expected owner/repo)')

  let apiBase
  if (provider === 'forgejo') {
    apiBase = process.env.FORGEJO_API_URL || process.env.GITHUB_API_URL || ''
    if (!apiBase) {
      const server = (process.env.GITHUB_SERVER_URL || process.env.FORGEJO_SERVER_URL || '').replace(/\/+$/, '')
      apiBase = server ? `${server}/api/v1` : ''
    }
  } else {
    apiBase = process.env.GITHUB_API_URL || 'https://api.github.com'
  }
  apiBase = apiBase.replace(/\/+$/, '')
  if (!apiBase) fail('Cannot determine the API URL for the provider')

  if (args['body-file'] === true) fail('--body-file needs a path')
  const bodyFile = typeof args['body-file'] === 'string' ? args['body-file'] : ''
  let body = `Automated Rust conversion by the slow-code agent.\n\nRequest: ${title}`
  if (bodyFile) {
    if (!existsSync(bodyFile)) fail(`Body file not found: ${bodyFile}`)
    try {
      body = readFileSync(bodyFile, 'utf8')
    } catch (error) {
      fail(`Cannot read body file ${bodyFile}: ${error.message}`)
    }
  }
  const MAX_BODY = 60000
  if (body.length > MAX_BODY) body = body.slice(0, MAX_BODY) + '\n\n... (truncated)'

  const headers = {
    Accept: provider === 'github' ? 'application/vnd.github+json' : 'application/json',
    Authorization: provider === 'github' ? `Bearer ${token}` : `token ${token}`,
    'Content-Type': 'application/json',
    'User-Agent': 'slow-code-agent',
  }
  if (provider === 'github') headers['X-GitHub-Api-Version'] = '2022-11-28'

  const url = `${apiBase}/repos/${repository}/pulls`
  let response
  try {
    response = await fetch(url, {
      method: 'POST',
      headers,
      body: JSON.stringify({ title, head, base, body }),
    })
  } catch (error) {
    fail(`Could not reach ${url}: ${error?.message || error}`)
  }
  const raw = await response.text()
  let parsed = null
  try {
    parsed = raw ? JSON.parse(raw) : null
  } catch {
    parsed = null
  }
  if (!response.ok) {
    const detail = parsed?.message || parsed?.error || raw.slice(0, 1000)
    if (response.status === 422 && /already exists/i.test(raw)) {
      console.log(`open-pr.mjs: pull request already exists for ${head} -> ${base}; leaving it in place.`)
      return
    }
    if (/not permitted to create or approve pull requests/i.test(detail)) {
      fail(
        `Pull request creation failed (HTTP ${response.status}): ${detail}\n` +
          'Enable "Allow GitHub Actions to create and approve pull requests" in the repository ' +
          'Settings > Actions > General, or use a token that can open pull requests.',
      )
    }
    fail(`Pull request creation failed (HTTP ${response.status}): ${detail}`)
  }
  const htmlUrl = parsed?.html_url || parsed?.url || '(no URL returned)'
  console.log(`open-pr.mjs: opened pull request ${htmlUrl}`)
  if (process.env.GITHUB_STEP_SUMMARY && htmlUrl.startsWith('http')) {
    // Best-effort link in the job summary; ignore failures on non-GitHub runners.
    try {
      const { appendFileSync } = await import('node:fs')
      appendFileSync(process.env.GITHUB_STEP_SUMMARY, `\nPull request: ${htmlUrl}\n`)
    } catch {
      // Ignore.
    }
  }
}

main().catch((error) => {
  console.error(`open-pr.mjs: unexpected error: ${error?.stack || error}`)
  process.exit(1)
})
