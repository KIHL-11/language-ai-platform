export type SourceLanguage = 'en' | 'de'
export type StudyKind = 'word' | 'chunk'
export type ReviewRating = 'again' | 'hard' | 'good' | 'easy'

export interface MediaProvenance {
  source_type: 'media'
  library_item_id: string
  lesson_id: string
  source_url: string
  media_title: string
  sentence_id: number
  sentence_text: string
  sentence_translation: string
  start: number
  end: number
}

export interface SpeakingProvenance {
  source_type: 'speaking'
  speaking_session_id: string
  suggestion_index: number
  originating_turn: number
  provider: 'gemini-live' | 'openai-realtime'
  mode: 'review_weak' | 'media' | 'custom'
  media_title_snapshot: string | null
  evidence_text: string | null
}

export interface AiTextProvenance {
  source_type: 'ai_text'
  source_label: string
  source_text: string
  evidence_start: number
  evidence_end: number
}

export type Provenance = MediaProvenance | SpeakingProvenance | AiTextProvenance

export interface StudyItemInput {
  kind: StudyKind
  source_language: SourceLanguage
  target_language: string
  text: string
  meaning: string
  lemma: string | null
  part_of_speech: string | null
  example: string | null
  usage: string | null
  note: string | null
  provenance: Provenance[]
}

export interface ReviewState {
  due_at: string
  interval_seconds: number
  ease_factor: number
  repetition_count: number
  lapse_count: number
  review_count: number
  again_count: number
  hard_count: number
  good_count: number
  easy_count: number
  last_reviewed_at: string | null
  last_rating: ReviewRating | null
}

export interface StudyItem {
  id: string
  user_id: string
  kind: StudyKind
  source_language: SourceLanguage
  target_language: string
  text: string
  normalized_text: string
  meaning: string
  active: boolean
  created_at: string
  updated_at: string
  provenance: Provenance[]
  lemma: string | null
  part_of_speech: string | null
  example: string | null
  usage: string | null
  note: string | null
  review: ReviewState
  revision: number
}

export interface CandidateEvidence {
  source_type: 'manual_text'
  quote: string
  source_label: string
  library_item_id: null
  lesson_id: null
  sentence_id: null
  source_url: null
  sentence_translation: string
  start: null
  end: null
  evidence_start: number
  evidence_end: number
}

export type CandidateState = 'proposed' | 'accepted' | 'edited_and_accepted' | 'rejected' | 'expired'

export interface AiChunkCandidate {
  candidate_id: string
  state: CandidateState
  version: number
  source_language: SourceLanguage
  text: string
  normalized_identity: string
  suggested_meaning_zh: string
  usage_note: string
  example: string
  explanation_of_value: string
  quality_flags: string[]
  evidence: CandidateEvidence
  proposal_model: string
  proposal_version: string
  existing_study_item_id: string | null
  existing_study_item_active: boolean | null
  accepted_study_item_id: string | null
}

export interface AiChunkBatch {
  batch_id: string
  user_id: string
  source_language: SourceLanguage
  source_type: 'manual_text'
  source_label: string
  created_at: string
  expires_at: string
  status: 'ready' | 'expired'
  candidates: AiChunkCandidate[]
}

export interface DecisionResponse {
  candidate: AiChunkCandidate
  study_item: StudyItem | null
  created: boolean
  warnings: string[]
}

export type LessonLevel = 'B1' | 'B2' | 'C1'

export interface SpeakingTopic {
  topic_id: string
  version: number
  language: SourceLanguage
  level: LessonLevel
  label: string
  scenario: string
  goal: string
  learner_role: string
  partner_role: string
  success_criteria: { id: string; label: string; evidence_terms: string[] }[]
  guided_prompts: string[]
  support_expressions: string[]
  state: 'published'
}

export interface SpeakingTarget {
  study_item_id: string
  text: string
  meaning: string
}

export interface TargetUsage extends SpeakingTarget {
  use_count: number
  first_used_turn: number | null
  last_used_turn: number | null
  evidence: string[]
}

export interface TopicTurn {
  sequence: number
  role: 'learner' | 'agent'
  text: string
  created_at: string
  provider_turn_id: null
}

export interface TopicFeedback {
  topic_id: string
  topic_version: number
  completion: 'completed' | 'interrupted'
  learner_turn_count: number
  checkpoints: { checkpoint_id: string; label: string; observed: boolean; evidence: string | null }[]
  target_usage: TargetUsage[]
  corrections: { learner_text: string; corrected_text: string; short_explanation: string; category: 'grammar' }[]
  limitations: string[]
}

export interface TopicAttemptState {
  session_id: string
  topic_id: string
  topic_version: number
  phase: 'live' | 'saved'
  event_count: number
  learner_turn_count: number
  target_usage: TargetUsage[]
  prompt: string | null
}

/** Stored as `topic_sessions.session_json`. */
export interface TopicSession {
  id: string
  topic_id: string
  topic_version: number
  status: 'active' | 'completed' | 'interrupted'
  event_count: number
  learner_turn_count: number
  started_at: string
  ended_at: string | null
  target_usage: TargetUsage[]
  turns: TopicTurn[]
  feedback: TopicFeedback | null
}
