import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CloudAuthError, cloudAuth } from '../auth/client'
import { readStudyToken, saveStudyToken, studyTokenStatus } from '../session/studyWorkerToken'
import { LOCAL, TOKEN, WORKER, assertTokenOnlyToWorker, disableWorker, enableWorker } from '../testFixtures/studyWorker'
import { studyCandidates, studyItem } from '../testFixtures/studyBank'
import { decideChunkSuggestion, generateChunkSuggestions } from './aiChunks'
import { API_BASE_URL, isStudyWorkerConfigured, resolveStudyApi, studyApi } from './apiBase'
import { lookupDictionary, synthesizePronunciation } from './dictionary'
import { getIntegrationOverview, getStudyPracticeEvidence, getTargetLanguages, saveSpeakingSuggestion } from './integration'
import { createLessonFromUrl } from './lesson'
import { listLibraryItems } from './library'
import { discoverMedia } from './mediaDiscovery'
import { createRealtimeClientCredential } from './realtime'
import { ReviewApiError, getReviewQueue, getReviewSummary, rateReviewItem } from './review'
import { getSpeakingProviders, previewSpeakingContext } from './speaking'
import {
  deleteStudyItem, getContextualWordStatus, listStudyCandidates, listStudyItems, saveContextualWord, saveStudyItems, updateStudyItem,
} from './studyBank'
import {
  finishTopicAttempt, getTopicAttempt, listTopicAttempts, listTopics, previewTopic, sendTopicTurn, startTopicAttempt,
} from './topics'
import { LOCAL_WRITE_DISABLED, StudyWorkerError, TOKEN_MISSING, TOKEN_REJECTED, studyErrorMessage, workerFetch } from './workerFetch'

const fetchMock = vi.fn<(input: string, init?: RequestInit) => Promise<Response>>()
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status })
const state = {
  session_id: 's-1', topic_id: 'en-x', topic_version: 1, phase: 'live' as const, event_count: 2, learner_turn_count: 1, target_usage: [], prompt: null,
}

/** Every call that moves to the Worker: name, path, method, call. */
const MOVED: [string, string, string, () => Promise<unknown>][] = [
  ['getReviewSummary', '/api/review/summary?user_id=u', 'GET', () => getReviewSummary({ userId: 'u' })],
  ['getReviewQueue', '/api/review/queue?user_id=u&language=de&kind=chunk', 'GET', () => getReviewQueue({ userId: 'u', language: 'de', kind: 'chunk' })],
  ['rateReviewItem', '/api/review/items/i%2F1/rate', 'POST', () => rateReviewItem('u', 'i/1', 'good', 0)],
  ['listStudyItems', '/api/study-bank/items?user_id=u&kind=word&active=true', 'GET', () => listStudyItems({ userId: 'u', kind: 'word', active: true })],
  ['saveStudyItems', '/api/study-bank/items/bulk', 'POST', () => saveStudyItems([])],
  ['updateStudyItem', '/api/study-bank/items/i?user_id=u', 'PATCH', () => updateStudyItem('u', 'i', { active: false, expected_revision: 1 })],
  ['deleteStudyItem', '/api/study-bank/items/i?user_id=u&expected_revision=3', 'DELETE', () => deleteStudyItem('u', 'i', 3)],
  ['generateChunkSuggestions', '/api/ai/chunk-suggestions', 'POST', () => generateChunkSuggestions('u', 'en', 'text')],
  ['decideChunkSuggestion', '/api/ai/chunk-suggestions/b/decisions', 'POST', () => decideChunkSuggestion('u', 'b', 'c', 1, 'reject')],
  ['listTopics', '/api/topics?language=en&level=B1', 'GET', () => listTopics('en', 'B1')],
  ['previewTopic', '/api/topics/en-x/preview', 'POST', () => previewTopic('en-x', 'u')],
  ['startTopicAttempt', '/api/topics/en-x/attempts', 'POST', () => startTopicAttempt('en-x', 'u', [])],
  ['sendTopicTurn', '/api/topics/en-x/attempts/s-1/turns', 'POST', () => sendTopicTurn('en-x', state, 'u', 'hi')],
  ['finishTopicAttempt', '/api/topics/en-x/attempts/s-1/finish', 'POST', () => finishTopicAttempt('en-x', state, 'u', false)],
  ['listTopicAttempts', '/api/topics/en-x/attempts?user_id=u', 'GET', () => listTopicAttempts('en-x', 'u')],
  ['getTopicAttempt', '/api/topics/en-x/attempts/s-1?user_id=u', 'GET', () => getTopicAttempt('en-x', 's-1', 'u')],
]

/** Calls that stay on the local backend, with or without a Worker. */
const LOCAL_ONLY: [string, () => Promise<unknown>][] = [
  ['/api/library/items/l/study-candidates?user_id=u', () => listStudyCandidates('l', 'u')],
  ['/api/library/items/l/study-bank/words/status?user_id=u&sentence_id=1&word=w', () => getContextualWordStatus('l', 'u', 1, 'w')],
  ['/api/library/items', () => listLibraryItems()],
  ['/api/integration/overview?user_id=u', () => getIntegrationOverview('u')],
  ['/api/integration/study-items/i?user_id=u', () => getStudyPracticeEvidence('u', 'i')],
  ['/api/integration/target-languages?user_id=u&source_language=en', () => getTargetLanguages('u', 'en')],
  ['/api/dictionary/lookup', () => lookupDictionary({ word: 'w', sentence: 'w', language: 'en' })],
  ['/api/tts', () => synthesizePronunciation('w', 'en-US')],
  ['/api/lesson/from-url', () => createLessonFromUrl({ url: 'https://media.example.test', source_language: 'en', target_language: 'zh-CN', level: 'B1' })],
  ['/api/media/discover', () => discoverMedia({ query: 'q', target_language: 'de', training_goal: 'general', min_duration_seconds: 1, max_duration_seconds: 2, limit: 1 })],
  ['/api/realtime/client-secret', () => createRealtimeClientCredential()],
  ['/api/speaking/providers', () => getSpeakingProviders()],
  ['/api/speaking/context', () => previewSpeakingContext({ user_id: 'u', language: 'en', level: 'B1', mode: 'custom', library_item_id: null, goal: null })],
]

beforeEach(() => {
  fetchMock.mockReset()
  fetchMock.mockImplementation(async () => json({}))
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => { disableWorker(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('resolveStudyApi', () => {
  const resolve = (value: string | undefined, local = LOCAL, page = 'http://localhost:5173/') => resolveStudyApi(value, local, page)

  it('stays local when the variable is missing or blank', () => {
    for (const value of [undefined, '', '   ', '\n']) expect(resolve(value)).toEqual({ kind: 'local' })
    expect(studyApi()).toEqual({ kind: 'local' })
  })

  it('accepts an https origin, or http on a loopback address', () => {
    for (const [value, origin] of [
      [WORKER, WORKER], [` ${WORKER}/ `, WORKER], ['https://Study.Example.test:8443', 'https://study.example.test:8443'], ['https://study.example.test:443', WORKER],
      ['http://localhost:8787', 'http://localhost:8787'], ['http://127.0.0.1:8787/', 'http://127.0.0.1:8787'], ['http://[::1]:8787', 'http://[::1]:8787'],
    ]) expect(resolve(value), value).toEqual({ kind: 'worker', origin })
  })

  it('reports every other value instead of falling back to the local backend', () => {
    for (const value of [
      'study.example.test', '//study.example.test', '/api', 'ftp://study.example.test', 'javascript:alert(1)', 'https://',
      'http://study.example.test', 'http://127.0.0.1.example.test', 'http://localhost.example.test', 'http://192.168.0.2:8787',
      'https://user:secret@study.example.test', 'https://user@study.example.test', 'https://@study.example.test',
      `${WORKER}/api`, `${WORKER}?x=1`, `${WORKER}?`, `${WORKER}#x`, `${WORKER}#`, 'https:\\\\study.example.test', 'https://study.example.test\\x',
    ]) {
      const result = resolve(value)
      expect(result.kind, value).toBe('invalid')
      expect(JSON.stringify(result)).not.toContain('secret')
    }
  })

  it('refuses the origin of the local backend, under any loopback name', () => {
    for (const value of [LOCAL, 'http://localhost:8000', 'http://[::1]:8000']) expect(resolve(value).kind, value).toBe('invalid')
    // A same-origin production build has no base URL of its own.
    expect(resolve('https://app.example.test', '', 'https://app.example.test/x').kind).toBe('invalid')
    expect(resolve('https://api.example.test', 'https://api.example.test/').kind).toBe('invalid')
    expect(resolve('http://localhost:8787').kind).toBe('worker')
  })
})

describe('without a Worker', () => {
  it('sends exactly the requests of before: local base, no options added, no token', async () => {
    const request = vi.spyOn(cloudAuth, 'request')
    sessionStorage.setItem(`language_ai_study_worker_token_v1:${WORKER}`, TOKEN)
    for (const [name, path, method, call] of MOVED) {
      fetchMock.mockClear()
      await call().catch(() => undefined)
      const [[url, init, ...rest]] = fetchMock.mock.calls
      expect(url, name).toBe(`${API_BASE_URL}${path}`)
      expect(rest).toEqual([])
      if (method === 'GET') expect(fetchMock.mock.calls[0], name).toHaveLength(1)
      else {
        expect(init?.method, name).toBe(method)
        expect(Object.keys(init!).filter((key) => !['method', 'headers', 'body'].includes(key)), name).toEqual([])
        if (init!.headers !== undefined) expect(init!.headers, name).toEqual({ 'Content-Type': 'application/json' })
      }
    }
    expect(request).toHaveBeenCalledTimes(MOVED.length)
    await expect(workerFetch(`${WORKER}/api/topics`)).rejects.toThrow(StudyWorkerError)
  })

  it('keeps the local write endpoints and saved markers', async () => {
    expect(isStudyWorkerConfigured()).toBe(false)
    fetchMock.mockImplementation(async (url) => url.includes('candidates')
      ? json({ candidates: [{ ...studyCandidates[0], already_saved: true, study_item_id: 'local' }] }) : json({ item: studyItem, created: true }))
    expect((await listStudyCandidates('l', 'u'))[0]).toMatchObject({ already_saved: true, study_item_id: 'local' })
    expect((await saveContextualWord('l', 'u', 1, 'w')).created).toBe(true)
    await saveSpeakingSuggestion('s', 0, { user_id: 'u', target_language: 'zh-CN' })
    expect(fetchMock.mock.calls.slice(1).map(([url]) => url)).toEqual([
      `${LOCAL}/api/library/items/l/study-bank/words`, `${LOCAL}/api/integration/speaking/sessions/s/suggestions/0/save`,
    ])
  })
})

describe('with a Worker', () => {
  it('sends every moved endpoint to the Worker with the token, and nothing else to it', async () => {
    enableWorker()
    for (const [name, path, method, call] of MOVED) {
      fetchMock.mockClear()
      await call().catch(() => undefined)
      const [[url, init]] = fetchMock.mock.calls
      expect(url, name).toBe(`${WORKER}${path}`)
      expect(init?.method ?? 'GET', name).toBe(method)
      expect(init, name).toMatchObject({ credentials: 'omit', redirect: 'error', mode: 'cors' })
      expect(new Headers(init!.headers).get('Authorization'), name).toBe(`Bearer ${TOKEN}`)
      expect(new Headers(init!.headers).has('X-CSRF-Token')).toBe(false)
      if (init!.body !== undefined) expect(new Headers(init!.headers).get('Content-Type'), name).toBe('application/json')
      expect(url + String(init!.body)).not.toContain(TOKEN)
    }
    for (const [path, call] of LOCAL_ONLY) {
      fetchMock.mockClear()
      await call().catch(() => undefined)
      expect(fetchMock.mock.calls[0][0], path).toBe(`${LOCAL}${path}`)
      expect(new Headers(fetchMock.mock.calls[0][1]?.headers).has('Authorization'), path).toBe(false)
      assertTokenOnlyToWorker(fetchMock.mock.calls)
    }
  })

  it('refuses every target that is not exactly the Worker origin', async () => {
    enableWorker()
    for (const target of [
      `${LOCAL}/api/review/summary`, 'http://localhost:5173/api/topics', 'https://third-party.example.org/api', 'http://study.example.test/api',
      'https://study.example.test:8443/api', 'https://study.example.test.evil.test/api', 'https://evil-study.example.test/api', 'https://studyxexample.test/api',
      'https://study.example.test@evil.test/api', 'https://user:pass@study.example.test/api', 'https://user@study.example.test/api',
      'https://evil.test/https://study.example.test/', '//study.example.test/api', '/api/topics', '', 'blob:https://study.example.test/x',
    ]) await expect(workerFetch(target), target).rejects.toThrow(StudyWorkerError)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('does not let a caller override credentials, redirects or the token', async () => {
    enableWorker()
    const signal = new AbortController().signal
    await workerFetch(`${WORKER}/api/topics`, {
      credentials: 'include', redirect: 'follow', mode: 'no-cors', headers: { authorization: 'Bearer other', 'X-Test': 'kept' }, signal,
    })
    const [, init] = fetchMock.mock.calls[0]
    expect(init).toMatchObject({ credentials: 'omit', redirect: 'error', mode: 'cors', signal })
    expect([...new Headers(init!.headers)]).toEqual([['authorization', `Bearer ${TOKEN}`], ['x-test', 'kept']])
  })

  it('returns 409 and 503 unchanged and never as a cloud account error', async () => {
    enableWorker()
    for (const status of [409, 422, 500, 503]) {
      const reply = json({ detail: 'x' }, status)
      fetchMock.mockResolvedValue(reply)
      expect(await workerFetch(`${WORKER}/api/topics`)).toBe(reply)
    }
    fetchMock.mockImplementation(async () => json({ detail: 'stale' }, 409))
    const error: unknown = await rateReviewItem('u', 'i', 'good', 0).catch((caught: unknown) => caught)
    expect(error).toBeInstanceOf(ReviewApiError)
    expect(error).not.toBeInstanceOf(CloudAuthError)
    expect(error).toMatchObject({ status: 409 })
    expect(cloudAuth.getSnapshot().status).toBe('personal')
  })

  it('sends nothing without a token and forgets a rejected one', async () => {
    enableWorker({ token: null })
    for (const [name, , , call] of MOVED) await expect(call(), name).rejects.toThrow(TOKEN_MISSING)
    expect(fetchMock).not.toHaveBeenCalled()
    saveStudyToken(WORKER, TOKEN)
    const refused = json({ detail: {} }, 401)
    fetchMock.mockResolvedValue(refused)
    expect(await workerFetch(`${WORKER}/api/topics`)).toBe(refused)
    expect(studyTokenStatus(WORKER)).toBe('rejected')
    expect(readStudyToken(WORKER)).toBeNull()
    expect(studyErrorMessage(new Error('x'), 'fallback')).toBe(TOKEN_REJECTED)
    await expect(workerFetch(`${WORKER}/api/topics`)).rejects.toThrow(TOKEN_REJECTED)
    expect(fetchMock).toHaveBeenCalledOnce()
  })

  it('keeps a token that was entered while an older one was being refused', async () => {
    enableWorker()
    fetchMock.mockImplementation(async () => { saveStudyToken(WORKER, 'newer-token'); return json({}, 401) })
    await workerFetch(`${WORKER}/api/topics`)
    expect([readStudyToken(WORKER), studyTokenStatus(WORKER)]).toEqual(['newer-token', 'ready'])
  })

  it('never offers a token that was entered for another Worker', async () => {
    enableWorker()
    vi.stubEnv('VITE_STUDY_API_BASE_URL', 'https://other.example.test')
    await expect(listTopics('en', 'B1')).rejects.toThrow(TOKEN_MISSING)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('refuses local Study Bank writes in the API layer and hides local saved markers', async () => {
    fetchMock.mockImplementation(async () => json({ candidates: [{ ...studyCandidates[0], already_saved: true, study_item_id: 'local' }] }))
    for (const url of [WORKER, 'not a url']) {
      enableWorker({ url })
      fetchMock.mockClear()
      await expect(saveContextualWord('l', 'u', 1, 'w')).rejects.toThrow(LOCAL_WRITE_DISABLED)
      await expect(saveSpeakingSuggestion('s', 0, { user_id: 'u', target_language: 'zh-CN' })).rejects.toThrow(LOCAL_WRITE_DISABLED)
      expect(fetchMock).not.toHaveBeenCalled()
      expect((await listStudyCandidates('l', 'u'))[0]).toMatchObject({ already_saved: false, study_item_id: null })
    }
  })

  it('sends nothing at all for an invalid URL and explains the setting', async () => {
    enableWorker({ url: 'https://user:secret@study.example.test' })
    for (const [name, , , call] of MOVED) await expect(call(), name).rejects.toThrow('VITE_STUDY_API_BASE_URL 设置有误')
    expect(String(await listTopics('en', 'B1').catch(String))).not.toContain('secret')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('never puts the token into an error or the console', async () => {
    const logs = (['log', 'info', 'warn', 'error', 'debug'] as const).map((name) => vi.spyOn(console, name).mockImplementation(() => undefined))
    enableWorker()
    const errors: unknown[] = []
    for (const respond of [async () => json({}, 401), async () => json({}, 500), async () => { throw new TypeError('Failed to fetch') }]) {
      fetchMock.mockImplementation(respond)
      for (const [, , , call] of MOVED) {
        saveStudyToken(WORKER, TOKEN)
        await call().catch((error: unknown) => errors.push(error))
      }
    }
    expect(errors.length).toBeGreaterThan(MOVED.length)
    for (const error of errors) expect(`${String(error)} ${(error as Error).stack} ${JSON.stringify(error)}`).not.toContain(TOKEN)
    for (const log of logs) expect(log).not.toHaveBeenCalled()
  })
})
