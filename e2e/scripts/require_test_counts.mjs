// Fail unless a test run executed exactly the expected number of tests and every
// one of them passed: a skipped, flaky, cancelled, missing or extra test is a
// failure, never a pass.
//
//   node scripts/require_test_counts.mjs playwright <report.json> <expected>
//   node scripts/require_test_counts.mjs tap <output.tap> <expected>
//
// Prints counts only (never test output, which can hold page content).
import { readFileSync } from 'node:fs'

export function checkPlaywright(report, expected) {
  const stats = report?.stats
  if (!stats) return ['report has no stats']
  const problems = []
  if (stats.expected !== expected) problems.push(`passed ${stats.expected}, expected exactly ${expected}`)
  for (const key of ['unexpected', 'flaky', 'skipped']) {
    if (stats[key] !== 0) problems.push(`${key} ${stats[key]}`)
  }
  if (Array.isArray(report.errors) && report.errors.length) problems.push(`${report.errors.length} run-level errors`)
  return problems
}

export function checkTap(text, expected) {
  const counts = {}
  for (const match of text.matchAll(/^# (tests|suites|pass|fail|cancelled|skipped|todo) (\d+)$/gm)) {
    counts[match[1]] = Number(match[2])
  }
  const problems = []
  for (const key of ['tests', 'pass', 'fail', 'cancelled', 'skipped', 'todo']) {
    if (!(key in counts)) problems.push(`no "${key}" summary`)
  }
  if (problems.length) return problems
  if (counts.tests !== expected) problems.push(`ran ${counts.tests} tests, expected exactly ${expected}`)
  if (counts.pass !== expected) problems.push(`passed ${counts.pass}, expected exactly ${expected}`)
  for (const key of ['fail', 'cancelled', 'skipped', 'todo']) {
    if (counts[key] !== 0) problems.push(`${key} ${counts[key]}`)
  }
  return problems
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const [kind, file, expectedText] = process.argv.slice(2)
  const expected = Number(expectedText)
  if (!['playwright', 'tap'].includes(kind) || !file || !Number.isInteger(expected) || expected < 1) {
    console.error('usage: require_test_counts.mjs playwright|tap <file> <expected>')
    process.exit(2)
  }
  let problems
  try {
    const text = readFileSync(file, 'utf8')
    problems = kind === 'playwright' ? checkPlaywright(JSON.parse(text), expected) : checkTap(text, expected)
  } catch (error) {
    problems = [`cannot read ${kind} results (${error?.code ?? error?.name ?? 'error'})`]
  }
  if (problems.length) {
    console.error(`Test count check failed: ${problems.join('; ')}`)
    process.exit(1)
  }
  console.log(`Test count OK: exactly ${expected} ${kind} tests ran and passed`)
}
