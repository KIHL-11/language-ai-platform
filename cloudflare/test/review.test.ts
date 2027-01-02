import { describe, expect, it } from 'vitest'
import type { StudyItem } from '../src/types'
import { type Harness, START, card, harness } from './support/harness'

const DAY = 86_400_000
const rate = (h: Harness, item: StudyItem, rating: string, count: number) =>
  h.api('POST', `/api/review/items/${item.id}/rate`, { user_id: 'browser', rating, expected_review_count: count })
const queue = async (h: Harness, query = '') =>
  ((await h.api('GET', `/api/review/queue?${query}`)).body.items as StudyItem[]).map((item) => item.text)

describe('rating', () => {
  it('returns the authoritative transition and keeps the counter identity', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    h.state.now += 5_000
    const first = await rate(h, item!, 'good', 0)
    expect(first.status).toBe(200)
    expect(first.body).toMatchObject({
      previous_due_at: new Date(START).toISOString(), next_due_at: new Date(START + 5_000 + DAY).toISOString(), interval_seconds: 86_400,
      item: { revision: 2, updated_at: new Date(START + 5_000).toISOString(), review: { review_count: 1, good_count: 1, last_rating: 'good' } },
    })
    for (const [index, rating] of ['easy', 'again', 'hard', 'good'].entries()) {
      const { review } = (await rate(h, item!, rating, index + 1)).body.item as StudyItem
      expect(review.again_count + review.hard_count + review.good_count + review.easy_count).toBe(review.review_count)
      expect(review.review_count).toBe(index + 2)
    }
    expect((await h.api('GET', '/api/study-bank/items')).body.items[0]).toMatchObject({
      revision: 6, review: { again_count: 1, hard_count: 1, good_count: 2, easy_count: 1, lapse_count: 1 },
    })
  })

  it('stores a half-even rounded interval', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    // 86405 * 1.5 = 129607.5: half-even gives 129608; 86403 * 1.5 = 129604.5 gives 129604.
    for (const [interval, expected] of [[86_405, 129_608], [86_403, 129_604]] as const) {
      h.db.sqlite.exec(`UPDATE study_items SET interval_seconds = ${interval}, ease_factor = 1.5, review_count = 1,
        again_count = 0, good_count = 1, last_rating = 'good', last_reviewed_at = created_at, last_reviewed_at_ms = created_at_ms`)
      expect((await rate(h, item!, 'good', 1)).body.interval_seconds).toBe(expected)
    }
  })

  it('rejects stale and archived cards with the exact wording', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    await rate(h, item!, 'good', 0)
    expect(await rate(h, item!, 'good', 0)).toMatchObject({ status: 409, body: { detail: 'Study Bank review state is stale' } })
    await h.api('PATCH', `/api/study-bank/items/${item!.id}`, { active: false, expected_revision: 2 })
    expect(await rate(h, item!, 'good', 1)).toMatchObject({ status: 409, body: { detail: 'Archived Study Bank items cannot be rated' } })
    expect((await rate(h, item!, 'great', 1)).status).toBe(422)
    expect(h.db.rows('SELECT review_count FROM study_items')).toEqual([{ review_count: 1 }])
  })

  it('counts two simultaneous ratings once', async () => {
    const h = harness()
    const [item] = await h.save(card('take it easy'))
    const replies = await Promise.all([rate(h, item!, 'good', 0), rate(h, item!, 'easy', 0)])
    expect(replies.map((reply) => reply.status).sort()).toEqual([200, 409])
    expect(h.db.rows('SELECT review_count, revision FROM study_items')).toEqual([{ review_count: 1, revision: 2 }])
  })

  it('decides between 404, archived, stale and retry when the conditional update misses', async () => {
    const path = (item: StudyItem) => `/api/study-bank/items/${item.id}`
    const cases: [(h: Harness, item: StudyItem) => Promise<unknown>, number, string | undefined][] = [
      [(h, item) => h.api('DELETE', `${path(item)}?expected_revision=1`), 404, 'Study Bank item not found'],
      [(h, item) => h.api('PATCH', path(item), { active: false, expected_revision: 1 }), 409, 'Archived Study Bank items cannot be rated'],
      [(h, item) => rate(h, item, 'easy', 0), 409, 'Study Bank review state is stale'],
      [(h, item) => h.api('PATCH', path(item), { note: 'kept', expected_revision: 1 }), 200, undefined],
    ]
    for (const [concurrent, status, detail] of cases) {
      const h = harness()
      const [item] = await h.save(card('take it easy'))
      h.db.before(1, () => concurrent(h, item!))
      const reply = await rate(h, item!, 'good', 0)
      expect({ status: reply.status, detail: reply.body.detail }).toEqual({ status, detail })
      if (status === 200) expect(reply.body.item).toMatchObject({ note: 'kept', revision: 3 })
    }
  })
})

describe('queue and summary', () => {
  it('lists due cards by due date, creation and id, then new cards by creation and id', async () => {
    const h = harness()
    const [a, b, c] = await h.save(card('due late'), card('due early'), card('due early too'))
    h.state.now += 1_000
    await h.save(card('new one'), card('new two'))
    h.state.now += 1_000
    const [archived] = await h.save(card('archived new'))
    await h.api('PATCH', `/api/study-bank/items/${archived!.id}`, { active: false, expected_revision: 1 })
    await rate(h, b!, 'again', 0)
    await rate(h, c!, 'again', 0)
    h.state.now += 1_000
    await rate(h, a!, 'again', 0)
    h.state.now += 599_000
    expect(await queue(h)).toEqual(['due early', 'due early too', 'new one', 'new two'])
    h.state.now += 1_000 // "due late" is due exactly now.
    expect(await queue(h)).toEqual(['due early', 'due early too', 'due late', 'new one', 'new two'])
    expect(await queue(h, 'limit=2')).toEqual(['due early', 'due early too'])
    expect(await queue(h, 'limit=4')).toEqual(['due early', 'due early too', 'due late', 'new one'])
    expect(await queue(h, 'new_limit=1')).toEqual(['due early', 'due early too', 'due late', 'new one'])
    expect(await queue(h, 'new_limit=0')).toEqual(['due early', 'due early too', 'due late'])
    for (const query of ['limit=0', 'limit=101', 'new_limit=-1', 'new_limit=101', 'kind=x']) {
      expect((await h.api('GET', `/api/review/queue?${query}`)).status, query).toBe(422)
    }
  })

  it('filters by kind and language and counts only active cards', async () => {
    const h = harness()
    const zero = { due_words: 0, due_chunks: 0, new_words: 0, new_chunks: 0, active_words: 0, active_chunks: 0 }
    expect((await h.api('GET', '/api/review/summary')).body).toEqual(zero)
    const [word, , , gone] = await h.save(
      card('alpha', { kind: 'word' }), card('beta gamma'), card('Haus', { kind: 'word', source_language: 'de' }), card('gone phrase'),
    )
    await h.api('PATCH', `/api/study-bank/items/${gone!.id}`, { active: false, expected_revision: 1 })
    await rate(h, word!, 'good', 0)
    expect((await h.api('GET', '/api/review/summary')).body).toEqual({ ...zero, new_words: 1, new_chunks: 1, active_words: 2, active_chunks: 1 })
    h.state.now += DAY
    expect((await h.api('GET', '/api/review/summary?language=en&user_id=x')).body).toEqual({ ...zero, due_words: 1, new_chunks: 1, active_words: 1, active_chunks: 1 })
    expect(await queue(h, 'kind=word')).toEqual(['alpha', 'Haus'])
    expect(await queue(h, 'language=de')).toEqual(['Haus'])
  })
})
