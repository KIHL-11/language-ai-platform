import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'

import { personalLesson, syntheticEnvelope } from '../testFixtures/personalLesson'
import { canSaveLesson, type AIEnvelope } from '../types/analysis'
import type { Lesson } from '../types/lesson'
import BlindListening from '../components/training/BlindListening'
import LessonViewer from './LessonViewer'
import LessonGenerator from './LessonGenerator'
import { createPersonalSession, savePersonalSession } from '../session/personalSession'

function unavailable(status: 'failed' | 'unconfigured'): AIEnvelope {
  return { ...syntheticEnvelope(null), status, failure_reason: 'no_result', error_message: 'Unavailable',
    meta: { ...syntheticEnvelope(null).meta, model: null, provider: null, analyzed_at: null } }
}

function german(): Lesson {
  const sentence = { ...personalLesson.sentences[0], text: '🔔 Ich stehe früh auf.', translation: '我起得早。' }
  return {
    ...personalLesson, ai: { ...personalLesson.ai }, audio_url: null, source_language: 'de', sentences: [sentence],
    analysis: { 1: {
      translations: { 'zh-CN': syntheticEnvelope(sentence.translation), en: syntheticEnvelope('I get up early.') },
      chunks: syntheticEnvelope([{ canonical_form: 'aufstehen', example: 'Wir stehen auf.',
        evidence_spans: [{ start: 6, end: 11 }, { start: 17, end: 20 }] }]),
      keywords: syntheticEnvelope([]), grammar: syntheticEnvelope('可分动词'),
    } },
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

it('AC-08 preserves raw material and its training entry without an AI service', async () => {
  const raw = german()
  const missing = unavailable('unconfigured')
  raw.ai = { provider: 'none', status: 'failed' }
  raw.sentences[0] = { ...raw.sentences[0], ai_status: 'failed', translation: '' }
  raw.analysis = { 1: { translations: { 'zh-CN': missing, en: missing }, chunks: missing, keywords: missing, grammar: missing } }
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  savePersonalSession(createPersonalSession(raw))
  render(<LessonGenerator />)
  expect(screen.getByText(raw.sentences[0].text)).toBeVisible()
  expect(screen.getByText('英语 · 尚未配置 AI')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Start Training' })).toBeEnabled()
  expect(screen.getByRole('button', { name: 'Save to My Library' })).toBeEnabled()
  expect(fetch).not.toHaveBeenCalled()
})

it('AC-22 removes both translations and evidence from the DOM until reveal, including after re-hide', async () => {
  const lesson = german()
  const user = userEvent.setup()
  const { container } = render(<BlindListening sentence={lesson.sentences[0]} analysis={lesson.analysis?.[1]}
    sentenceIndex={0} sentenceCount={1} audioUrl={null} onNext={vi.fn()} other="en" />)
  const hidden = () => expect(container.innerHTML).not.toMatch(/stehe|起得早|I get up|可分动词|aufstehen|Wir stehen/)
  hidden()
  await user.click(screen.getByRole('button', { name: 'Reveal transcript' }))
  expect(screen.getByText('我起得早。')).toBeVisible()
  expect(screen.queryByText('I get up early.')).toBeNull()
  await user.click(screen.getByRole('button', { name: '英语译文' }))
  await user.click(screen.getByRole('button', { name: '中文译文' }))
  expect(screen.queryByText('我起得早。')).toBeNull()
  expect(screen.getByText('I get up early.')).toBeVisible()
  expect(Array.from(container.querySelectorAll('mark'), m => m.textContent)).toEqual(['stehe', 'auf'])
  expect(screen.getByText('AI 例句')).toBeVisible()
  expect(screen.getByText('aufstehen')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Hide again' }))
  hidden()
})

it('AC-26 retries only a failed target, preserves its sibling during pending and requires confirmation', async () => {
  const lesson = german()
  lesson.ai.status = 'partial'
  lesson.analysis![1].translations.en = unavailable('failed')
  savePersonalSession(createPersonalSession(lesson))
  let finish!: (value: Response) => void
  const fetch = vi.fn().mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve }))
  vi.stubGlobal('fetch', fetch)
  render(<LessonGenerator />)
  const user = userEvent.setup()
  expect(screen.getByText('中文 · 真实分析已完成')).toBeVisible()
  expect(screen.getByText('英语 · 分析失败')).toBeVisible()
  expect(screen.queryByText('Save to My Library')).toBeNull()
  await user.click(screen.getByRole('button', { name: '英语译文' }))
  await user.click(screen.getByRole('button', { name: /重试英语/ }))
  expect(screen.getByText('英语 · 正在分析')).toBeVisible()
  expect(screen.getByText('我起得早。')).toBeVisible()
  expect(fetch.mock.calls[0][0]).toMatch(/\/api\/v2\/ai\/retry$/)
  const body = JSON.parse(fetch.mock.calls[0][1].body)
  expect(body).toMatchObject({ sentence_id: 1, dimension: 'en', request_id: 'sample' })
  expect(body.lesson.analysis).toBeUndefined()
  finish(Response.json(german()))
  expect(await screen.findByText('I get up early.')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Save to My Library' })).toBeEnabled()
  expect(fetch).toHaveBeenCalledOnce()
})

it('uses only the Library id for stored retries and preserves the successful analysis on conflict', async () => {
  const lesson = german()
  lesson.analysis![1].grammar = unavailable('failed')
  const fetch = vi.fn().mockResolvedValue(new Response(null, { status: 409 }))
  vi.stubGlobal('fetch', fetch)
  render(<LessonViewer lesson={lesson} libraryItemId="stored" />)
  fireEvent.click(screen.getByRole('button', { name: /重试Grammar/ }))
  expect(await screen.findByRole('alert')).toHaveTextContent('重新打开课程')
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
    library_item_id: 'stored', lesson_id: lesson.id, sentence_id: 1, dimension: 'grammar', request_id: 'sample',
  })
  expect(screen.getByText('我起得早。')).toBeVisible()
  expect(screen.getByText('Grammar · 分析失败')).toBeVisible()
})

it('never promotes legacy, mock or pending lesson data to the Library', () => {
  const legacy = german()
  delete legacy.analysis
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  savePersonalSession(createPersonalSession(legacy))
  render(<LessonGenerator />)
  expect(screen.getByText('历史分析 · 来源未经验证')).toBeVisible()
  expect(screen.queryByText('Save to My Library')).toBeNull()
  expect(fetch).not.toHaveBeenCalled()
  const lesson = german()
  for (const status of ['mock', 'pending'] as const) {
    lesson.analysis![1].chunks.status = status
    expect(canSaveLesson(lesson)).toBe(false)
  }
})
