/**
 * Python string semantics the Study Bank identity depends on.
 * Parity with the Python implementation is proven by test/fixtures/python-vectors.json.
 */
import { HTML5_ENTITY_RECORDS, INVALID_CHARREFS } from './html-entities'

/** Characters matched by Python's `str.isspace()`, `str.strip()` and `\s`. */
export const PY_SPACE = '\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000'
/** Python's `\w` for `str` patterns: `str.isalnum()` or underscore (no combining marks). */
export const PY_WORD = '\\p{L}\\p{N}_'

const SPACE_RUN = new RegExp(`[${PY_SPACE}]+`, 'gu')
const STRIP = new RegExp(`^[${PY_SPACE}]+|[${PY_SPACE}]+$`, 'gu')
const ALNUM = /[\p{L}\p{N}]/u
const WORD_CHARACTER = new RegExp(`^[${PY_WORD}]$`, 'u')
// Pydantic strips with Rust's `str::trim` (Unicode White_Space), which keeps U+001C-U+001F.
const RUST_SPACE = '\\t-\\r\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000'
const RUST_TRIM = new RegExp(`^[${RUST_SPACE}]+|[${RUST_SPACE}]+$`, 'gu')

export function strip(value: string): string {
  return value.replace(STRIP, '')
}

export function pydanticStrip(value: string): string {
  return value.replace(RUST_TRIM, '')
}

/** `re.sub(r"\s+", " ", value).strip()` */
export function collapseSpaces(value: string): string {
  return strip(value.replace(SPACE_RUN, ' '))
}

export function hasAlnum(value: string): boolean {
  return ALNUM.test(value)
}

export function isWordCharacter(character: string): boolean {
  return WORD_CHARACTER.test(character)
}

/** Python `len()`: code points, not UTF-16 units. */
export function codePointLength(value: string): number {
  let length = value.length
  for (let index = 0; index < value.length - 1; index += 1) {
    const unit = value.charCodeAt(index)
    if (unit >= 0xd800 && unit < 0xdc00) {
      const next = value.charCodeAt(index + 1)
      if (next >= 0xdc00 && next < 0xe000) {
        length -= 1
        index += 1
      }
    }
  }
  return length
}

function isCherokee(codePoint: number): boolean {
  return (codePoint >= 0x13a0 && codePoint <= 0x13fd) || (codePoint >= 0xab70 && codePoint <= 0xabbf)
}

/**
 * Full Unicode case folding, as Python's `str.casefold()`.
 *
 * JS only offers case mapping. lower(upper(lower(c))) applied per code point
 * (never to the whole string, so Greek final sigma has no context) equals the
 * full folding for every assigned character except the two rules below.
 */
export function casefold(value: string): string {
  if (/^[\x00-\x7f]*$/.test(value)) return value.toLowerCase()
  let result = ''
  for (const character of value) {
    if (character === '\u0131') result += character // dotless i folds to itself
    else if (isCherokee(character.codePointAt(0)!)) result += character.toUpperCase() // folds to upper case
    else result += character.toLowerCase().toUpperCase().toLowerCase()
  }
  return result
}

let entityTable: Map<string, string> | undefined

function entities(): Map<string, string> {
  if (entityTable === undefined) {
    entityTable = new Map()
    for (const line of HTML5_ENTITY_RECORDS) {
      for (const record of line.split(',')) {
        const [name, codes] = record.split('=') as [string, string]
        entityTable.set(name, String.fromCodePoint(...codes.split(' ').map((code) => parseInt(code, 16))))
      }
    }
  }
  return entityTable
}

function isInvalidCodePoint(code: number): boolean {
  return (code >= 0x1 && code <= 0x8) || code === 0xb || (code >= 0xe && code <= 0x1f) ||
    (code >= 0x7f && code <= 0x9f) || (code >= 0xfdd0 && code <= 0xfdef) ||
    ((code & 0xfffe) === 0xfffe && code <= 0x10ffff)
}

function replaceCharref(match: string, body: string): string {
  if (body.startsWith('#')) {
    const digits = body.replace(/;$/, '')
    const code = /^#[xX]/.test(digits) ? parseInt(digits.slice(2), 16) : parseInt(digits.slice(1), 10)
    const mapped = INVALID_CHARREFS.get(code)
    if (mapped !== undefined) return String.fromCodePoint(mapped)
    if ((code >= 0xd800 && code <= 0xdfff) || code > 0x10ffff) return '\uFFFD'
    return isInvalidCodePoint(code) ? '' : String.fromCodePoint(code)
  }
  const table = entities()
  const exact = table.get(body)
  if (exact !== undefined) return exact
  const characters = [...body]
  for (let size = characters.length - 1; size > 1; size -= 1) {
    const prefix = table.get(characters.slice(0, size).join(''))
    if (prefix !== undefined) return prefix + characters.slice(size).join('')
  }
  return match
}

/** Python's `html.unescape()`. */
export function unescapeHtml(value: string): string {
  if (!value.includes('&')) return value
  return value.replace(/&(#[0-9]+;?|#[xX][0-9a-fA-F]+;?|[^\t\n\f <&#;]{1,32};?)/gu, replaceCharref)
}
