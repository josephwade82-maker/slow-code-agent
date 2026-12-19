#!/usr/bin/env node
/**
 * Sanitize untrusted Markdown report text before it is shown in trusted CI
 * output such as pull request comments and job summaries.
 *
 * Usage: node .agent/ci/sanitize-markdown.mjs <report-file>
 */

import { readFileSync } from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'

export function sanitizeUntrustedMarkdown(text) {
  return String(text)
    .replace(/\r\n?/g, '\n')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/^[ \t]{0,3}\[[^\]\r\n]+\]:[^\r\n]*$/gm, '')
    .replace(/!\[([^\]]*)\]\[[^\]]*\]/g, '$1')
    .replace(/\[([^\]]+)\]\[[^\]]*\]/g, '$1')
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/\b(https?|ftp):\/\//gi, '$1[:]//')
    .replace(/\bwww\./gi, 'www[.]')
    .replace(/@/g, '@\u200b')
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const input = process.argv[2]
  if (!input) {
    console.error('sanitize-markdown.mjs: provide a Markdown file path.')
    process.exit(1)
  }
  process.stdout.write(sanitizeUntrustedMarkdown(readFileSync(input, 'utf8')))
}
