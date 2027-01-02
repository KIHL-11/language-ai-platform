import type { Env } from './env'
import { ApiError } from './http'

export async function sha256(value: string): Promise<Uint8Array> {
  return new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value)))
}

export async function sha256Hex(value: string): Promise<string> {
  return [...await sha256(value)].map((byte) => byte.toString(16).padStart(2, '0')).join('')
}

/** Compares fixed-length digests without an early exit, so timing reveals neither content nor length. */
async function constantTimeEqual(left: string, right: string): Promise<boolean> {
  const [a, b] = await Promise.all([sha256(left), sha256(right)])
  let difference = 0
  for (let index = 0; index < a.length; index += 1) difference |= a[index]! ^ b[index]!
  return difference === 0
}

export async function requireAccess(request: Request, env: Env): Promise<void> {
  const expected = env.APP_ACCESS_TOKEN
  if (typeof expected !== 'string' || expected.trim() === '') {
    throw new ApiError(503, { code: 'access_token_not_configured', message: 'Access is not configured.' })
  }
  const supplied = /^Bearer ([^\s]+)$/i.exec(request.headers.get('Authorization') ?? '')?.[1]
  if (supplied === undefined || !(await constantTimeEqual(supplied, expected))) {
    throw new ApiError(
      401,
      { code: 'authentication_required', message: 'Authentication is required.' },
      { 'WWW-Authenticate': 'Bearer' },
    )
  }
}
