export interface Env {
  DB: D1Database
  ALLOWED_ORIGINS?: string
  APP_ACCESS_TOKEN?: string
  AI_PROVIDER?: string
  AI_MODEL?: string
  AI_VERIFIED_FREE_KEY_SHA256?: string
  GROQ_API_KEY?: string
  GROQ_FREE_MODELS?: string
  GEMINI_API_KEY?: string
  GEMINI_FREE_MODELS?: string
  LYROUTER_ENABLED?: string
  LYROUTER_URL?: string
  LYROUTER_ALLOWED_URLS?: string
  LYROUTER_ALLOWED_MODELS?: string
  LYROUTER_API_KEY?: string
}

/** Everything impure, so tests can control time, ids and the network. */
export interface Dependencies {
  fetch: typeof fetch
  now: () => number
  uuid: () => string
  upstreamTimeoutMs: number
}

/** One person uses this deployment; the access token, not the client, decides the owner. */
export const OWNER_ID = 'personal-owner'

export function csv(value: string | undefined): string[] {
  return (value ?? '').split(',').map((entry) => entry.trim()).filter((entry) => entry !== '')
}
