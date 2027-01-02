import { DatabaseSync } from 'node:sqlite'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { migrations } from './support/d1'
import { AI_ENV, type Harness, ORIGIN, START, TOKEN, card, harness } from './support/harness'

afterEach(() => vi.restoreAllMocks())

const TOPIC = 'en-friends-reunion'
const BASE = `/api/topics/${TOPIC}/attempts`
const STALE = { status: 409, body: { detail: 'Topic attempt state is stale' } }
const KEY_REUSED = { status: 409, body: { detail: 'Idempotency key payload changed' } }
const NOT_FOUND = { status: 404, body: { detail: 'Topic resource not found' } }

const start = (h: Harness, body: object = {}, base = BASE) =>
  h.api('POST', base, { target_ids: [], topic_version: 1, idempotency_key: 'start-key', ...body })
const turn = (h: Harness, id: string, expected: number, body: object = {}) =>
  h.api('POST', `${BASE}/${id}/turns`, { expected_event_count: expected, text: 'Hello', topic_version: 1, idempotency_key: `turn-key-${expected}`, ...body })
const finish = (h: Harness, id: string, expected: number, body: object = {}) =>
  h.api('POST', `${BASE}/${id}/finish`, { expected_event_count: expected, interrupted: false, topic_version: 1, idempotency_key: `finish-key-${expected}`, ...body })
const started = async (h: Harness): Promise<string> => (await start(h)).body.session_id

/** Everything a topic write may touch, to prove that a refused one left nothing behind. */
const snapshot = (h: Harness) => ({
  sessions: h.db.rows('SELECT * FROM topic_sessions ORDER BY session_id'),
  records: h.db.rows('SELECT * FROM idempotency_records ORDER BY scope, idempotency_key'),
  cards: h.db.rows('SELECT * FROM study_items ORDER BY id'),
})

describe('catalog', () => {
  it('filters by language and level and never exposes the selection keywords', async () => {
    const h = harness()
    const list = async (query = '') => (await h.api('GET', `/api/topics${query}`)).body
    const all = await list()
    expect(all.catalog_version).toBe(1)
    expect(all.topics).toHaveLength(14)
    expect(all.topics[0]).toEqual({
      topic_id: TOPIC, version: 1, language: 'en', level: 'B1', label: 'Meeting an old friend',
      scenario: expect.any(String), goal: expect.any(String), learner_role: 'An old friend', partner_role: 'Your returning friend',
      success_criteria: expect.any(Array), guided_prompts: expect.any(Array), support_expressions: expect.any(Array), state: 'published',
    })
    const ids = (body: { topics: { topic_id: string }[] }) => body.topics.map((topic) => topic.topic_id)
    expect((await list('?language=de')).topics).toHaveLength(7)
    expect(ids(await list('?language=de&level=C1'))).toEqual(['de-workplace-meeting', 'de-university-discussion'])
    expect(ids(await list('?level=B2&unknown=x'))).toEqual(['en-shared-housing', 'en-job-interview', 'de-shared-housing', 'de-job-interview'])
    for (const query of ['?language=fr', '?level=A1', '?level=']) expect((await h.api('GET', `/api/topics${query}`)).status, query).toBe(422)
    expect((await h.api('GET', `/api/topics/${TOPIC}`)).body).toEqual(all.topics[0])
    expect(h.db.queries).toBe(0)
  })

  it('answers 404 for an unknown topic on every route', async () => {
    const h = harness()
    const write = { idempotency_key: 'synthetic', expected_event_count: 0, text: 'x' }
    const { text: _, ...end } = write
    for (const [method, path, body] of [
      ['GET', '', undefined], ['POST', '/preview', {}], ['GET', '/attempts', undefined], ['POST', '/attempts', { idempotency_key: 'synthetic' }],
      ['GET', '/attempts/x', undefined], ['POST', '/attempts/x/turns', write], ['POST', '/attempts/x/finish', end],
    ] as const) expect(await h.api(method, `/api/topics/en-unknown${path}`, body), path).toMatchObject(NOT_FOUND)
  })
})

describe('preview', () => {
  it('offers active chunks of the topic language from D1 and drops archived and deleted ones', async () => {
    const h = harness()
    const [weak, fresh, archived, deleted] = await h.save(
      card('catch up soon', { meaning: '叙旧' }), card('meet a friend'), card('old friend'), card('friend of mine'),
      card('friend', { kind: 'word' }), card('unrelated phrase'), card('Freund treffen friend', { source_language: 'de' }),
    )
    await h.api('POST', `/api/review/items/${weak!.id}/rate`, { rating: 'again', expected_review_count: 0 })
    await h.api('PATCH', `/api/study-bank/items/${archived!.id}`, { active: false, expected_revision: 1 })
    await h.api('DELETE', `/api/study-bank/items/${deleted!.id}?expected_revision=1`)
    const reply = await h.api('POST', `/api/topics/${TOPIC}/preview`, { user_id: 'browser', target_limit: 5 })
    expect(reply.body).toEqual({
      topic: (await h.api('GET', `/api/topics/${TOPIC}`)).body,
      // "meet a friend" matches two keywords, which outranks the weak card.
      target_chunks: [
        { study_item_id: fresh!.id, text: 'meet a friend', meaning: '' },
        { study_item_id: weak!.id, text: 'catch up soon', meaning: '叙旧' },
      ],
      lifecycle: ['setup', 'preview', 'connecting', 'live', 'ended', 'feedback', 'saved'],
      evidence_notice: expect.stringContaining('exact normalized matches'),
    })
  })

  it('limits the number of chunks', async () => {
    const h = harness()
    await h.save(...Array.from({ length: 7 }, (_, index) => card(`friend number ${index}`)))
    const count = async (body: object) => (await h.api('POST', `/api/topics/${TOPIC}/preview`, body)).body.target_chunks.length
    expect([await count({}), await count({ target_limit: 3 })]).toEqual([5, 3])
    for (const body of [{ target_limit: 2 }, { target_limit: 6 }, { level: 'B1' }, []]) {
      expect((await h.api('POST', `/api/topics/${TOPIC}/preview`, body)).status).toBe(422)
    }
  })
})

describe('one practice session', () => {
  it('runs from start through turns to feedback and stays readable', async () => {
    const h = harness()
    const [target] = await h.save(card("let's catch up", { meaning: '叙旧' }))
    const before = h.db.rows('SELECT * FROM study_items')
    const first = await start(h, { target_ids: [target!.id, target!.id], user_id: 'ignored' })
    const unused = { study_item_id: target!.id, text: "let's catch up", meaning: '叙旧', use_count: 0, first_used_turn: null, last_used_turn: null, evidence: [] }
    const state = {
      session_id: expect.any(String), topic_id: TOPIC, topic_version: 1, phase: 'live', event_count: 0, learner_turn_count: 0,
      target_usage: [unused], prompt: 'It has been a long time. What has changed for you?',
    }
    expect(first).toMatchObject({ status: 200, body: state })
    expect(Object.keys(first.body).sort()).toEqual(Object.keys(state).sort())
    const id = first.body.session_id
    expect((await h.api('GET', `${BASE}/${id}`)).body).toEqual({ state: first.body, turns: [], feedback: null, status: 'active' })

    h.state.now += 1_000
    const second = await turn(h, id, 0, { text: '  Recently:  LET’S catch\u3000up  ' })
    const used = { ...unused, use_count: 1, first_used_turn: 1, last_used_turn: 1, evidence: ['Recently: LET’S catch up'] }
    const reply = 'What have you been doing lately?'
    expect(second.body).toEqual({
      state: { ...first.body, event_count: 2, learner_turn_count: 1, target_usage: [used], prompt: reply }, agent_reply: reply,
    })
    const last = await finish(h, id, 2)
    expect(last.body.state).toEqual({ ...second.body.state, event_count: 3, phase: 'saved', prompt: null })
    expect(last.body.feedback).toMatchObject({
      topic_id: TOPIC, topic_version: 1, completion: 'completed', learner_turn_count: 1, target_usage: [used], corrections: [],
      checkpoints: [
        { checkpoint_id: 'recent-news', observed: true, evidence: 'Recently: LET’S catch up' },
        // Checkpoint terms tell ’ and ' apart, as in Python; target usage does not.
        { checkpoint_id: 'next-plan', observed: false, evidence: null },
      ],
    })
    expect((await h.api('GET', `${BASE}/${id}`)).body).toEqual({
      ...last.body, status: 'completed',
      turns: [
        { sequence: 1, role: 'learner', text: 'Recently: LET’S catch up', created_at: new Date(START + 1_000).toISOString(), provider_turn_id: null },
        { sequence: 2, role: 'agent', text: reply, created_at: new Date(START + 1_000).toISOString(), provider_turn_id: null },
      ],
    })
    // Practice never changes the Study Bank or the review schedule.
    expect(h.db.rows('SELECT * FROM study_items')).toEqual(before)
  })

  it('refuses writes to an ended session and records the interruption', async () => {
    const h = harness()
    const id = await started(h)
    const ended = await finish(h, id, 0, { interrupted: true })
    expect(ended.body).toMatchObject({ state: { event_count: 1, phase: 'saved' }, feedback: { completion: 'interrupted' } })
    expect((await h.api('GET', `${BASE}/${id}`)).body.status).toBe('interrupted')
    const before = snapshot(h)
    for (const expected of [0, 1]) {
      expect(await turn(h, id, expected)).toMatchObject(STALE)
      expect(await finish(h, id, expected, { idempotency_key: 'another-key' })).toMatchObject(STALE)
    }
    expect(snapshot(h)).toEqual(before)
  })

  it('accepts 40 turns and refuses the next exchange', async () => {
    const h = harness()
    const id = await started(h)
    for (let count = 0; count < 40; count += 2) expect((await turn(h, id, count)).status, String(count)).toBe(200)
    const before = snapshot(h)
    expect(await turn(h, id, 40)).toMatchObject({ status: 422, body: { detail: 'Topic transcript limit reached' } })
    expect(snapshot(h)).toEqual(before)
    expect((await finish(h, id, 40)).body.state).toMatchObject({ event_count: 41, learner_turn_count: 20 })
  })

  it('accepts exactly 30,000 code points and refuses one more', async () => {
    const h = harness()
    const id = await started(h)
    const prompts: string[] = (await h.api('GET', `/api/topics/${TOPIC}`)).body.guided_prompts
    let total = 0
    let count = 0
    for (; 30_000 - total > 2_000 + prompts[2]!.length; count += 2) {
      total += 2_000 + prompts[Math.min(count / 2 + 1, 2)]!.length
      // Each emoji is one code point but two UTF-16 units.
      expect((await turn(h, id, count, { text: '😀'.repeat(2_000) })).status).toBe(200)
    }
    const room = 30_000 - total - prompts[2]!.length
    expect(room).toBeGreaterThan(0)
    const before = snapshot(h)
    expect(await turn(h, id, count, { text: '😀'.repeat(room + 1) })).toMatchObject({ status: 422, body: { detail: 'Topic transcript limit reached' } })
    expect(snapshot(h)).toEqual(before)
    expect((await turn(h, id, count, { text: '😀'.repeat(room) })).status).toBe(200)
    const turns: { text: string }[] = (await h.api('GET', `${BASE}/${id}`)).body.turns
    expect(turns.reduce((sum, { text }) => sum + [...text].length, 0)).toBe(30_000)
  })
})

describe('request validation', () => {
  it('answers 422 for missing, unknown and out-of-range fields without writing', async () => {
    const h = harness()
    const id = await started(h)
    const before = snapshot(h)
    const bad: [string, object][] = [
      ['', { idempotency_key: undefined }], ['', { idempotency_key: 'short' }], ['', { idempotency_key: null }], ['', { target_ids: Array(6).fill('x') }],
      ['', { topic_version: 0 }], ['', { level: 'B1' }],
    ]
    for (const [, body] of bad) expect((await start(h, body)).status, JSON.stringify(body)).toBe(422)
    for (const body of [
      { text: 'x'.repeat(2_001) }, { text: '  ' }, { text: '\x1c' }, { text: undefined }, { idempotency_key: undefined },
      { expected_event_count: undefined }, { expected_event_count: -1 }, { role: 'learner' },
    ]) expect((await turn(h, id, 0, body)).status, JSON.stringify(body)).toBe(422)
    for (const body of [{ interrupted: 'maybe' }, { idempotency_key: undefined }, { expected_event_count: undefined }, { text: 'x' }]) {
      expect((await finish(h, id, 0, body)).status, JSON.stringify(body)).toBe(422)
    }
    expect(snapshot(h)).toEqual(before)
  })

  it('answers 409 for another topic version and 404 for a session of another topic', async () => {
    const h = harness()
    const id = await started(h)
    const before = snapshot(h)
    const changed = { status: 409, body: { detail: 'Topic version changed; reload the preview' } }
    expect(await start(h, { topic_version: 2, idempotency_key: 'another-key' })).toMatchObject(changed)
    expect(await turn(h, id, 0, { topic_version: 2 })).toMatchObject(changed)
    expect(await finish(h, id, 0, { topic_version: 2 })).toMatchObject(changed)
    const other = `/api/topics/en-job-interview/attempts/${id}`
    expect(await h.api('GET', other)).toMatchObject(NOT_FOUND)
    expect(await h.api('POST', `${other}/turns`, { expected_event_count: 0, text: 'x', idempotency_key: 'another-key' })).toMatchObject(NOT_FOUND)
    expect(await h.api('GET', `${BASE}/not-an-id`)).toMatchObject(NOT_FOUND)
    expect(snapshot(h)).toEqual(before)
  })

  it('uses the shared token, CORS and method rules, and hides storage errors', async () => {
    const h = harness()
    expect((await h.raw(BASE, { headers: { Origin: ORIGIN } })).status).toBe(401)
    expect((await h.api('GET', BASE, undefined, { Origin: 'https://evil.example.test' })).status).toBe(403)
    const refused = await h.api('DELETE', BASE)
    expect([refused.status, refused.headers.get('Allow')]).toEqual([405, 'GET, POST'])
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    h.db.sqlite.exec('DROP TABLE topic_sessions')
    const broken = await start(h)
    expect(broken).toMatchObject({ status: 503, body: { detail: { code: 'topic_speaking_storage_unavailable' } } })
    expect(broken.headers.get('Access-Control-Allow-Origin')).toBe(ORIGIN)
    expect(h.db.rows('SELECT * FROM idempotency_records')).toEqual([])
    expect(TOKEN).not.toBe('')
  })
})

describe('idempotency', () => {
  it('replays the original response without counting twice, also after later changes', async () => {
    const h = harness()
    const [target] = await h.save(card('catch up'))
    const first = await start(h, { target_ids: [target!.id] })
    const id = first.body.session_id
    const second = await turn(h, id, 0)
    const last = await finish(h, id, 2)
    await h.api('DELETE', `/api/study-bank/items/${target!.id}?expected_revision=1`)
    const before = snapshot(h)
    expect((await start(h, { target_ids: [target!.id] })).body).toEqual(first.body)
    expect((await turn(h, id, 0)).body).toEqual(second.body)
    expect((await finish(h, id, 2)).body).toEqual(last.body)
    expect(snapshot(h)).toEqual(before)
  })

  it('refuses a key that was used for another request of any kind', async () => {
    const h = harness()
    const id = await started(h)
    await turn(h, id, 0)
    const before = snapshot(h)
    expect(await start(h, {}, '/api/topics/de-friends-reunion/attempts')).toMatchObject(KEY_REUSED)
    expect(await turn(h, id, 0, { text: 'Something else' })).toMatchObject(KEY_REUSED)
    expect(await turn(h, id, 2, { idempotency_key: 'turn-key-0' })).toMatchObject(KEY_REUSED)
    expect(await finish(h, id, 2, { idempotency_key: 'turn-key-0' })).toMatchObject(KEY_REUSED)
    expect(await finish(h, id, 2, { idempotency_key: 'start-key' })).toMatchObject(KEY_REUSED)
    expect(snapshot(h)).toEqual(before)
  })

  it('does not share keys with the AI chunk scopes', async () => {
    const h = harness(AI_ENV)
    h.upstreamJson({ candidates: [] })
    const body = { source_language: 'en', source: { source_type: 'manual_text', text: 'a b' }, idempotency_key: 'start-key' }
    expect((await h.api('POST', '/api/ai/chunk-suggestions', body)).status).toBe(200)
    expect((await start(h)).status).toBe(200)
    expect(h.db.rows<{ scope: string }>('SELECT scope FROM idempotency_records ORDER BY scope').map(({ scope }) => scope))
      .toEqual(['chunk_generation', 'topic_attempt'])
  })
})

describe('concurrent writers', () => {
  // 0: before the session is read, 1: before the key is looked up, 2: right before the batch.
  const MOMENTS = [0, 1, 2]

  it('lets exactly one of two different writes win and keeps nothing of the other', async () => {
    const writes = {
      turn: (h: Harness, id: string, name: string) => turn(h, id, 0, { text: `Text ${name}`, idempotency_key: `key-of-${name}` }),
      finish: (h: Harness, id: string, name: string) => finish(h, id, 0, { idempotency_key: `key-of-${name}` }),
    }
    for (const [slow, fast] of [['turn', 'turn'], ['turn', 'finish'], ['finish', 'turn'], ['finish', 'finish']] as const) {
      for (const moment of MOMENTS) {
        const h = harness()
        const id = await started(h)
        let after: ReturnType<typeof snapshot> | undefined
        h.db.before(moment, async () => {
          expect((await writes[fast](h, id, 'winner')).status).toBe(200)
          after = snapshot(h)
        })
        expect(await writes[slow](h, id, 'loser'), `${slow}/${fast} at ${moment}`).toMatchObject(STALE)
        expect(after).toBeDefined()
        expect(snapshot(h)).toEqual(after)
        expect(JSON.stringify(after)).not.toContain('loser')
      }
    }
  })

  it('replays an identical request that commits at any moment', async () => {
    for (const moment of MOMENTS) {
      const h = harness()
      const [target] = await h.save(card('catch up'))
      const requests: (() => ReturnType<typeof start>)[] = []
      let id = ''
      requests.push(() => start(h, { target_ids: [target!.id] }), () => turn(h, id, 0), () => finish(h, id, 2))
      for (const request of requests) {
        let first: Awaited<ReturnType<typeof start>> | undefined
        h.db.before(moment, async () => { first = await request() })
        const second = await request()
        expect(second.status).toBe(200)
        expect(second.body).toEqual(first!.body)
        id ||= second.body.session_id
      }
      expect(h.db.rows('SELECT event_count, status FROM topic_sessions')).toEqual([{ event_count: 3, status: 'completed' }])
      expect(h.db.rows('SELECT COUNT(*) AS n FROM idempotency_records')).toEqual([{ n: 3 }])
    }
  })

  it('answers 409 when the same key commits another body first', async () => {
    for (const moment of MOMENTS) {
      const h = harness()
      const id = await started(h)
      h.db.before(moment, () => turn(h, id, 0, { text: 'First' }))
      expect(await turn(h, id, 0, { text: 'Second' })).toMatchObject(KEY_REUSED)
      h.db.before(moment === 2 ? 1 : 0, () => start(h, { idempotency_key: 'shared-key' }))
      expect(await start(h, { idempotency_key: 'shared-key' }, '/api/topics/de-friends-reunion/attempts')).toMatchObject(KEY_REUSED)
      expect(h.db.rows('SELECT COUNT(*) AS n FROM topic_sessions')).toEqual([{ n: 2 }])
    }
  })

  it('survives really interleaved requests', async () => {
    const h = harness()
    const id = await started(h)
    const same = await Promise.all(Array.from({ length: 4 }, () => turn(h, id, 0)))
    expect(same.map(({ status }) => status)).toEqual([200, 200, 200, 200])
    expect(new Set(same.map(({ body }) => JSON.stringify(body))).size).toBe(1)
    const different = await Promise.all([1, 2, 3].map((n) => turn(h, id, 2, { idempotency_key: `different-${n}` })))
    expect(different.map(({ status }) => status).sort()).toEqual([200, 409, 409])
    expect(h.db.rows('SELECT event_count FROM topic_sessions')).toEqual([{ event_count: 4 }])
    expect(h.db.rows('SELECT COUNT(*) AS n FROM idempotency_records')).toEqual([{ n: 3 }])
  })
})

describe('targets at the start of a session', () => {
  it('refuses unknown, archived, foreign-language and word targets', async () => {
    const h = harness()
    const [good, archived, german, word] = await h.save(
      card('catch up'), card('old friend'), card('Freund treffen', { source_language: 'de' }), card('friend', { kind: 'word' }),
    )
    await h.api('PATCH', `/api/study-bank/items/${archived!.id}`, { active: false, expected_revision: 1 })
    const before = snapshot(h)
    for (const id of [archived!.id, german!.id, word!.id, '0'.repeat(32), 'not-an-id', '']) {
      expect(await start(h, { target_ids: [good!.id, id] }), id).toMatchObject(NOT_FOUND)
    }
    expect(snapshot(h)).toEqual(before)
  })

  it('never creates a session for a card that disappears before the commit', async () => {
    const path = (id: string) => `/api/study-bank/items/${id}`
    for (const remove of [
      (h: Harness, id: string) => h.api('DELETE', `${path(id)}?expected_revision=1`),
      (h: Harness, id: string) => h.api('PATCH', path(id), { active: false, expected_revision: 1 }),
    ]) {
      for (const moment of [0, 1, 2]) {
        const h = harness()
        const [kept, lost] = await h.save(card('catch up'), card('meet a friend'))
        h.db.before(moment, async () => expect((await remove(h, lost!.id)).status).toBeLessThan(300))
        expect(await start(h, { target_ids: [kept!.id, lost!.id] }), String(moment)).toMatchObject(NOT_FOUND)
        expect(h.db.rows('SELECT * FROM topic_sessions')).toEqual([])
        expect(h.db.rows('SELECT * FROM idempotency_records')).toEqual([])
      }
    }
  })

  it('takes the new wording of a card that is edited before the commit', async () => {
    const h = harness()
    const [target] = await h.save(card('catch up', { meaning: 'old' }))
    h.db.before(2, () => h.api('PATCH', `/api/study-bank/items/${target!.id}`, { meaning: 'new', expected_revision: 1 }))
    const reply = await start(h, { target_ids: [target!.id] })
    expect(reply.body.target_usage).toMatchObject([{ text: 'catch up', meaning: 'new' }])
    expect(h.db.rows('SELECT COUNT(*) AS n FROM topic_sessions')).toEqual([{ n: 1 }])
  })

  it('does not retry for a review that leaves the wording alone', async () => {
    const h = harness()
    const [target] = await h.save(card('catch up'))
    h.db.before(2, () => h.api('POST', `/api/review/items/${target!.id}/rate`, { rating: 'good', expected_review_count: 0 }))
    expect((await start(h, { target_ids: [target!.id] })).status).toBe(200)
    expect(h.db.batches).toBe(1)
  })

  it('stays within the D1 limits with the most targets', async () => {
    const h = harness()
    const saved = await h.save(...Array.from({ length: 5 }, (_, index) => card(`friend number ${index}`)))
    const reply = await start(h, { target_ids: saved.map(({ id }) => id).reverse() })
    expect(reply.body.target_usage.map((usage: { study_item_id: string }) => usage.study_item_id)).toEqual(saved.map(({ id }) => id).reverse())
    expect(h.db.queries).toBe(5)
    expect(h.db.maxParameters).toBeLessThanOrEqual(10)
  })
})

describe('history', () => {
  const history = async (h: Harness, topic = TOPIC) => (await h.api('GET', `/api/topics/${topic}/attempts?user_id=x`)).body.session_ids
  const create = async (h: Harness, name: string, topic = TOPIC): Promise<string> =>
    (await start(h, { idempotency_key: `history-${name}` }, `/api/topics/${topic}/attempts`)).body.session_id

  it('lists the ten most recently created sessions of this topic', async () => {
    const h = harness()
    const ids: string[] = []
    for (let index = 0; index < 12; index += 1) {
      h.state.now += 1_000
      ids.push(await create(h, String(index)))
    }
    await create(h, 'other', 'de-friends-reunion')
    expect(await history(h)).toEqual(ids.slice(2).reverse())
    expect(await history(h, 'en-job-interview')).toEqual([])
  })

  it('keeps the order when an older session is continued', async () => {
    const h = harness()
    const older = await create(h, 'older')
    h.state.now += 1_000
    const newer = await create(h, 'newer')
    h.state.now += 1_000
    await turn(h, older, 0)
    await finish(h, older, 2)
    expect(await history(h)).toEqual([newer, older])
    expect(h.db.rows(`SELECT created_at_ms, updated_at_ms FROM topic_sessions WHERE session_id = '${older}'`))
      .toEqual([{ created_at_ms: START, updated_at_ms: START + 2_000 }])
  })

  it('orders sessions created in the same millisecond by id, ascending, through the index', async () => {
    const h = harness()
    const ids = [await create(h, 'a'), await create(h, 'b'), await create(h, 'c')]
    expect(await history(h)).toEqual([...ids].sort())
    const [plan] = h.db.rows<{ detail: string }>(
      "EXPLAIN QUERY PLAN SELECT session_id FROM topic_sessions WHERE owner_id = 'x' AND topic_id = 'y' ORDER BY created_at_ms DESC, session_id LIMIT 10",
    )
    expect(plan!.detail).toContain('topic_sessions_recent')
  })
})

describe('migration 0002', () => {
  it('keeps all data of 0001 and the rules of the rebuilt table', async () => {
    // Real rows, written by the Worker and then moved into a database that only has 0001.
    const source = harness(AI_ENV)
    await source.save(card('take it easy'))
    source.upstreamJson({ candidates: [{ text: 'catch up', evidence_segment_id: 'manual:0' }] })
    const ai = { source_language: 'en', source: { source_type: 'manual_text', text: 'We catch up' } }
    const batch = (await source.api('POST', '/api/ai/chunk-suggestions', { ...ai, idempotency_key: 'generation-key' })).body
    await source.api('POST', `/api/ai/chunk-suggestions/${batch.batch_id}/decisions`, {
      candidate_id: batch.candidates[0].candidate_id, action: 'accept', expected_version: 1, idempotency_key: 'decision-key',
    })
    const old = new DatabaseSync(':memory:')
    old.exec(migrations[0]!)
    const tables = ['study_items', 'ai_chunk_batches', 'idempotency_records']
    for (const table of tables) {
      for (const row of source.db.rows(`SELECT * FROM ${table}`)) {
        old.prepare(`INSERT INTO ${table} (${Object.keys(row).join(', ')}) VALUES (${Object.keys(row).map(() => '?').join(', ')})`)
          .run(...Object.values(row) as string[])
      }
    }
    old.exec(`INSERT INTO idempotency_records (owner_id, scope, idempotency_key, fingerprint, status, lease_token, lease_expires_at_ms, created_at, created_at_ms, expires_at, expires_at_ms)
      VALUES ('personal-owner', 'chunk_generation', 'pending-key', '${'f'.repeat(64)}', 'pending', 'lease', 5, 'x', 1, 'y', 2)`)
    const read = () => tables.map((table) => old.prepare(`SELECT * FROM ${table} ORDER BY 1, 2, 3`).all())
    const indexes = () => old.prepare("SELECT name, sql FROM sqlite_schema WHERE type = 'index' AND tbl_name = 'idempotency_records' AND sql IS NOT NULL ORDER BY name").all()
    const before = { data: read(), indexes: indexes() }
    expect(before.data.map((rows) => rows.length)).toEqual([2, 1, 3])
    old.exec(migrations[1]!)
    expect({ data: read(), indexes: indexes() }).toEqual(before)

    const insert = (scope: string, batchId: string | null, response: string | null) => old.prepare(
      `INSERT INTO idempotency_records (owner_id, scope, idempotency_key, fingerprint, status, batch_id, response_json, created_at, created_at_ms, expires_at, expires_at_ms)
       VALUES ('o', ?, 'some-other-key', ?, 'completed', ?, ?, 'x', 1, 'y', 2)`).run(scope, 'f'.repeat(64), batchId, response)
    expect(() => insert('unknown', 'b', '{}')).toThrow(/CHECK/)
    expect(() => insert('chunk_decision', null, '{}')).toThrow(/CHECK/)
    expect(() => insert('topic_attempt', null, null)).toThrow(/CHECK/)
    insert('topic_attempt', null, '{}')
  })

  it('refuses session rows whose columns disagree with their JSON', async () => {
    const h = harness()
    await started(h)
    for (const change of [
      'event_count = 2', "status = 'completed'", "session_json = json_remove(session_json, '$.status')", "session_json = '[]'",
      "session_json = json_set(session_json, '$.event_count', 7)",
    ]) expect(() => h.db.sqlite.exec(`UPDATE topic_sessions SET ${change}`), change).toThrow(/CHECK/)
  })
})
