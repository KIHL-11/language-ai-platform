/**
 * Deterministic Topic Speaking rules, ported from backend/services/topics/service.py
 * and backend/services/speaking/matching.py. Nothing here calls a model.
 */
import { evidenceTokens } from '../normalize'
import { PY_WORD, casefold, collapseSpaces } from '../python-text'
import type { SpeakingTarget, SpeakingTopic, TargetUsage, TopicFeedback, TopicTurn } from '../types'
import type { CatalogTopic } from './catalog'

export const LIFECYCLE = ['setup', 'preview', 'connecting', 'live', 'ended', 'feedback', 'saved']
export const EVIDENCE_NOTICE =
  'Only exact normalized matches in finalized learner turns count as observed use. ' +
  'This is not a fluency, pronunciation, or CEFR assessment.'
const LIMITATIONS = [
  'Evidence is limited to finalized learner text entered in this mock practice.',
  'Expression matches do not measure pronunciation, fluency, or CEFR level.',
  'No Study Bank or Daily Review state was changed.',
  'Checkpoint term matches are lexical clues only; they do not establish task completion.',
]
const MAX_EVIDENCE = 3
const MAX_EVIDENCE_LENGTH = 500
const MAX_CORRECTIONS = 8

// Python IGNORECASE also lets "i" match U+0130 and U+0131, and its \b is Unicode-aware.
const AM_AGREE = new RegExp(`(?<![${PY_WORD}])[i\u0130\u0131] am agree(?![${PY_WORD}])`, 'giu')

/** `_normalized`: unlike `evidenceTokens`, a word keeps at most one apostrophe part. */
export function topicWords(value: string): string[] {
  return casefold(value.normalize('NFKC')).match(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)?/gu) ?? []
}

/** `normalize_tokens`: both apostrophes are the same character here. */
export function targetWords(value: string): string[] {
  return evidenceTokens(value).map((token) => token.replaceAll('’', "'"))
}

function includesRun(words: string[], run: string[]): boolean {
  return run.length > 0 && words.some((_, start) => run.every((word, offset) => words[start + offset] === word))
}

/** `contains` of a checkpoint term. */
export function containsTerm(text: string, term: string): boolean {
  return includesRun(topicWords(text), topicWords(term))
}

// --------------------------------------------------------------- selection

export interface SelectableChunk {
  id: string
  text: string
  meaning: string
  note: string | null
  last_rating: string | null
  review_count: number
  lapse_count: number
  due_at_ms: number
  created_at_ms: number
}

/** Weak cards first, then due, new and the rest. */
function category(chunk: SelectableChunk, nowMs: number): number {
  if (chunk.last_rating === 'again') return 0
  if (chunk.last_rating === 'hard') return 1
  if (chunk.review_count === 0) return 3
  return chunk.due_at_ms <= nowMs ? 2 : 4
}

export function selectChunks(
  chunks: SelectableChunk[], topic: CatalogTopic, limit: number, nowMs: number,
): SelectableChunk[] {
  const keywords = topic.keywords.map((keyword) => topicWords(keyword).join(' '))
  const ranked = chunks.flatMap((chunk) => {
    const searchable = topicWords([chunk.text, chunk.meaning, chunk.note ?? ''].join(' ')).join(' ')
    const relevance = keywords.filter((keyword) => searchable.includes(keyword)).length
    return relevance === 0 ? [] : [{
      chunk,
      rank: [-relevance, category(chunk, nowMs), -chunk.lapse_count, chunk.due_at_ms, chunk.created_at_ms],
    }]
  })
  ranked.sort((a, b) => {
    const index = a.rank.findIndex((value, position) => value !== b.rank[position])
    if (index >= 0) return a.rank[index]! - b.rank[index]!
    return a.chunk.id < b.chunk.id ? -1 : 1
  })
  return ranked.slice(0, limit).map(({ chunk }) => chunk)
}

// ------------------------------------------------------------ conversation

/** Prompt that follows `learnerTurns` learner turns; the last one repeats. */
export function promptAfter(topic: SpeakingTopic, learnerTurns: number): string {
  return topic.guided_prompts[Math.min(learnerTurns, topic.guided_prompts.length - 1)]!
}

export function unusedTarget(target: SpeakingTarget): TargetUsage {
  return { ...target, use_count: 0, first_used_turn: null, last_used_turn: null, evidence: [] }
}

export function recordTargetUsage(usages: TargetUsage[], text: string, sequence: number): TargetUsage[] {
  const words = targetWords(text)
  const evidence = [...collapseSpaces(text)].slice(0, MAX_EVIDENCE_LENGTH).join('')
  return usages.map((usage) => {
    if (!includesRun(words, targetWords(usage.text))) return usage
    const isNew = evidence !== '' && !usage.evidence.includes(evidence) && usage.evidence.length < MAX_EVIDENCE
    return {
      ...usage,
      use_count: usage.use_count + 1,
      first_used_turn: usage.first_used_turn ?? sequence,
      last_used_turn: sequence,
      evidence: isNew ? [...usage.evidence, evidence] : usage.evidence,
    }
  })
}

export function buildFeedback(
  topic: SpeakingTopic, turns: TopicTurn[], targetUsage: TargetUsage[], interrupted: boolean,
): TopicFeedback {
  const spoken = turns.filter((turn) => turn.role === 'learner').map((turn) => turn.text)
  const corrections: TopicFeedback['corrections'] = []
  for (const text of topic.language === 'en' ? spoken : []) {
    const corrected = text.replace(AM_AGREE, 'I agree')
    // The replacement is never equal to what it replaces, so this means "matched".
    if (corrected === text) continue
    corrections.push({
      learner_text: text,
      corrected_text: corrected,
      short_explanation: 'Use ‘agree’ directly without ‘am’.',
      category: 'grammar',
    })
    if (corrections.length >= MAX_CORRECTIONS) break
  }
  return {
    topic_id: topic.topic_id,
    topic_version: topic.version,
    completion: interrupted ? 'interrupted' : 'completed',
    learner_turn_count: spoken.length,
    checkpoints: topic.success_criteria.map((checkpoint) => {
      const evidence = spoken.find((text) => checkpoint.evidence_terms.some((term) => containsTerm(text, term)))
      return {
        checkpoint_id: checkpoint.id,
        label: checkpoint.label,
        observed: evidence !== undefined,
        evidence: evidence ?? null,
      }
    }),
    target_usage: targetUsage,
    corrections,
    limitations: LIMITATIONS,
  }
}
