/** Port of `normalized_identity` (study_bank/store.py) and its chunk/transcript helpers. */
import { PY_SPACE, casefold, codePointLength, collapseSpaces, hasAlnum, unescapeHtml } from './python-text'
import type { SourceLanguage, StudyKind } from './types'

const S = `[${PY_SPACE}]`
const LETTERS = '[\\p{L}\\p{Nl}\\p{No}]' // Python [^\W\d_]

/** ASCII label alternation; Python IGNORECASE also lets "i" match U+0130 and U+0131. */
function labels(values: readonly string[]): string {
  return values.map((value) => value.replaceAll('i', '[i\u0130\u0131]').replaceAll(' ', `${S}+`)).join('|')
}

const TRANSCRIPT_LABELS = labels(['music', 'musik', 'singing', 'singen', 'applause', 'laughter', 'cheering', 'inaudible'])
const CAPTION_LABELS = labels(['audience cheering', 'inaudible', 'applause', 'laughter', 'cheering', 'laughs', 'music'])

const TRANSCRIPT_NOISE = new RegExp(`\\[${S}*(?:${TRANSCRIPT_LABELS})${S}*\\]`, 'giu')
const CURATION_NOISE = new RegExp(`^[\\[(]${S}*(?:${TRANSCRIPT_LABELS})${S}*[\\])]$`, 'iu')
const CAPTION_TAG = `(?:\\[${S}*(?:${CAPTION_LABELS})${S}*\\]|\\(${S}*(?:${CAPTION_LABELS})${S}*\\))`
const MARKER = `(?:${CAPTION_TAG}|>>|[♪♫]+)`
const LEADING_MARKERS = new RegExp(`^(?:${S}*${MARKER}${S}*)+`, 'iu')
const TRAILING_MARKERS = new RegExp(`(?:${S}*${MARKER}${S}*)+$`, 'iu')
const WORDS = new RegExp(`${LETTERS}+(?:['’]${LETTERS}+)*`, 'gu')
const SPEAKER_PREFIX = new RegExp(`^[A-ZÄÖÜẞ][A-ZÄÖÜẞ'’.-]*,${S}*(.+)$`, 'u')
const INTERJECTIONS = new Set(['ah', 'hm', 'hmm', 'oh', 'ooh', 'uh', 'ugh', 'um', 'whoa', 'äh', 'ähm'])
const TRAILING_PUNCTUATION = /[ .!?。！？]+$/u

export class TextRejected extends Error {}

export interface Identity {
  text: string
  normalized: string
}

function isNoise(cleaned: string): boolean {
  return collapseSpaces(cleaned.replace(TRANSCRIPT_NOISE, ' ')) === '' || CURATION_NOISE.test(cleaned)
}

function clean(value: string): string {
  return collapseSpaces(unescapeHtml(value).normalize('NFKC'))
}

function cleanWord(value: string): string {
  const cleaned = clean(value)
  if (isNoise(cleaned) || !hasAlnum(cleaned)) throw new TextRejected('word text must contain lexical content')
  return cleaned
}

function isRepeatedInterjection(text: string): boolean {
  const words = text.match(WORDS) ?? []
  return words.length >= 2 && words.every((word) => INTERJECTIONS.has(casefold(word)))
}

function isReusable(text: string): boolean {
  if (!hasAlnum(text) || isRepeatedInterjection(text)) return false
  const remainder = SPEAKER_PREFIX.exec(text)?.[1]
  return remainder === undefined || !isRepeatedInterjection(remainder)
}

function prepareChunk(value: string, language: SourceLanguage): Identity {
  if (isNoise(clean(value))) throw new TextRejected('chunk text must contain reusable spoken language')
  const text = collapseSpaces(
    unescapeHtml(value).normalize('NFKC').replace(LEADING_MARKERS, '').replace(TRAILING_MARKERS, ''),
  )
  if (!isReusable(text)) throw new TextRejected('chunk text must contain reusable spoken language')
  const normalized = collapseSpaces(text.normalize('NFKC')).replace(TRAILING_PUNCTUATION, '')
  // German chunks keep their case: it is meaningful there.
  return { text, normalized: language === 'en' ? casefold(normalized) : normalized }
}

export function normalizedIdentity(value: {
  kind: StudyKind
  source_language: SourceLanguage
  text: string
  lemma?: string | null
}): Identity {
  let identity: Identity
  if (value.kind === 'chunk') {
    identity = prepareChunk(value.text, value.source_language)
  } else {
    const text = cleanWord(value.text)
    const source = value.lemma ? cleanWord(value.lemma) : text
    identity = { text, normalized: casefold(source.replace(TRAILING_PUNCTUATION, '')) }
  }
  if (!identity.normalized) throw new TextRejected('word text must contain lexical content')
  // NFKC can expand the text past the StudyItem field bounds.
  if (codePointLength(identity.text) > 500 || codePointLength(identity.normalized) > 500) {
    throw new TextRejected('normalized text must have at most 500 characters')
  }
  return identity
}

/** Python `[^\W_]+(?:['’][^\W_]+)*` over NFKC + casefold (`_evidence_tokens`). */
export function evidenceTokens(value: string): string[] {
  return casefold(value.normalize('NFKC')).match(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu) ?? []
}
