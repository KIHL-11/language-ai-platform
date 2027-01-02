import { afterEach, describe, expect, it, vi } from 'vitest'
import { ORIGIN, TOKEN, card, harness } from './support/harness'

afterEach(() => vi.restoreAllMocks())
const ITEMS = '/api/study-bank/items'

describe('deployment mode', () => {
  it('reports personal mode without authentication, even when no token is configured', async () => {
    for (const env of [{}, { APP_ACCESS_TOKEN: '' }]) {
      const reply = await harness(env).raw('/api/deployment', { headers: { Origin: ORIGIN } })
      expect(reply).toMatchObject({ status: 200, body: { mode: 'personal' } })
      expect(reply.headers.get('Access-Control-Allow-Origin')).toBe(ORIGIN)
    }
  })
})

describe('bearer token', () => {
  it('rejects missing, malformed and wrong tokens on every other API path', async () => {
    const h = harness()
    const wrong = [undefined, '', TOKEN, `Basic ${TOKEN}`, 'Bearer ', `Bearer ${TOKEN}x`, `Bearer ${TOKEN.slice(0, -1)}`, `Bearer ${TOKEN} x`]
    for (const value of wrong) {
      const reply = await h.raw(ITEMS, { headers: value === undefined ? {} : { Authorization: value } })
      expect(reply.status, String(value)).toBe(401)
      expect(reply.headers.get('WWW-Authenticate')).toBe('Bearer')
    }
    for (const [method, path] of [
      ['POST', `${ITEMS}/bulk`], ['PATCH', `${ITEMS}/x`], ['DELETE', `${ITEMS}/x`], ['GET', '/api/review/summary'],
      ['GET', '/api/review/queue'], ['POST', '/api/review/items/x/rate'], ['POST', '/api/ai/chunk-suggestions'],
      ['GET', '/api/ai/chunk-suggestions/x'], ['POST', '/api/ai/chunk-suggestions/x/decisions'], ['GET', '/api/unknown'],
      ['POST', '/api/deployment'], ['GET', '/api/topics'], ['GET', '/api/topics/x'], ['POST', '/api/topics/x/preview'],
      ['GET', '/api/topics/x/attempts'], ['POST', '/api/topics/x/attempts'], ['GET', '/api/topics/x/attempts/y'],
      ['POST', '/api/topics/x/attempts/y/turns'], ['POST', '/api/topics/x/attempts/y/finish'],
    ] as const) {
      expect((await h.raw(path, { method })).status, `${method} ${path}`).toBe(401)
    }
    expect(h.db.queries).toBe(0)
  })

  it('fails closed when the token is missing, empty or blank', async () => {
    for (const configured of [undefined, '', '   ']) {
      const h = harness({ APP_ACCESS_TOKEN: configured })
      for (const sent of ['Bearer ', 'Bearer undefined', `Bearer ${TOKEN}`, 'Bearer    ']) {
        const reply = await h.raw(ITEMS, { headers: { Authorization: sent, Origin: ORIGIN } })
        expect(reply.status).toBe(503)
        expect(reply.body.detail.code).toBe('access_token_not_configured')
      }
      expect(h.db.queries).toBe(0)
    }
  })

  it('compares digests of equal length whatever the supplied length', async () => {
    const digest = vi.spyOn(crypto.subtle, 'digest')
    await harness().raw(ITEMS, { headers: { Authorization: 'Bearer x' } })
    expect(digest).toHaveBeenCalledTimes(2)
  })

  it('maps every request to one stable owner and ignores the client user_id', async () => {
    const h = harness()
    const [saved] = await h.save(card('take it easy', { user_id: 'browser-a' }))
    expect(saved!.user_id).toBe('personal-owner')
    const other = await h.api('GET', `${ITEMS}?user_id=browser-b`)
    expect(other.body.items).toEqual([saved])
    expect((await h.save(card('take it easy', { user_id: 42 })))[0]!.id).toBe(saved!.id)
    const { user_id: _, ...anonymous } = card('take it easy')
    expect((await h.save(anonymous))[0]!.id).toBe(saved!.id)
  })
})

describe('CORS', () => {
  it('answers preflight without authentication and without credentials or wildcards', async () => {
    const reply = await harness().raw(`${ITEMS}/bulk`, {
      method: 'OPTIONS', headers: { Origin: ORIGIN, 'Access-Control-Request-Method': 'POST' },
    })
    expect(reply.status).toBe(204)
    expect(reply.headers.get('Access-Control-Allow-Origin')).toBe(ORIGIN)
    expect(reply.headers.get('Access-Control-Allow-Methods')).toBe('GET, POST, PATCH, DELETE, OPTIONS')
    expect(reply.headers.get('Access-Control-Allow-Headers')).toBe('Authorization, Content-Type')
    expect(reply.headers.get('Access-Control-Allow-Credentials')).toBeNull()
    expect(reply.headers.get('Vary')).toBe('Origin')
  })

  it('matches origins exactly and never treats the allowlist as a pattern', async () => {
    const refused: [string, string][] = [
      [ORIGIN, `${ORIGIN}.evil.test`], [ORIGIN, 'http://app.example.test'], [ORIGIN, `${ORIGIN}:8443`], [ORIGIN, 'null'],
      ['*', ORIGIN], ['', ORIGIN], [`${ORIGIN}/`, ORIGIN], ['null', 'null'], ['https://*.example.test', ORIGIN],
    ]
    for (const [configured, origin] of refused) {
      const h = harness({ ALLOWED_ORIGINS: configured })
      for (const method of ['GET', 'OPTIONS']) {
        const reply = await h.api(method, ITEMS, undefined, { Origin: origin })
        expect(reply.status, `${configured} <- ${origin}`).toBe(403)
        expect(reply.headers.get('Access-Control-Allow-Origin')).toBeNull()
      }
    }
    const several = harness({ ALLOWED_ORIGINS: `http://localhost:5173, ${ORIGIN}` })
    expect((await several.api('GET', ITEMS)).headers.get('Access-Control-Allow-Origin')).toBe(ORIGIN)
  })

  it('adds CORS headers to every error status for an allowed origin', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    const ai = { source_language: 'en', source: { source_type: 'manual_text', text: 'a b' }, idempotency_key: 'synthetic-key' }
    const broken = harness()
    broken.db.sqlite.exec('DROP TABLE study_items')
    const { AI_ENV } = await import('./support/harness')
    const upstream = harness(AI_ENV)
    upstream.upstreamJson('not json')
    const crashing = harness()
    Object.defineProperty(crashing.env, 'DB', { get: () => { throw new TypeError('secret detail') } })

    const replies = {
      401: await h.raw(ITEMS, { headers: { Origin: ORIGIN } }),
      404: await h.api('GET', '/api/nope'),
      405: await h.api('PUT', ITEMS),
      409: await h.api('PATCH', `${ITEMS}/${item!.id}`, { note: 'x' }),
      413: await h.api('PATCH', `${ITEMS}/${item!.id}`, { note: 'x'.repeat(70_000) }),
      422: await h.api('POST', `${ITEMS}/bulk`, { items: [] }),
      500: await crashing.api('GET', ITEMS),
      502: await upstream.api('POST', '/api/ai/chunk-suggestions', ai),
      503: await broken.api('GET', ITEMS),
    }
    for (const [status, reply] of Object.entries(replies)) {
      expect(reply.status).toBe(Number(status))
      expect(reply.headers.get('Access-Control-Allow-Origin'), status).toBe(ORIGIN)
      expect(reply.headers.get('Access-Control-Allow-Credentials')).toBeNull()
      expect(reply.body).toHaveProperty('detail')
    }
    expect(replies[500].body).toEqual({ detail: 'Internal Server Error' })
    expect(replies[503].body.detail.code).toBe('cloud_study_bank_unavailable')
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toContain('secret detail')
  })
})

describe('request parsing', () => {
  it('reports malformed JSON and invalid UTF-8 as 422', async () => {
    const h = harness()
    for (const body of ['{', '', new Uint8Array([0x22, 0xff, 0x22])]) {
      const reply = await h.raw(`${ITEMS}/bulk`, { method: 'POST', body, headers: { Authorization: `Bearer ${TOKEN}` } })
      expect(reply.status).toBe(422)
      expect(reply.body.detail[0].type).toBe('json_invalid')
    }
  })

  it('does not echo rejected input', async () => {
    const reply = await harness().api('POST', `${ITEMS}/bulk`, { items: [card('x'.repeat(501))], secret: 'do-not-echo' })
    expect(reply.status).toBe(422)
    expect(reply.body.detail).toContainEqual(expect.objectContaining({ type: 'string_too_long', loc: ['body', 'items', 0, 'text'] }))
    expect(JSON.stringify(reply.body)).not.toContain('do-not-echo')
  })
})
