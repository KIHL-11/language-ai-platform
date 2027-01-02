import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { groundPhrase } from '../src/ai/grounding'
import { TextRejected, normalizedIdentity } from '../src/normalize'
import { casefold, pydanticStrip, unescapeHtml } from '../src/python-text'
import { newReviewState, roundHalfEven, scheduleReview } from '../src/scheduler'
import * as schemas from '../src/schemas'
import type { ReviewRating, ReviewState } from '../src/types'
import { type Parser, safeParse } from '../src/validate'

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
    }
    for (const { model, payload, expected } of vectors.validation) {
      const { value, issues } = safeParse(parsers[model]!, payload)
      expect(issues.length === 0 ? value : null, `${model} ${JSON.stringify(payload).slice(0, 300)}`).toEqual(expected)
    }
  })
})
