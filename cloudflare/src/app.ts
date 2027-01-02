import { decideChunk, loadBatch, suggestChunks } from './ai/chunk-organizer'
import { requireAccess } from './auth'
import { Db, StorageUnavailable } from './db'
import type { Dependencies, Env } from './env'
import { ApiError, isAllowedOrigin, json, preflight, readJson, withCommonHeaders } from './http'
import { reviewQueue, reviewSummary } from './review'
import * as schemas from './schemas'
import { deleteItem, listItems, rateItem, saveItems, updateItem } from './study-bank'
import {
  addTurn, finishAttempt, listAttempts, loadAttempt, previewTopic, requireTopic, startAttempt,
} from './topics/attempts'
import { CATALOG_VERSION, listTopics, publicTopic } from './topics/catalog'
import { parse, parseQuery } from './validate'

const BULK_BODY_BYTES = 16 * 1024 * 1024
const BODY_BYTES = 64 * 1024

interface Context {
  request: Request
  env: Env
  dependencies: Dependencies
  db: Db
  query: URLSearchParams
  id: string
  /** Second path parameter; only topic attempts have one. */
  sessionId: string
}

type Handler = (context: Context) => Promise<Response>

const routes: { path: RegExp; methods: Record<string, Handler> }[] = [
  {
    path: /^\/api\/study-bank\/items$/,
    methods: {
      GET: async ({ db, query }) => json({ items: await listItems(db, parseQuery(schemas.listQuery, query)) }),
    },
  },
  {
    path: /^\/api\/study-bank\/items\/bulk$/,
    methods: {
      POST: async ({ request, db, dependencies }) => {
        const { items } = parse(schemas.bulkRequest, await readJson(request, BULK_BODY_BYTES))
        return json(await saveItems(db, items, dependencies.now, dependencies.uuid))
      },
    },
  },
  {
    path: /^\/api\/study-bank\/items\/([^/]+)$/,
    methods: {
      PATCH: async ({ request, db, id, dependencies }) => {
        const patch = parse(schemas.studyItemPatch, await readJson(request, BODY_BYTES))
        return json(await updateItem(db, id, patch, dependencies.now()))
      },
      DELETE: async ({ db, id, query }) => {
        await deleteItem(db, id, parseQuery(schemas.deleteQuery, query).expected_revision)
        return new Response(null, { status: 204 })
      },
    },
  },
  {
    path: /^\/api\/review\/summary$/,
    methods: {
      GET: async ({ db, query, dependencies }) =>
        json(await reviewSummary(db, parseQuery(schemas.summaryQuery, query).language, dependencies.now())),
    },
  },
  {
    path: /^\/api\/review\/queue$/,
    methods: {
      GET: async ({ db, query, dependencies }) =>
        json({ items: await reviewQueue(db, parseQuery(schemas.queueQuery, query), dependencies.now()) }),
    },
  },
  {
    path: /^\/api\/review\/items\/([^/]+)\/rate$/,
    methods: {
      POST: async ({ request, db, id, dependencies }) => {
        const body = parse(schemas.ratingRequest, await readJson(request, BODY_BYTES))
        const { item, previousDueAt } = await rateItem(
          db, id, body.rating, body.expected_review_count, dependencies.now,
        )
        return json({
          item,
          previous_due_at: previousDueAt,
          next_due_at: item.review.due_at,
          interval_seconds: item.review.interval_seconds,
        })
      },
    },
  },
  {
    path: /^\/api\/ai\/chunk-suggestions$/,
    methods: {
      POST: async ({ request, db, env, dependencies }) => {
        const body = parse(schemas.suggestionRequest, await readJson(request, BODY_BYTES))
        return json(await suggestChunks(db, env, dependencies, body))
      },
    },
  },
  {
    path: /^\/api\/ai\/chunk-suggestions\/([^/]+)$/,
    methods: { GET: async ({ db, id }) => json(await loadBatch(db, id)) },
  },
  {
    path: /^\/api\/ai\/chunk-suggestions\/([^/]+)\/decisions$/,
    methods: {
      POST: async ({ request, db, env, id, dependencies }) => {
        const body = parse(schemas.decisionRequest, await readJson(request, BODY_BYTES))
        return json(await decideChunk(db, env, dependencies, id, body))
      },
    },
  },
  {
    path: /^\/api\/topics$/,
    methods: {
      GET: async ({ query }) => {
        const { language, level } = parseQuery(schemas.topicsQuery, query)
        return json({ catalog_version: CATALOG_VERSION, topics: listTopics(language, level).map(publicTopic) })
      },
    },
  },
  {
    path: /^\/api\/topics\/([^/]+)$/,
    methods: { GET: async ({ id }) => json(publicTopic(requireTopic(id))) },
  },
  {
    path: /^\/api\/topics\/([^/]+)\/preview$/,
    methods: {
      POST: async ({ request, db, id, dependencies }) => {
        const { target_limit: limit } = parse(schemas.topicPreviewRequest, await readJson(request, BODY_BYTES))
        return json(await previewTopic(db, id, limit, dependencies.now()))
      },
    },
  },
  {
    path: /^\/api\/topics\/([^/]+)\/attempts$/,
    methods: {
      GET: async ({ db, id }) => json({ session_ids: await listAttempts(db, id) }),
      POST: async ({ request, db, id, dependencies }) => {
        const body = parse(schemas.topicStartRequest, await readJson(request, BODY_BYTES))
        return json(await startAttempt(db, dependencies, id, body))
      },
    },
  },
  {
    path: /^\/api\/topics\/([^/]+)\/attempts\/([^/]+)$/,
    methods: { GET: async ({ db, id, sessionId }) => json(await loadAttempt(db, id, sessionId)) },
  },
  {
    path: /^\/api\/topics\/([^/]+)\/attempts\/([^/]+)\/turns$/,
    methods: {
      POST: async ({ request, db, id, sessionId, dependencies }) => {
        const body = parse(schemas.topicTurnRequest, await readJson(request, BODY_BYTES))
        return json(await addTurn(db, dependencies, id, sessionId, body))
      },
    },
  },
  {
    path: /^\/api\/topics\/([^/]+)\/attempts\/([^/]+)\/finish$/,
    methods: {
      POST: async ({ request, db, id, sessionId, dependencies }) => {
        const body = parse(schemas.topicFinishRequest, await readJson(request, BODY_BYTES))
        return json(await finishAttempt(db, dependencies, id, sessionId, body))
      },
    },
  },
]

async function route(request: Request, env: Env, dependencies: Dependencies): Promise<Response> {
  const url = new URL(request.url)
  if (url.pathname === '/api/deployment' && request.method === 'GET') return json({ mode: 'personal' })
  if (!url.pathname.startsWith('/api/')) throw new ApiError(404, 'Not Found')
  await requireAccess(request, env)
  for (const { path, methods } of routes) {
    const match = path.exec(url.pathname)
    if (match === null) continue
    const handler = Object.hasOwn(methods, request.method) ? methods[request.method] : undefined
    if (handler === undefined) {
      throw new ApiError(405, 'Method Not Allowed', { Allow: Object.keys(methods).join(', ') })
    }
    // Ids are plain ASCII, so a percent-encoded or malformed one simply is not found.
    return handler({
      request, env, dependencies, db: new Db(env.DB), query: url.searchParams,
      id: match[1] ?? '', sessionId: match[2] ?? '',
    })
  }
  throw new ApiError(404, 'Not Found')
}

function storageDetail(pathname: string): { code: string; message: string } {
  if (pathname.startsWith('/api/ai/')) {
    return { code: 'cloud_ai_candidate_storage_unavailable', message: 'Cloud AI candidate storage is unavailable.' }
  }
  if (pathname.startsWith('/api/topics/')) {
    return { code: 'topic_speaking_storage_unavailable', message: 'Cloud topic storage is unavailable' }
  }
  return { code: 'cloud_study_bank_unavailable', message: 'Cloud Study Bank storage is unavailable.' }
}

function errorResponse(error: unknown, pathname: string): Response {
  if (error instanceof ApiError) return json({ detail: error.detail }, error.status, error.headers)
  if (error instanceof StorageUnavailable) {
    console.error(JSON.stringify({ event: 'storage_unavailable' }))
    return json({ detail: storageDetail(pathname) }, 503)
  }
  // The message could contain user text or configuration, so only the type is logged.
  console.error(JSON.stringify({ event: 'unhandled_error', type: error instanceof Error ? error.name : typeof error }))
  return json({ detail: 'Internal Server Error' }, 500)
}

export function createApp(dependencies: Dependencies) {
  return {
    async fetch(request: Request, env: Env): Promise<Response> {
      const origin = request.headers.get('Origin')
      const allowed = origin !== null && isAllowedOrigin(origin, env.ALLOWED_ORIGINS)
      let response: Response
      try {
        if (origin !== null && !allowed) {
          throw new ApiError(403, { code: 'origin_not_allowed', message: 'This origin is not allowed.' })
        }
        response = request.method === 'OPTIONS' ? preflight() : await route(request, env, dependencies)
      } catch (error) {
        response = errorResponse(error, new URL(request.url).pathname)
      }
      return withCommonHeaders(response, allowed ? origin : null)
    },
  }
}
