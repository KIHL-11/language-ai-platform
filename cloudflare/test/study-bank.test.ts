import { describe, expect, it } from 'vitest'
import type { StudyItem } from '../src/types'
import { START, aiText, card, harness, media } from './support/harness'

const ITEMS = '/api/study-bank/items'
const BULK = `${ITEMS}/bulk`
const MISSING_ID = '0123456789abcdef0123456789abcdef'

describe('bulk save', () => {
  it('returns complete v3 items with explicit nulls and both timestamps stored', async () => {
    const h = harness()
    const reply = await h.api('POST', BULK, { items: [card('Take It Easy.', { usage: 'casual' })] })
    expect(reply.status).toBe(200)
    const now = new Date(START).toISOString()
    expect(reply.body).toEqual({
      created: 1,
      items: [{
        id: '00000000-0000-4000-8000-000000000001', user_id: 'personal-owner', kind: 'chunk', source_language: 'en',
        target_language: 'zh-CN', text: 'Take It Easy.', normalized_text: 'take it easy', meaning: '', active: true,
        created_at: now, updated_at: now, provenance: [aiText('Take It Easy.')],
        lemma: null, part_of_speech: null, example: null, usage: 'casual', note: null, revision: 1,
        review: {
          due_at: now, interval_seconds: 0, ease_factor: 2.5, repetition_count: 0, lapse_count: 0, review_count: 0,
          again_count: 0, hard_count: 0, good_count: 0, easy_count: 0, last_reviewed_at: null, last_rating: null,
        },
      }],
    })
    expect(h.db.rows('SELECT created_at, created_at_ms, due_at_ms FROM study_items')).toEqual([
      { created_at: now, created_at_ms: START, due_at_ms: START },
    ])
    expect((await h.api('GET', ITEMS)).body.items).toEqual(reply.body.items)
  })

  it('merges duplicates: adds provenance, fills blanks, never overwrites', async () => {
    const h = harness()
    const [first] = await h.save(card('take it easy', { meaning: 'kept', note: '' }))
    h.state.now += 1_000
    const [merged] = await h.save(card('TAKE it easy!', { meaning: 'ignored', note: 'filled', example: 'An example', provenance: [aiText('TAKE it easy!'), aiText('take it easy')] }))
    expect(merged).toEqual({
      ...first, note: 'filled', example: 'An example', revision: 2, updated_at: new Date(START + 1_000).toISOString(),
      provenance: [aiText('take it easy'), aiText('TAKE it easy!')],
    })
    h.state.now += 1_000
    const unchanged = await h.api('POST', BULK, { items: [card('take it easy', { meaning: 'x' })] })
    expect(unchanged.body).toEqual({ created: 0, items: [merged] })
    expect(h.db.queries).toBe(2) // One read and the revision check; nothing was written.
  })

  it('merges repeats inside one request and persists the final revision', async () => {
    const h = harness()
    const reply = await h.api('POST', BULK, {
      items: [card('take it easy'), card('Take it easy', { note: 'n' }), card('take it easy'), card('other words')],
    })
    expect(reply.body.created).toBe(2)
    expect(reply.body.items.map((item: StudyItem) => item.revision)).toEqual([1, 2, 2, 1])
    expect(new Set(reply.body.items.map((item: StudyItem) => item.id)).size).toBe(2)
    const stored = (await h.api('GET', ITEMS)).body.items as StudyItem[]
    expect(stored).toHaveLength(2)
    expect(stored).toContainEqual(reply.body.items[2])
  })

  it('keys on owner, both languages, kind and normalized text', async () => {
    const h = harness()
    await h.save(
      card('Straße', { kind: 'word', source_language: 'de' }), card('STRASSE', { kind: 'word', source_language: 'de' }),
      card('Straße', { kind: 'chunk', source_language: 'de' }), card('straße', { kind: 'chunk', source_language: 'de' }),
      card('Straße', { kind: 'word', source_language: 'en' }), card('Straße', { kind: 'word', source_language: 'de', target_language: 'en' }),
    )
    expect(h.db.rows('SELECT kind, source_language AS s, target_language AS t, normalized_text AS n FROM study_items ORDER BY rowid')).toEqual([
      { kind: 'word', s: 'de', t: 'zh-CN', n: 'strasse' }, { kind: 'chunk', s: 'de', t: 'zh-CN', n: 'Straße' },
      { kind: 'chunk', s: 'de', t: 'zh-CN', n: 'straße' }, { kind: 'word', s: 'en', t: 'zh-CN', n: 'strasse' },
      { kind: 'word', s: 'de', t: 'en', n: 'strasse' },
    ])
  })

  it.each([
    ['101 items', { items: Array.from({ length: 101 }, () => card('x')) }],
    ['an unknown top-level field', { items: [card('x')], extra: 1 }],
    ['an unknown item field', { items: [card('x', { active: true })] }],
    ['an unknown provenance field', { items: [card('x', { provenance: [{ ...aiText('x'), extra: 1 }] })] }],
    ['text without lexical content', { items: [card('ok'), card('!!!')] }],
    ['chunk words in the wrong order', { items: [card('an rufe', { source_language: 'de', provenance: [media('Ich rufe dich an.')] })] }],
    ['a lone surrogate', { items: [card('ok', { note: '\ud800' })] }],
  ])('rejects %s with 422 and stores nothing', async (_, body) => {
    const h = harness()
    expect((await h.api('POST', BULK, body)).status).toBe(422)
    expect(h.db.rows('SELECT id FROM study_items')).toEqual([])
  })

  it('accepts media evidence, separable chunks and speaking provenance', async () => {
    const h = harness()
    const saved = await h.save(
      card('barks', { kind: 'word', provenance: [media('The dog barks.')] }),
      card('rufe an', { source_language: 'de', provenance: [media('Ich rufe dich an.')] }),
      card('by the way', { provenance: [{ source_type: 'speaking', speaking_session_id: 's', suggestion_index: 0, originating_turn: 1, provider: 'gemini-live', mode: 'custom' }] }),
    )
    expect(saved[2]!.provenance).toEqual([{
      source_type: 'speaking', speaking_session_id: 's', suggestion_index: 0, originating_turn: 1,
      provider: 'gemini-live', mode: 'custom', media_title_snapshot: null, evidence_text: null,
    }])
  })

  const CALL = 'Er ruft seine Mutter an.'
  const german = (text: string, overrides: Record<string, unknown> = {}) =>
    card(text, { source_language: 'de', provenance: [media(CALL)], ...overrides })
  const anrufen = german('anrufen', { kind: 'word', lemma: 'anrufen', meaning: '打电话', part_of_speech: 'verb' })

  it.each([
    ['a separable verb', anrufen, 'anrufen'],
    ['a base form', german('gehen', { kind: 'word', lemma: 'gehen', provenance: [media('Er ging nach Hause.')] }), 'gehen'],
    ['a base form without a lemma', german('Haus', { kind: 'word', provenance: [media('Die Häuser sind alt.')] }), 'haus'],
    ['any other word', card('cat', { kind: 'word', provenance: [media('The dog barks.')] }), 'cat'],
  ])('trusts a lesson word that its sentence does not contain: %s', async (_, item, normalized) => {
    const h = harness()
    const first = await h.api('POST', BULK, { items: [item] })
    expect(first).toMatchObject({ status: 200, body: { created: 1 } })
    const { text, lemma, provenance } = item as unknown as StudyItem
    expect(first.body.items[0]).toMatchObject({ kind: 'word', text, lemma: lemma ?? null, normalized_text: normalized, provenance, revision: 1 })
    const again = await h.api('POST', BULK, { items: [item] })
    expect(again.body).toEqual({ created: 0, items: first.body.items })
    expect((await h.api('GET', ITEMS)).body.items).toEqual(first.body.items)
  })

  it('saves literal words, base forms and chunks with gaps in one request', async () => {
    const h = harness()
    const items = [german('Mutter', { kind: 'word' }), anrufen, german('seine Mutter'), german('ruft an')]
    const reply = await h.api('POST', BULK, { items })
    expect(reply).toMatchObject({ status: 200, body: { created: 4 } })
    expect(reply.body.items.map((item: StudyItem) => item.text)).toEqual(['Mutter', 'anrufen', 'seine Mutter', 'ruft an'])
    expect(h.db.rows('SELECT COUNT(*) AS n FROM study_items')).toEqual([{ n: 4 }])
  })

  const { sentence_text: _sentence, ...withoutSentence } = media(CALL)
  it.each<[string, Record<string, unknown>]>([
    ['a chunk with a word its sentence lacks', german('ruft Vater an')],
    ['a chunk in the wrong order', german('an ruft')],
    ['a word of punctuation', german('!!!', { kind: 'word' })],
    ['a word of punctuation with a lemma', german('!!!', { kind: 'word', lemma: 'anrufen' })],
    ['an ai_text range outside its source', german('anrufen', { kind: 'word', provenance: [{ ...aiText(CALL), evidence_end: 999 }] })],
    ['an unknown word field', { ...anrufen, verified: true }],
    ['an unknown provenance field', { ...anrufen, provenance: [media(CALL, { verified: true })] }],
    ['a missing provenance field', { ...anrufen, provenance: [withoutSentence] }],
    ['a wrong provenance type', { ...anrufen, provenance: [media(CALL, { sentence_id: 'one' })] }],
    ['an unknown source type', { ...anrufen, provenance: [media(CALL, { source_type: 'lesson' })] }],
    ['no provenance', { ...anrufen, provenance: [] }],
    ['an overlong word', { ...anrufen, text: 'a'.repeat(501) }],
    ['an overlong sentence', { ...anrufen, provenance: [media('a'.repeat(20_001))] }],
  ])('still rejects the whole request for %s', async (_, invalid) => {
    const h = harness()
    expect((await h.api('POST', BULK, { items: [german('Mutter', { kind: 'word' }), invalid] })).status).toBe(422)
    expect(h.db.rows('SELECT id FROM study_items')).toEqual([])
  })

  it('enforces the 1000-record provenance limit', async () => {
    const h = harness()
    const batch = (from: number) => card('take it easy', { provenance: Array.from({ length: 100 }, (_, index) => aiText(`take it easy ${from + index}`)) })
    for (let from = 0; from < 1_000; from += 100) await h.save(batch(from))
    expect((await h.api('POST', BULK, { items: [batch(1_000)] })).status).toBe(422)
    expect(h.db.rows('SELECT json_array_length(provenance_json) AS n FROM study_items')).toEqual([{ n: 1_000 }])
  })
})

describe('bulk query budget', () => {
  const hundred = (note: string | null, length = 12) => Array.from({ length: 100 }, (_, index) =>
    card(`phrase number ${index}`, { note, provenance: [aiText(`phrase number ${index} ${'x'.repeat(length)}`)] }))

  it('creates, updates and mixes 100 items in a handful of statements', async () => {
    const h = harness()
    const created = await h.api('POST', BULK, { items: hundred(null) })
    expect(created.body.created).toBe(100)
    expect({ queries: h.db.queries, batches: h.db.batches, parameters: h.db.maxParameters }).toEqual({ queries: 2, batches: 1, parameters: 2 })

    const updated = await h.api('POST', BULK, { items: hundred('filled') })
    expect(updated.body.created).toBe(0)
    expect(updated.body.items.every((item: StudyItem) => item.revision === 2 && item.note === 'filled')).toBe(true)
    expect({ queries: h.db.queries, parameters: h.db.maxParameters }).toEqual({ queries: 3, parameters: 3 })

    const unchanged = await h.api('POST', BULK, { items: hundred('ignored') })
    expect(unchanged.body.items).toEqual(updated.body.items)
    expect({ queries: h.db.queries, parameters: h.db.maxParameters }).toEqual({ queries: 2, parameters: 3 })

    const mixed = [...hundred('ignored', 13).slice(0, 50), ...Array.from({ length: 50 }, (_, index) => card(`new phrase ${index}`))]
    expect((await h.api('POST', BULK, { items: mixed })).body.created).toBe(50)
    expect(h.db.queries).toBe(4)
    expect(h.db.rows('SELECT COUNT(*) AS n FROM study_items')).toEqual([{ n: 150 }])
  })

  it('splits large payloads to respect the 2 MB value limit and stays within budget', async () => {
    const h = harness()
    const items = Array.from({ length: 100 }, (_, index) => card(`phrase number ${index}`, {
      meaning: '义'.repeat(1_000), example: '例'.repeat(2_000), usage: '用'.repeat(2_000), note: '注'.repeat(2_000),
      provenance: [media(`phrase number ${index} ${'句'.repeat(19_000)}`, { sentence_translation: '译'.repeat(20_000) })],
    }))
    const reply = await h.api('POST', BULK, { items })
    expect(reply.status).toBe(200)
    expect(h.db.queries).toBeLessThanOrEqual(12)
    expect(h.db.rows('SELECT COUNT(*) AS n FROM study_items')).toEqual([{ n: 100 }])
  })

  it('refuses a card that could not fit a D1 row instead of failing midway', async () => {
    const h = harness()
    const provenance = Array.from({ length: 40 }, (_, index) => media(`take it easy ${index} ${'句'.repeat(19_000)}`))
    const reply = await h.api('POST', BULK, { items: [card('other'), card('take it easy', { provenance })] })
    expect(reply).toMatchObject({ status: 422, body: { detail: 'Study Bank item exceeds the cloud storage row limit' } })
    expect(h.db.rows('SELECT id FROM study_items')).toEqual([])
  })
})

describe('bulk concurrency', () => {
  it('re-merges when another writer changes the card between read and write', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    h.db.before(1, () => h.api('PATCH', `${ITEMS}/${item!.id}`, { note: 'concurrent note', expected_revision: 1 }))
    const reply = await h.api('POST', BULK, { items: [card('take it easy', { note: 'mine', example: 'mine' }), card('brand new')] })
    expect(reply.body.items[0]).toMatchObject({ note: 'concurrent note', example: 'mine', revision: 3 })
    expect(reply.body.created).toBe(1)
    expect((await h.api('GET', ITEMS)).body.items).toHaveLength(2)
  })

  it('merges into a card that a concurrent request just inserted', async () => {
    const h = harness()
    h.db.before(1, () => h.save(card('take it easy', { provenance: [aiText('take it easy A')] })))
    const reply = await h.api('POST', BULK, { items: [card('take it easy', { provenance: [aiText('take it easy B')] })] })
    expect(reply.body).toMatchObject({ created: 0, items: [{ revision: 2, provenance: [aiText('take it easy A'), aiText('take it easy B')] }] })
  })

  it('recreates a card that was deleted concurrently, without losing the rest', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    h.db.before(1, () => h.api('DELETE', `${ITEMS}/${item!.id}?expected_revision=1`))
    const reply = await h.api('POST', BULK, { items: [card('take it easy', { note: 'n' }), card('other words')] })
    expect(reply.body.created).toBe(2)
    expect((await h.api('GET', ITEMS)).body.items).toHaveLength(2)
  })

  it.each([['with a new card', [card('other words')]], ['alone', []]])(
    'never returns a deleted card for an unchanged one, %s', async (_, others) => {
      const h = harness()
      const [item] = await h.save(card('take it easy'))
      h.db.before(1, () => h.api('DELETE', `${ITEMS}/${item!.id}?expected_revision=1`))
      const reply = await h.api('POST', BULK, { items: [card('take it easy'), ...others] })
      expect(reply).toMatchObject({ status: 200, body: { created: 1 + others.length } })
      const stored = (await h.api('GET', ITEMS)).body.items as StudyItem[]
      expect(stored).toHaveLength(1 + others.length)
      expect(stored).toEqual(expect.arrayContaining(reply.body.items))
    })

  it('returns the current state of an unchanged card that was edited concurrently', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    h.db.before(1, () => h.api('PATCH', `${ITEMS}/${item!.id}`, { note: 'concurrent', expected_revision: 1 }))
    const reply = await h.api('POST', BULK, { items: [card('take it easy'), card('other words')] })
    expect(reply.body).toMatchObject({ created: 1, items: [{ id: item!.id, note: 'concurrent', revision: 2 }, { revision: 1 }] })
  })

  it('writes none of the new cards when an unchanged card keeps changing', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    const collide = () => {
      h.db.sqlite.exec('UPDATE study_items SET revision = revision + 1')
      h.db.before(1, collide)
    }
    h.db.before(1, collide)
    const reply = await h.api('POST', BULK, { items: [card('take it easy'), card('other words')] })
    expect(reply).toMatchObject({ status: 409, body: { detail: 'Study Bank item state is stale' } })
    expect(h.db.rows('SELECT id FROM study_items')).toEqual([{ id: item!.id }])
  })

  it('answers 409 and commits nothing when every attempt collides', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    const collide = () => {
      h.db.sqlite.exec('UPDATE study_items SET revision = revision + 1')
      h.db.before(1, collide)
    }
    h.db.before(1, collide)
    const reply = await h.api('POST', BULK, { items: [card('take it easy', { note: 'n' }), card('other words')] })
    expect(reply).toMatchObject({ status: 409, body: { detail: 'Study Bank item state is stale' } })
    expect(h.db.rows('SELECT id, note FROM study_items')).toEqual([{ id: item!.id, note: null }])
  })
})

describe('listing', () => {
  it('filters and sorts by updated_at, then id, descending', async () => {
    const h = harness()
    const [a, b] = await h.save(card('alpha one'), card('beta two', { kind: 'word' }))
    h.state.now += 5
    const [c] = await h.save(card('Gamma drei', { source_language: 'de', provenance: [media('Gamma drei')] }))
    const ids = async (query: string) => (await h.api('GET', `${ITEMS}?${query}`)).body.items.map((item: StudyItem) => item.id)
    expect(await ids('')).toEqual([c!.id, b!.id, a!.id])
    expect(await ids('kind=word')).toEqual([b!.id])
    expect(await ids('language=de')).toEqual([c!.id])
    expect(await ids('library_item_id=library-1')).toEqual([c!.id])
    expect(await ids('library_item_id=library-2')).toEqual([])
    await h.api('PATCH', `${ITEMS}/${a!.id}`, { active: false, expected_revision: 1 })
    expect(await ids('')).toEqual([c!.id, b!.id])
    expect(await ids('active=false')).toEqual([a!.id])
    for (const query of ['kind=phrase', 'language=fr', 'active=maybe', `search=${'x'.repeat(501)}`]) {
      expect((await h.api('GET', `${ITEMS}?${query}`)).status, query).toBe(422)
    }
  })

  it('searches text, meaning and media title with full case folding and literal wildcards', async () => {
    const h = harness()
    const [a, b, c] = await h.save(
      card('Große Straße', { source_language: 'de' }), card('100% sure', { meaning: 'ÄRGER' }),
      card('plain words', { provenance: [media('plain words', { media_title: 'Der Fußball' })] }),
    )
    const search = async (query: string) =>
      (await h.api('GET', `${ITEMS}?search=${encodeURIComponent(query)}`)).body.items.map((item: StudyItem) => item.id)
    expect(await search('STRASSE')).toEqual([a!.id])
    expect(await search('  ärger ')).toEqual([b!.id])
    expect(await search('FUSSBALL')).toEqual([c!.id])
    expect(await search('0%')).toEqual([b!.id])
    expect(await search('%')).toEqual([b!.id])
    expect(await search('_')).toEqual([])
    expect(await search('x'.repeat(500))).toEqual([])
    expect(await search('   ')).toHaveLength(3)
    await h.api('PATCH', `${ITEMS}/${b!.id}`, { meaning: 'Übung', expected_revision: 1 })
    expect(await search('ärger')).toEqual([])
    expect(await search('ÜBUNG')).toEqual([b!.id])
  })
})

describe('PATCH and DELETE', () => {
  it('works with both id formats and answers 404 for anything else', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    h.db.sqlite.prepare('UPDATE study_items SET id = ?').run(MISSING_ID)
    expect((await h.api('GET', ITEMS)).body.items[0].id).toBe(MISSING_ID)
    expect((await h.api('PATCH', `${ITEMS}/${MISSING_ID}`, { note: 'hex', expected_revision: 1 })).body).toMatchObject({ id: MISSING_ID, note: 'hex' })
    expect((await h.api('POST', `/api/review/items/${MISSING_ID}/rate`, { rating: 'good', expected_review_count: 0 })).status).toBe(200)
    for (const id of [item!.id, 'nope', '%00', `${MISSING_ID}0`, MISSING_ID.toUpperCase()]) {
      for (const reply of [
        await h.api('PATCH', `${ITEMS}/${id}`, { note: 'x', expected_revision: 1 }),
        await h.api('DELETE', `${ITEMS}/${id}?expected_revision=1`),
        await h.api('POST', `/api/review/items/${id}/rate`, { rating: 'good', expected_review_count: 0 }),
      ]) expect(reply, id).toMatchObject({ status: 404, body: { detail: 'Study Bank item not found' } })
    }
    expect((await h.api('DELETE', `${ITEMS}/${MISSING_ID}?expected_revision=3`)).status).toBe(204)
  })

  it('ignores null, clears the note with an empty string and raises the revision', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy', { note: 'n', meaning: 'm' }))
    h.state.now += 1_000
    const reply = await h.api('PATCH', `${ITEMS}/${item!.id}?user_id=x`, { note: '', meaning: null, active: null, expected_revision: 1 })
    expect(reply.body).toEqual({ ...item, note: '', revision: 2, updated_at: new Date(START + 1_000).toISOString() })
    expect((await h.api('PATCH', `${ITEMS}/${item!.id}`, { note: null, expected_revision: 2 })).status).toBe(422)
    expect((await h.api('PATCH', `${ITEMS}/${item!.id}`, { text: 'x', note: 'y', expected_revision: 2 })).status).toBe(422)
  })

  it('requires the current revision, with the exact 409 wording', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    const path = `${ITEMS}/${item!.id}`
    const detail = async (reply: ReturnType<typeof h.api>) => ({ status: (await reply).status, detail: (await reply).body.detail })
    expect(await detail(h.api('PATCH', path, { note: 'x' }))).toEqual({ status: 409, detail: 'Cloud Study Bank updates require expected_revision' })
    expect(await detail(h.api('PATCH', path, { note: 'x', expected_revision: 2 }))).toEqual({ status: 409, detail: 'Study Bank item state is stale' })
    expect(await detail(h.api('DELETE', path))).toEqual({ status: 409, detail: 'Cloud Study Bank deletes require expected_revision' })
    expect(await detail(h.api('DELETE', `${path}?expected_revision=2`))).toEqual({ status: 409, detail: 'Study Bank item state is stale' })
    expect((await h.api('DELETE', `${path}?expected_revision=0`)).status).toBe(422)
    expect((await h.api('GET', ITEMS)).body.items).toEqual([item])
    const deleted = await h.api('DELETE', `${path}?expected_revision=1`)
    expect(deleted).toMatchObject({ status: 204, body: null })
    expect(h.db.rows('SELECT id FROM study_items')).toEqual([])
  })

  it('lets exactly one of two concurrent edits win', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    const replies = await Promise.all(['a', 'b'].map((note) => h.api('PATCH', `${ITEMS}/${item!.id}`, { note, expected_revision: 1 })))
    expect(replies.map((reply) => reply.status).sort()).toEqual([200, 409])
    expect((await h.api('GET', ITEMS)).body.items[0]).toMatchObject({ note: replies.find((reply) => reply.status === 200)!.body.note, revision: 2 })
  })
})
