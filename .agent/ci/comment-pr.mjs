#!/usr/bin/env node
/**
 * Post or update one sticky comment on a pull request with the slowest-code
 * table from .agent/state/HOTSPOTS.md.
 *
 * The comment starts with a hidden marker. Re-runs find that marker and update
 * the same comment instead of adding duplicates.
 *
 * Works with GitHub and Forgejo issue-comment APIs. Uses only Node's built-in
 * fetch. No npm install is needed.
 *
 * Environment / arguments:
 *   TOKEN             API token with pull-request (issue) comment access
 *   REPOSITORY        owner/repo (GITHUB_REPOSITORY is used as a fallback)
 *   PROVIDER          github (default) or forgejo; or --provider
 *   PR_NUMBER         pull request number; or --pr
 *   META_FILE         JSON file with {"pr_number": N}; used when PR_NUMBER is absent
 *   REPORT            path to HOTSPOTS.md (default .agent/state/HOTSPOTS.md); or --report
 *   RUN_URL           optional link to the benchmark workflow run
 *   MISSING_REPORT    true/1/yes or --missing-report: replace the comment with a no-fresh-report note
 *   SOFT_FAIL         true/1/yes: turn 401/403/404 into a warning (for read-only fork tokens)
 *   CONFIG            config file for comment settings (default .agent/config.json); or --config
 *   COMMENT_MODE      full (default) or compact; or --mode. Config: pr_comment_mode
 *   COMMENT_TOP_N     rows shown in compact mode (default 10); or --top. Config: pr_comment_top_n
 *   --preview         print the comment body to stdout without calling GitHub or Forgejo
 */

import { appendFileSync, existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { sanitizeUntrustedMarkdown } from './sanitize-markdown.mjs'

const MARKER = '<!-- slow-code-agent:hotspots -->'
const MAX_COMMENT_LENGTH = 60000

class CommentError extends Error {
  constructor(message, status = 0) {
    super(message)
    this.name = 'CommentError'
    this.status = status
  }
}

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

function envFlag(value) {
  return /^(1|true|yes|on)$/i.test(String(value || '').trim())
}

function fail(message) {
  console.error(`comment-pr.mjs: ${message}`)
  process.exit(1)
}

function parsePullRequestNumber(value) {
  const text = String(value ?? '').trim()
  if (!/^\d+$/.test(text)) return null
  const number = Number.parseInt(text, 10)
  return Number.isInteger(number) && number > 0 ? number : null
}

function resolvePullRequest(args) {
  const direct = parsePullRequestNumber(args.pr ?? process.env.PR_NUMBER)
  if (direct) return direct

  const metaFile = String(args['meta-file'] || process.env.META_FILE || '').trim()
  if (metaFile && existsSync(metaFile)) {
    try {
      const meta = JSON.parse(readFileSync(metaFile, 'utf8'))
      const fromMeta = parsePullRequestNumber(meta?.pr_number ?? meta?.number)
      if (fromMeta) return fromMeta
    } catch (error) {
      throw new CommentError(`Cannot read PR metadata file ${metaFile}: ${error.message}`)
    }
  }

  const pullRequestsJson = process.env.PULL_REQUESTS_JSON
  if (pullRequestsJson) {
    try {
      const pullRequests = JSON.parse(pullRequestsJson)
      if (Array.isArray(pullRequests) && pullRequests.length > 0) {
        const fromPayload = parsePullRequestNumber(pullRequests[0]?.number)
        if (fromPayload) return fromPayload
      }
    } catch {
      // Fall through to the error below.
    }
  }

  throw new CommentError(
    'Cannot determine the pull request number. Set PR_NUMBER, pass --pr, or provide META_FILE with {"pr_number": N}.',
  )
}

function parseSections(report) {
  const lines = report.replace(/\r\n/g, '\n').split('\n')
  const sections = []
  let current = null
  for (const line of lines) {
    if (line.startsWith('## ')) {
      if (current) sections.push(current)
      current = { heading: line.slice(3).trim(), lines: [line] }
    } else if (current) {
      current.lines.push(line)
    }
  }
  if (current) sections.push(current)
  return sections
}

function loadCommentSettings(args) {
  const configPath = path.resolve(String(args.config || process.env.CONFIG || '.agent/config.json'))
  let config = {}
  if (existsSync(configPath)) {
    try {
      config = JSON.parse(readFileSync(configPath, 'utf8'))
    } catch (error) {
      throw new CommentError(`Cannot read comment config ${configPath}: ${error.message}`)
    }
    if (!config || typeof config !== 'object' || Array.isArray(config)) {
      throw new CommentError(`${configPath}: top-level JSON value must be an object`)
    }
  }

  const rawMode = args.mode ?? process.env.COMMENT_MODE ?? config.pr_comment_mode ?? 'full'
  const mode = String(rawMode).trim().toLowerCase()
  if (!['full', 'compact'].includes(mode)) {
    throw new CommentError(`pr_comment_mode must be 'full' or 'compact', got '${rawMode}'.`)
  }

  const rawTop = args.top ?? process.env.COMMENT_TOP_N ?? config.pr_comment_top_n ?? 10
  const topText = String(rawTop).trim()
  const topN = /^\d+$/.test(topText) ? Number.parseInt(topText, 10) : Number.NaN
  if (!Number.isInteger(topN) || topN < 1) {
    throw new CommentError(`pr_comment_top_n must be a positive integer, got '${rawTop}'.`)
  }

  return { mode, topN, configPath }
}

function buildCompactParts(primary, topN) {
  const tableLines = primary.lines.map((line) => line.trim()).filter((line) => line.startsWith('|'))
  const header = tableLines.slice(0, 2)
  const rows = tableLines.slice(2)
  if (header.length < 2 || rows.length === 0) return null

  const topRows = rows.slice(0, topN)
  const newHotspots = primary.lines.map((line) => line.trim()).find((line) => line.startsWith('New hotspots:'))
  const regressions = primary.lines.map((line) => line.trim()).filter((line) => line.startsWith('- Regression:'))

  const parts = [
    '## Slow-code hotspots (compact)',
    '',
    '### New hotspots',
    '',
    newHotspots || '_No new hotspots in this run._',
    '',
    '### Regressions',
    '',
    ...(regressions.length > 0 ? regressions : ['_No regressions in this run._']),
    '',
    `### Top ${topRows.length} slowest row${topRows.length === 1 ? '' : 's'}`,
    '',
    ...[...header, ...topRows],
    '',
  ]
  if (rows.length > topRows.length) {
    parts.push(`_Showing the top ${topRows.length} of ${rows.length} rows. See the full report for the complete table._`, '')
  } else {
    parts.push(`_Showing all ${rows.length} row${rows.length === 1 ? '' : 's'}. See the full report for targets and notes._`, '')
  }
  return parts
}

function buildFooter(runUrl) {
  let footer = '_Updated automatically by the benchmark job.'
  const url = String(runUrl || '').trim()
  if (/^https?:\/\//i.test(url)) {
    footer += ` [View workflow run](${url}).`
  }
  footer += ' Full report: `.agent/state/HOTSPOTS.md`._'
  return footer
}

function buildMissingReportBody(runUrl) {
  return [
    MARKER,
    '## Slow-code hotspots',
    '',
    '_No fresh benchmark report was produced for this run. The previous hotspot table was replaced so it does not look current._',
    '',
    '---',
    '',
    buildFooter(runUrl),
  ].join('\n').trim() + '\n'
}

function buildCommentBody(report, runUrl, settings = {}) {
  const mode = settings.mode === 'compact' ? 'compact' : 'full'
  const topN = Number.isInteger(settings.topN) && settings.topN > 0 ? settings.topN : 10
  // The report can come from a pull request run. Treat its text as data so a
  // fork cannot inject HTML, images, links or mentions into a trusted comment.
  const sanitized = sanitizeUntrustedMarkdown(report)
  const lines = sanitized.replace(/\r\n/g, '\n').split('\n')
  const metadata = lines
    .filter((line) => /^- (Run|Commit|Total sampled self time|Tracked hotspots):/.test(line))
    .slice(0, 4)
  const sections = parseSections(sanitized)
  const byHeading = new Map(sections.map((section) => [section.heading, section]))

  const slowest = byHeading.get('Slowest functions in this run')
  const primary = slowest || byHeading.get('No benchmark targets yet') || byHeading.get('No samples in this run')

  const compactParts = mode === 'compact' && slowest ? buildCompactParts(slowest, topN) : null
  const parts = [MARKER]
  let notes = null
  if (compactParts) {
    parts.push(...compactParts)
  } else {
    // Use the full report layout when compact mode has no usable table.
    parts.push('## Slow-code hotspots', '')
    if (metadata.length > 0) {
      parts.push(...metadata, '')
    }
    if (primary) {
      parts.push(primary.lines.join('\n').trim(), '')
    } else {
      parts.push('_No slowest-code table was produced for this run._', '')
    }
    notes = byHeading.get('Notes')
  }
  const gate = byHeading.get('Regression gate')
  if (gate) {
    parts.push(gate.lines.join('\n').trim(), '')
  }
  if (notes) {
    parts.push(notes.lines.join('\n').trim(), '')
  }

  parts.push('---', '', buildFooter(runUrl))

  let body = parts.join('\n').replace(/\n{3,}/g, '\n\n').trim() + '\n'
  if (body.length > MAX_COMMENT_LENGTH) {
    body =
      body.slice(0, MAX_COMMENT_LENGTH - 160).trimEnd() +
      '\n\n... (comment truncated; see the workflow log for the full report.)\n'
  }
  return body
}

function resolveApi(provider, token) {
  const repository =
    process.env.REPOSITORY || process.env.GITHUB_REPOSITORY || process.env.FORGEJO_REPOSITORY || ''
  if (!repository.includes('/')) {
    throw new CommentError('Missing or invalid REPOSITORY (expected owner/repo).')
  }
  if (!token.trim()) {
    throw new CommentError('Missing API token. Set TOKEN (map github.token or secrets.GITHUB_TOKEN).')
  }

  let apiBase
  if (provider === 'forgejo') {
    apiBase = process.env.FORGEJO_API_URL || process.env.GITHUB_API_URL || ''
    if (!apiBase) {
      const server = String(process.env.GITHUB_SERVER_URL || process.env.FORGEJO_SERVER_URL || '').replace(/\/+$/, '')
      apiBase = server ? `${server}/api/v1` : ''
    }
  } else {
    apiBase = process.env.GITHUB_API_URL || 'https://api.github.com'
  }
  apiBase = apiBase.replace(/\/+$/, '')
  if (!apiBase) throw new CommentError('Cannot determine the API URL for the provider.')

  const headers = {
    Accept: provider === 'github' ? 'application/vnd.github+json' : 'application/json',
    Authorization: provider === 'github' ? `Bearer ${token}` : `token ${token}`,
    'Content-Type': 'application/json',
    'User-Agent': 'slow-code-agent',
  }
  if (provider === 'github') headers['X-GitHub-Api-Version'] = '2022-11-28'
  return { apiBase, repository, headers }
}

async function apiRequest(url, options, context) {
  let response
  try {
    response = await fetch(url, options)
  } catch (error) {
    throw new CommentError(`${context}: cannot reach ${url}: ${error?.message || error}`)
  }
  const raw = await response.text()
  let data = null
  try {
    data = raw ? JSON.parse(raw) : null
  } catch {
    data = null
  }
  if (!response.ok) {
    const detail = data?.message || data?.error || raw.slice(0, 500) || response.statusText
    throw new CommentError(`${context} failed (HTTP ${response.status}): ${detail}`, response.status)
  }
  return data
}

async function findExistingComment(api, prNumber) {
  const comments = []
  for (let page = 1; page <= 10; page += 1) {
    const url = `${api.apiBase}/repos/${api.repository}/issues/${prNumber}/comments?per_page=100&page=${page}`
    const batch = await apiRequest(url, { method: 'GET', headers: api.headers }, 'List pull request comments')
    const items = Array.isArray(batch) ? batch : []
    comments.push(...items)
    if (items.length < 100) break
  }
  return comments.find((comment) => typeof comment?.body === 'string' && comment.body.includes(MARKER)) || null
}

function softSkipMessage(error) {
  return (
    `comment-pr.mjs: warning: ${error.message}\n` +
    'comment-pr.mjs: skipped the PR comment because this token cannot write comments (read-only fork token, or comments are disabled). ' +
    'The benchmark result is still in the job summary.'
  )
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  const provider = String(args.provider || process.env.PROVIDER || 'github').toLowerCase()
  if (!['github', 'forgejo'].includes(provider)) {
    fail('--provider must be github or forgejo.')
  }
  const softFail = envFlag(args['soft-fail'] === true ? 'true' : args['soft-fail']) || envFlag(process.env.SOFT_FAIL)
  const missingReport =
    args['missing-report'] === true || envFlag(process.env.MISSING_REPORT)
  const token = process.env.TOKEN || process.env.GITHUB_TOKEN || process.env.FORGEJO_TOKEN || ''

  const preview = args.preview === true
  let api
  let prNumber
  let body
  try {
    const runUrl = args['run-url'] || process.env.RUN_URL
    if (missingReport) {
      body = buildMissingReportBody(runUrl)
    } else {
      const reportPath = path.resolve(String(args.report || process.env.REPORT || '.agent/state/HOTSPOTS.md'))
      if (!existsSync(reportPath)) {
        throw new CommentError(`Hotspot report not found: ${reportPath}`)
      }
      let report
      try {
        report = readFileSync(reportPath, 'utf8')
      } catch (error) {
        throw new CommentError(`Cannot read hotspot report ${reportPath}: ${error.message}`)
      }
      const settings = loadCommentSettings(args)
      body = buildCommentBody(report, runUrl, settings)
    }
    if (preview) {
      process.stdout.write(body)
      return
    }
    api = resolveApi(provider, token)
    prNumber = resolvePullRequest(args)
  } catch (error) {
    if (error instanceof CommentError) fail(error.message)
    throw error
  }

  try {
    const existing = await findExistingComment(api, prNumber)
    let comment
    let action
    if (existing) {
      const url = `${api.apiBase}/repos/${api.repository}/issues/comments/${encodeURIComponent(String(existing.id))}`
      comment = await apiRequest(url, { method: 'PATCH', headers: api.headers, body: JSON.stringify({ body }) }, 'Update pull request comment')
      action = 'updated'
    } else {
      const url = `${api.apiBase}/repos/${api.repository}/issues/${prNumber}/comments`
      comment = await apiRequest(url, { method: 'POST', headers: api.headers, body: JSON.stringify({ body }) }, 'Create pull request comment')
      action = 'created'
    }
    const where = comment?.html_url || comment?.url || `comment ${comment?.id ?? '(unknown id)'}`
    console.log(`comment-pr.mjs: ${action} sticky hotspot comment on PR #${prNumber}: ${where}`)
  } catch (error) {
    if (error instanceof CommentError && softFail && [401, 403, 404].includes(error.status)) {
      console.warn(softSkipMessage(error))
      if (process.env.GITHUB_STEP_SUMMARY) {
        try {
          appendFileSync(
            process.env.GITHUB_STEP_SUMMARY,
            `\n> Slow-code PR comment skipped: ${error.message}\n`,
          )
        } catch {
          // Summary output is best effort.
        }
      }
      return
    }
    fail(error.message)
  }
}

main().catch((error) => {
  console.error(`comment-pr.mjs: unexpected error: ${error?.stack || error}`)
  process.exit(1)
})
