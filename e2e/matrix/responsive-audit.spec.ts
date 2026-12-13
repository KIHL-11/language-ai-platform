import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

// Frontend Reliability T5: responsive audit of the main learning pages, 320-1440px.
//
// REPORT-ONLY by design. This spec measures and records findings; it does not assert
// that the layout is correct, so it never turns the (non-required) matrix red on its own.
// The smoke spec (app-shell.spec.ts) still fails on document-level horizontal overflow.
// Findings are printed as `[t5-audit] <json>` lines so they can be read in the CI job log
// without downloading artifacts, and attached as JSON to the HTML report.
//
// Synthetic data only: the matrix config refuses to run unless the target is a disposable
// loopback personal-mode app (E2E_MATRIX_DISPOSABLE=yes, never port 8000).

const LEARNER_ID = '00000000-0000-4000-8000-00000000a005'
const LEARNER_KEY = 'language_ai_learner_id_v1'

// Desktop projects resize through these widths; mobile projects keep their device viewport.
const WIDTHS = [320, 360, 375, 390, 414, 768, 1024, 1280, 1440]
const AUDIT_HEIGHT = 800

type Step = { name: string, open: (page: Page) => Promise<void> }

const nav = (page: Page) => page.getByRole('navigation', { name: 'Primary' })
const go = (label: string) => async (page: Page) => {
  await nav(page).getByRole('button', { name: label, exact: true }).click()
  await expect(nav(page).getByRole('button', { name: label, exact: true })).toHaveAttribute('aria-current', 'page')
}

const PLAIN_TITLE = 'T5 audit plain lesson'
const LONG_TITLE = 'T5 audit long-token lesson with a deliberately long title to test wrapping on narrow phones'

const openWorkspace = (navLabel: string, title: string, button: RegExp, heading: RegExp) => async (page: Page) => {
  await go(navLabel)(page)
  await page.getByRole('listitem').filter({ has: page.getByRole('heading', { name: title, exact: true }) }).getByRole('button', { name: button }).click()
  await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible()
}

const STEPS: Step[] = [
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
const LESSONS = [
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

async function seed(request: APIRequestContext) {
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

type Finding = Awaited<ReturnType<typeof measure>>

// Runs in the page. Returns plain data only.
async function measure(page: Page) {
  return page.evaluate(() => {
    const vw = document.documentElement.clientWidth
    const vh = window.innerHeight
    const describe = (el: Element) => {
      const parts: string[] = []
      let node: Element | null = el
      while (node && node !== document.body && parts.length < 4) {
        const tag = node.tagName.toLowerCase()
        const role = node.getAttribute('role')
        const label = node.getAttribute('aria-label')
        parts.unshift(tag + (role ? `[role=${role}]` : '') + (label ? `[aria-label="${label.slice(0, 30)}"]` : ''))
        node = node.parentElement
      }
      return parts.join(' > ')
    }
    const text = (el: Element) => (el.textContent ?? '').replace(/\s+/g, ' ').trim().slice(0, 60)
    const cls = (el: Element) => (el.getAttribute('class') ?? '').slice(0, 120)
    const clipsX = (el: Element) => {
      const s = getComputedStyle(el)
      return s.overflowX !== 'visible'
    }

    // An element overflows when it extends past the layout viewport and no ancestor
    // between it and <body> clips horizontally. Only the outermost overflowing element
    // of each chain is kept: that is where the width is introduced.
    const all = Array.from(document.body.querySelectorAll('*'))
    const overflowing = new Set<Element>()
    for (const el of all) {
      const r = el.getBoundingClientRect()
      if (r.width === 0 && r.height === 0) continue
      if (r.right <= vw + 1 && r.left >= -1) continue
      let clipped = false
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        if (clipsX(p)) { clipped = true; break }
      }
      if (!clipped) overflowing.add(el)
    }
    const offenders = Array.from(overflowing)
      .filter((el) => !(el.parentElement && overflowing.has(el.parentElement)))
      .slice(0, 8)
      .map((el) => {
        const r = el.getBoundingClientRect()
        const s = getComputedStyle(el)
        return { path: describe(el), class: cls(el), text: text(el), left: Math.round(r.left), right: Math.round(r.right), width: Math.round(r.width), minWidth: s.minWidth, whiteSpace: s.whiteSpace, display: s.display }
      })

    // Inner scroll containers that actually scroll (document scroller excluded).
    const scrollers = all
      .filter((el) => {
        const s = getComputedStyle(el)
        const y = /(auto|scroll)/.test(s.overflowY) && el.scrollHeight > el.clientHeight + 1
        const x = /(auto|scroll)/.test(s.overflowX) && el.scrollWidth > el.clientWidth + 1
        return x || y
      })
      .slice(0, 8)
      .map((el) => {
        const s = getComputedStyle(el)
        return { path: describe(el), class: cls(el), overflowX: s.overflowX, overflowY: s.overflowY, clientHeight: el.clientHeight, scrollHeight: el.scrollHeight, clientWidth: el.clientWidth, scrollWidth: el.scrollWidth, overscrollBehavior: s.overscrollBehaviorY }
      })

    // Elements that hide horizontal content without a way to scroll to it.
    const clippedContent = all
      .filter((el) => {
        const s = getComputedStyle(el)
        // clientWidth <= 1 is the sr-only pattern (1px clip), which hides text on purpose.
        return (s.overflowX === 'hidden' || s.overflowX === 'clip') && el.clientWidth > 1 && el.scrollWidth > el.clientWidth + 1 && el !== document.body && el !== document.documentElement
      })
      .slice(0, 5)
      .map((el) => ({ path: describe(el), class: cls(el), clientWidth: el.clientWidth, scrollWidth: el.scrollWidth, text: text(el) }))

    // Fixed/sticky chrome and how much of the viewport it takes.
    const pinned = all
      .filter((el) => /^(fixed|sticky)$/.test(getComputedStyle(el).position))
      .map((el) => { const r = el.getBoundingClientRect(); return { path: describe(el), position: getComputedStyle(el).position, height: Math.round(r.height), width: Math.round(r.width) } })
      .filter((p) => p.height > 0)
      .slice(0, 5)

    // Interactive targets: WCAG 2.5.8 minimum is 24x24 CSS px; 44 is the Apple HIG / 2.5.5 target.
    const targets = Array.from(document.querySelectorAll('button, a[href], input, select, textarea, [role="button"], [tabindex]:not([tabindex="-1"])'))
      .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' })
    const small = (limit: number) => targets.filter((el) => { const r = el.getBoundingClientRect(); return r.width < limit || r.height < limit })
    const below24 = small(24).slice(0, 6).map((el) => { const r = el.getBoundingClientRect(); return { path: describe(el), text: text(el), w: Math.round(r.width), h: Math.round(r.height) } })

    // iOS Safari zooms the page when a focused field's font-size is below 16px.
    const zoomOnFocus = Array.from(document.querySelectorAll('input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=file]), select, textarea'))
      .filter((el) => el.getBoundingClientRect().width > 0 && parseFloat(getComputedStyle(el).fontSize) < 16)
      .slice(0, 5)
      .map((el) => ({ path: describe(el), fontSize: getComputedStyle(el).fontSize, name: el.getAttribute('aria-label') ?? el.getAttribute('name') ?? el.getAttribute('placeholder') ?? '' }))

    const header = document.querySelector('header')?.getBoundingClientRect()
    return {
      viewport: { width: vw, height: vh },
      document: { scrollWidth: document.documentElement.scrollWidth, clientWidth: vw, overflowPx: document.documentElement.scrollWidth - vw },
      header: { height: Math.round(header?.height ?? 0), shareOfViewport: Number(((header?.height ?? 0) / vh).toFixed(2)) },
      offenders,
      scrollers,
      clippedContent,
      pinned,
      targets: { total: targets.length, below24Count: small(24).length, below44Count: small(44).length, below24 },
      zoomOnFocus,
    }
  })
}

// Opens the dictionary popover on the first clickable word of the Listening workspace and
// records whether it stays inside the visual viewport. Overlap with the anchor word is T4's
// scope (#110) and is only recorded here, not re-diagnosed.
async function waitForScrollIdle(page: Page) {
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

async function measurePopover(page: Page, isMobile: boolean) {
  const word = page.getByRole('button', { name: /^Look up (internationalization|Donaudampf)/ }).first()
  if (!(await word.count())) return { opened: false, reason: 'no clickable word' }
  await word.scrollIntoViewIfNeeded()
  // Let the workspace's own smooth auto-follow scroll settle first: a scroll that is still
  // running closes the popover (T1 / #110), which is not what this audit measures.
  await waitForScrollIdle(page)
  if (isMobile) await word.tap()
  else await word.click()
  const dialog = page.getByRole('dialog').first()
  try { await expect(dialog).toBeVisible({ timeout: 5_000 }) } catch { return { opened: false, reason: 'dialog not visible after activation' } }
  await page.waitForTimeout(300)
  if (!(await dialog.isVisible())) return { opened: false, reason: 'dialog closed within 300ms of opening' }
  const result = await page.evaluate(() => {
    const d = document.querySelector('[role="dialog"]')!.getBoundingClientRect()
    const vv = window.visualViewport
    const vw = vv?.width ?? window.innerWidth
    const vh = vv?.height ?? window.innerHeight
    const s = getComputedStyle(document.querySelector('[role="dialog"]')!)
    return {
      rect: { left: Math.round(d.left), top: Math.round(d.top), right: Math.round(d.right), bottom: Math.round(d.bottom), width: Math.round(d.width), height: Math.round(d.height) },
      visualViewport: { width: Math.round(vw), height: Math.round(vh) },
      position: s.position,
      maxHeight: s.maxHeight,
      overflowY: s.overflowY,
      outsideX: d.left < -1 || d.right > vw + 1,
      outsideY: d.top < -1 || d.bottom > vh + 1,
      documentOverflowPx: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    }
  })
  await page.keyboard.press('Escape')
  return { opened: true, ...result }
}

function report(project: string, step: string, width: number, data: unknown) {
  const line = JSON.stringify({ project, step, width, ...(data as object) })
  console.log(`[t5-audit] ${line}`)
  return line
}

test.describe.configure({ mode: 'serial' })

test.beforeAll(async ({ request }) => { await seed(request) })

test.beforeEach(async ({ page }) => {
  await page.addInitScript(([key, id]) => { window.localStorage.setItem(key, id) }, [LEARNER_KEY, LEARNER_ID])
  await page.goto('/')
  await expect(nav(page)).toBeVisible()
})

test('T5 audit: main learning pages across 320-1440px (report-only)', async ({ page, isMobile }) => {
  test.setTimeout(240_000)
  const project = test.info().project.name
  const widths = isMobile ? [page.viewportSize()!.width] : WIDTHS
  const lines: string[] = []
  const errors: string[] = []
  for (const step of STEPS) {
    try {
      await page.goto('/')
      await expect(nav(page)).toBeVisible()
      await step.open(page)
      await page.waitForLoadState('networkidle')
    } catch (error) {
      errors.push(`${step.name}: could not open (${(error as Error).message.split('\n')[0]})`)
      continue
    }
    for (const width of widths) {
      if (!isMobile) await page.setViewportSize({ width, height: AUDIT_HEIGHT })
      await page.waitForTimeout(150)
      const data: Finding = await measure(page)
      lines.push(report(project, step.name, width, data))
    }
  }
  // Dictionary popover placement at each width.
  try {
    await page.goto('/')
    await STEPS.find((s) => s.name === 'Listening (workspace, long tokens)')!.open(page)
    for (const width of widths) {
      if (!isMobile) await page.setViewportSize({ width, height: AUDIT_HEIGHT })
      await page.waitForTimeout(150)
      lines.push(report(project, 'Dictionary popover', width, await measurePopover(page, isMobile)))
    }
  } catch (error) {
    errors.push(`Dictionary popover: ${(error as Error).message.split('\n')[0]}`)
  }
  for (const error of errors) console.log(`[t5-audit-error] ${project} ${error}`)
  await test.info().attach('t5-audit.jsonl', { body: lines.join('\n'), contentType: 'application/x-ndjson' })
  test.info().annotations.push({ type: 't5-audit', description: `${lines.length} measurements, ${errors.length} steps not reachable` })
  // The only hard expectation: the audit itself ran on every step.
  expect(errors, 'audit steps that could not be opened').toEqual([])
})

test('T5 audit: full-page screenshots at 320 / 390 / 768 / 1440 (report-only)', async ({ page, isMobile }) => {
  test.setTimeout(180_000)
  const widths = isMobile ? [page.viewportSize()!.width] : [320, 390, 768, 1440]
  for (const step of STEPS) {
    await page.goto('/')
    await expect(nav(page)).toBeVisible()
    await step.open(page)
    for (const width of widths) {
      if (!isMobile) await page.setViewportSize({ width, height: AUDIT_HEIGHT })
      await page.waitForTimeout(150)
      const name = `${step.name.replace(/[^A-Za-z]+/g, '-').replace(/-+$/, '')}-${width}.png`
      await test.info().attach(name, { body: await page.screenshot({ fullPage: true }), contentType: 'image/png' })
    }
  }
})
