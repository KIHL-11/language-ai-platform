import { spawnSync } from 'node:child_process'
import { copyFileSync, mkdirSync, mkdtempSync, readdirSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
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

const SEPARATOR = process.platform === 'win32' ? ';' : ':'

interface RunOptions { pythonPath?: string[]; script?: string; env?: Record<string, string> }

function environment(extra: Record<string, string> = {}) {
  const { PYTHONDONTWRITEBYTECODE: _, PYTHONPATH: __, ...env } = process.env
  return { ...env, ...extra }
}

function run(isolated?: string, { pythonPath, script = SCRIPT, env }: RunOptions = {}) {
  const before = tree()
  const output = join(root, 'output-must-not-appear')
  const result = spawnSync(python[0]!, [...python.slice(1), script, output, ...(isolated === undefined ? [] : [isolated])], {
    cwd: root, encoding: 'utf8',
    env: environment({ ...env, ...(pythonPath && { PYTHONPATH: pythonPath.join(SEPARATOR) }) }),
  })
  return { status: result.status, stderr: result.stderr, created: tree().filter((path) => !before.includes(path)) }
}

/** Runs a one-line Python probe that prints JSON. */
function probe(code: string, env: Record<string, string>): unknown {
  const result = spawnSync(python[0]!, [...python.slice(1), '-c', code], { cwd: root, encoding: 'utf8', env: environment(env) })
  expect(result.stderr).toBe('')
  return JSON.parse(result.stdout)
}

function tree(directory = root, prefix = ''): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => [
    prefix + entry.name, ...(entry.isDirectory() ? tree(join(directory, entry.name), `${prefix}${entry.name}/`) : []),
  ])
}

function refusedFor(reason: string) {
  return { status: 2, stderr: expect.stringMatching(new RegExp(`^refused: .*${reason}`)), created: [] }
}
const refusedPythonPath = refusedFor('unset PYTHONPATH')
const refusedGit = refusedFor('inside a git worktree')
const refusedLink = refusedFor('use the resolved real path')
const refusedElsewhere = refusedFor('finds services without the isolated backend copy')
const refusedOrigin = refusedFor('must resolve to the isolated backend copy')

describe('parity vector generator', () => {
  it('imports services from the copy named on the command line, without bytecode', () => {
    const copy = fakeBackend('copy')
    const result = run(copy)
    // Positive control: the sentinel works. The fake package then has no submodules.
    expect(result.created).toEqual([`copy/${SENTINEL}`])
    expect(result.stderr).toContain("No module named 'services.")
  })

  it.each(['directory', 'file'] as const)('refuses a backend inside a git worktree (.git %s)', (git) => {
    const backend = fakeRepository('repository', git)
    expect(run(backend)).toEqual(refusedGit)
    expect(run()).toEqual(refusedFor('usage'))
    expect(run(fakeBackend('copy'), { pythonPath: [backend] })).toEqual(refusedPythonPath)
  })

  it('refuses a copy made inside a repository', () => {
    fakeRepository('repository')
    expect(run(fakeBackend('repository', 'scratch', 'copy'))).toEqual(refusedGit)
  })

  it('refuses links and junctions that lead into a repository', () => {
    const backend = fakeRepository('repository')
    const link = join(root, 'link')
    symlinkSync(backend, link, 'junction')
    expect(run(link)).toEqual(refusedLink)

    const copy = fakeBackend('copy')
    mkdirSync(join(backend, 'storage'))
    symlinkSync(join(backend, 'storage'), join(copy, 'storage'), 'junction')
    expect(run(copy)).toEqual(refusedFor('contains a link or junction'))
  })

  describe('with links to an isolated copy outside any repository', () => {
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
      expect(run(link)).toEqual(refusedLink)
      expect(run(`${link}/`)).toEqual(refusedLink)
    })

    it('refuses a root below a linked parent', () => {
      expect(run(join(parentLink, 'copy'))).toEqual(refusedLink)
      expect(run('parent-link/copy')).toEqual(refusedLink)
    })

    it('refuses a link that ".." would hide', () => {
      expect(run(`${link}/../copy`)).toEqual(refusedLink)
    })

    it('accepts the same copy by its real path, also relative or with ".."', () => {
      for (const path of [copy, 'outside/copy', `${root}/outside/../outside/copy/`]) {
        expect(run(path).created, path).toEqual([`outside/copy/${SENTINEL}`])
        rmSync(join(copy, SENTINEL))
      }
    })

    it('refuses an import path through a link when the root is real', () => {
      for (const path of [link, join(parentLink, 'copy'), `${link}/../copy`]) {
        expect(run(copy, { pythonPath: [path] }), path).toEqual(refusedPythonPath)
      }
    })
  })

  it('refuses PYTHONPATH even when it names the isolated copy or nothing useful', () => {
    const copy = fakeBackend('copy')
    for (const pythonPath of [[copy], [copy, fakeBackend('other')], [join(root, 'absent')], ['', '']]) {
      expect(run(copy, { pythonPath })).toEqual(refusedPythonPath)
    }
  })

  it('refuses a PYTHONPATH link that Python folds away at startup', () => {
    // The link target has another parent, so POSIX resolves <link>/../copy to
    // elsewhere/copy, which does not exist. Python folds it to links/copy, which does.
    const copy = fakeBackend('links', 'copy')
    mkdirSync(join(root, 'elsewhere', 'target'), { recursive: true })
    symlinkSync(join(root, 'elsewhere', 'target'), join(root, 'links', 'link'), 'junction')
    const written = `${root}/links/link/../copy`
    const found = probe(
      'import importlib.util as u, importlib.machinery as m, json, os; ' +
      'print(json.dumps({"asWritten": m.PathFinder.find_spec("services", [os.environ["PYTHONPATH"]]) is not None, ' +
      '"afterStartup": u.find_spec("services") is not None}))',
      { PYTHONPATH: written },
    )
    // Windows folds ".." itself, so there both spellings work.
    expect(found).toEqual({ asWritten: process.platform === 'win32', afterStartup: true })
    console.info(`folded PYTHONPATH link checked on ${process.platform}: ${JSON.stringify(found)}`)
    expect(run(copy, { pythonPath: [written] })).toEqual(refusedPythonPath)
  })

  it('refuses services next to the script', () => {
    const copy = fakeBackend('copy')
    const script = join(fakeBackend('scripts'), 'generate_python_vectors.py')
    copyFileSync(SCRIPT, script)
    expect(run(copy, { script })).toEqual(refusedElsewhere)
  })

  describe('with a user site-packages directory', () => {
    let copy: string
    let site: string
    let env: Record<string, string>
    beforeEach(() => {
      copy = fakeBackend('copy')
      env = { PYTHONUSERBASE: join(root, 'user') }
      site = probe('import json, site; print(json.dumps(site.getusersitepackages()))', env) as string
      expect(site.startsWith(root)).toBe(true)
      mkdirSync(site, { recursive: true })
    })

    it('accepts the copy when nothing there provides services', () => {
      expect(run(copy, { env }).created).toEqual([`copy/${SENTINEL}`])
    })

    it('refuses services reached through a .pth file, even from the same copy', () => {
      for (const path of [fakeBackend('other'), copy]) {
        writeFileSync(join(site, 'fake.pth'), `${path}\n`)
        expect(run(copy, { env }), path).toEqual(refusedElsewhere)
      }
    })

    it('refuses services provided by an import hook, as in an editable install', () => {
      writeFileSync(join(site, 'fake_editable.py'), [
        'import importlib.machinery, sys',
        'class Finder:',
        '    @staticmethod',
        '    def find_spec(name, path=None, target=None):',
        `        return importlib.machinery.PathFinder.find_spec(name, [${JSON.stringify(fakeBackend('other'))}]) if name == "services" else None`,
        'sys.meta_path.append(Finder)', '',
      ].join('\n'))
      writeFileSync(join(site, 'fake.pth'), 'import fake_editable\n')
      // Startup compiles the fake hook before the script can turn bytecode off.
      expect(run(copy, { env: { ...env, PYTHONDONTWRITEBYTECODE: '1' } })).toEqual(refusedElsewhere)
    })

    it('refuses services that is already imported', () => {
      writeFileSync(join(site, 'fake.pth'), "import sys, types; sys.modules['services'] = types.ModuleType('services')\n")
      expect(run(copy, { env })).toEqual(refusedFor('already imported'))
    })
  })

  it('refuses a copy that is missing or has no services package', () => {
    const empty = join(root, 'empty')
    mkdirSync(empty)
    expect(run(empty)).toEqual(refusedOrigin)
    expect(run(join(root, 'absent'))).toEqual(refusedFor('does not exist'))
  })

  it('refuses a services directory without an __init__ module', () => {
    const copy = fakeBackend('copy')
    rmSync(join(copy, 'services', '__init__.py'))
    expect(run(copy)).toEqual(refusedOrigin)
  })
})
