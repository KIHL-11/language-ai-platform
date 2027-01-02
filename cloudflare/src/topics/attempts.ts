/** Topic previews and durable practice sessions, ported from backend/services/topics/postgres.py. */
import { sha256Hex } from '../auth'
import { type Db, WriteConflict } from '../db'
import { type Dependencies, OWNER_ID } from '../env'
import { ApiError } from '../http'
import { codePointLength, collapseSpaces } from '../python-text'
import type { FinishRequest, StartRequest, TurnRequest } from '../schemas'
import { ITEM_ID } from '../study-bank'
import type { SpeakingTarget, TopicAttemptState, TopicFeedback, TopicSession, TopicTurn } from '../types'
import { type CatalogTopic, findTopic, publicTopic } from './catalog'
import {
  EVIDENCE_NOTICE, LIFECYCLE, type SelectableChunk, buildFeedback, promptAfter, recordTargetUsage, selectChunks,
  unusedTarget,
} from './rules'

const MAX_TURNS = 40
const MAX_TRANSCRIPT_LENGTH = 30_000
const HISTORY_LIMIT = 10
const MAX_ATTEMPTS = 3
const RETENTION_MS = 30 * 86_400_000

const notFound = () => new ApiError(404, 'Topic resource not found')
const conflict = (message: string) => new ApiError(409, message)

export function requireTopic(topicId: string): CatalogTopic {
  const topic = findTopic(topicId)
  if (topic === undefined) throw notFound()
  return topic
}

function requireVersion(topicId: string, version: number): CatalogTopic {
  const topic = requireTopic(topicId)
  if (topic.version !== version) throw conflict('Topic version changed; reload the preview')
  return topic
}

export async function previewTopic(db: Db, topicId: string, limit: number, nowMs: number): Promise<unknown> {
  const topic = requireTopic(topicId)
  const chunks = await db.all<SelectableChunk>(
    `SELECT id, text, meaning, note, last_rating, review_count, lapse_count, due_at_ms, created_at_ms
     FROM study_items WHERE owner_id = ? AND active = 1 AND kind = 'chunk' AND source_language = ?`,
    OWNER_ID, topic.language,
  )
  return {
    topic: publicTopic(topic),
    target_chunks: selectChunks(chunks, topic, limit, nowMs)
      .map(({ id, text, meaning }) => ({ study_item_id: id, text, meaning })),
    lifecycle: LIFECYCLE,
    evidence_notice: EVIDENCE_NOTICE,
  }
}

// ----------------------------------------------------------------- reading

function stateOf(session: TopicSession, topic: CatalogTopic): TopicAttemptState {
  const live = session.status === 'active'
  return {
    session_id: session.id,
    topic_id: session.topic_id,
    topic_version: session.topic_version,
    phase: live ? 'live' : 'saved',
    event_count: session.event_count,
    learner_turn_count: session.learner_turn_count,
    target_usage: session.target_usage,
    prompt: live ? promptAfter(topic, session.learner_turn_count) : null,
  }
}

async function findSession(db: Db, topicId: string, sessionId: string): Promise<TopicSession | undefined> {
  if (!ITEM_ID.test(sessionId)) return undefined
  const [row] = await db.all<{ session_json: string }>(
    'SELECT session_json FROM topic_sessions WHERE session_id = ? AND owner_id = ? AND topic_id = ?',
    sessionId, OWNER_ID, topicId,
  )
  return row && JSON.parse(row.session_json) as TopicSession
}

export async function loadAttempt(db: Db, topicId: string, sessionId: string): Promise<unknown> {
  const session = await findSession(db, topicId, sessionId)
  if (session === undefined) throw notFound()
  const topic = requireVersion(topicId, session.topic_version)
  return { state: stateOf(session, topic), turns: session.turns, feedback: session.feedback, status: session.status }
}

export async function listAttempts(db: Db, topicId: string): Promise<string[]> {
  requireTopic(topicId)
  const rows = await db.all<{ session_id: string }>(
    `SELECT session_id FROM topic_sessions WHERE owner_id = ? AND topic_id = ?
     ORDER BY created_at_ms DESC, session_id LIMIT ?`, OWNER_ID, topicId, HISTORY_LIMIT,
  )
  return rows.map((row) => row.session_id)
}

// ----------------------------------------------------------------- writing

interface Plan<Result> {
  /** First statement is a guard, or the only session write is an INSERT. */
  writes: D1PreparedStatement[]
  result: Result
}

/**
 * Runs one idempotent write. `read` loads what the request relies on and `plan`
 * decides about it. The writes and the idempotency record share one batch, so
 * either all of them commit or none.
 *
 * The record is looked up after `read` on purpose: when an identical request
 * commits in between, its record is found here and replayed, instead of this
 * request calling the data stale. A conflict inside the batch starts over and
 * ends in the same replay, or in the error for what has changed.
 */
async function writeOnce<Data, Result>(
  db: Db, dependencies: Dependencies, key: string, content: unknown[],
  read: () => Promise<Data>, plan: (data: Data, nowMs: number) => Plan<Result>,
): Promise<Result> {
  const fingerprint = await sha256Hex(JSON.stringify(content))
  for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt += 1) {
    const data = await read()
    const [record] = await db.all<{ fingerprint: string; response_json: string }>(
      `SELECT fingerprint, response_json FROM idempotency_records
       WHERE owner_id = ? AND scope = 'topic_attempt' AND idempotency_key = ?`, OWNER_ID, key,
    )
    if (record !== undefined) {
      if (record.fingerprint !== fingerprint) throw conflict('Idempotency key payload changed')
      return JSON.parse(record.response_json) as Result
    }
    const nowMs = dependencies.now()
    const { writes, result } = plan(data, nowMs)
    try {
      await db.batch([
        ...writes,
        db.statement(
          `INSERT INTO idempotency_records (
             owner_id, scope, idempotency_key, fingerprint, status, response_json,
             created_at, created_at_ms, expires_at, expires_at_ms
           ) VALUES (?, 'topic_attempt', ?, ?, 'completed', ?, ?, ?, ?, ?)`,
          OWNER_ID, key, fingerprint, JSON.stringify(result), new Date(nowMs).toISOString(), nowMs,
          new Date(nowMs + RETENTION_MS).toISOString(), nowMs + RETENTION_MS,
        ),
      ])
      return result
    } catch (error) {
      if (!(error instanceof WriteConflict)) throw error
    }
  }
  throw conflict('Topic attempt state is stale')
}

export async function startAttempt(
  db: Db, dependencies: Dependencies, topicId: string, request: StartRequest,
): Promise<TopicAttemptState> {
  const topic = requireVersion(topicId, request.topic_version)
  const ids = [...new Set(request.target_ids)]
  return writeOnce(
    db, dependencies, request.idempotency_key, ['start', topicId, request.topic_version, request.target_ids],
    () => findTargets(db, topic, ids.filter((id) => ITEM_ID.test(id))),
    (found, nowMs) => {
      const targets = ids.map((id) => {
        const target = found.get(id)
        if (target === undefined) throw notFound()
        return target
      })
      const session: TopicSession = {
        id: dependencies.uuid(),
        topic_id: topicId,
        topic_version: topic.version,
        status: 'active',
        event_count: 0,
        learner_turn_count: 0,
        started_at: new Date(nowMs).toISOString(),
        ended_at: null,
        target_usage: targets.map(unusedTarget),
        turns: [],
        feedback: null,
      }
      const writes = [db.statement(
        `INSERT INTO topic_sessions (
           session_id, owner_id, topic_id, event_count, status, session_json, created_at_ms, updated_at_ms
         ) VALUES (?1, ?2, ?3, 0, 'active', ?4, ?5, ?5)`,
        session.id, OWNER_ID, topicId, JSON.stringify(session), nowMs,
      )]
      // The snapshot must still be true at commit time. Reviewing a card in the
      // meantime is fine; deleting, archiving or rewording it is not.
      if (targets.length > 0) {
        writes.unshift(db.guard(
          `(SELECT COUNT(*) FROM json_each(?3) AS t JOIN study_items AS s
            ON s.owner_id = ?1 AND s.id = t.value ->> 'study_item_id' AND s.active = 1 AND s.kind = 'chunk'
            AND s.source_language = ?2 AND s.text = t.value ->> 'text' AND s.meaning = t.value ->> 'meaning') = ?4`,
          OWNER_ID, topic.language, JSON.stringify(targets), targets.length,
        ))
      }
      return { writes, result: stateOf(session, topic) }
    },
  )
}

async function findTargets(db: Db, topic: CatalogTopic, ids: string[]): Promise<Map<string, SpeakingTarget>> {
  if (ids.length === 0) return new Map()
  const rows = await db.all<SpeakingTarget>(
    `SELECT s.id AS study_item_id, s.text, s.meaning FROM json_each(?3) AS t JOIN study_items AS s
      ON s.owner_id = ?1 AND s.id = t.value AND s.active = 1 AND s.kind = 'chunk' AND s.source_language = ?2`,
    OWNER_ID, topic.language, JSON.stringify(ids),
  )
  return new Map(rows.map((row) => [row.study_item_id, row]))
}

/** Advances one live session. Only the request that still sees `expected` events can write. */
async function advance<Result>(
  db: Db, dependencies: Dependencies, topicId: string, sessionId: string,
  request: { topic_version: number; expected_event_count: number; idempotency_key: string }, content: unknown[],
  change: (session: TopicSession, topic: CatalogTopic, nowIso: string) => { session: TopicSession; result: Result },
): Promise<Result> {
  const topic = requireVersion(topicId, request.topic_version)
  const expected = request.expected_event_count
  return writeOnce(
    db, dependencies, request.idempotency_key, [...content, topicId, sessionId, request.topic_version, expected],
    () => findSession(db, topicId, sessionId),
    (current, nowMs) => {
      if (current === undefined) throw notFound()
      if (current.topic_version !== topic.version || current.status !== 'active' || current.event_count !== expected) {
        throw conflict('Topic attempt state is stale')
      }
      const { session, result } = change(current, topic, new Date(nowMs).toISOString())
      const live = `session_id = ?1 AND owner_id = ?2 AND topic_id = ?3 AND status = 'active' AND event_count = ?4`
      const key = [sessionId, OWNER_ID, topicId, expected] as const
      return {
        writes: [
          // An UPDATE without a match is no error in D1, so the guard has to abort the batch.
          db.guard(`EXISTS (SELECT 1 FROM topic_sessions WHERE ${live})`, ...key),
          db.statement(
            `UPDATE topic_sessions SET event_count = ?5, status = ?6, session_json = ?7, updated_at_ms = ?8
             WHERE ${live}`,
            ...key, session.event_count, session.status, JSON.stringify(session), nowMs,
          ),
        ],
        result,
      }
    },
  )
}

export async function addTurn(
  db: Db, dependencies: Dependencies, topicId: string, sessionId: string, request: TurnRequest,
): Promise<{ state: TopicAttemptState; agent_reply: string }> {
  return advance(db, dependencies, topicId, sessionId, request, ['turn', request.text], (current, topic, nowIso) => {
    const text = collapseSpaces(request.text)
    if (text === '') throw new ApiError(422, 'Topic turn text must not be empty')
    const reply = promptAfter(topic, current.learner_turn_count + 1)
    const length = [...current.turns.map((turn) => turn.text), text, reply]
      .reduce((total, value) => total + codePointLength(value), 0)
    if (current.turns.length + 2 > MAX_TURNS || length > MAX_TRANSCRIPT_LENGTH) {
      throw new ApiError(422, 'Topic transcript limit reached')
    }
    const sequence = current.turns.length + 1
    const turn = (offset: number, role: TopicTurn['role'], value: string): TopicTurn =>
      ({ sequence: sequence + offset, role, text: value, created_at: nowIso, provider_turn_id: null })
    const session: TopicSession = {
      ...current,
      event_count: current.event_count + 2,
      learner_turn_count: current.learner_turn_count + 1,
      target_usage: recordTargetUsage(current.target_usage, text, sequence),
      turns: [...current.turns, turn(0, 'learner', text), turn(1, 'agent', reply)],
    }
    return { session, result: { state: stateOf(session, topic), agent_reply: reply } }
  })
}

export async function finishAttempt(
  db: Db, dependencies: Dependencies, topicId: string, sessionId: string, request: FinishRequest,
): Promise<{ state: TopicAttemptState; feedback: TopicFeedback }> {
  const { interrupted } = request
  return advance(db, dependencies, topicId, sessionId, request, ['finish', interrupted], (current, topic, nowIso) => {
    const feedback = buildFeedback(topic, current.turns, current.target_usage, interrupted)
    const session: TopicSession = {
      ...current,
      status: interrupted ? 'interrupted' : 'completed',
      event_count: current.event_count + 1,
      ended_at: nowIso,
      feedback,
    }
    return { session, result: { state: stateOf(session, topic), feedback } }
  })
}
