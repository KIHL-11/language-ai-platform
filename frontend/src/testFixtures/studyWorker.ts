import { vi } from 'vitest'
import { clearStudyToken, saveStudyToken } from '../session/studyWorkerToken'

export const WORKER = 'https://study.example.test'
export const LOCAL = 'http://127.0.0.1:8000'
export const TOKEN = 'synthetic-worker-token'

export function enableWorker({ token = TOKEN as string | null, url = WORKER } = {}) {
  vi.stubEnv('VITE_STUDY_API_BASE_URL', url)
  if (token !== null) saveStudyToken(WORKER, token)
}

export function disableWorker() {
  vi.unstubAllEnvs()
  clearStudyToken(WORKER)
  sessionStorage.clear()
}

/** Throws if any request left for the wrong server or carried the token there. */
export function assertTokenOnlyToWorker(calls: readonly (readonly unknown[])[]) {
  for (const [input, init] of calls) {
    const url = new URL(String(input), location.href)
    const sent = JSON.stringify([String(input), init, [...new Headers((init as RequestInit | undefined)?.headers)]])
    if (url.origin !== WORKER && sent.includes(TOKEN)) throw new Error(`Token sent to ${url.origin}`)
  }
}
