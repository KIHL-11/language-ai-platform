/** Port of backend/services/review/scheduler.py. */
import type { ReviewRating, ReviewState } from './types'

export const MIN_EASE = 1.3
export const DEFAULT_EASE = 2.5
export const MAX_EASE = 3.0
const MINUTE = 60
const DAY = 86_400
export const MAX_INTERVAL_SECONDS = 365 * DAY

/** Python's `round(x)`: exact ties go to the even integer, unlike `Math.round`. */
export function roundHalfEven(value: number): number {
  const floor = Math.floor(value)
  const fraction = value - floor
  if (fraction !== 0.5) return fraction < 0.5 ? floor : floor + 1
  return floor % 2 === 0 ? floor : floor + 1
}

export function newReviewState(nowIso: string): ReviewState {
  return {
    due_at: nowIso,
    interval_seconds: 0,
    ease_factor: DEFAULT_EASE,
    repetition_count: 0,
    lapse_count: 0,
    review_count: 0,
    again_count: 0,
    hard_count: 0,
    good_count: 0,
    easy_count: 0,
    last_reviewed_at: null,
    last_rating: null,
  }
}

export function scheduleReview(previous: ReviewState, rating: ReviewRating, nowMs: number): ReviewState {
  const isNew = previous.review_count === 0
  let interval = previous.interval_seconds
  let ease = previous.ease_factor
  let repetitions = previous.repetition_count + 1
  let lapses = previous.lapse_count

  if (rating === 'again') {
    interval = 10 * MINUTE
    repetitions = 0
    lapses += 1
    ease = Math.max(MIN_EASE, ease - 0.2)
  } else if (rating === 'hard') {
    ease = Math.max(MIN_EASE, ease - 0.15)
    interval = isNew || interval < DAY ? DAY : Math.max(DAY, roundHalfEven(interval * 1.2))
  } else if (rating === 'good') {
    if (isNew || interval < DAY) interval = DAY
    else if (interval <= DAY) interval = 3 * DAY
    else interval = roundHalfEven(interval * ease)
  } else {
    ease = Math.min(MAX_EASE, ease + 0.15)
    interval = isNew || interval < 4 * DAY
      ? 4 * DAY
      : roundHalfEven(interval * previous.ease_factor * 1.3)
  }
  interval = Math.min(interval, MAX_INTERVAL_SECONDS)

  const next: ReviewState = {
    ...previous,
    due_at: new Date(nowMs + interval * 1000).toISOString(),
    interval_seconds: interval,
    ease_factor: ease,
    repetition_count: repetitions,
    lapse_count: lapses,
    review_count: previous.review_count + 1,
    last_reviewed_at: new Date(nowMs).toISOString(),
    last_rating: rating,
  }
  next[`${rating}_count`] += 1
  return next
}
