/** Request models, ported from backend/services/schemas/{study_bank,review,ai_chunks,topics}.py. */
import { codePointLength } from './python-text'
import type { Provenance } from './types'
import { type Parser, boolean, list, literal, nullable, number, object, optional, required, text, union } from './validate'

const sourceLanguage = literal('en', 'de')
const count = (min: number, max?: number) => number({ integer: true, min, max })
// The Worker maps the token to one owner, so a client-supplied user_id is ignored.
const ignored = ['user_id']
const idempotencyKey = text(0, 128, /^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/)

const provenance: Parser<Provenance> = union<Provenance>('source_type', {
  media: object({
    source_type: required(literal('media')),
    library_item_id: required(text(1, 128)),
    lesson_id: required(text(1, 128)),
    source_url: required(text(1, 2_048)),
    media_title: required(text(1, 1_000)),
    sentence_id: required(count(1)),
    sentence_text: required(text(1, 20_000)),
    sentence_translation: optional(text(0, 20_000), ''),
    start: required(number({ min: 0 })),
    end: required(number({ min: 0 })),
  }, {
    check: (value) => value.end < value.start ? 'provenance end must be greater than or equal to start' : null,
  }),
  speaking: object({
    source_type: required(literal('speaking')),
    speaking_session_id: required(text(1, 128)),
    suggestion_index: required(count(0, 7)),
    originating_turn: required(count(1)),
    provider: required(literal('gemini-live', 'openai-realtime')),
    mode: required(literal('review_weak', 'media', 'custom')),
    media_title_snapshot: optional(nullable(text(0, 1_000)), null),
    evidence_text: optional(nullable(text(0, 2_000)), null),
  }),
  ai_text: object({
    source_type: required(literal('ai_text')),
    source_label: optional(text(1, 200), 'Manual learning text'),
    source_text: required(text(1, 6_000)),
    evidence_start: required(count(0)),
    evidence_end: required(count(1)),
  }, {
    check: (value) => {
      if (value.evidence_end <= value.evidence_start) return 'AI text evidence end must be after start'
      if (value.evidence_end > codePointLength(value.source_text)) return 'AI text evidence range exceeds source text'
      return null
    },
  }),
})

export const studyItemInput = object({
  kind: required(literal('word', 'chunk')),
  source_language: required(sourceLanguage),
  target_language: required(text(1, 64)),
  text: required(text(1, 500)),
  meaning: optional(text(0, 1_000), ''),
  lemma: optional(nullable(text(0, 500)), null),
  part_of_speech: optional(nullable(text(0, 128)), null),
  example: optional(nullable(text(0, 2_000)), null),
  usage: optional(nullable(text(0, 2_000)), null),
  note: optional(nullable(text(0, 2_000)), null),
  provenance: required(list(provenance, 1, 100)),
}, { ignored })

export const bulkRequest = object({ items: required(list(studyItemInput, 1, 100)) })

export const studyItemPatch = object({
  active: optional(nullable(boolean), null),
  meaning: optional(nullable(text(0, 1_000)), null),
  note: optional(nullable(text(0, 2_000)), null),
  expected_revision: optional(nullable(count(1)), null),
}, {
  check: (value) => value.active === null && value.meaning === null && value.note === null
    ? 'At least one editable Study Bank field is required'
    : null,
})

export const listQuery = {
  kind: optional(nullable(literal('word', 'chunk')), null),
  language: optional(nullable(sourceLanguage), null),
  active: optional(boolean, true),
  library_item_id: optional(nullable(text(0, 2_048)), null),
  search: optional(nullable(text(0, 500)), null),
}

export const deleteQuery = { expected_revision: optional(nullable(count(1)), null) }

export const summaryQuery = { language: listQuery.language }

export const queueQuery = {
  language: listQuery.language,
  kind: listQuery.kind,
  limit: optional(count(1, 100), 20),
  new_limit: optional(count(0, 100), 10),
}

export const ratingRequest = object({
  rating: required(literal('again', 'hard', 'good', 'easy')),
  expected_review_count: required(count(0)),
}, { ignored })

export const suggestionRequest = object({
  source_language: required(sourceLanguage),
  // library_passage needs the local Learning Library and is rejected here.
  source: required(union('source_type', {
    manual_text: object({
      source_type: required(literal('manual_text')),
      text: required(text(1, 2_000)),
      label: optional(text(1, 200), 'Manual learning text'),
    }),
  })),
  max_candidates: optional(count(1, 8), 5),
  idempotency_key: required(idempotencyKey),
}, { ignored })

const candidateEdit = object({
  text: required(text(1, 500)),
  suggested_meaning_zh: optional(text(0, 1_000), ''),
  usage_note: optional(text(0, 2_000), ''),
  example: optional(text(0, 2_000), ''),
})

export const decisionRequest = object({
  candidate_id: required(text(1, 64)),
  action: required(literal('accept', 'edit_and_accept', 'reject')),
  expected_version: required(count(1)),
  idempotency_key: required(idempotencyKey),
  edit: optional(nullable(candidateEdit), null),
}, {
  ignored,
  check: (value) => {
    if (value.action === 'edit_and_accept' && value.edit === null) return 'edit is required for edit_and_accept'
    if (value.action !== 'edit_and_accept' && value.edit !== null) return 'edit is only valid for edit_and_accept'
    return null
  },
})

export const proposedChunk = object({
  text: required(text(1, 500)),
  suggested_meaning_zh: optional(text(0, 1_000), ''),
  usage_note: optional(text(0, 2_000), ''),
  example: optional(text(0, 2_000), ''),
  explanation_of_value: optional(text(0, 1_000), ''),
  quality_flags: optional(list(text(1, 100), 0, 20), []),
  evidence_segment_id: required(text(1, 64)),
})

// -------------------------------------------------- backend/services/schemas/topics.py

export const topicsQuery = {
  language: listQuery.language,
  level: optional(nullable(literal('B1', 'B2', 'C1')), null),
}

export const topicPreviewRequest = object({ target_limit: optional(count(3, 5), 5) }, { ignored })

const topicWrite = {
  topic_version: optional(count(1), 1),
  // FastAPI makes the key optional for the local mode; its cloud mode answers 422 without one.
  idempotency_key: required(text(8, 128)),
}

export const topicStartRequest = object({
  target_ids: optional(list(text(0, Infinity), 0, 5), []),
  ...topicWrite,
}, { ignored })

export const topicTurnRequest = object({
  expected_event_count: required(count(0)),
  text: required(text(1, 2_000)),
  ...topicWrite,
}, { ignored })

export const topicFinishRequest = object({
  expected_event_count: required(count(0)),
  interrupted: optional(boolean, false),
  ...topicWrite,
}, { ignored })

type Output<P> = P extends Parser<infer T> ? T : never
export type SuggestionRequest = Output<typeof suggestionRequest>
export type DecisionRequest = Output<typeof decisionRequest>
export type ProposedChunk = Output<typeof proposedChunk>
export type StartRequest = Output<typeof topicStartRequest>
export type TurnRequest = Output<typeof topicTurnRequest>
export type FinishRequest = Output<typeof topicFinishRequest>
