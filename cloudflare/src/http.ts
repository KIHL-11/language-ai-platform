import { csv } from './env'

export class ApiError extends Error {
  readonly status: number
  readonly detail: unknown
  readonly headers: Record<string, string>

  constructor(status: number, detail: unknown, headers: Record<string, string> = {}) {
    super(`HTTP ${status}`)
    this.status = status
    this.detail = detail
    this.headers = headers
  }
}

export function json(value: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(value), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8', ...headers },
  })
}

/** Keeps only exact http(s) origins, so "*", "null" and URLs with a path never match. */
export function isAllowedOrigin(origin: string, configured: string | undefined): boolean {
  return csv(configured).some((entry) => {
    if (entry !== origin) return false
    try {
      const url = new URL(entry)
      return url.origin === entry && (url.protocol === 'https:' || url.protocol === 'http:')
    } catch {
      return false
    }
  })
}

export function withCommonHeaders(response: Response, allowedOrigin: string | null): Response {
  const headers = new Headers(response.headers)
  headers.set('Vary', 'Origin')
  headers.set('Cache-Control', 'no-store')
  headers.set('X-Content-Type-Options', 'nosniff')
  if (allowedOrigin !== null) headers.set('Access-Control-Allow-Origin', allowedOrigin)
  return new Response(response.body, { status: response.status, headers })
}

export function preflight(): Response {
  return new Response(null, {
    status: 204,
    headers: {
      'Access-Control-Allow-Methods': 'GET, POST, PATCH, DELETE, OPTIONS',
      'Access-Control-Allow-Headers': 'Authorization, Content-Type',
      'Access-Control-Max-Age': '600',
    },
  })
}

/** Reads at most `limit` bytes; returns null as soon as the stream exceeds it. */
export async function readCapped(body: ReadableStream<Uint8Array> | null, limit: number): Promise<string | null> {
  if (body === null) return ''
  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: false })
  let size = 0
  let text = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return text + decoder.decode()
    size += value.byteLength
    if (size > limit) {
      await reader.cancel()
      return null
    }
    text += decoder.decode(value, { stream: true })
  }
}

export async function readJson(request: Request, limit: number): Promise<unknown> {
  const tooLarge = () => new ApiError(413, {
    code: 'upload_too_large', message: `The request body exceeds the ${limit}-byte limit.`,
  })
  if (Number(request.headers.get('Content-Length') ?? 0) > limit) throw tooLarge()
  let text: string | null
  try {
    text = await readCapped(request.body, limit)
  } catch {
    throw invalidJson()
  }
  if (text === null) throw tooLarge()
  try {
    return JSON.parse(text)
  } catch {
    throw invalidJson()
  }
}

function invalidJson(): ApiError {
  return new ApiError(422, [{ type: 'json_invalid', loc: ['body'], msg: 'JSON decode error' }])
}
