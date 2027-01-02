import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { workerFetch } from '../api/workerFetch'
import DailyReviewPage from '../pages/DailyReviewPage'
import ListeningWorkspace from '../pages/ListeningWorkspace'
import SpeakingPage from '../pages/SpeakingPage'
import StudyBankPage from '../pages/StudyBankPage'
import TodayPage from '../pages/TodayPage'
import { dictionaryEntry } from '../testFixtures/dictionary'
import { libraryItem } from '../testFixtures/libraryItem'
import { speakingContext, speakingProviders, speakingSession } from '../testFixtures/speaking'
import { studyCandidates, studyItem } from '../testFixtures/studyBank'
import { LOCAL, TOKEN, WORKER, assertTokenOnlyToWorker, disableWorker, enableWorker } from '../testFixtures/studyWorker'
import AiChunkOrganizer from './AiChunkOrganizer'
import DictionaryPanel from './DictionaryPanel'
import StudyCuration from './StudyCuration'
import StudyWorkerAccess from './StudyWorkerAccess'

const FIELD = '云端 Study Bank 访问令牌'
const DISABLED = /此入口只能写入本机旧 Study Bank/
const fetchMock = vi.fn<(input: string, init?: RequestInit) => Promise<Response>>()
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status })
const summary = { due_words: 1, due_chunks: 0, new_words: 0, new_chunks: 0, active_words: 1, active_chunks: 0 }
const suggestion = { text: 'that makes sense', meaning: '有道理', kind: 'chunk' as const, short_usage_note: '', originating_turn: 1 }
const action = { label: '', source_language: 'en', study_item_id: 'i', library_item_id: 'l', sentence_id: 1, speaking_session_id: null, suggestion_index: null }
const overview = {
  review: { ...summary, due_words: 77 }, continue_listening: [], has_study_items: true, has_library_items: true, has_speaking_sessions: true,
  weak_chunks: [],
  speaking_suggestions: [{ ...suggestion, speaking_session_id: 's', suggestion_index: 0, source_language: 'en', started_at: '2026-10-20T00:00:00Z', target_languages: ['zh-CN'] }],
  next_actions: [
    { ...action, type: 'review', label: 'Review due cards' }, { ...action, type: 'speak', label: 'Speak it' }, { ...action, type: 'shadow', label: 'Shadow it' },
    { ...action, type: 'save_speaking_suggestion', label: 'Save a suggestion' }, { ...action, type: 'listen', label: 'Keep listening' },
  ],
}

function routes(url: string, init?: RequestInit): Promise<Response> {
  const { pathname } = new URL(url)
  const reply = (value: unknown, status?: number) => Promise.resolve(json(value, status))
  if (pathname.endsWith('/study-candidates')) return reply({ candidates: studyCandidates.map((value) => ({ ...value, already_saved: true, study_item_id: 'local' })) })
  if (pathname === '/api/study-bank/items/bulk') {
    const { items } = JSON.parse(String(init!.body))
    return reply({ items: items.map((item: object) => ({ ...studyItem, ...item })), created: 1 })
  }
  if (pathname === '/api/study-bank/items') return reply({ items: [studyItem] })
  if (pathname === '/api/review/summary') return reply(summary)
  if (pathname === '/api/review/queue') return reply({ items: [studyItem] })
  if (pathname === '/api/topics') return reply({ catalog_version: 1, topics: [] })
  if (pathname === '/api/dictionary/lookup') return reply(dictionaryEntry)
  if (pathname === '/api/integration/overview') return reply(overview)
  if (pathname === '/api/library/items') return reply({ items: [] })
  if (pathname === '/api/speaking/providers') return reply({ providers: speakingProviders })
  if (pathname === '/api/speaking/context') return reply(speakingContext)
  if (pathname === '/api/speaking/sessions') return reply({ sessions: [{ ...speakingSession, status: 'completed', suggestions: [suggestion] }] })
  return reply({})
}

const requested = () => fetchMock.mock.calls.map(([url]) => url)

beforeEach(() => {
  localStorage.clear()
  fetchMock.mockReset()
  fetchMock.mockImplementation(routes)
  vi.stubGlobal('fetch', fetchMock)
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(() => {
  assertTokenOnlyToWorker(fetchMock.mock.calls)
  disableWorker(); vi.restoreAllMocks(); vi.unstubAllGlobals()
})

describe('token entry', () => {
  it('renders nothing when no Worker is configured', () => {
    expect(render(<StudyWorkerAccess />).container).toBeEmptyDOMElement()
  })

  it('takes a token from the keyboard, never shows it again and can clear it', async () => {
    enableWorker({ token: null })
    const user = userEvent.setup()
    const { container } = render(<StudyWorkerAccess />)
    const field = screen.getByLabelText(FIELD)
    expect(field).toHaveAttribute('type', 'password')
    expect(field).toHaveAttribute('autocomplete', 'off')
    expect(field).not.toHaveAttribute('name')
    expect(field).toHaveAccessibleDescription('尚未输入令牌，云端功能暂不可用。')
    expect(screen.getByRole('button', { name: '清除令牌' })).toBeDisabled()
    await user.type(field, ` ${TOKEN} {Enter}`)
    expect(screen.getByRole('status')).toHaveTextContent('已保存到本标签页')
    expect(field).toHaveValue('')
    expect(container.innerHTML).not.toContain(TOKEN)
    expect(Object.values({ ...sessionStorage })).toEqual([TOKEN])
    expect(JSON.stringify({ ...localStorage }) + location.href + document.cookie).not.toContain(TOKEN)
    await user.click(screen.getByRole('button', { name: '清除令牌' }))
    expect(sessionStorage).toHaveLength(0)
    expect(field).toHaveFocus()
  })

  it('refuses unusable tokens without repeating them', async () => {
    enableWorker({ token: null })
    const user = userEvent.setup()
    const { container } = render(<StudyWorkerAccess />)
    for (const value of ['   ', 'with space', 'geheim-ü']) {
      await user.type(screen.getByLabelText(FIELD), value)
      await user.click(screen.getByRole('button', { name: '保存令牌' }))
      expect(screen.getByRole('alert')).toHaveTextContent('令牌为空或包含不支持的字符')
      expect(container.innerHTML).not.toContain(value)
      expect(sessionStorage).toHaveLength(0)
    }
  })

  it('asks for a new token after a 401', async () => {
    enableWorker()
    fetchMock.mockImplementation(async () => json({}, 401))
    render(<StudyWorkerAccess />)
    await act(async () => { await workerFetch(`${WORKER}/api/topics`) })
    expect(screen.getByRole('alert')).toHaveTextContent('访问令牌被拒绝，请重新输入。')
  })

  it('shows a configuration error instead of the form', () => {
    enableWorker({ url: 'http://study.example.test' })
    render(<StudyWorkerAccess />)
    expect(screen.getByRole('alert')).toHaveTextContent('VITE_STUDY_API_BASE_URL 设置有误：http 只允许用于本机地址')
    expect(screen.queryByLabelText(FIELD)).not.toBeInTheDocument()
  })
})

describe('App', () => {
  const open = (name: string) => userEvent.click(screen.getByRole('button', { name }))

  it('is unchanged without a Worker', async () => {
    render(<App />)
    expect(screen.queryByLabelText(FIELD)).not.toBeInTheDocument()
    await open('Words & Chunks')
    expect(await screen.findByText('figuring')).toBeInTheDocument()
    await open('Daily Review')
    expect(await screen.findByText('Due now')).toBeInTheDocument()
    await open('Today')
    expect(await screen.findByText(/Words 77/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save to Words & Chunks' })).toBeEnabled()
    expect(screen.queryByRole('note')).not.toBeInTheDocument()
    expect(requested().every((url) => url.startsWith(LOCAL))).toBe(true)
  })

  it('guides to the token first, then loads, and returns to the guide after a 401', async () => {
    enableWorker({ token: null })
    const user = userEvent.setup()
    render(<App />)
    for (const name of ['Words & Chunks', 'Daily Review']) {
      await open(name)
      expect(screen.getByText(/请先在页面顶部的“云端 Study Bank”中输入访问令牌/)).toBeInTheDocument()
    }
    expect(requested().filter((url) => url.startsWith(WORKER))).toEqual([])
    await user.type(screen.getByLabelText(FIELD), `${TOKEN}{Enter}`)
    expect(await screen.findByText('Due now')).toBeInTheDocument()
    fetchMock.mockImplementation(async () => json({}, 401))
    await user.click(screen.getByRole('button', { name: 'German' }))
    expect(await screen.findByText(/访问令牌被拒绝。请在页面顶部/)).toBeInTheDocument()
    expect(document.body.innerHTML).not.toContain(TOKEN)
  })

  it('gates the topic curriculum and leaves a way back', async () => {
    enableWorker({ token: null })
    const user = userEvent.setup()
    render(<SpeakingPage />)
    await user.click(screen.getByRole('button', { name: 'Browse topic curriculum' }))
    expect(screen.getByText(/请先在页面顶部/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '← Back' }))
    await user.click(screen.getByRole('button', { name: 'Browse topic curriculum' }))
    act(() => enableWorker())
    expect(await screen.findByRole('heading', { name: 'Topic speaking curriculum' })).toBeInTheDocument()
    await waitFor(() => expect(requested()).toContain(`${WORKER}/api/topics?language=en&level=B1`))
  })
})

describe('pages on the Worker', () => {
  it('refreshes the Daily Review queue after a 409', async () => {
    enableWorker()
    const user = userEvent.setup()
    fetchMock.mockImplementation((url, init) => url.endsWith('/rate') ? Promise.resolve(json({ detail: 'stale' }, 409)) : routes(url, init))
    render(<DailyReviewPage />)
    await user.click(await screen.findByRole('button', { name: 'Start Daily Review' }))
    await user.click(await screen.findByRole('button', { name: 'Reveal' }))
    await user.click(screen.getByRole('button', { name: 'Good' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The review queue has been refreshed')
    expect(requested().filter((url) => url.startsWith(`${WORKER}/api/review/queue`))).toHaveLength(2)
  })

  it('tells an unconfigured AI provider (503) apart from other failures', async () => {
    enableWorker()
    const user = userEvent.setup()
    render(<AiChunkOrganizer learnerId="u" />)
    await user.type(screen.getByLabelText('Learning text'), 'Some text')
    for (const [detail, message] of [[{ code: 'no_provider_configured' }, '尚未配置 AI'], [{ code: 'other' }, 'could not be generated']] as const) {
      fetchMock.mockImplementation(async () => json({ detail }, 503))
      await user.click(screen.getByRole('button', { name: 'Generate candidates' }))
      await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(message))
    }
  })

  it('does not ask the local backend for evidence about D1 cards', async () => {
    enableWorker()
    render(<StudyBankPage />)
    expect(await screen.findByText('figuring')).toBeInTheDocument()
    expect(requested().every((url) => url.startsWith(WORKER))).toBe(true)
  })

  it('saves lesson candidates to D1, whatever the local bank says about them', async () => {
    enableWorker()
    const user = userEvent.setup()
    const { unmount } = render(<StudyCuration item={libraryItem} onBack={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Saved')).toBeInTheDocument()
    expect(screen.getByRole('note')).toHaveTextContent('保存会写入云端 Study Bank')
    unmount()
    render(<ListeningWorkspace item={libraryItem} onBack={vi.fn()} controllerFactory={vi.fn().mockResolvedValue({ controller: null, kind: 'transcript', message: null })} />)
    await waitFor(() => expect(requested().filter((url) => url.startsWith(LOCAL))).toHaveLength(2))
    expect(requested().filter((url) => url.includes('/bulk'))).toEqual([`${WORKER}/api/study-bank/items/bulk`])
  })

  it('explains a missing token where a lesson candidate is saved', async () => {
    enableWorker({ token: null })
    const user = userEvent.setup()
    render(<StudyCuration item={libraryItem} onBack={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: 'Save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('输入访问令牌')
    expect(requested().some((url) => url.includes('/bulk'))).toBe(false)
  })
})

describe('entries that write to the local Study Bank', () => {
  it.each([['a Worker', WORKER], ['an invalid setting', 'not a url']])('are off with %s', async (_, url) => {
    enableWorker({ url })
    const user = userEvent.setup()
    const anchor = document.body.appendChild(document.createElement('button'))
    const dictionary = render(<DictionaryPanel anchor={anchor} onClose={vi.fn()}
      selection={{ word: 'Sentence', sentence: 'Sentence 2.', language: 'en', libraryItemId: 'l', sentenceId: 2, learnerId: 'u' }} />)
    expect(await screen.findByText(DISABLED)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Save Word|Restore|Retry/ })).not.toBeInTheDocument()
    dictionary.unmount()
    anchor.remove()

    const today = render(<TodayPage onReview={vi.fn()} onSpeak={vi.fn()} onListen={vi.fn()} onShadow={vi.fn()} />)
    expect(await screen.findByText('that makes sense')).toBeInTheDocument()
    expect(screen.getByText(DISABLED)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Save/ })).not.toBeInTheDocument()
    // Local review numbers and card-based actions would contradict Daily Review.
    expect(screen.queryByText(/Words 77/)).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Weak expressions' })).not.toBeInTheDocument()
    expect(screen.queryByText(/Review due cards|Speak it|Shadow it|Save a suggestion/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Keep listening' })).toBeInTheDocument()
    today.unmount()

    render(<SpeakingPage />)
    expect(await screen.findByText(/目标表达来自本机旧 Study Bank/)).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: /learner turns/ }))
    expect(screen.getByText(/that makes sense — 有道理/)).toBeInTheDocument()
    expect(screen.getByText(DISABLED)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Save/ })).not.toBeInTheDocument()

    expect(requested().filter((value) => /words|target-languages|suggestions/.test(value))).toEqual([])
  })
})
