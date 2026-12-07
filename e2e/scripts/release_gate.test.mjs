// Fail-closed behaviour of the release gate decision and the exact test-count
// checks: skipped, cancelled, stale and incomplete runs must never pass.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { decide, loadManifests, PHASE_FILES, PROFILES, OUTBOX_CHECKS } from './release_gate_verdict.mjs'
import { checkPlaywright, checkTap } from './require_test_counts.mjs'

const MAIN = 'a'.repeat(40)
const HEAD = 'b'.repeat(40)
const CAND = 'c'.repeat(40)
const TREE = 'd'.repeat(40)

function manifestsFor(appSha, tree) {
  const manifests = {}
  for (const profile of PROFILES) {
    manifests[profile] = {}
    for (const [phase, files] of Object.entries(PHASE_FILES)) {
      manifests[profile][phase] = {
        phase, app_sha: appSha, app_tree: tree, db_profile: profile, harness_sha: appSha,
        files: files.map((name) => ({ file: name + '.json', records: name === 'outbox-retention' ? OUTBOX_CHECKS : 2 })),
      }
    }
  }
  return manifests
}

function mainRun(overrides = {}) {
  return {
    jobs: { resolve: 'success', chromium: 'success' },
    resolved: { mode: 'main', main_sha: MAIN, prs: '', heads: '', app_sha: MAIN, app_tree: TREE },
    live: { main: MAIN, heads: '' },
    manifests: manifestsFor(MAIN, TREE),
    ...overrides,
  }
}

function prRun(overrides = {}) {
  return {
    jobs: { resolve: 'success', chromium: 'success' },
    resolved: { mode: 'pr', main_sha: MAIN, prs: '104', heads: HEAD, app_sha: CAND, app_tree: TREE },
    live: { main: MAIN, heads: HEAD },
    manifests: manifestsFor(CAND, TREE),
    ...overrides,
  }
}

test('a complete main run passes', () => assert.deepEqual(decide(mainRun()), []))
test('a complete PR candidate run passes', () => assert.deepEqual(decide(prRun()), []))

for (const result of ['skipped', 'cancelled', 'failure', '', undefined]) {
  test(`a chromium result of "${result}" fails the gate`, () => {
    const problems = decide(mainRun({ jobs: { resolve: 'success', chromium: result } }))
    assert.ok(problems.some((p) => p.startsWith('job chromium')), problems.join('\n'))
  })
}

test('a resolve failure fails the gate', () => {
  assert.ok(decide(prRun({ jobs: { resolve: 'failure', chromium: 'success' } })).length)
})

test('main moving during the run is a stale baseline', () => {
  const problems = decide(mainRun({ live: { main: 'e'.repeat(40), heads: '' } }))
  assert.ok(problems.some((p) => p.startsWith('stale baseline')), problems.join('\n'))
})

test('a PR head moving during the run is a stale candidate', () => {
  const problems = decide(prRun({ live: { main: MAIN, heads: 'f'.repeat(40) } }))
  assert.ok(problems.some((p) => p.startsWith('stale candidate')), problems.join('\n'))
})

test('an unreadable live main fails the gate', () => {
  assert.ok(decide(mainRun({ live: { main: '', heads: '' } })).length)
})

test('main mode cannot certify anything but main itself', () => {
  const run = mainRun()
  run.resolved = { ...run.resolved, app_sha: CAND }
  run.manifests = manifestsFor(CAND, TREE)
  assert.ok(decide(run).some((p) => p.startsWith('main mode')))
})

test('a missing phase manifest fails the gate', () => {
  const run = prRun()
  delete run.manifests['0014']['upgrade-restart']
  assert.ok(decide(run).includes('0014/upgrade-restart: manifest missing'))
})

test('a missing database profile fails the gate', () => {
  const run = prRun()
  delete run.manifests['0009']
  assert.equal(decide(run).filter((p) => p.endsWith('manifest missing')).length, Object.keys(PHASE_FILES).length)
})

for (const [key, value] of [['app_sha', MAIN], ['app_tree', MAIN], ['db_profile', '0009'], ['harness_sha', HEAD], ['phase', 'upgrade']]) {
  test(`evidence naming another ${key} fails the gate`, () => {
    const run = prRun()
    run.manifests['0014']['post-restart'][key] = value
    assert.ok(decide(run).some((p) => p.startsWith(`0014/post-restart: ${key}=`)))
  })
}

test('a missing or extra evidence file fails the gate', () => {
  const run = prRun()
  run.manifests['0009']['pre-restart'].files.pop()
  run.manifests['0014']['upgrade'].files.push({ file: 'extra.json', records: 1 })
  const problems = decide(run)
  assert.ok(problems.some((p) => p.startsWith('0009/pre-restart: files')))
  assert.ok(problems.some((p) => p.startsWith('0014/upgrade: files')))
})

test('fewer outbox retention checks fail the gate', () => {
  const run = mainRun()
  run.manifests['0009'].upgrade.files.find((f) => f.file === 'outbox-retention.json').records = OUTBOX_CHECKS - 1
  assert.ok(decide(run).some((p) => p.includes('outbox retention has')))
})

test('manifests are loaded from the downloaded artifact layout', () => {
  const root = mkdtempSync(join(tmpdir(), 'gate-'))
  try {
    const all = manifestsFor(MAIN, TREE)
    for (const profile of PROFILES) {
      for (const phase of Object.keys(PHASE_FILES)) {
        const dir = join(root, `browser-e2e-http-evidence-${profile}`, phase)
        mkdirSync(dir, { recursive: true })
        writeFileSync(join(dir, 'manifest.json'), JSON.stringify(all[profile][phase]))
      }
    }
    assert.deepEqual(decide(mainRun({ manifests: loadManifests(root) })), [])
    rmSync(join(root, 'browser-e2e-http-evidence-0014'), { recursive: true })
    assert.ok(decide(mainRun({ manifests: loadManifests(root) })).length)
  } finally { rmSync(root, { recursive: true, force: true }) }
})

const pw = (stats) => ({ stats: { expected: 7, unexpected: 0, flaky: 0, skipped: 0, ...stats }, errors: [] })
test('exactly the expected Playwright tests passing is accepted', () => assert.deepEqual(checkPlaywright(pw({}), 7), []))
test('a skipped Playwright test is not a pass', () => assert.ok(checkPlaywright(pw({ expected: 6, skipped: 1 }), 7).length))
test('a flaky Playwright test is not a pass', () => assert.ok(checkPlaywright(pw({ flaky: 1 }), 7).length))
test('fewer Playwright tests than expected is not a pass', () => assert.ok(checkPlaywright(pw({ expected: 6 }), 7).length))
test('more Playwright tests than expected is not a pass', () => assert.ok(checkPlaywright(pw({ expected: 8 }), 7).length))
test('a Playwright report without stats is not a pass', () => assert.ok(checkPlaywright({}, 7).length))

const tap = (c) => ['tests', 'suites', 'pass', 'fail', 'cancelled', 'skipped', 'todo']
  .map((k) => `# ${k} ${c[k] ?? { tests: 26, suites: 0, pass: 26 }[k] ?? 0}`).join('\n')
test('exactly the expected node tests passing is accepted', () => assert.deepEqual(checkTap(tap({}), 26), []))
test('a skipped node test is not a pass', () => assert.ok(checkTap(tap({ pass: 25, skipped: 1 }), 26).length))
test('a cancelled node test is not a pass', () => assert.ok(checkTap(tap({ pass: 25, cancelled: 1 }), 26).length))
test('a different node test count is not a pass', () => assert.ok(checkTap(tap({ tests: 25, pass: 25 }), 26).length))
test('node output without a summary is not a pass', () => assert.ok(checkTap('ok 1 - x', 26).length))
