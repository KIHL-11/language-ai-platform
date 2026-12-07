// The single release-gate decision for the browser E2E workflow.
//
// PASS only when ALL of these hold; anything else (including a skipped or
// cancelled job, a moved main or PR head, or incomplete evidence) is a FAIL:
//   - the resolve job and every chromium profile job concluded "success";
//   - main and every PR head are still exactly what was resolved (re-read live
//     at the end of the run, after the browser jobs finished);
//   - for both database profiles and all four phases a manifest exists that
//     names the resolved candidate commit, tree, profile and harness, and lists
//     exactly the expected evidence files;
//   - the outbox retention evidence holds exactly the expected number of checks.
//
//   node scripts/release_gate_verdict.mjs <evidence-root>
// with RESOLVE_RESULT, CHROMIUM_RESULT, MODE, MAIN_SHA, PRS, HEADS, APP_SHA,
// APP_TREE, LIVE_MAIN, LIVE_HEADS in the environment.
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

export const PROFILES = ['0009', '0014']
export const PHASE_FILES = {
  'pre-restart': ['cloud-api-responses', 'logout-http', 'two-account-isolation', 'csrf-refusal',
    'cookie-replay', 'media-provenance', 'email-relogin-cross-tab'],
  'post-restart': ['restart-persistence'],
  'upgrade': ['audio-outbox', 'outbox-retention'],
  'upgrade-restart': ['upgrade-restart-audio'],
}
export const OUTBOX_CHECKS = 11
const SHA = /^[0-9a-f]{40}$/

export function decide({ jobs, resolved, live, manifests }) {
  const problems = []
  for (const [name, result] of Object.entries(jobs)) {
    if (result !== 'success') problems.push(`job ${name} concluded "${result || 'missing'}" (only success passes)`)
  }
  if (!['main', 'pr'].includes(resolved.mode)) problems.push(`unknown mode "${resolved.mode}"`)
  for (const key of ['main_sha', 'app_sha', 'app_tree']) {
    if (!SHA.test(resolved[key] ?? '')) problems.push(`resolved ${key} is not a full SHA`)
  }
  const prs = (resolved.prs ?? '').split(/\s+/).filter(Boolean)
  const heads = (resolved.heads ?? '').split(/\s+/).filter(Boolean)
  if (resolved.mode === 'main' && (prs.length || heads.length || resolved.app_sha !== resolved.main_sha)) {
    problems.push('main mode must certify main itself, with no PR heads')
  }
  if (resolved.mode === 'pr' && (!prs.length || prs.length !== heads.length)) {
    problems.push('PR mode needs one resolved head per PR')
  }
  if (live.main !== resolved.main_sha) {
    problems.push(`stale baseline: main is ${live.main || 'unknown'}, the run certified ${resolved.main_sha}`)
  }
  const liveHeads = (live.heads ?? '').split(/\s+/).filter(Boolean)
  if (liveHeads.join(' ') !== heads.join(' ')) {
    problems.push(`stale candidate: PR heads are "${liveHeads.join(' ')}", the run certified "${heads.join(' ')}"`)
  }
  for (const profile of PROFILES) {
    for (const [phase, files] of Object.entries(PHASE_FILES)) {
      const manifest = manifests?.[profile]?.[phase]
      const where = `${profile}/${phase}`
      if (!manifest) { problems.push(`${where}: manifest missing`); continue }
      const expected = { phase, app_sha: resolved.app_sha, app_tree: resolved.app_tree,
        db_profile: profile, harness_sha: resolved.app_sha }
      for (const [key, value] of Object.entries(expected)) {
        if (manifest[key] !== value) problems.push(`${where}: ${key}=${JSON.stringify(manifest[key])}`)
      }
      const listed = (manifest.files ?? []).map((entry) => entry.file).sort()
      const wanted = files.map((name) => name + '.json').sort()
      if (listed.join(',') !== wanted.join(',')) problems.push(`${where}: files ${listed.join(',') || 'none'}`)
      for (const entry of manifest.files ?? []) {
        if (!Number.isInteger(entry.records) || entry.records < 1) problems.push(`${where}: ${entry.file} has no records`)
      }
      if (phase === 'upgrade') {
        const outbox = (manifest.files ?? []).find((entry) => entry.file === 'outbox-retention.json')
        if (outbox && outbox.records !== OUTBOX_CHECKS) {
          problems.push(`${where}: outbox retention has ${outbox.records} checks, expected ${OUTBOX_CHECKS}`)
        }
      }
    }
  }
  return problems
}

export function loadManifests(root) {
  const manifests = {}
  for (const profile of PROFILES) {
    manifests[profile] = {}
    for (const phase of Object.keys(PHASE_FILES)) {
      const path = join(root, `browser-e2e-http-evidence-${profile}`, phase, 'manifest.json')
      if (!existsSync(path)) continue
      try { manifests[profile][phase] = JSON.parse(readFileSync(path, 'utf8')) } catch { manifests[profile][phase] = { invalid: true } }
    }
  }
  return manifests
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const env = process.env
  const root = process.argv[2]
  const problems = root ? decide({
    jobs: { resolve: env.RESOLVE_RESULT, chromium: env.CHROMIUM_RESULT },
    resolved: { mode: env.MODE, main_sha: env.MAIN_SHA, prs: env.PRS, heads: env.HEADS,
      app_sha: env.APP_SHA, app_tree: env.APP_TREE },
    live: { main: env.LIVE_MAIN, heads: env.LIVE_HEADS },
    manifests: loadManifests(root),
  }) : ['usage: release_gate_verdict.mjs <evidence-root>']
  const target = env.MODE === 'pr' ? `PR ${env.PRS} (${env.HEADS}) merged into main ${env.MAIN_SHA}` : `main ${env.MAIN_SHA}`
  if (problems.length) {
    console.log(`Release gate FAIL for ${target}`)
    for (const problem of problems) console.log(`  - ${problem}`)
    process.exit(1)
  }
  console.log(`Release gate PASS for ${target}: candidate ${env.APP_SHA}, tree ${env.APP_TREE}, profiles ${PROFILES.join(' + ')}, all phases, outbox ${OUTBOX_CHECKS}/${OUTBOX_CHECKS}`)
}
