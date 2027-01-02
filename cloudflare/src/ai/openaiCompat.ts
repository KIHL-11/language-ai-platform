/**
 * The only module that talks to an LLM provider. URL, model and key come from
 * Worker configuration; nothing in a client request can influence them.
 */
import { sha256Hex } from '../auth'
import { type Dependencies, type Env, csv } from '../env'
import { readCapped } from '../http'

const MAX_RESPONSE_BYTES = 1_000_000
const MAX_TOKENS = 4_096

/**
 * Models confirmed to be usable without charge (checked 2027-01-02):
 * - gemini-2.5-flash-lite: backend FREE_MODELS and the "Free Tier" column of
 *   ai.google.dev/gemini-api/docs/pricing. Google only serves it to projects
 *   that already used Gemini 2.5.
 * - gemini-3.5-flash-lite: "Free Tier" column of the same page.
 * - openai/gpt-oss-20b: Groq's replacement for llama-3.1-8b-instant, which the
 *   backend still lists but Groq shut down for free accounts on 2026-08-16
 *   (console.groq.com/docs/deprecations).
 */
const BUILT_IN = {
  groq: {
    url: 'https://api.groq.com/openai/v1/chat/completions',
    models: ['openai/gpt-oss-20b'],
    // gpt-oss reasons before answering; "low" keeps it inside MAX_TOKENS.
    extra: { reasoning_effort: 'low' },
  },
  gemini: {
    url: 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
    models: ['gemini-2.5-flash-lite', 'gemini-3.5-flash-lite'],
    extra: {},
  },
} as const

export interface Provider {
  /** `provider/model`, stored with every candidate. */
  id: string
  url: string
  model: string
  key: string
  extra: Readonly<Record<string, unknown>>
}

export type FailureReason =
  | 'timeout' | 'rate_limited' | 'authorization_failed' | 'quota_exhausted'
  | 'provider_error' | 'response_too_large' | 'invalid_response'

/** Carries a fixed reason only, never upstream text, the prompt or the key. */
export class UpstreamFailure extends Error {
  readonly reason: FailureReason

  constructor(reason: FailureReason) {
    super(reason)
    this.reason = reason
  }
}

/** The configured provider, or null when any zero-cost precondition is missing. */
export async function resolveProvider(env: Env): Promise<Provider | null> {
  const name = (env.AI_PROVIDER ?? '').trim()
  let candidate: { url: string; models: readonly string[]; key: string | undefined; extra: object } | null = null
  if (name === 'groq' || name === 'gemini') {
    const configured = name === 'groq' ? env.GROQ_FREE_MODELS : env.GEMINI_FREE_MODELS
    const { url, models, extra } = BUILT_IN[name]
    candidate = {
      url,
      // Configuration can narrow the built-in list but never extend it.
      models: configured === undefined ? models : csv(configured).filter((model) => (models as readonly string[]).includes(model)),
      key: name === 'groq' ? env.GROQ_API_KEY : env.GEMINI_API_KEY,
      extra,
    }
  } else if (name === 'lyrouter' && env.LYROUTER_ENABLED === 'true' && env.AI_MODEL?.trim()) {
    const url = (env.LYROUTER_URL ?? '').trim()
    if (isPublicHttpsEndpoint(url) && csv(env.LYROUTER_ALLOWED_URLS).includes(url)) {
      candidate = { url, models: csv(env.LYROUTER_ALLOWED_MODELS), key: env.LYROUTER_API_KEY, extra: {} }
    }
  }
  const key = candidate?.key?.trim()
  if (!candidate || !key) return null
  const model = (env.AI_MODEL ?? '').trim() || candidate.models[0]
  if (!model || !candidate.models.includes(model)) return null
  // Free and billed projects share model ids, so the key itself must be one the
  // administrator verified as billing-disabled (same rule as the local backend).
  if (!csv(env.AI_VERIFIED_FREE_KEY_SHA256).includes(await sha256Hex(key))) return null
  return { id: `${name}/${model}`, url: candidate.url, model, key, extra: { ...candidate.extra } }
}

function isPublicHttpsEndpoint(value: string): boolean {
  try {
    const url = new URL(value)
    return url.href === value && url.protocol === 'https:' && url.port === '' && url.username === '' &&
      url.password === '' && url.search === '' && url.hash === '' &&
      /^(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*$/.test(url.hostname) && url.pathname.endsWith('/chat/completions')
  } catch {
    return false
  }
}

/** One attempt, no retries, no redirects. Returns the parsed JSON object the model wrote. */
export async function completeJson(
  provider: Provider,
  prompt: { system: string; user: string; schema: unknown },
  dependencies: Pick<Dependencies, 'fetch' | 'upstreamTimeoutMs'>,
): Promise<unknown> {
  const signal = AbortSignal.timeout(dependencies.upstreamTimeoutMs)
  let body: string | null
  try {
    const response = await dependencies.fetch(provider.url, {
      method: 'POST',
      redirect: 'manual',
      signal,
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${provider.key}` },
      body: JSON.stringify({
        model: provider.model,
        messages: [
          { role: 'system', content: `${prompt.system}\nJSON schema: ${JSON.stringify(prompt.schema)}` },
          { role: 'user', content: prompt.user },
        ],
        temperature: 0,
        max_tokens: MAX_TOKENS,
        response_format: { type: 'json_object' },
        ...provider.extra,
      }),
    })
    if (response.status !== 200) {
      await response.body?.cancel()
      throw new UpstreamFailure(reasonFor(response.status))
    }
    body = await readCapped(response.body, MAX_RESPONSE_BYTES)
  } catch (error) {
    if (error instanceof UpstreamFailure) throw error
    throw new UpstreamFailure(signal.aborted ? 'timeout' : 'provider_error')
  }
  if (body === null) throw new UpstreamFailure('response_too_large')
  try {
    const content = (JSON.parse(body) as { choices: { message: { content: unknown } }[] }).choices[0]!.message.content
    if (typeof content !== 'string' || content.includes(provider.key)) throw new UpstreamFailure('invalid_response')
    return JSON.parse(content)
  } catch {
    throw new UpstreamFailure('invalid_response')
  }
}

function reasonFor(status: number): FailureReason {
  if (status === 429) return 'rate_limited'
  if (status === 401 || status === 403) return 'authorization_failed'
  return status === 402 ? 'quota_exhausted' : 'provider_error'
}
