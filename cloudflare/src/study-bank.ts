import { type Db, MAX_JSON_BYTES, WriteConflict } from './db'
import { OWNER_ID } from './env'
import { ApiError } from './http'
import { TextRejected, evidenceTokens, normalizedIdentity } from './normalize'
import { casefold, strip } from './python-text'
import { newReviewState, scheduleReview } from './scheduler'
import type { MediaProvenance, Provenance, ReviewRating, ReviewState, StudyItem, StudyItemInput } from './types'

export const STALE_ITEM = 'Study Bank item state is stale'
const STALE_REVIEW = 'Study Bank review state is stale'
const ARCHIVED = 'Archived Study Bank items cannot be rated'
const NOT_FOUND = 'Study Bank item not found'
const MAX_PROVENANCE = 1_000
const MAX_ATTEMPTS = 3
/** 32 lowercase hex digits (local ids) or a hyphenated UUID (cloud ids). */
export const ITEM_ID = /^(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/

type ItemRow = Omit<StudyItem, 'user_id' | 'active' | 'provenance' | 'review'> & ReviewState & {
  owner_id: string
  active: number
  provenance_json: string
}

export function rowToItem(row: ItemRow): StudyItem {
  return {
    id: row.id,
    user_id: row.owner_id,
    kind: row.kind,
    source_language: row.source_language,
    target_language: row.target_language,
    text: row.text,
    normalized_text: row.normalized_text,
    meaning: row.meaning,
    active: row.active === 1,
    created_at: row.created_at,
    updated_at: row.updated_at,
    provenance: JSON.parse(row.provenance_json) as Provenance[],
    lemma: row.lemma,
    part_of_speech: row.part_of_speech,
    example: row.example,
    usage: row.usage,
    note: row.note,
    review: {
      due_at: row.due_at,
      interval_seconds: row.interval_seconds,
      ease_factor: row.ease_factor,
      repetition_count: row.repetition_count,
      lapse_count: row.lapse_count,
      review_count: row.review_count,
      again_count: row.again_count,
      hard_count: row.hard_count,
      good_count: row.good_count,
      easy_count: row.easy_count,
      last_reviewed_at: row.last_reviewed_at,
      last_rating: row.last_rating,
    },
    revision: row.revision,
  }
}

// ---------------------------------------------------------------- listing

export async function listItems(db: Db, filters: {
  kind: string | null
  language: string | null
  active: boolean
  library_item_id: string | null
  search: string | null
}): Promise<StudyItem[]> {
  const clauses = ['owner_id = ?', 'active = ?']
  const values: (string | number)[] = [OWNER_ID, Number(filters.active)]
  if (filters.kind !== null) {
    clauses.push('kind = ?')
    values.push(filters.kind)
  }
  if (filters.language !== null) {
    clauses.push('source_language = ?')
    values.push(filters.language)
  }
  if (filters.library_item_id !== null) {
    clauses.push("EXISTS (SELECT 1 FROM json_each(provenance_json) AS p WHERE p.value ->> 'source_type' = 'media' AND p.value ->> 'library_item_id' = ?)")
    values.push(filters.library_item_id)
  }
  const query = casefold(strip(filters.search ?? ''))
  if (query !== '') {
    // instr, not LIKE: D1 caps LIKE patterns at 50 bytes and "%" must stay literal.
    clauses.push('(instr(text_fold, ?) > 0 OR instr(meaning_fold, ?) > 0 OR instr(media_titles_fold, ?) > 0)')
    values.push(query, query, query)
  }
  const rows = await db.all<ItemRow>(
    `SELECT * FROM study_items WHERE ${clauses.join(' AND ')} ORDER BY updated_at_ms DESC, id DESC`, ...values,
  )
  return rows.map(rowToItem)
}

// ------------------------------------------------------------ bulk upsert

export interface PreparedInput {
  value: StudyItemInput
  text: string
  normalized: string
}

/**
 * The Worker has no Learning Library to compare with, so a media snapshot is
 * only checked against itself: the saved words must occur, in order, in the
 * quoted sentence. Gaps are allowed for separable expressions in chunks.
 */
function assertMediaEvidence(value: StudyItemInput, source: MediaProvenance): void {
  const sentence = evidenceTokens(source.sentence_text)
  const wanted = evidenceTokens(value.text)
  let found: boolean
  if (value.kind === 'chunk') {
    let next = 0
    for (const token of sentence) if (token === wanted[next]) next += 1
    found = next === wanted.length
  } else {
    found = sentence.some((_, start) => wanted.every((token, offset) => sentence[start + offset] === token))
  }
  if (wanted.length === 0 || !found) {
    throw new ApiError(422, 'Study text is not present in the authorized sentence evidence')
  }
}

export function prepareInput(value: StudyItemInput): PreparedInput {
  let identity
  try {
    identity = normalizedIdentity(value)
  } catch (error) {
    if (error instanceof TextRejected) throw new ApiError(422, error.message)
    throw error
  }
  for (const source of value.provenance) {
    if (source.source_type === 'media') assertMediaEvidence(value, source)
  }
  return { value, text: identity.text, normalized: identity.normalized }
}

const keyOf = (item: { source_language: string; target_language: string; kind: string }, normalized: string) =>
  JSON.stringify([item.source_language, item.target_language, item.kind, normalized])

const PROVENANCE_FIELDS: Record<Provenance['source_type'], string[]> = {
  media: ['source_type', 'library_item_id', 'lesson_id', 'source_url', 'media_title', 'sentence_id', 'sentence_text', 'sentence_translation', 'start', 'end'],
  speaking: ['source_type', 'speaking_session_id', 'suggestion_index', 'originating_turn', 'provider', 'mode', 'media_title_snapshot', 'evidence_text'],
  ai_text: ['source_type', 'source_label', 'source_text', 'evidence_start', 'evidence_end'],
}

/** Field order of stored JSON must not matter when records are compared. */
function fingerprint(source: Provenance): string {
  const record = source as unknown as Record<string, unknown>
  return JSON.stringify(PROVENANCE_FIELDS[source.source_type].map((name) => record[name] ?? null))
}

/** Appends new provenance and fills blanks; never overwrites. Returns `existing` itself when nothing changes. */
function mergeItem(existing: StudyItem, value: StudyItemInput, nowIso: string): StudyItem {
  const provenance = [...existing.provenance]
  const known = new Set(provenance.map(fingerprint))
  for (const source of value.provenance) {
    const key = fingerprint(source)
    if (!known.has(key)) {
      provenance.push(source)
      known.add(key)
    }
  }
  if (provenance.length > MAX_PROVENANCE) throw new ApiError(422, 'Study Bank provenance limit exceeded')
  const filled = {
    meaning: existing.meaning || value.meaning,
    lemma: existing.lemma || value.lemma,
    part_of_speech: existing.part_of_speech || value.part_of_speech,
    example: existing.example || value.example,
    usage: existing.usage || value.usage,
    note: existing.note || value.note,
  }
  const changed = provenance.length !== existing.provenance.length ||
    (Object.keys(filled) as (keyof typeof filled)[]).some((name) => existing[name] !== filled[name])
  if (!changed) return existing
  return { ...existing, ...filled, provenance, updated_at: nowIso, revision: existing.revision + 1 }
}

interface Planned {
  item: StudyItem
  /** Revision read from storage; null for an item that does not exist yet. */
  base: number | null
}

export class UpsertPlan {
  readonly results: StudyItem[] = []
  created = 0
  private readonly planned: Map<string, Planned>

  private constructor(planned: Map<string, Planned>) {
    this.planned = planned
  }

  /** True when the plan relies on a card that was already stored. */
  get usesStoredCards(): boolean {
    return [...this.planned.values()].some(({ base }) => base !== null)
  }

  /** One read for all keys, then a pure in-memory merge in input order. */
  static async load(db: Db, inputs: PreparedInput[], nowMs: number, uuid: () => string): Promise<UpsertPlan> {
    const keys = [...new Set(inputs.map((input) => keyOf(input.value, input.normalized)))]
    const existing = await findByKeys(db, keys)
    const plan = new UpsertPlan(new Map(existing.map((item) => [
      keyOf(item, item.normalized_text), { item, base: item.revision },
    ])))
    const nowIso = new Date(nowMs).toISOString()
    for (const { value, text, normalized } of inputs) {
      const key = keyOf(value, normalized)
      const entry = plan.planned.get(key)
      if (entry) {
        entry.item = mergeItem(entry.item, value, nowIso)
        plan.results.push(entry.item)
        continue
      }
      const item: StudyItem = {
        ...value,
        id: uuid(),
        user_id: OWNER_ID,
        text,
        normalized_text: normalized,
        active: true,
        created_at: nowIso,
        updated_at: nowIso,
        review: newReviewState(nowIso),
        revision: 1,
      }
      plan.planned.set(key, { item, base: null })
      plan.results.push(item)
      plan.created += 1
    }
    return plan
  }

  /**
   * Set-based writes: the number of statements depends on the payload size,
   * not on the number of items, and each binds at most three parameters.
   * A concurrent insert hits the UNIQUE key and a concurrent update or delete
   * hits the guard, so a stale plan never commits partially. The guard covers
   * every existing card in the results, also those that need no write: they are
   * returned to the client and must still exist, unchanged, at commit time.
   */
  statements(db: Db): D1PreparedStatement[] {
    const inserts: string[] = []
    const updates: string[] = []
    const expected: { id: string; revision: number }[] = []
    for (const { item, base } of this.planned.values()) {
      if (base === null) {
        inserts.push(writeRecord(item, null))
        continue
      }
      expected.push({ id: item.id, revision: base })
      if (item.revision !== base) updates.push(writeRecord(item, base))
    }
    const statements: D1PreparedStatement[] = []
    if (expected.length > 0) {
      statements.push(db.guard(
        `(SELECT COUNT(*) FROM json_each(?2) AS e JOIN study_items AS s
          ON s.owner_id = ?1 AND s.id = e.value ->> 'id' AND s.revision = e.value ->> 'revision') = ?3`,
        OWNER_ID, JSON.stringify(expected), expected.length,
      ))
    }
    for (const chunk of jsonChunks(inserts)) statements.push(db.statement(INSERT_ITEMS, OWNER_ID, chunk))
    for (const chunk of jsonChunks(updates)) statements.push(db.statement(UPDATE_ITEMS, OWNER_ID, chunk))
    return statements
  }
}

async function findByKeys(db: Db, keys: string[]): Promise<StudyItem[]> {
  const rows = await db.all<ItemRow>(
    `SELECT s.* FROM json_each(?2) AS k JOIN study_items AS s
      ON s.owner_id = ?1 AND s.source_language = k.value ->> 0 AND s.target_language = k.value ->> 1
      AND s.kind = k.value ->> 2 AND s.normalized_text = k.value ->> 3`,
    OWNER_ID, `[${keys.join(',')}]`,
  )
  return rows.map(rowToItem)
}

export async function findChunksByIdentity(
  db: Db, language: string, targetLanguage: string, identities: string[],
): Promise<Map<string, StudyItem>> {
  const keys = identities.map((identity) => JSON.stringify([language, targetLanguage, 'chunk', identity]))
  const items = keys.length === 0 ? [] : await findByKeys(db, keys)
  return new Map(items.map((item) => [item.normalized_text, item]))
}

function writeRecord(item: StudyItem, base: number | null): string {
  const titles = item.provenance.flatMap((source) => source.source_type === 'media' ? [source.media_title] : [])
  const record = JSON.stringify({
    id: item.id,
    base,
    // Above 1 for a new item when one request repeats its key with more content.
    revision: item.revision,
    kind: item.kind,
    source_language: item.source_language,
    target_language: item.target_language,
    text: item.text,
    normalized_text: item.normalized_text,
    meaning: item.meaning,
    lemma: item.lemma,
    part_of_speech: item.part_of_speech,
    example: item.example,
    usage: item.usage,
    note: item.note,
    provenance: item.provenance,
    text_fold: casefold(item.text),
    meaning_fold: casefold(item.meaning),
    media_titles_fold: [...new Set(titles.map(casefold))].join('\u001f'),
    now: item.updated_at,
    now_ms: Date.parse(item.updated_at),
  })
  if (byteLength(record) > MAX_JSON_BYTES) {
    throw new ApiError(422, 'Study Bank item exceeds the cloud storage row limit')
  }
  return record
}

const byteLength = (value: string) => new TextEncoder().encode(value).byteLength

/** Packs serialized records into JSON arrays that each fit one bound parameter. */
function jsonChunks(records: string[]): string[] {
  const chunks: string[] = []
  let current: string[] = []
  let size = 2
  for (const record of records) {
    const bytes = byteLength(record) + 1
    if (current.length > 0 && size + bytes > MAX_JSON_BYTES) {
      chunks.push(`[${current.join(',')}]`)
      current = []
      size = 2
    }
    current.push(record)
    size += bytes
  }
  if (current.length > 0) chunks.push(`[${current.join(',')}]`)
  return chunks
}

const COPIED = [
  'id', 'kind', 'source_language', 'target_language', 'text', 'normalized_text', 'meaning', 'lemma',
  'part_of_speech', 'example', 'usage', 'note', 'text_fold', 'meaning_fold', 'media_titles_fold',
]
const field = (name: string) => `e.value ->> '${name}'`
const INSERT_ITEMS = `INSERT INTO study_items (
    owner_id, ${COPIED.join(', ')}, provenance_json, active, created_at, created_at_ms, updated_at, updated_at_ms,
    due_at, due_at_ms, interval_seconds, ease_factor, repetition_count, lapse_count, review_count,
    again_count, hard_count, good_count, easy_count, revision
  ) SELECT ?1, ${COPIED.map(field).join(', ')}, ${field('provenance')}, 1, ${field('now')}, ${field('now_ms')},
    ${field('now')}, ${field('now_ms')}, ${field('now')}, ${field('now_ms')}, 0, 2.5, 0, 0, 0, 0, 0, 0, 0, ${field('revision')}
  FROM json_each(?2) AS e`
const UPDATE_ITEMS = `UPDATE study_items AS s SET
    meaning = ${field('meaning')}, lemma = ${field('lemma')}, part_of_speech = ${field('part_of_speech')},
    example = ${field('example')}, usage = ${field('usage')}, note = ${field('note')},
    provenance_json = ${field('provenance')}, meaning_fold = ${field('meaning_fold')},
    media_titles_fold = ${field('media_titles_fold')}, updated_at = ${field('now')}, updated_at_ms = ${field('now_ms')},
    revision = ${field('revision')}
  FROM json_each(?2) AS e
  WHERE s.owner_id = ?1 AND s.id = ${field('id')} AND s.revision = ${field('base')}`

export async function saveItems(
  db: Db, values: StudyItemInput[], now: () => number, uuid: () => string,
): Promise<{ items: StudyItem[]; created: number }> {
  const inputs = values.map(prepareInput)
  for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt += 1) {
    const plan = await UpsertPlan.load(db, inputs, now(), uuid)
    const statements = plan.statements(db)
    if (statements.length > db.remaining) {
      if (attempt > 0) break
      throw new ApiError(413, { code: 'bulk_too_large', message: 'Save fewer or smaller items at once.' })
    }
    try {
      await db.batch(statements)
      return { items: plan.results, created: plan.created }
    } catch (error) {
      if (!(error instanceof WriteConflict)) throw error
      // Somebody else wrote first. Nothing was committed: merge again with fresh rows.
    }
  }
  throw new ApiError(409, STALE_ITEM)
}

// ------------------------------------------------- single item operations

async function findItem(db: Db, id: string): Promise<StudyItem> {
  const row = ITEM_ID.test(id)
    ? (await db.all<ItemRow>('SELECT * FROM study_items WHERE owner_id = ? AND id = ?', OWNER_ID, id))[0]
    : undefined
  if (row === undefined) throw new ApiError(404, NOT_FOUND)
  return rowToItem(row)
}

export async function updateItem(db: Db, id: string, patch: {
  active: boolean | null
  meaning: string | null
  note: string | null
  expected_revision: number | null
}, nowMs: number): Promise<StudyItem> {
  if (patch.expected_revision === null) {
    throw new ApiError(409, 'Cloud Study Bank updates require expected_revision')
  }
  if (!ITEM_ID.test(id)) throw new ApiError(404, NOT_FOUND)
  const [row] = await db.all<ItemRow>(
    `UPDATE study_items SET active = COALESCE(?, active), meaning = COALESCE(?, meaning),
      meaning_fold = COALESCE(?, meaning_fold), note = COALESCE(?, note),
      updated_at = ?, updated_at_ms = ?, revision = revision + 1
     WHERE id = ? AND owner_id = ? AND revision = ? RETURNING *`,
    patch.active === null ? null : Number(patch.active),
    patch.meaning,
    patch.meaning === null ? null : casefold(patch.meaning),
    patch.note,
    new Date(nowMs).toISOString(), nowMs, id, OWNER_ID, patch.expected_revision,
  )
  if (row !== undefined) return rowToItem(row)
  await findItem(db, id)
  throw new ApiError(409, STALE_ITEM)
}

export async function deleteItem(db: Db, id: string, expectedRevision: number | null): Promise<void> {
  if (expectedRevision === null) {
    throw new ApiError(409, 'Cloud Study Bank deletes require expected_revision')
  }
  if (!ITEM_ID.test(id)) throw new ApiError(404, NOT_FOUND)
  const deleted = await db.all(
    'DELETE FROM study_items WHERE id = ? AND owner_id = ? AND revision = ? RETURNING id',
    id, OWNER_ID, expectedRevision,
  )
  if (deleted.length > 0) return
  await findItem(db, id)
  throw new ApiError(409, STALE_ITEM)
}

export async function rateItem(
  db: Db, id: string, rating: ReviewRating, expectedReviewCount: number, now: () => number,
): Promise<{ item: StudyItem; previousDueAt: string }> {
  for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt += 1) {
    const item = await findItem(db, id)
    if (!item.active) throw new ApiError(409, ARCHIVED)
    if (item.review.review_count !== expectedReviewCount) throw new ApiError(409, STALE_REVIEW)
    const nowMs = now()
    const review = scheduleReview(item.review, rating, nowMs)
    const [row] = await db.all<ItemRow>(
      `UPDATE study_items SET due_at = ?, due_at_ms = ?, interval_seconds = ?, ease_factor = ?,
        repetition_count = ?, lapse_count = ?, review_count = ?, again_count = ?, hard_count = ?,
        good_count = ?, easy_count = ?, last_reviewed_at = ?, last_reviewed_at_ms = ?, last_rating = ?,
        updated_at = ?, updated_at_ms = ?, revision = revision + 1
       WHERE id = ? AND owner_id = ? AND revision = ? AND active = 1 AND review_count = ? RETURNING *`,
      review.due_at, Date.parse(review.due_at), review.interval_seconds, review.ease_factor,
      review.repetition_count, review.lapse_count, review.review_count, review.again_count, review.hard_count,
      review.good_count, review.easy_count, review.last_reviewed_at, nowMs, review.last_rating,
      review.last_reviewed_at, nowMs, id, OWNER_ID, item.revision, expectedReviewCount,
    )
    if (row !== undefined) return { item: rowToItem(row), previousDueAt: item.review.due_at }
    // The re-read above decides between 404, archived, stale review and, when
    // only an unrelated field such as the note changed, another attempt.
  }
  throw new ApiError(409, STALE_REVIEW)
}
