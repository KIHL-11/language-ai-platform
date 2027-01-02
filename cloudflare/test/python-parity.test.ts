import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { groundPhrase } from '../src/ai/grounding'
import { TextRejected, normalizedIdentity } from '../src/normalize'
import { casefold, pydanticStrip, unescapeHtml } from '../src/python-text'
import { newReviewState, roundHalfEven, scheduleReview } from '../src/scheduler'
import * as schemas from '../src/schemas'
import { TOPICS, findTopic } from '../src/topics/catalog'
import {
  type SelectableChunk, selectChunks, targetWords, topicWords,
} from '../src/topics/rules'
import type { ReviewRating, ReviewState, SpeakingTarget } from '../src/types'
import { type Parser, safeParse } from '../src/validate'
import { card, harness } from './support/harness'

// Expected values were produced by the repository's Python implementation
// (scripts/generate_python_vectors.py); none were written by hand.
interface Vectors {
  casefold: [string, string][]
  unescape: [string, string][]
  rounding: [number, number][]
  identity: { kind: 'word' | 'chunk'; language: 'en' | 'de'; text: string; lemma: string | null; expected: [string, string] | null }[]
  scheduler: [number[], ReviewRating, number[]][]
  grounding: { source: string; phrase: string; expected: [number, number] | null }[]
  validation: { model: string; payload: unknown; expected: Record<string, unknown> | null }[]
  topicCatalog: unknown[]
  topicWords: [string, string, string[]][]
  topicSelection: { topic: string; limit: number; chunks: SelectableChunk[]; expected: string[] }[]
  topicSession: {
    topic: string; targets: SpeakingTarget[]; texts: string[]; interrupted: boolean; status: string
    states: { prompt: string | null; event_count: number; target_usage: unknown }[]
    turns: { sequence: number; role: string; text: string }[]; feedback: unknown
  }[]
}
const vectors = JSON.parse(
  readFileSync(join(import.meta.dirname, 'fixtures/python-vectors.json'), 'utf8'),
) as Vectors

const NOW = Date.UTC(2026, 2, 4, 5, 6, 7, 89)

function reviewState(row: number[]): ReviewState {
  const [interval, ease, repetitions, lapses, again, hard, good, easy] = row as
    [number, number, number, number, number, number, number, number]
  const total = again + hard + good + easy
  return {
    due_at: new Date(NOW).toISOString(),
    interval_seconds: interval, ease_factor: ease, repetition_count: repetitions, lapse_count: lapses,
    review_count: total, again_count: again, hard_count: hard, good_count: good, easy_count: easy,
    last_reviewed_at: total ? new Date(NOW).toISOString() : null, last_rating: total ? 'good' : null,
  }
}

describe('parity with the Python implementation', () => {
  it('casefolds like str.casefold(), including ß, ẞ, dotless i, sigma and Cherokee', () => {
    for (const [input, expected] of vectors.casefold) expect(casefold(input), JSON.stringify(input)).toBe(expected)
    expect(casefold('Straße')).toBe('strasse')
    expect('Straße'.toLowerCase()).not.toBe(casefold('Straße'))
  })

  it('unescapes like html.unescape()', () => {
    for (const [input, expected] of vectors.unescape) expect(unescapeHtml(input), input).toBe(expected)
  })

  it('derives the same text and normalized_text, or rejects the same input', () => {
    for (const { kind, language, text, lemma, expected } of vectors.identity) {
      let actual: [string, string] | null
      try {
        const identity = normalizedIdentity({ kind, source_language: language, text: pydanticStrip(text), lemma })
        actual = [identity.text, identity.normalized]
      } catch (error) {
        if (!(error instanceof TextRejected)) throw error
        actual = null
      }
      expect(actual, JSON.stringify({ kind, language, text, lemma })).toEqual(expected)
    }
  })

  it('rounds half to even', () => {
    for (const [input, expected] of vectors.rounding) expect(roundHalfEven(input), String(input)).toBe(expected)
    expect(roundHalfEven(2.5)).toBe(2)
    expect(Math.round(2.5)).toBe(3)
  })

  it('schedules every recorded transition identically and keeps the counter identity', () => {
    expect(vectors.scheduler.length).toBeGreaterThan(1_000)
    for (const [before, rating, after] of vectors.scheduler) {
      const next = scheduleReview(reviewState(before), rating, NOW)
      expect([
        next.interval_seconds, next.ease_factor, next.repetition_count, next.lapse_count,
        next.again_count, next.hard_count, next.good_count, next.easy_count,
      ], `${JSON.stringify(before)} ${rating}`).toEqual(after)
      expect(next.review_count).toBe(next.again_count + next.hard_count + next.good_count + next.easy_count)
      expect(Date.parse(next.due_at)).toBe(NOW + next.interval_seconds * 1000)
      expect(next.interval_seconds).toBeLessThanOrEqual(365 * 86_400)
      expect(next.ease_factor).toBeGreaterThanOrEqual(1.3)
      expect(next.ease_factor).toBeLessThanOrEqual(3)
      expect(next).toMatchObject({ last_rating: rating, last_reviewed_at: new Date(NOW).toISOString() })
    }
  })

  it('starts new cards like ReviewState.new()', () => {
    expect(newReviewState('2026-01-01T00:00:00.000Z')).toMatchObject({
      due_at: '2026-01-01T00:00:00.000Z', interval_seconds: 0, ease_factor: 2.5, review_count: 0, last_rating: null,
    })
  })

  it('grounds phrases at the same code point offsets', () => {
    for (const { source, phrase, expected } of vectors.grounding) {
      expect(groundPhrase(source, phrase), JSON.stringify({ source, phrase })).toEqual(expected)
    }
  })

  it('accepts, normalizes and rejects the same request bodies as the Pydantic models', () => {
    const parsers: Record<string, Parser<unknown>> = {
      StudyItemInput: schemas.studyItemInput,
      StudyItemPatch: schemas.studyItemPatch,
      ReviewRatingRequest: schemas.ratingRequest,
      ChunkSuggestionRequest: schemas.suggestionRequest,
      CandidateDecisionRequest: schemas.decisionRequest,
      ProposedChunk: schemas.proposedChunk,
      TopicPreviewRequest: schemas.topicPreviewRequest,
      TopicAttemptStartRequest: schemas.topicStartRequest,
      TopicAttemptTurnRequest: schemas.topicTurnRequest,
      TopicAttemptFinishRequest: schemas.topicFinishRequest,
    }
    for (const { model, payload, expected } of vectors.validation) {
      const { value, issues } = safeParse(parsers[model]!, payload)
      expect(issues.length === 0 ? value : null, `${model} ${JSON.stringify(payload).slice(0, 300)}`).toEqual(expected)
    }
  })
  it('has the same topics, word for word and in the same order', () => {
    expect(TOPICS).toHaveLength(14)
    expect(TOPICS).toEqual(vectors.topicCatalog)
  })

  it('splits words like _normalized() and normalize_tokens()', () => {
    for (const [input, topic, target] of vectors.topicWords) {
      expect(topicWords(input).join(' '), JSON.stringify(input)).toBe(topic)
      expect(targetWords(input), JSON.stringify(input)).toEqual(target)
    }
  })

  it('selects and orders the same saved chunks for a preview', () => {
    expect(vectors.topicSelection.some(({ expected, limit }) => expected.length === limit)).toBe(true)
    for (const { topic, limit, chunks, expected } of vectors.topicSelection) {
      const selected = selectChunks(chunks, findTopic(topic)!, limit, NOW).map(({ id }) => id)
      expect(selected, JSON.stringify({ topic, chunks })).toEqual(expected)
    }
  })

  it('gives the same replies, target usage and feedback for whole sessions', async () => {
    for (const expected of vectors.topicSession) {
      const h = harness()
      // The cards only have to exist; the texts include some that could not be saved as a chunk.
      await h.save(card('template', { source_language: expected.topic.slice(0, 2) }))
      h.db.sqlite.exec('CREATE TEMP TABLE copy AS SELECT * FROM study_items; DELETE FROM study_items')
      for (const target of expected.targets) {
        h.db.sqlite.prepare('UPDATE copy SET id = ?, text = ?, normalized_text = ?, meaning = ?')
          .run(target.study_item_id, target.text, target.study_item_id, target.meaning)
        h.db.sqlite.exec('INSERT INTO study_items SELECT * FROM copy')
      }
      const base = `/api/topics/${expected.topic}/attempts`
      let key = 0
      const write = async (path: string, body: object) => {
        const reply = await h.api('POST', path, { ...body, topic_version: 1, idempotency_key: `synthetic-${key += 1}` })
        expect(reply.status, JSON.stringify(reply.body)).toBe(200)
        return reply.body
      }
      const first = await write(base, { target_ids: expected.targets.map((target) => target.study_item_id) })
      const path = `${base}/${first.session_id}`
      const states = [first]
      for (const text of expected.texts) {
        const { state, agent_reply: reply } = await write(`${path}/turns`, { text, expected_event_count: states.at(-1).event_count })
        expect(reply).toBe(state.prompt)
        states.push(state)
      }
      const last = await write(`${path}/finish`, { interrupted: expected.interrupted, expected_event_count: states.at(-1).event_count })
      states.push(last.state)
      expect(states.map(({ session_id: _, ...state }) => state)).toEqual(expected.states)
      expect(last.feedback).toEqual(expected.feedback)
      const saved = (await h.api('GET', path)).body
      expect(saved.turns.map(({ created_at: _, ...turn }: Record<string, unknown>) => turn)).toEqual(expected.turns)
      expect(saved).toMatchObject({ status: expected.status, feedback: expected.feedback, state: last.state })
    }
  })
})
