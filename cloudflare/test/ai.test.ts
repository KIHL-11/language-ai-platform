import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Env } from '../src/env'
import type { AiChunkBatch, AiChunkCandidate, DecisionResponse } from '../src/types'
import { AI_ENV, type Harness, PROVIDER_KEY, START, card, harness, sha256 } from './support/harness'

const SUGGEST = '/api/ai/chunk-suggestions'
const TEXT = 'As far as I know, it depends on the weather.'
const proposal = (text: string, overrides: Record<string, unknown> = {}) => ({
  text, suggested_meaning_zh: '含义', usage_note: '用法', explanation_of_value: '', evidence_segment_id: 'manual:0', ...overrides,
})
const TWO = { candidates: [proposal('As far as I know'), proposal('depends on', { example: 'It depends on you.' })] }
const request = (overrides: Record<string, unknown> = {}) => ({
  user_id: 'browser', source_language: 'en', source: { source_type: 'manual_text', text: TEXT, label: 'Synthetic' },
  idempotency_key: 'generation-1', ...overrides,
})

let warnings: string[]
beforeEach(() => {
  warnings = []
  for (const method of ['log', 'warn', 'error'] as const) {
    vi.spyOn(console, method).mockImplementation((...values) => { warnings.push(values.join(' ')) })
  }
})
afterEach(() => vi.restoreAllMocks())

describe('provider policy', () => {
  it('sends a fixed OpenAI-compatible request and nothing from the client but the text', async () => {
    const h = harness(AI_ENV)
    h.upstreamJson(TWO)
    expect((await h.api('POST', SUGGEST, request())).status).toBe(200)
    const [call] = h.calls
    expect(call!.url).toBe('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions')
    expect(new Headers(call!.init.headers).get('Authorization')).toBe(`Bearer ${PROVIDER_KEY}`)
    expect(call!.init).toMatchObject({ method: 'POST', redirect: 'manual' })
    expect(call!.init.signal).toBeInstanceOf(AbortSignal)
    expect(call!.body).toMatchObject({ model: 'gemini-2.5-flash-lite', temperature: 0, response_format: { type: 'json_object' } })
    expect(call!.body.messages[0]!.content).toContain('JSON schema: {"type":"object"')
    expect(JSON.parse(call!.body.messages[1]!.content)).toEqual({
      language: 'en', max_candidates: 5, segments: [{ segment_id: 'manual:0', text: TEXT }],
    })
    expect(JSON.stringify(call!.body)).not.toContain('browser')
  })

  it('selects allowlisted models for Groq and Gemini', async () => {
    const cases: [Partial<Env>, string, string][] = [
      [{ AI_PROVIDER: 'groq', GROQ_API_KEY: PROVIDER_KEY }, 'https://api.groq.com/openai/v1/chat/completions', 'openai/gpt-oss-20b'],
      [{ AI_MODEL: 'gemini-3.5-flash-lite' }, 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', 'gemini-3.5-flash-lite'],
    ]
    for (const [env, url, model] of cases) {
      const h = harness({ ...AI_ENV, ...env })
      h.upstreamJson({ candidates: [] })
      expect((await h.api('POST', SUGGEST, request())).body.candidates).toEqual([])
      expect(h.calls[0]).toMatchObject({ url, body: { model } })
    }
  })

  const lyrouter: Partial<Env> = {
    AI_PROVIDER: 'lyrouter', AI_MODEL: 'free-model', LYROUTER_ENABLED: 'true', LYROUTER_API_KEY: PROVIDER_KEY,
    LYROUTER_URL: 'https://router.example.test/v1/chat/completions',
    LYROUTER_ALLOWED_URLS: 'https://router.example.test/v1/chat/completions', LYROUTER_ALLOWED_MODELS: 'free-model',
  }

  it('enables the LYRouter slot only when fully and explicitly configured', async () => {
    const h = harness({ ...AI_ENV, ...lyrouter })
    h.upstreamJson({ candidates: [] })
    expect((await h.api('POST', SUGGEST, request())).status).toBe(200)
    expect(h.calls[0]).toMatchObject({ url: lyrouter.LYROUTER_URL, body: { model: 'free-model' } })
  })

  it.each<[string, Partial<Env>]>([
    ['no provider', { AI_PROVIDER: '' }],
    ['an unknown provider', { AI_PROVIDER: 'openai' }],
    ['a prototype name', { AI_PROVIDER: 'constructor' }],
    ['no key', { GEMINI_API_KEY: '' }],
    ['a key that was not verified as free', { AI_VERIFIED_FREE_KEY_SHA256: sha256('another key') }],
    ['no verified keys', { AI_VERIFIED_FREE_KEY_SHA256: undefined }],
    ['a paid model', { AI_MODEL: 'gemini-3.1-pro-preview' }],
    ['a paid model added to the configured list', { AI_MODEL: 'gemini-3.1-pro-preview', GEMINI_FREE_MODELS: 'gemini-3.1-pro-preview' }],
    ['an emptied allowlist', { GEMINI_FREE_MODELS: '' }],
    ['the model Groq retired', { AI_PROVIDER: 'groq', GROQ_API_KEY: PROVIDER_KEY, AI_MODEL: 'llama-3.1-8b-instant' }],
    ['LYRouter disabled', { ...lyrouter, LYROUTER_ENABLED: 'false' }],
    ['LYRouter without the flag', { ...lyrouter, LYROUTER_ENABLED: undefined }],
    ['LYRouter without a model', { ...lyrouter, AI_MODEL: '' }],
    ['LYRouter with another model', { ...lyrouter, AI_MODEL: 'paid-model' }],
    ['LYRouter without a key', { ...lyrouter, LYROUTER_API_KEY: undefined }],
    ['LYRouter with an unlisted URL', { ...lyrouter, LYROUTER_ALLOWED_URLS: '' }],
    ...['http://router.example.test/v1/chat/completions', 'https://127.0.0.1/v1/chat/completions', 'https://localhost/v1/chat/completions',
      'https://user:pw@router.example.test/v1/chat/completions', 'https://router.example.test:8443/v1/chat/completions',
      'https://router.example.test/v1/other'].map((url): [string, Partial<Env>] => [
      `LYRouter at ${url}`, { ...lyrouter, LYROUTER_URL: url, LYROUTER_ALLOWED_URLS: url },
    ]),
  ])('answers 503 without any upstream call for %s', async (_, env) => {
    const h = harness({ ...AI_ENV, ...env })
    const reply = await h.api('POST', SUGGEST, request())
    expect(reply).toMatchObject({ status: 503, body: { detail: { code: 'no_provider_configured' } } })
    expect(h.calls).toEqual([])
    expect(h.db.rows('SELECT * FROM idempotency_records')).toEqual([])
  })

  it('keeps wrangler.toml free of secrets and inside the built-in allowlist', async () => {
    const toml = readFileSync(join(import.meta.dirname, '../wrangler.toml'), 'utf8')
    const value = (name: string) => new RegExp(`^${name} = "(.*)"$`, 'm').exec(toml)?.[1]
    for (const [provider, name, key] of [['groq', 'GROQ_FREE_MODELS', 'GROQ_API_KEY'], ['gemini', 'GEMINI_FREE_MODELS', 'GEMINI_API_KEY']] as const) {
      for (const model of value(name)!.split(',')) {
        const h = harness({ ...AI_ENV, AI_PROVIDER: provider, [key]: PROVIDER_KEY, AI_MODEL: model, [name]: value(name) })
        h.upstreamJson({ candidates: [] })
        expect((await h.api('POST', SUGGEST, request())).status, model).toBe(200)
      }
    }
    expect(value('database_id')).toBe('00000000-0000-0000-0000-000000000000')
    expect(value('LYROUTER_ENABLED')).toBe('false')
    expect(toml).not.toMatch(/^\s*(account_id|APP_ACCESS_TOKEN|\w+_API_KEY)\s*=/m)
  })
})

describe('upstream failures', () => {
  const SECRET_BODY = `upstream says ${PROVIDER_KEY} is over quota`
  it.each<[string, (h: Harness) => void]>([
    ['HTTP 429', (h) => { h.state.upstream = async () => new Response(SECRET_BODY, { status: 429 }) }],
    ['HTTP 401', (h) => { h.state.upstream = async () => new Response(SECRET_BODY, { status: 401 }) }],
    ['HTTP 500', (h) => { h.state.upstream = async () => new Response(SECRET_BODY, { status: 500 }) }],
    ['a redirect', (h) => { h.state.upstream = async () => new Response(null, { status: 302, headers: { Location: 'https://evil.test' } }) }],
    ['a network error', (h) => { h.state.upstream = async () => { throw new TypeError(SECRET_BODY) } }],
    ['a timeout', (h) => {
      h.state.upstream = (init) => new Promise((_, reject) => {
        init.signal!.addEventListener('abort', () => reject(new Error(SECRET_BODY)))
      })
    }],
    ['a stalled body', (h) => {
      h.state.upstream = async (init) => new Response(new ReadableStream({
        start: (controller) => init.signal!.addEventListener('abort', () => controller.error(new Error(SECRET_BODY))),
      }))
    }],
    ['a non-JSON envelope', (h) => { h.state.upstream = async () => new Response(SECRET_BODY) }],
    ['an envelope without choices', (h) => { h.state.upstream = async () => Response.json({ error: SECRET_BODY }) }],
    ['an oversized body', (h) => { h.state.upstream = async () => new Response('x'.repeat(1_000_001)) }],
    ['non-JSON content', (h) => h.upstreamJson(`Sure! ${SECRET_BODY}`)],
    ['content that leaks the key', (h) => h.upstreamJson({ candidates: [proposal('depends on', { usage_note: PROVIDER_KEY })] })],
    ['a bare array', (h) => h.upstreamJson([proposal('depends on')])],
    ['an extra field', (h) => h.upstreamJson({ candidates: [proposal('depends on', { offset: 3 })] })],
    ['a missing field', (h) => h.upstreamJson({ candidates: [{ text: 'depends on' }] })],
    ['too many candidates', (h) => h.upstreamJson({ candidates: Array.from({ length: 6 }, () => proposal('depends on')) })],
    ['an ungrounded phrase', (h) => h.upstreamJson({ candidates: [proposal('depends on'), proposal('look forward to')] })],
    ['a phrase that cuts a word', (h) => h.upstreamJson({ candidates: [proposal('epends on')] })],
    ['a phrase without words', (h) => h.upstreamJson({ candidates: [proposal('!!!')] })],
    ['unknown evidence', (h) => h.upstreamJson({ candidates: [proposal('depends on', { evidence_segment_id: 'manual:1' })] })],
  ])('maps %s to a redacted 502 and allows an immediate retry', async (_, arrange) => {
    const h = harness(AI_ENV)
    arrange(h)
    const reply = await h.api('POST', SUGGEST, request())
    expect(reply).toMatchObject({ status: 502, body: { detail: { code: 'ai_chunk_provider_invalid' } } })
    const visible = JSON.stringify(reply.body) + warnings.join()
    for (const secret of [PROVIDER_KEY, 'upstream says', TEXT]) expect(visible).not.toContain(secret)
    expect(h.calls).toHaveLength(1)
    expect(h.db.rows('SELECT * FROM ai_chunk_batches')).toEqual([])
    h.upstreamJson(TWO)
    expect((await h.api('POST', SUGGEST, request())).status).toBe(200)
  })
})

describe('suggestions', () => {
  it('stores a grounded batch and returns it again', async () => {
    const h = harness(AI_ENV)
    const [saved] = await h.save(card('Depends on'))
    h.upstreamJson({ candidates: [...TWO.candidates, proposal('AS FAR as I know')] })
    const batch = (await h.api('POST', SUGGEST, request())).body as AiChunkBatch
    expect(batch).toMatchObject({
      user_id: 'personal-owner', source_language: 'en', source_type: 'manual_text', source_label: 'Synthetic', status: 'ready',
      created_at: new Date(START).toISOString(), expires_at: new Date(START + 30 * 86_400_000).toISOString(),
    })
    expect(batch.candidates).toHaveLength(2)
    expect(batch.candidates[0]).toMatchObject({
      state: 'proposed', version: 1, text: 'As far as I know', normalized_identity: 'as far as i know', example: TEXT,
      proposal_model: 'gemini/gemini-2.5-flash-lite', existing_study_item_id: null, existing_study_item_active: null, accepted_study_item_id: null,
      evidence: { source_type: 'manual_text', quote: TEXT, evidence_start: 0, evidence_end: 16, library_item_id: null, start: null },
    })
    expect(batch.candidates[1]).toMatchObject({ existing_study_item_id: saved!.id, existing_study_item_active: true })
    expect((await h.api('GET', `${SUGGEST}/${batch.batch_id}?user_id=x`)).body).toEqual(batch)
    for (const id of ['nope', '0'.repeat(32)]) expect((await h.api('GET', `${SUGGEST}/${id}`)).status).toBe(404)
  })

  it.each([
    ['a library passage', { source: { source_type: 'library_passage', library_item_id: 'x', sentence_ids: [1] } }],
    ['2001 characters', { source: { source_type: 'manual_text', text: 'x'.repeat(2_001) } }],
    ['9 candidates', { max_candidates: 9 }],
    ['0 candidates', { max_candidates: 0 }],
    ['a short idempotency key', { idempotency_key: 'short' }],
    ['a client-chosen model', { model: 'gemini-3.1-pro-preview' }],
    ['a client-chosen URL', { base_url: 'https://evil.test' }],
  ])('rejects %s with 422 before any upstream call', async (_, overrides) => {
    const h = harness(AI_ENV)
    expect((await h.api('POST', SUGGEST, request(overrides))).status).toBe(422)
    expect(h.calls).toEqual([])
  })

  it('replays a completed key, rejects a reused key and calls upstream once', async () => {
    const h = harness(AI_ENV)
    h.upstreamJson(TWO)
    const first = await h.api('POST', SUGGEST, request())
    expect((await h.api('POST', SUGGEST, request({ user_id: 'other', max_candidates: 5 }))).body).toEqual(first.body)
    const reused = await h.api('POST', SUGGEST, request({ max_candidates: 4 }))
    expect(reused).toMatchObject({ status: 409, body: { detail: 'Idempotency key was already used for another request' } })
    expect(h.calls).toHaveLength(1)
  })

  it('runs one generation per key at a time and recovers an abandoned lease', async () => {
    const h = harness(AI_ENV)
    h.upstreamJson(TWO)
    const answer = h.state.upstream
    let during: Awaited<ReturnType<Harness['api']>> | undefined
    h.state.upstream = async (init) => {
      during = await h.api('POST', SUGGEST, request())
      return answer(init)
    }
    expect((await h.api('POST', SUGGEST, request())).status).toBe(200)
    expect(during).toMatchObject({ status: 409, body: { detail: 'Candidate generation is already in progress' } })
    expect(h.calls).toHaveLength(1)

    // A lease that outlives its holder is taken over; the late first holder gets the stored batch.
    h.state.upstream = async (init) => {
      h.state.upstream = answer
      h.state.now += 60_000
      during = await h.api('POST', SUGGEST, request({ idempotency_key: 'generation-2' }))
      return answer(init)
    }
    const late = await h.api('POST', SUGGEST, request({ idempotency_key: 'generation-2' }))
    expect(during!.status).toBe(200)
    expect(late.body).toEqual(during!.body)
    expect(h.db.rows('SELECT COUNT(*) AS n FROM ai_chunk_batches')).toEqual([{ n: 2 }])
  })

  it('limits simultaneous generations', async () => {
    const h = harness(AI_ENV)
    h.upstreamJson(TWO)
    const answer = h.state.upstream
    const statuses: number[] = []
    let depth = 0
    h.state.upstream = async (init) => {
      depth += 1
      if (depth <= 10) {
        const reply = await h.api('POST', SUGGEST, request({ idempotency_key: `generation-${depth}-x` }))
        statuses.push(reply.status)
        if (reply.status === 409) expect(reply.body.detail).toBe('Too many candidate requests are in progress')
      }
      return answer(init)
    }
    await h.api('POST', SUGGEST, request())
    expect(statuses).toEqual([409, ...Array.from({ length: 9 }, () => 200)])
  })
})

describe('decisions', () => {
  async function prepared(content: unknown = TWO) {
    const h = harness(AI_ENV)
    h.upstreamJson(content)
    const batch = (await h.api('POST', SUGGEST, request())).body as AiChunkBatch
    const decide = (index: number, action: string, overrides: Record<string, unknown> = {}) =>
      h.api('POST', `${SUGGEST}/${batch.batch_id}/decisions`, {
        user_id: 'browser', candidate_id: batch.candidates[index]!.candidate_id, action, expected_version: 1,
        idempotency_key: `decision-${index}`, ...overrides,
      })
    const stored = async () => (await h.api('GET', `${SUGGEST}/${batch.batch_id}`)).body as AiChunkBatch
    const cards = () => h.db.rows<{ text: string; revision: number }>('SELECT text, revision FROM study_items ORDER BY rowid')
    return { h, batch, decide, stored, cards }
  }
  const detail = (reply: { status: number; body: { detail: unknown } }) => [reply.status, reply.body.detail]

  it('accepts a candidate, creates the card and replays the same response', async () => {
    const { h, batch, decide, stored, cards } = await prepared()
    const reply = await decide(0, 'accept')
    const body = reply.body as DecisionResponse
    expect(reply.status).toBe(200)
    expect(body).toMatchObject({
      created: true, warnings: [],
      candidate: { state: 'accepted', version: 2, accepted_study_item_id: body.study_item!.id, existing_study_item_active: true },
      study_item: {
        kind: 'chunk', text: 'As far as I know', meaning: '含义', usage: '用法', example: TEXT, target_language: 'zh-CN', revision: 1,
        provenance: [{ source_type: 'ai_text', source_label: 'Synthetic', source_text: TEXT, evidence_start: 0, evidence_end: 16 }],
      },
    })
    expect((await h.api('GET', '/api/study-bank/items')).body.items).toEqual([body.study_item])
    expect((await stored()).candidates).toEqual([body.candidate, batch.candidates[1]])
    expect((await decide(0, 'accept')).body).toEqual(body)
    expect(cards()).toHaveLength(1)
    expect(detail(await decide(0, 'reject'))).toEqual([409, 'Idempotency key was already used for another decision'])
    expect(detail(await decide(0, 'accept', { idempotency_key: 'decision-new' }))).toEqual([409, 'Candidate decision is stale'])
  })

  it('accepts an edit only when it is still grounded', async () => {
    const { decide, cards } = await prepared()
    const edit = { text: 'it depends on', suggested_meaning_zh: '取决于', usage_note: '', example: '' }
    expect(detail(await decide(1, 'edit_and_accept', { edit: { ...edit, text: 'look forward to' } }))).toEqual([422, 'Candidate text is not grounded in the authorized source'])
    expect((await decide(1, 'edit_and_accept')).status).toBe(422)
    expect(cards()).toEqual([])
    expect((await decide(1, 'edit_and_accept', { edit })).body).toMatchObject({
      candidate: { state: 'edited_and_accepted', text: 'it depends on', suggested_meaning_zh: '取决于', evidence: { evidence_start: 18, evidence_end: 31 } },
      study_item: { text: 'it depends on', meaning: '取决于', usage: '', example: '' },
    })
  })

  it('merges into an existing card and reports it as not created', async () => {
    const { h, decide, cards } = await prepared()
    await h.save(card('as far as i know', { meaning: 'kept' }))
    const { body } = await decide(0, 'accept')
    expect(body).toMatchObject({ created: false, study_item: { meaning: 'kept', usage: '用法', revision: 2 }, candidate: { text: 'as far as i know' } })
    expect(cards()).toEqual([{ text: 'as far as i know', revision: 2 }])
  })

  it('rejects without creating a card, also when no provider is configured any more', async () => {
    const { h, decide, cards } = await prepared()
    h.env.AI_PROVIDER = ''
    expect((await decide(0, 'reject')).body).toMatchObject({ candidate: { state: 'rejected', version: 2 }, study_item: null, created: false })
    expect(detail(await decide(1, 'accept'))).toEqual([422, 'Unverified candidate source'])
    expect(cards()).toEqual([])
  })

  it('refuses candidates from a mock adapter or a mock model', async () => {
    const flagged = await prepared({ candidates: [proposal('depends on', { quality_flags: ['mock_adapter'] })] })
    expect(detail(await flagged.decide(0, 'accept'))).toEqual([422, 'Unverified candidate source'])
    for (const model of ['mock-chunk-organizer', 'MOCK', 'gemini/another-model']) {
      const { h, decide, cards } = await prepared()
      h.db.sqlite.prepare("UPDATE ai_chunk_batches SET candidates_json = json_set(candidates_json, '$[0].proposal_model', ?)").run(model)
      expect(detail(await decide(0, 'accept'))).toEqual([422, 'Unverified candidate source'])
      expect(cards()).toEqual([])
      expect(h.db.rows("SELECT * FROM idempotency_records WHERE scope = 'chunk_decision'")).toEqual([])
    }
  })

  it('expires a batch after 30 days', async () => {
    const { h, decide, stored, cards } = await prepared()
    await decide(1, 'reject')
    h.state.now = START + 30 * 86_400_000
    expect(detail(await decide(0, 'accept'))).toEqual([409, 'Candidate batch has expired'])
    expect(detail(await decide(0, 'accept'))).toEqual([409, 'Candidate batch has expired'])
    const batch = await stored()
    expect(batch.status).toBe('expired')
    expect(batch.candidates.map(({ state, version }: AiChunkCandidate) => [state, version])).toEqual([['expired', 2], ['rejected', 2]])
    expect(cards()).toEqual([])
  })

  it('answers 404 for unknown batches and candidates and 409 for a wrong version', async () => {
    const { h, decide } = await prepared()
    expect((await decide(0, 'accept', { candidate_id: 'unknown' })).status).toBe(404)
    expect((await h.api('POST', `${SUGGEST}/${'0'.repeat(32)}/decisions`, { candidate_id: 'x', action: 'reject', expected_version: 1, idempotency_key: 'decision-x' })).status).toBe(404)
    expect(detail(await decide(0, 'accept', { expected_version: 2 }))).toEqual([409, 'Candidate decision is stale'])
  })

  // Reads of an accepting decision: idempotency key, batch, existing card. Then the batch write.
  const BEFORE_WRITE = 3

  it('never saves the card when the candidate was decided between read and write', async () => {
    const { h, decide, stored, cards } = await prepared()
    h.db.before(BEFORE_WRITE, () => decide(0, 'reject', { idempotency_key: 'decision-other' }))
    expect(detail(await decide(0, 'accept'))).toEqual([409, 'Candidate decision is stale'])
    expect(cards()).toEqual([])
    expect((await stored()).candidates[0]).toMatchObject({ state: 'rejected', version: 2 })
    expect(h.db.rows("SELECT idempotency_key FROM idempotency_records WHERE scope = 'chunk_decision'")).toEqual([{ idempotency_key: 'decision-other' }])
  })

  it('shows why the guard is needed: without it D1 would commit the card after a 0-row update', async () => {
    const { h, batch, decide, cards } = await prepared()
    await decide(0, 'reject')
    const miss = h.db.prepare("UPDATE ai_chunk_batches SET status = 'ready' WHERE batch_id = ? AND json_extract(candidates_json, '$[0].state') = 'proposed'").bind(batch.batch_id)
    const write = h.db.prepare("INSERT INTO idempotency_records (owner_id, scope, idempotency_key, fingerprint, status, batch_id, created_at, created_at_ms, expires_at, expires_at_ms) VALUES ('o', 'chunk_decision', 'unguarded', ?, 'completed', 'b', '', 0, '', 0)").bind('0'.repeat(64))
    await h.db.batch([miss, write])
    expect(h.db.rows("SELECT idempotency_key FROM idempotency_records WHERE owner_id = 'o'")).toHaveLength(1)
    expect(cards()).toEqual([])
  })

  it('does not save the card when the batch expires between read and write', async () => {
    const { h, decide, cards } = await prepared()
    h.db.before(BEFORE_WRITE, () => h.db.sqlite.exec("UPDATE ai_chunk_batches SET status = 'expired'"))
    expect(detail(await decide(0, 'accept'))).toEqual([409, 'Candidate batch has expired'])
    expect(cards()).toEqual([])
  })

  it('returns the winner\'s response to a concurrent request with the same key', async () => {
    const { h, decide, cards } = await prepared()
    let winner: unknown
    h.db.before(BEFORE_WRITE, async () => { winner = (await decide(0, 'accept')).body })
    expect((await decide(0, 'accept')).body).toEqual(winner)
    expect(cards()).toHaveLength(1)
  })

  it('rejects the same key for another candidate decided concurrently', async () => {
    const { h, decide, stored, cards } = await prepared()
    h.db.before(BEFORE_WRITE, () => decide(1, 'accept', { idempotency_key: 'decision-shared' }))
    expect(detail(await decide(0, 'accept', { idempotency_key: 'decision-shared' }))).toEqual([409, 'Idempotency key was already used for another decision'])
    expect(cards()).toEqual([{ text: 'depends on', revision: 1 }])
    expect((await stored()).candidates.map((candidate) => candidate.state)).toEqual(['proposed', 'accepted'])
  })

  it('keeps both decisions on sibling candidates', async () => {
    const { h, decide, stored, cards } = await prepared()
    h.db.before(BEFORE_WRITE, () => decide(1, 'accept'))
    expect((await decide(0, 'accept')).status).toBe(200)
    expect((await stored()).candidates.map((candidate) => candidate.state)).toEqual(['accepted', 'accepted'])
    expect(cards()).toHaveLength(2)
  })

  describe('when the card already exists', () => {
    const EDIT = { text: 'As far as I know', suggested_meaning_zh: '含义', usage_note: '用法', example: '' }
    const STALE = [409, 'Study Bank item state is stale']
    const decisionKeys = (h: Harness) => h.db.rows("SELECT idempotency_key FROM idempotency_records WHERE scope = 'chunk_decision'")

    /** `unchanged`: accepting adds nothing to the card, so no card write is planned. */
    async function withCard(unchanged: boolean) {
      const context = await prepared()
      const evidence = { source_type: 'ai_text', source_label: 'Synthetic', source_text: TEXT, evidence_start: 0, evidence_end: 16 }
      const [item] = await context.h.save(card('As far as I know', unchanged
        ? { meaning: 'kept', usage: 'kept', example: 'kept', provenance: [evidence] }
        : {}))
      context.h.state.now += 1_000
      return { ...context, item: item!, path: `/api/study-bank/items/${item!.id}` }
    }

    it('accepts an unchanged card without touching it, and replays', async () => {
      const { h, decide, item } = await withCard(true)
      const reply = await decide(0, 'accept')
      expect(reply).toMatchObject({ status: 200, body: { created: false, study_item: item, candidate: { state: 'accepted' } } })
      expect((await h.api('GET', '/api/study-bank/items')).body.items).toEqual([item])
      expect((await decide(0, 'accept')).body).toEqual(reply.body)
      expect(h.db.queries).toBe(1)
    })

    it.each([
      ['accept', true], ['accept', false], ['edit_and_accept', true], ['edit_and_accept', false],
    ] as const)('%s answers 409 when the card is deleted before the write (unchanged: %s)', async (action, unchanged) => {
      const { h, batch, decide, stored, cards, path } = await withCard(unchanged)
      const overrides = action === 'accept' ? {} : { edit: EDIT }
      h.db.before(BEFORE_WRITE, () => h.api('DELETE', `${path}?expected_revision=1`))
      expect(detail(await decide(0, action, overrides))).toEqual(STALE)
      expect(cards()).toEqual([])
      expect(await stored()).toEqual(batch)
      expect(decisionKeys(h)).toEqual([])

      const retry = await decide(0, action, overrides)
      expect(retry).toMatchObject({ status: 200, body: { created: true, study_item: { revision: 1 } } })
      expect((await h.api('GET', '/api/study-bank/items')).body.items).toEqual([retry.body.study_item])
      expect((await decide(0, action, overrides)).body).toEqual(retry.body)
    })

    it.each([true, false])('answers 409 when the card is edited before the write (unchanged: %s)', async (unchanged) => {
      const { h, batch, decide, stored, item, path } = await withCard(unchanged)
      h.db.before(BEFORE_WRITE, () => h.api('PATCH', path, { meaning: 'concurrent', expected_revision: 1 }))
      expect(detail(await decide(0, 'accept'))).toEqual(STALE)
      expect((await h.api('GET', '/api/study-bank/items')).body.items).toMatchObject([{ id: item.id, meaning: 'concurrent', revision: 2 }])
      expect(await stored()).toEqual(batch)
      expect(decisionKeys(h)).toEqual([])
      expect((await decide(0, 'accept')).body).toMatchObject({
        created: false, study_item: { id: item.id, meaning: 'concurrent', revision: unchanged ? 2 : 3 },
      })
    })

    it('still replays the winner when the same key is accepted concurrently', async () => {
      const { h, decide, item } = await withCard(true)
      h.db.before(BEFORE_WRITE, () => decide(0, 'accept'))
      expect(await decide(0, 'accept')).toMatchObject({ status: 200, body: { study_item: item } })
    })
  })

  it('merges when the same card is inserted concurrently by a bulk save', async () => {
    const { h, decide, cards } = await prepared()
    h.db.before(BEFORE_WRITE, () => h.save(card('As far as I know', { meaning: 'bulk' })))
    expect((await decide(0, 'accept')).body).toMatchObject({ created: false, study_item: { meaning: 'bulk', revision: 2 } })
    expect(cards()).toHaveLength(1)
  })

  it('lets exactly one of several simultaneous decisions win', async () => {
    const { decide, cards } = await prepared()
    const replies = await Promise.all(['accept', 'reject', 'accept'].map((action, index) =>
      decide(0, action, { idempotency_key: `decision-race-${index}` })))
    expect(replies.map((reply) => reply.status).sort()).toEqual([200, 409, 409])
    const accepted = replies.some((reply) => reply.status === 200 && reply.body.study_item !== null)
    expect(cards()).toHaveLength(accepted ? 1 : 0)
  })
})

describe('offline contract', () => {
  it('fails on any unmocked network access', async () => {
    await expect(fetch('https://example.test')).rejects.toThrow('Unmocked network access')
  })
})
