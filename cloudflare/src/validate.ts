/**
 * Minimal strict-object validation that mirrors the Pydantic models:
 * extra="forbid", str_strip_whitespace=True, lax scalars and code point lengths.
 */
import { codePointLength, pydanticStrip } from './python-text'
import { ApiError } from './http'

type Loc = (string | number)[]
export interface Issue {
  type: string
  loc: Loc
  msg: string
}
export type Parser<T> = (value: unknown, loc: Loc, issues: Issue[]) => T

interface Field<T> {
  parse: Parser<T>
  fallback?: T
  required: boolean
}
type Fields = Record<string, Field<unknown>>
type Parsed<F extends Fields> = { [K in keyof F]: F[K] extends Field<infer T> ? T : never }

function fail(issues: Issue[], type: string, loc: Loc, msg: string): never {
  issues.push({ type, loc, msg })
  // Callers never use the value: parse() throws when any issue was recorded.
  return undefined as never
}

export function required<T>(parse: Parser<T>): Field<T> {
  return { parse, required: true }
}

export function optional<T>(parse: Parser<T>, fallback: T): Field<T> {
  return { parse, fallback, required: false }
}

export function nullable<T>(parse: Parser<T>): Parser<T | null> {
  return (value, loc, issues) => value === null ? null : parse(value, loc, issues)
}

export function text(min: number, max: number, pattern?: RegExp): Parser<string> {
  return (value, loc, issues) => {
    if (typeof value !== 'string') return fail(issues, 'string_type', loc, 'Input should be a valid string')
    // Lone surrogates and NUL cannot be stored faithfully as SQLite text.
    if (/[\p{Surrogate}\0]/u.test(value)) return fail(issues, 'string_unicode', loc, 'Input should be a valid string')
    const stripped = pydanticStrip(value)
    const length = codePointLength(stripped)
    if (length < min) return fail(issues, 'string_too_short', loc, `String should have at least ${min} character(s)`)
    if (length > max) return fail(issues, 'string_too_long', loc, `String should have at most ${max} characters`)
    if (pattern && !pattern.test(stripped)) {
      return fail(issues, 'string_pattern_mismatch', loc, 'String does not match the required pattern')
    }
    return stripped
  }
}

export function number(options: { min?: number; max?: number; integer?: boolean } = {}): Parser<number> {
  const { min = -Infinity, max = Infinity, integer = false } = options
  const type = integer ? 'int_parsing' : 'float_parsing'
  return (value, loc, issues) => {
    let parsed: unknown = value
    if (typeof value === 'boolean') parsed = Number(value)
    else if (typeof value === 'string' && /^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*$/.test(value)) parsed = Number(value)
    if (typeof parsed !== 'number' || !Number.isFinite(parsed) || (integer && !Number.isSafeInteger(parsed))) {
      return fail(issues, type, loc, `Input should be a valid ${integer ? 'integer' : 'number'}`)
    }
    if (parsed < min) return fail(issues, 'greater_than_equal', loc, `Input should be greater than or equal to ${min}`)
    if (parsed > max) return fail(issues, 'less_than_equal', loc, `Input should be less than or equal to ${max}`)
    return parsed
  }
}

const TRUE = new Set<unknown>([true, 1, '1', 'true', 't', 'yes', 'y', 'on'])
const FALSE = new Set<unknown>([false, 0, '0', 'false', 'f', 'no', 'n', 'off'])

export const boolean: Parser<boolean> = (value, loc, issues) => {
  const key = typeof value === 'string' ? value.toLowerCase() : value
  if (TRUE.has(key)) return true
  if (FALSE.has(key)) return false
  return fail(issues, 'bool_parsing', loc, 'Input should be a valid boolean')
}

export function literal<const T extends string>(...values: T[]): Parser<T> {
  return (value, loc, issues) => values.includes(value as T)
    ? value as T
    : fail(issues, 'literal_error', loc, `Input should be ${values.map((entry) => `'${entry}'`).join(' or ')}`)
}

export function list<T>(parse: Parser<T>, min: number, max: number): Parser<T[]> {
  return (value, loc, issues) => {
    if (!Array.isArray(value)) return fail(issues, 'list_type', loc, 'Input should be a valid list')
    if (value.length < min) return fail(issues, 'too_short', loc, `List should have at least ${min} item(s)`)
    if (value.length > max) return fail(issues, 'too_long', loc, `List should have at most ${max} items`)
    return value.map((entry, index) => parse(entry, [...loc, index], issues))
  }
}

/** `check` returns a message when the otherwise valid object breaks a cross-field rule. */
export function object<F extends Fields>(
  fields: F,
  options: { ignored?: string[]; check?: (value: Parsed<F>) => string | null } = {},
): Parser<Parsed<F>> {
  return (value, loc, issues) => {
    if (value === null || typeof value !== 'object' || Array.isArray(value)) {
      return fail(issues, 'model_attributes_type', loc, 'Input should be a valid object')
    }
    const input = value as Record<string, unknown>
    const before = issues.length
    const output: Record<string, unknown> = {}
    for (const [name, field] of Object.entries(fields)) {
      if (Object.hasOwn(input, name)) output[name] = field.parse(input[name], [...loc, name], issues)
      else if (field.required) fail(issues, 'missing', [...loc, name], 'Field required')
      else output[name] = field.fallback
    }
    for (const name of Object.keys(input)) {
      if (!Object.hasOwn(fields, name) && !options.ignored?.includes(name)) {
        fail(issues, 'extra_forbidden', [...loc, name], 'Extra inputs are not permitted')
      }
    }
    const message = issues.length === before ? options.check?.(output as Parsed<F>) : null
    if (message) return fail(issues, 'value_error', loc, `Value error, ${message}`)
    return output as Parsed<F>
  }
}

export function union<T>(tag: string, variants: Record<string, Parser<T>>): Parser<T> {
  return (value, loc, issues) => {
    const name = value !== null && typeof value === 'object' ? (value as Record<string, unknown>)[tag] : undefined
    if (typeof name !== 'string' || !Object.hasOwn(variants, name)) {
      return fail(issues, 'union_tag_invalid', loc, `Input should have a supported '${tag}'`)
    }
    return variants[name]!(value, loc, issues)
  }
}

export function safeParse<T>(parser: Parser<T>, value: unknown, loc: Loc = []): { value: T; issues: Issue[] } {
  const issues: Issue[] = []
  return { value: parser(value, loc, issues), issues }
}

/** Throws the same 422 shape as FastAPI, without echoing the rejected input. */
export function parse<T>(parser: Parser<T>, value: unknown, root: 'body' | 'query' = 'body'): T {
  const result = safeParse(parser, value, [root])
  if (result.issues.length > 0) throw new ApiError(422, result.issues.slice(0, 50))
  return result.value
}

/** FastAPI ignores unknown query parameters, unlike unknown body fields. */
export function parseQuery<F extends Fields>(fields: F, params: URLSearchParams): Parsed<F> {
  const input = Object.fromEntries(
    Object.keys(fields).filter((name) => params.has(name)).map((name) => [name, params.getAll(name).at(-1)]),
  )
  return parse(object(fields), input, 'query')
}
