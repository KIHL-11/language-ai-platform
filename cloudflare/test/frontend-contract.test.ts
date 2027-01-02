import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { AI_ENV, type Harness, ORIGIN, TOKEN, harness } from './support/harness'

// The real API modules of ../frontend against the real Worker handler, so the two
// cannot drift apart behind separate mocks. They are imported through a variable
// path and typed loosely on purpose: the type check of this package must not pull
// in frontend sources, and CI installs no frontend dependencies for this job.
const WORKER = 'https://worker.example.test'
const USER = 'browser-learner'
const TOPIC = 'en-friends-reunion'
const load = (path: string): Promise<any> => import(/* @vite-ignore */ new URL(`../../frontend/src/${path}.ts`, import.meta.url).href)

let h: Harness
let sent: { method: string; path: string; status: number }[]

beforeEach(async () => {
  h = harness(AI_ENV)
  sent = []
  const stored = new Map<string, string>()
  vi.stubGlobal('sessionStorage', {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => { stored.set(key, value) },
    removeItem: (key: string) => { stored.delete(key) },
  })
  vi.stubGlobal('location', new URL(ORIGIN))
  vi.stubEnv('VITE_STUDY_API_BASE_URL', WORKER)
  vi.stubGlobal('fetch', browserFetch)
  ;(await load('auth/client')).cloudAuth.usePersonal()
  ;(await load('session/studyWorkerToken')).saveStudyToken(WORKER, TOKEN)
})
afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs() })

/** What a browser does for a cross-origin call: preflight, request, then the CORS check. */
async function browserFetch(input: string, init: RequestInit): Promise<Response> {
  const url = new URL(input)
  expect(url.origin).toBe(WORKER)
  expect(init).toMatchObject({ credentials: 'omit', redirect: 'error' })
  const path = url.pathname + url.search
  const method = init.method ?? 'GET'
  const headers = new Headers(init.headers)
  const preflight = await h.raw(path, {
    method: 'OPTIONS',
    headers: { Origin: ORIGIN, 'Access-Control-Request-Method': method, 'Access-Control-Request-Headers': [...headers.keys()].join(',') },
  })
  const allowed = (name: string) => preflight.headers.get(name)!.toLowerCase().split(', ')
  expect(preflight.status).toBe(204)
  expect(allowed('Access-Control-Allow-Methods')).toContain(method.toLowerCase())
  for (const name of headers.keys()) expect(allowed('Access-Control-Allow-Headers')).toContain(name)
  headers.set('Origin', ORIGIN)
  const reply = await h.raw(path, { method, headers, ...(init.body == null ? {} : { body: init.body }) })
  expect(reply.headers.get('Access-Control-Allow-Origin')).toBe(ORIGIN)
  sent.push({ method, path, status: reply.status })
  return new Response(reply.body === null ? null : JSON.stringify(reply.body), { status: reply.status })
}

/** Lesson candidates as the local backend returns them, turned into the body the app saves. */
async function saveCandidates() {
  const { candidateInput, saveStudyItems } = await load('api/studyBank')
  const { studyCandidates } = await load('testFixtures/studyBank')
  const [, chunk] = studyCandidates
  const provenance = { ...chunk.provenance, sentence_text: 'We can figure it out with an old friend.' }
  const word = { ...studyCandidates[0], text: 'figure', provenance }
  const friend = { ...chunk, text: 'old friend', normalized_text: 'old friend', provenance }
  return { provenance, items: await saveStudyItems([word, { ...chunk, provenance }, friend].map((value) => candidateInput(USER, value))) }
}

it('saves, lists, edits and deletes cards, including lesson provenance', async () => {
  const bank = await load('api/studyBank')
  const { items, provenance } = await saveCandidates()
  expect(items.map((item: { text: string }) => item.text)).toEqual(['figure', 'figure it out', 'old friend'])
  // The page marks a candidate as saved by looking for exactly this provenance.
  for (const item of items) expect(item.provenance).toEqual([provenance])
  expect(await bank.listStudyItems({ userId: USER, kind: 'chunk', language: 'en', search: 'figure', active: true }))
    .toEqual([items[1]])
  const edited = await bank.updateStudyItem(USER, items[1].id, { note: 'Synthetic note', active: false, expected_revision: items[1].revision })
  expect(edited).toMatchObject({ note: 'Synthetic note', active: false, revision: 2 })
  await expect(bank.deleteStudyItem(USER, edited.id, 1)).rejects.toThrow('(409)')
  await bank.deleteStudyItem(USER, edited.id, 2)
  expect(await bank.listStudyItems({ userId: USER, kind: 'chunk', active: false })).toEqual([])
  expect(sent.map(({ status }) => status)).toEqual([200, 200, 200, 409, 204, 200])
})

it('saves a lesson selection with a separable verb and refuses it whole when a chunk is not in the sentence', async () => {
  const { candidateInput, listStudyItems, saveStudyItems } = await load('api/studyBank')
  const { germanStudyCandidates } = await load('testFixtures/studyBank')
  const [mother, call, chunk] = germanStudyCandidates.map((value: object) => candidateInput(USER, value))
  await expect(saveStudyItems([mother, call, { ...chunk, text: 'seine Schwester' }])).rejects.toThrow('(422)')
  expect(await listStudyItems({ userId: USER, kind: 'word', active: true })).toEqual([])
  const items = await saveStudyItems([mother, call, chunk])
  expect(items.map((item: { text: string }) => item.text)).toEqual(['Mutter', 'anrufen', 'ruft an'])
  // The page finds its candidates again by kind and normalized text.
  expect(items.map((item: { normalized_text: string }) => item.normalized_text))
    .toEqual(germanStudyCandidates.map((value: { normalized_text: string }) => value.normalized_text))
  expect(items[1]).toMatchObject({ lemma: 'anrufen', provenance: call.provenance })
  expect(await saveStudyItems([mother, call, chunk])).toEqual(items)
})

it('reviews a card and reports a stale rating as 409', async () => {
  const review = await load('api/review')
  const { items: [word] } = await saveCandidates()
  expect(await review.getReviewSummary({ userId: USER, language: 'en' })).toMatchObject({ new_words: 1, new_chunks: 2 })
  expect(await review.getReviewQueue({ userId: USER, language: 'en', kind: 'word' })).toEqual([word])
  const rated = await review.rateReviewItem(USER, word.id, 'good', word.review.review_count)
  expect(rated.item.review).toMatchObject({ review_count: 1, last_rating: 'good' })
  await expect(review.rateReviewItem(USER, word.id, 'good', 0)).rejects.toMatchObject({ status: 409 })
})

it('organizes pasted text and recognises a missing AI provider', async () => {
  const ai = await load('api/aiChunks')
  const text = 'We can figure it out with an old friend.'
  h.upstreamJson({ candidates: ['figure it out', 'old friend'].map((chunk) => ({
    text: chunk, suggested_meaning_zh: '含义', usage_note: '用法', explanation_of_value: '', evidence_segment_id: 'manual:0', example: text,
  })) })
  const batch = await ai.generateChunkSuggestions(USER, 'en', text)
  expect(batch.candidates).toHaveLength(2)
  const [first, second] = batch.candidates
  const accepted = await ai.decideChunkSuggestion(USER, batch.batch_id, first.candidate_id, first.version, 'edit_and_accept', {
    text: 'figure it out', suggested_meaning_zh: '想出办法', usage_note: 'Edited', example: text,
  })
  expect(accepted.study_item).toMatchObject({ text: 'figure it out', meaning: '想出办法', usage: 'Edited' })
  const rejected = await ai.decideChunkSuggestion(USER, batch.batch_id, second.candidate_id, second.version, 'reject')
  expect(rejected.study_item).toBeNull()
  h = harness()
  await expect(ai.generateChunkSuggestions(USER, 'en', 'We can figure it out.')).rejects.toBeInstanceOf(ai.AnalysisUnavailable)
})

it('runs a topic attempt from the catalog to the saved feedback', async () => {
  const topics = await load('api/topics')
  await saveCandidates()
  expect((await topics.listTopics('en', 'B1')).map((topic: { topic_id: string }) => topic.topic_id)).toContain(TOPIC)
  const preview = await topics.previewTopic(TOPIC, USER)
  expect(preview.target_chunks.map((target: { text: string }) => target.text)).toEqual(['old friend'])
  const ids = preview.target_chunks.map((target: { study_item_id: string }) => target.study_item_id)
  const key = crypto.randomUUID()
  const state = await topics.startTopicAttempt(TOPIC, USER, ids, key, preview.topic.version)
  expect(await topics.startTopicAttempt(TOPIC, USER, ids, key, preview.topic.version)).toEqual(state)
  const turn = await topics.sendTopicTurn(TOPIC, state, USER, 'Hello, old friend!')
  expect(turn).toMatchObject({ state: { event_count: 2, learner_turn_count: 1 }, agent_reply: expect.any(String) })
  // Same expected event count with another text: the page shows its stale-state hint for 409.
  await expect(topics.sendTopicTurn(TOPIC, state, USER, 'Other')).rejects.toMatchObject({ status: 409 })
  const done = await topics.finishTopicAttempt(TOPIC, turn.state, USER, false)
  expect(done.feedback).toMatchObject({ completion: 'completed', target_usage: [{ text: 'old friend', use_count: 1 }] })
  expect(await topics.listTopicAttempts(TOPIC, USER)).toEqual([state.session_id])
  expect(await topics.getTopicAttempt(TOPIC, state.session_id, USER)).toMatchObject({
    status: 'completed', state: done.state, feedback: done.feedback, turns: [{ role: 'learner', text: 'Hello, old friend!' }, { role: 'agent' }],
  })
})

it('forgets a token the Worker refuses and then sends nothing', async () => {
  const { listTopics } = await load('api/topics')
  const { saveStudyToken, studyTokenStatus } = await load('session/studyWorkerToken')
  saveStudyToken(WORKER, 'synthetic-wrong-token')
  await expect(listTopics('en', 'B1')).rejects.toMatchObject({ status: 401 })
  expect(studyTokenStatus(WORKER)).toBe('rejected')
  await expect(listTopics('en', 'B1')).rejects.toThrow()
  expect(sent).toHaveLength(1)
})
