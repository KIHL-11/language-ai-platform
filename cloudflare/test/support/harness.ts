import { createHash } from 'node:crypto'
import { createApp } from '../../src/app'
import type { Env } from '../../src/env'
import type { StudyItem } from '../../src/types'
import { FakeD1 } from './d1'

export const TOKEN = 'synthetic-access-token'
export const ORIGIN = 'https://app.example.test'
export const PROVIDER_KEY = 'synthetic-provider-key'
export const START = Date.UTC(2026, 2, 4, 5, 6, 7, 89)
export const sha256 = (value: string) => createHash('sha256').update(value).digest('hex')

export const AI_ENV: Partial<Env> = {
  AI_PROVIDER: 'gemini',
  GEMINI_API_KEY: PROVIDER_KEY,
  AI_VERIFIED_FREE_KEY_SHA256: sha256(PROVIDER_KEY),
}

export interface Call {
  url: string
  init: RequestInit
  body: { model: string; messages: { role: string; content: string }[]; [key: string]: unknown }
}

export interface Reply {
  status: number
  headers: Headers
  // Response bodies are asserted field by field, so a loose type is enough here.
  body: any
}

export function harness(overrides: Partial<Env> = {}) {
  const db = new FakeD1()
  const calls: Call[] = []
  const state = {
    now: START,
    upstream: (async () => { throw new Error('Unmocked upstream call') }) as (init: RequestInit) => Promise<Response>,
  }
  let sequence = 0
  const env = {
    DB: db as unknown as D1Database, APP_ACCESS_TOKEN: TOKEN, ALLOWED_ORIGINS: ORIGIN, ...overrides,
  } as Env
  const app = createApp({
    fetch: (async (input: RequestInfo, init: RequestInit) => {
      calls.push({ url: String(input), init, body: JSON.parse(String(init.body)) })
      return state.upstream(init)
    }) as unknown as typeof fetch,
    now: () => state.now,
    uuid: () => `00000000-0000-4000-8000-${(sequence += 1).toString(16).padStart(12, '0')}`,
    upstreamTimeoutMs: 50,
  })

  async function raw(path: string, init: RequestInit = {}): Promise<Reply> {
    db.beginInvocation()
    const response = await app.fetch(new Request(`https://worker.example.test${path}`, init), env)
    const text = await response.text()
    return { status: response.status, headers: response.headers, body: text === '' ? null : JSON.parse(text) }
  }

  function api(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<Reply> {
    return raw(path, {
      method,
      headers: { Authorization: `Bearer ${TOKEN}`, Origin: ORIGIN, ...headers },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
  }

  return {
    db, env, calls, state, raw, api,
    save: async (...items: unknown[]): Promise<StudyItem[]> => {
      const reply = await api('POST', '/api/study-bank/items/bulk', { items })
      if (reply.status !== 200) throw new Error(`save failed: ${JSON.stringify(reply.body)}`)
      return reply.body.items as StudyItem[]
    },
    upstreamJson: (content: unknown) => {
      state.upstream = async () => Response.json({
        choices: [{ message: { content: typeof content === 'string' ? content : JSON.stringify(content) } }],
      })
    },
  }
}

export type Harness = ReturnType<typeof harness>

export const aiText = (text: string) => ({
  source_type: 'ai_text', source_label: 'Synthetic', source_text: text, evidence_start: 0, evidence_end: [...text].length,
})

export const media = (sentence: string, overrides: Record<string, unknown> = {}) => ({
  source_type: 'media', library_item_id: 'library-1', lesson_id: 'lesson-1', source_url: 'https://media.example.test/1',
  media_title: 'Synthetic Title', sentence_id: 1, sentence_text: sentence, sentence_translation: '', start: 0, end: 1.5,
  ...overrides,
})

export const card = (text: string, overrides: Record<string, unknown> = {}) => ({
  user_id: 'browser-generated-id', kind: 'chunk', source_language: 'en', target_language: 'zh-CN',
  text, meaning: '', provenance: [aiText(text)], ...overrides,
})
