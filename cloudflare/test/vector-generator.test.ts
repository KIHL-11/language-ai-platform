import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readdirSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

// Importing the real backend writes into backend/storage, so these tests only ever
// use fake trees in a temporary directory. The fake `services` package leaves a
// sentinel file the moment it is imported.
const SCRIPT = join(import.meta.dirname, '../scripts/generate_python_vectors.py')
const SENTINEL = 'services-was-imported'

/** Missing Python is a failure, never a silent skip. */
function findPython(): string[] {
  for (const command of [['python3'], ['python'], ['py', '-3']]) {
    const probe = spawnSync(command[0]!, [...command.slice(1), '-c', 'import sys; sys.exit(sys.version_info < (3, 11))'])
    if (probe.status === 0) return command
  }
  throw new Error('These tests need Python 3.11 or later on PATH')
}
const python = findPython()

let root: string
beforeEach(() => { root = realpathSync(mkdtempSync(join(tmpdir(), 'vector-generator-'))) })
afterEach(() => rmSync(root, { recursive: true, force: true }))

function fakeBackend(...path: string[]): string {
  const backend = join(root, ...path)
  mkdirSync(join(backend, 'services'), { recursive: true })
  // Lets the script get as far as the services imports without third-party packages.
  writeFileSync(join(backend, 'pydantic.py'), 'class ValidationError(Exception): pass\n')
  writeFileSync(join(backend, 'services', '__init__.py'),
    `import pathlib\npathlib.Path(__file__).parents[1].joinpath('${SENTINEL}').touch()\n`)
  return backend
}

function fakeRepository(name: string, git: 'directory' | 'file' = 'directory'): string {
  const backend = fakeBackend(name, 'backend')
  if (git === 'directory') mkdirSync(join(root, name, '.git'))
  else writeFileSync(join(root, name, '.git'), 'gitdir: elsewhere\n') // A linked worktree.
  return backend
}

function run(pythonPath: string[], isolated?: string) {
  const before = tree()
  const { PYTHONDONTWRITEBYTECODE: _, ...env } = process.env
  const output = join(root, 'output-must-not-appear')
  const result = spawnSync(python[0]!, [...python.slice(1), SCRIPT, output, ...(isolated === undefined ? [] : [isolated])], {
    cwd: root, encoding: 'utf8', env: { ...env, PYTHONPATH: pythonPath.join(process.platform === 'win32' ? ';' : ':') },
  })
  return { status: result.status, stderr: result.stderr, created: tree().filter((path) => !before.includes(path)) }
}

function tree(directory = root, prefix = ''): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => [
    prefix + entry.name, ...(entry.isDirectory() ? tree(join(directory, entry.name), `${prefix}${entry.name}/`) : []),
  ])
}

const refused = { status: 2, stderr: expect.stringContaining('refused:'), created: [] }

describe('parity vector generator', () => {
  it('imports services from an isolated copy, without bytecode', () => {
    const copy = fakeBackend('copy')
    const result = run([copy], copy)
    // Positive control: the sentinel works. The fake package then has no submodules.
    expect(result.created).toEqual([`copy/${SENTINEL}`])
    expect(result.stderr).toContain("No module named 'services.")
  })

  it.each(['directory', 'file'] as const)('refuses a backend inside a git worktree (.git %s)', (git) => {
    const backend = fakeRepository('repository', git)
    expect(run([backend], backend)).toEqual(refused)
    expect(run([backend])).toEqual(refused)
    expect(run([backend], fakeBackend('copy'))).toEqual(refused)
  })

  it('refuses a copy made inside a repository', () => {
    fakeRepository('repository')
    const copy = fakeBackend('repository', 'scratch', 'copy')
    expect(run([copy], copy)).toEqual(refused)
  })

  it('refuses links and junctions that lead into a repository', () => {
    const backend = fakeRepository('repository')
    const link = join(root, 'link')
    symlinkSync(backend, link, 'junction')
    expect(run([link], link)).toEqual(refused)

    const copy = fakeBackend('copy')
    mkdirSync(join(backend, 'storage'))
    symlinkSync(join(backend, 'storage'), join(copy, 'storage'), 'junction')
    expect(run([copy], copy)).toEqual(refused)
  })

  describe('with links to an isolated copy outside any repository', () => {
    const refusedLink = { ...refused, stderr: expect.stringContaining('use the resolved real path') }
    let copy: string
    let link: string
    let parentLink: string
    beforeEach(() => {
      copy = fakeBackend('outside', 'copy')
      link = join(root, 'outside', 'link')
      parentLink = join(root, 'parent-link')
      // A junction on Windows (no privileges needed), a symbolic link elsewhere.
      symlinkSync(copy, link, 'junction')
      symlinkSync(join(root, 'outside'), parentLink, 'junction')
    })

    it('refuses a root that is a link', () => {
      expect(run([link], link)).toEqual(refusedLink)
      expect(run([copy], link)).toEqual(refusedLink)
      expect(run([copy], `${link}/`)).toEqual(refusedLink)
    })

    it('refuses a root below a linked parent', () => {
      expect(run([join(parentLink, 'copy')], join(parentLink, 'copy'))).toEqual(refusedLink)
      expect(run([copy], join(parentLink, 'copy'))).toEqual(refusedLink)
      expect(run([copy], 'parent-link/copy')).toEqual(refusedLink)
    })

    it('refuses an import path through a link when the root is real', () => {
      expect(run([link], copy)).toEqual(refusedLink)
      expect(run([join(parentLink, 'copy')], copy)).toEqual(refusedLink)
    })

    it('refuses a link that ".." would hide', () => {
      expect(run([copy], `${link}/../copy`)).toEqual(refusedLink)
      expect(run([`${link}/../copy`], copy)).toEqual(refusedLink)
    })

    it('accepts the same copy by its real path, also relative or with ".."', () => {
      for (const path of [copy, 'outside/copy', `${root}/outside/../outside/copy/`]) {
        expect(run([path], path).created, path).toEqual([`outside/copy/${SENTINEL}`])
        rmSync(join(copy, SENTINEL))
      }
    })
  })

  it('refuses when services is missing, ambiguous or not the named copy', () => {
    const copy = fakeBackend('copy')
    const other = fakeBackend('other')
    const empty = join(root, 'empty')
    mkdirSync(empty)
    expect(run([], copy)).toEqual(refused)
    expect(run([empty], empty)).toEqual(refused)
    expect(run([copy, other], copy)).toEqual(refused)
    expect(run([other], copy)).toEqual(refused)
    expect(run([copy], join(root, 'absent'))).toEqual(refused)
    expect(existsSync(join(copy, SENTINEL))).toBe(false)
  })

  it('refuses a services directory without an __init__ module', () => {
    const copy = fakeBackend('copy')
    rmSync(join(copy, 'services', '__init__.py'))
    expect(run([copy], copy)).toEqual(refused)
  })
})
