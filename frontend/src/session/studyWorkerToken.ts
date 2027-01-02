/**
 * Access token of the Study Worker. Entered at runtime and kept in sessionStorage,
 * per Worker origin, so a token is never offered to a different Worker.
 */
export type StudyTokenStatus = 'missing' | 'ready' | 'rejected'

const PREFIX = 'language_ai_study_worker_token_v1:'
// Anything else could not be sent as a header, and fetch would quote it in its error.
const TOKEN = /^[\x21-\x7e]{1,4096}$/
const listeners = new Set<() => void>()
let rejected = false

function publish(wasRejected: boolean) {
  rejected = wasRejected
  listeners.forEach((listener) => listener())
}

export function subscribeStudyToken(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function readStudyToken(origin: string): string | null {
  try {
    const value = sessionStorage.getItem(PREFIX + origin)
    return value !== null && TOKEN.test(value) ? value : null
  } catch {
    return null
  }
}

export function studyTokenStatus(origin: string): StudyTokenStatus {
  if (readStudyToken(origin) !== null) return 'ready'
  return rejected ? 'rejected' : 'missing'
}

export function saveStudyToken(origin: string, value: string): 'saved' | 'invalid' | 'unavailable' {
  const token = value.trim()
  if (!TOKEN.test(token)) return 'invalid'
  try {
    sessionStorage.setItem(PREFIX + origin, token)
  } catch {
    return 'unavailable'
  }
  publish(false)
  return 'saved'
}

function remove(origin: string) {
  try {
    sessionStorage.removeItem(PREFIX + origin)
  } catch {
    // Without storage there is no saved token either.
  }
}

export function clearStudyToken(origin: string): void {
  remove(origin)
  publish(false)
}

/** Forgets a token the Worker refused, unless a new one was entered in the meantime. */
export function rejectStudyToken(origin: string, token: string): void {
  if (readStudyToken(origin) !== token) return
  remove(origin)
  publish(true)
}
