import { expect, test, type Page } from '@playwright/test'
import { go, openWorkspace } from './t5-fixtures.js'

// Browser-side HTTP doubles. The companion FastAPI tests exercise the real stores,
// provider parsing, owner lookup, revision conflicts and multi-span provenance.
const text = 'Ich stehe früh auf.'
const zh = '我起得早。'
const en = 'I get up early.'
const stamp = '2026-01-02T03:04:05Z'
const title = 'Synthetic German morning'
const source = 'https://example.invalid/synthetic-morning'
const chunk = {
  text: 'stehe … auf', canonical_form: 'aufstehen', meaning: '起床', usage: '日常',
  evidence_spans: [{ start: 4, end: 9 }, { start: 15, end: 18 }], example: 'Wir stehen auf.',
}
const enabled = { enabled: true }

function specimen(state: 'raw' | 'partial' | 'complete') {
  const raw = state === 'raw'
  function envelope(data: unknown, failed = false) {
    const status = raw ? 'unconfigured' : failed ? 'failed' : 'real_success'
    const ok = status === 'real_success'
    return {
      status, data: ok ? data : null, failure_reason: ok ? null : 'unavailable',
      error_message: ok ? null : 'Unavailable',
      meta: { provider: ok ? 'fixture' : null, model: ok ? 'synthetic' : null, cached: false,
        latency_ms: 10, retry_after_sec: null, request_id: 'r1', prompt_version: '2.1', analyzed_at: ok ? stamp : null },
    }
  }
  return {
    id: 'synthetic-only', title, source_url: source, source_language: 'de', target_language: 'zh-CN',
    source: 'subtitles', level: 'B2', audio_url: null,
    ai: { provider: raw ? 'none' : 'fixture', status: raw ? 'failed' : state },
    sentences: [{ id: 1, start: 0, end: 3, text, translation: raw ? '' : zh, keywords: [],
      chunks: raw ? [] : [chunk], grammar: raw ? '' : '可分动词', ai_status: state === 'complete' ? 'ok' : 'failed',
      training: { blind_listening: true, dictation: true, shadowing: true, retell: true } }],
    training_plan: { active_recall: { ...enabled, count: 5 }, blind_listening: enabled,
      comprehension: enabled, mini_dictation: enabled, shadowing: enabled, retell: enabled, live_dialogue: enabled },
    training_order: ['active_recall', 'blind_listening', 'comprehension', 'mini_dictation',
      'shadowing', 'retell', 'live_dialogue'],
    analysis: { 1: { translations: { 'zh-CN': envelope(zh), en: envelope(en, state === 'partial') },
      chunks: envelope([chunk]), grammar: envelope('可分动词'), keywords: envelope([]) } },
  }
}

const lesson = specimen('complete')
const item = {
  id: 'syn-1', lesson, source_key: source, created_at: stamp, updated_at: stamp,
  persistent_audio: { status: 'unavailable' },
  progress: { stage_index: 0, sentence_index: 0, training_order: lesson.training_order,
    is_training: false, completed_stages: [], lesson_memory_imported: false },
  listening_progress: { last_position_seconds: 0, current_sentence_id: 1, playback_rate: 1,
    source_visible: true, translation_visible: true, mode: 'listen' },
  shadowing_progress: { last_sentence_id: null, last_practiced_at: null, sentences: {} },
}
const summary = {
  ...lesson, id: item.id, lesson_id: lesson.id, created_at: stamp, updated_at: stamp, duration_seconds: 3,
  sentence_count: 1, progress_status: 'not_started', audio_available: false, last_position_seconds: 0,
  has_listening_progress: false, shadowing_attempt_count: 0, shadowing_target_sentence_count: 0,
  shadowing_stable_sentence_count: 0, shadowing_last_practiced_at: null,
}
const candidate = {
  candidate_id: 'morning', kind: 'chunk', source_language: 'de', target_language: 'zh-CN',
  text: chunk.text, normalized_text: 'stehe auf', meaning: chunk.meaning, usage: chunk.usage,
  lemma: null, part_of_speech: null, example: null, quality: 'recommended', quality_reasons: [],
  already_saved: false, study_item_id: null,
  provenance: { source_type: 'media', library_item_id: item.id, lesson_id: lesson.id, source_url: source,
    media_title: title, sentence_id: 1, sentence_text: text, sentence_translation: zh, start: 0, end: 3 },
}

async function generate(page: Page, state: 'raw' | 'partial') {
  await page.route('**/api/lesson/from-url', route => route.fulfill({ json: specimen(state) }))
  await page.goto('/')
  await go('Learn')(page)
  await page.getByLabel('Source language').selectOption('de')
  await page.getByLabel('YouTube URL').fill(source)
  await page.getByRole('button', { name: 'Generate Lesson', exact: true }).click()
  await expect(page.getByRole('heading', { name: title })).toBeVisible()
}

async function expectBlind(page: Page) {
  const secrets = /stehe|起得早|I get up|可分动词|aufstehen|Wir stehen|起床/
  await expect(page.locator('body')).not.toContainText(secrets)
  expect(await page.locator('body').ariaSnapshot()).not.toMatch(secrets)
}

test('AC-08 original-only study and AC-22 blind training without a provider', async ({ page }) => {
  const writes: string[] = []
  page.on('request', r => {
    if (r.method() === 'POST' && !r.url().endsWith('/api/lesson/from-url')) writes.push(r.url())
  })
  await page.route('**/api/chunks/memory/active-recall?*', route => route.fulfill({ json: { chunks: [] } }))
  await generate(page, 'raw')
  await expect(page.getByText('英语 · 尚未配置 AI')).toBeVisible()
  await expect(page.getByText(text, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Start Training' }).click()
  await page.getByRole('button', { name: 'Complete Active Recall' }).click()
  await expect(page.getByRole('heading', { name: 'Listen before you read' })).toBeVisible()
  await expectBlind(page)
  await page.getByRole('button', { name: 'Reveal transcript' }).click()
  await expect(page.getByText(text, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Hide again' }).click()
  await expectBlind(page)
  expect(writes).toEqual([])
})

test('AC-26 selective retry, parallel study, AC-22 blind protection and explicit review', async ({ page }) => {
  const writes: string[] = []
  let saved: unknown[] = []
  await page.route('**/api/v2/ai/retry', async route => {
    const request = route.request().postDataJSON()
    expect(request).toMatchObject({ sentence_id: 1, dimension: 'en', request_id: 'r1' })
    writes.push('retry')
    await route.fulfill({ json: lesson })
  })
  await page.route('**/api/library/items**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (request.method() === 'POST') {
      expect(request.postDataJSON().lesson.analysis['1'].translations.en.status).toBe('real_success')
      writes.push('library')
    } else if (path.endsWith('/study-candidates')) {
      return route.fulfill({ json: { candidates: [candidate] } })
    } else if (path.endsWith('/items')) {
      return route.fulfill({ json: { items: writes.includes('library') ? [summary] : [] } })
    }
    await route.fulfill({ json: item })
  })
  await page.route('**/api/study-bank/items**', async route => {
    if (route.request().method() === 'POST') {
      const [input] = route.request().postDataJSON().items
      expect(input).toMatchObject({ text: candidate.text, provenance: [candidate.provenance] })
      saved = [{ ...input, id: 'synthetic', normalized_text: candidate.normalized_text,
        created_at: stamp, updated_at: stamp, active: true, review: { due_at: stamp, interval_seconds: 0,
          repetition_count: 0, lapse_count: 0, review_count: 0, again_count: 0, hard_count: 0, good_count: 0,
          easy_count: 0, ease_factor: 2.5, last_reviewed_at: null, last_rating: null } }]
      writes.push('study')
    }
    await route.fulfill({ json: { items: saved } })
  })
  await page.route('**/api/review/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/summary')) return route.fulfill({ json: {
      new_words: 0, active_words: 0, due_words: 0, due_chunks: 0,
      new_chunks: writes.includes('review') ? 0 : saved.length, active_chunks: saved.length,
    } })
    if (path.endsWith('/queue')) return route.fulfill({ json: { items: saved } })
    expect(path).toBe('/api/review/items/synthetic/rate')
    expect(route.request().postDataJSON()).toMatchObject({ rating: 'good', expected_review_count: 0 })
    writes.push('review')
    const card = saved[0] as { review: Record<string, unknown> }
    const next = '2026-01-03T03:04:05Z'
    card.review = { ...card.review, review_count: 1, interval_seconds: 86400, last_rating: 'good', due_at: next }
    await route.fulfill({ json: { item: card, previous_due_at: stamp, next_due_at: next, interval_seconds: 86400 } })
  })
  await generate(page, 'partial')
  await expect(page.getByText(zh, { exact: true })).toBeVisible()
  await expect(page.getByText('英语 · 分析失败')).toBeVisible()
  await expect(page.getByText('Save to My Library')).toHaveCount(0)
  await page.getByRole('button', { name: '英语译文' }).click()
  await page.getByRole('button', { name: /重试英语/ }).click()
  await expect(page.getByText(en)).toBeVisible()
  await expect(page.locator('mark')).toHaveText(['stehe', 'auf'])
  await expect(page.getByText('AI 例句')).toBeVisible()
  expect(writes).toEqual(['retry'])
  await page.getByRole('button', { name: 'Save to My Library' }).click()
  await expect(page.getByText(/已存入 My Library/)).toBeVisible()
  await openWorkspace('Listening', title, /Start Listening/, /Synthetic German/)(page)
  await page.getByRole('button', { name: 'Show English' }).click()
  await expect(page.getByText(en).first()).toBeVisible()
  await page.getByRole('button', { name: 'Blind', exact: true }).click()
  await expectBlind(page)
  await expect(page.getByRole('button', { name: 'Seek to sentence 1' })).toBeVisible()
  await page.getByRole('button', { name: 'Reveal text' }).click()
  await expect(page.getByText('aufstehen', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Hide again' }).click()
  await expectBlind(page)
  await page.getByRole('button', { name: 'Listen', exact: true }).click()
  expect(writes).toEqual(['retry', 'library'])
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText('Saved', { exact: true })).toBeVisible()
  await go('Words & Chunks')(page)
  await page.getByRole('button', { name: 'Chunks', exact: true }).click()
  await expect(page.getByText(chunk.text, { exact: true })).toBeVisible()
  expect(writes).toEqual(['retry', 'library', 'study'])
  await go('Daily Review')(page)
  await page.getByRole('button', { name: 'Start Daily Review' }).click()
  await expect(page.getByText(chunk.meaning, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Reveal' }).click()
  await expect(page.getByRole('heading', { name: chunk.text })).toBeVisible()
  await page.getByRole('button', { name: 'Good', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Review complete' })).toBeVisible()
  expect(writes).toEqual(['retry', 'library', 'study', 'review'])
})
