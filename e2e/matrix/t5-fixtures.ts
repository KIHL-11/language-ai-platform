import { expect, type APIRequestContext, type Page } from '@playwright/test'

// Shared fixtures for the T5 responsive audit (report-only) and the T7 responsive layout
// regression (hard assertions). Synthetic data only: the matrix config refuses to run unless
// the target is a disposable loopback personal-mode app.

export const LEARNER_ID = '00000000-0000-4000-8000-00000000a005'
export const LEARNER_KEY = 'language_ai_learner_id_v1'

export type Step = { name: string, open: (page: Page) => Promise<void> }

export const nav = (page: Page) => page.getByRole('navigation', { name: 'Primary' })
export const go = (label: string) => async (page: Page) => {
  await nav(page).getByRole('button', { name: label, exact: true }).click()
  await expect(nav(page).getByRole('button', { name: label, exact: true })).toHaveAttribute('aria-current', 'page')
}

export const PLAIN_TITLE = 'T5 audit plain lesson'
export const LONG_TITLE = 'T5 audit long-token lesson with a deliberately long title to test wrapping on narrow phones'

export const openWorkspace = (navLabel: string, title: string, button: RegExp, heading: RegExp) => async (page: Page) => {
  await go(navLabel)(page)
  await page.getByRole('listitem').filter({ has: page.getByRole('heading', { name: title, exact: true }) }).getByRole('button', { name: button }).click()
  await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible()
}

export const STEPS: Step[] = [
  { name: 'Today', open: go('Today') },
  { name: 'Learn', open: go('Learn') },
  { name: 'Listening (home)', open: go('Listening') },
  { name: 'Listening (workspace, plain)', open: openWorkspace('Listening', PLAIN_TITLE, /Start Listening|Continue Listening/, /T5 audit plain/) },
  { name: 'Listening (workspace, long tokens)', open: openWorkspace('Listening', LONG_TITLE, /Start Listening|Continue Listening/, /T5 audit long-token/) },
  { name: 'Shadowing (home)', open: go('Shadowing') },
  { name: 'Shadowing (workspace, plain)', open: openWorkspace('Shadowing', PLAIN_TITLE, /Start Shadowing|Continue Shadowing/, /Sync Shadowing/) },
  { name: 'Shadowing (workspace, long tokens)', open: openWorkspace('Shadowing', LONG_TITLE, /Start Shadowing|Continue Shadowing/, /Sync Shadowing/) },
  { name: 'Speaking', open: go('Speaking') },
  { name: 'Daily Review', open: go('Daily Review') },
  {
    name: 'Daily Review (session)',
    open: async (page) => {
      await go('Daily Review')(page)
      await page.getByRole('button', { name: 'Start Daily Review' }).click()
      await expect(page.getByRole('button', { name: 'Start Daily Review' })).toHaveCount(0)
    },
  },
  { name: 'My Library', open: go('My Library') },
  { name: 'Words & Chunks', open: go('Words & Chunks') },
]

// The long-token lesson uses unbreakable tokens (a German compound, a URL) because real
// subtitles produce them; the plain lesson is the control that separates content-driven
// overflow from layout-driven overflow.
export const LESSONS = [
  {
    title: PLAIN_TITLE,
    source_url: 'https://example.com/t5-audit-plain',
    sentences: [
      { text: 'We walked to the station and bought two tickets for the morning train.', start: 0, end: 4 },
      { text: 'Short line.', start: 4, end: 6 },
      { text: 'The weather was cold, but the coffee on the platform was warm and cheap.', start: 6, end: 10 },
    ],
  },
  {
    title: LONG_TITLE,
    source_url: 'https://example.com/t5-audit-long-token',
    sentences: [
      { text: 'The internationalization of Donaudampfschifffahrtsgesellschaftskapitän expressions can overflow narrow containers.', start: 0, end: 4 },
      { text: 'Short line.', start: 4, end: 6 },
      { text: 'Visit https://example.com/a/very/long/path/that/does/not/wrap/naturally/at/all for details.', start: 6, end: 10 },
    ],
  },
]

export async function seed(request: APIRequestContext) {
  const existing: { items: { title: string }[] } = await (await request.get('/api/library/items')).json()
  for (const spec of LESSONS) {
    // A non-empty source_url is required by the frontend lesson parser; these are synthetic.
    const created = await request.post('/api/lesson/create', { data: spec })
    expect(created.ok(), 'mock lesson create').toBe(true)
    const lesson = await created.json()
    if (!existing.items.some((item) => item.title === lesson.title)) {
      const saved = await request.post('/api/library/items', { data: { lesson, progress: { training_order: lesson.training_order } } })
      expect(saved.ok(), 'library save').toBe(true)
    }
    const memory = await request.post('/api/chunks/memory/from-lesson', { data: { user_id: LEARNER_ID, lesson } })
    expect(memory.ok(), 'chunk memory seed').toBe(true)
  }
  // Save every Study candidate so Words & Chunks and Daily Review render real cards, not empty states.
  const items: { items: { id: string }[] } = await (await request.get('/api/library/items')).json()
  for (const item of items.items) {
    const response = await request.get(`/api/library/items/${item.id}/study-candidates`, { params: { user_id: LEARNER_ID } })
    expect(response.ok(), 'study candidates').toBe(true)
    const { candidates } = await response.json() as { candidates: Record<string, unknown>[] }
    if (!candidates.length) continue
    const fields = ['kind', 'source_language', 'target_language', 'text', 'meaning', 'lemma', 'part_of_speech', 'example', 'usage'] as const
    const bulk = candidates.map((c) => ({ ...Object.fromEntries(fields.map((f) => [f, c[f]])), user_id: LEARNER_ID, provenance: [c.provenance] }))
    const saved = await request.post('/api/study-bank/items/bulk', { data: { items: bulk } })
    expect(saved.ok(), 'study bank seed').toBe(true)
  }
}

export async function waitForScrollIdle(page: Page) {
  await page.evaluate(() => new Promise<void>((resolve) => {
    let last = -1
    let stable = 0
    const tick = () => {
      const y = window.scrollY
      stable = y === last ? stable + 1 : 0
      last = y
      if (stable >= 5) resolve()
      else requestAnimationFrame(tick)
    }
    requestAnimationFrame(tick)
  }))
}

