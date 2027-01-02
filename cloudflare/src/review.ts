import type { Db } from './db'
import { OWNER_ID } from './env'
import { rowToItem } from './study-bank'
import type { StudyItem } from './types'

type Row = Parameters<typeof rowToItem>[0]

export async function reviewSummary(db: Db, language: string | null, nowMs: number): Promise<unknown> {
  const [row] = await db.all(
    `SELECT
      COALESCE(SUM(kind = 'word' AND review_count > 0 AND due_at_ms <= ?1), 0) AS due_words,
      COALESCE(SUM(kind = 'chunk' AND review_count > 0 AND due_at_ms <= ?1), 0) AS due_chunks,
      COALESCE(SUM(kind = 'word' AND review_count = 0), 0) AS new_words,
      COALESCE(SUM(kind = 'chunk' AND review_count = 0), 0) AS new_chunks,
      COALESCE(SUM(kind = 'word'), 0) AS active_words,
      COALESCE(SUM(kind = 'chunk'), 0) AS active_chunks
     FROM study_items WHERE owner_id = ?2 AND active = 1 AND (?3 IS NULL OR source_language = ?3)`,
    nowMs, OWNER_ID, language,
  )
  return row
}

/** Due cards first, oldest due date first; then new cards in creation order. */
export async function reviewQueue(db: Db, filters: {
  language: string | null
  kind: string | null
  limit: number
  new_limit: number
}, nowMs: number): Promise<StudyItem[]> {
  const select = (condition: string, order: string) =>
    `SELECT * FROM study_items WHERE owner_id = ?1 AND active = 1 AND ${condition}
      AND (?2 IS NULL OR source_language = ?2) AND (?3 IS NULL OR kind = ?3)
     ORDER BY ${order} LIMIT ?4`
  const due = await db.all<Row>(
    select('review_count > 0 AND due_at_ms <= ?5', 'due_at_ms, created_at_ms, id'),
    OWNER_ID, filters.language, filters.kind, filters.limit, nowMs,
  )
  const room = Math.min(filters.limit - due.length, filters.new_limit)
  const fresh = room <= 0 ? [] : await db.all<Row>(
    select('review_count = 0', 'created_at_ms, id'), OWNER_ID, filters.language, filters.kind, room,
  )
  return [...due, ...fresh].map(rowToItem)
}
