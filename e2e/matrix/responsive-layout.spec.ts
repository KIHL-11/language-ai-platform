import { expect, test, type Page } from '@playwright/test'
import { LEARNER_ID, LEARNER_KEY, STEPS, nav, seed, waitForScrollIdle, type Step } from './t5-fixtures.js'

// Frontend Reliability T7: responsive layout regression for the T5 findings F1, F2, F3, F5,
// plus the F4 check that is accepted together with #110 (dictionary popover on mobile).
//
// Unlike responsive-audit.spec.ts (report-only), every check here is a hard assertion.
// The page must fit 320-1440px with ordinary text AND with unbreakable tokens (a German
// compound, a long URL), and the fix must not hide content: the document and the page
// containers keep `overflow-x: visible`, and the long tokens stay inside the viewport.

const WIDTHS = [320, 360, 375, 390, 414, 768, 1024, 1280, 1440]
const HEIGHT = 800
const LONG_WORD = /^Look up Donaudampf/

const step = (name: string): Step => {
  const found = STEPS.find((s) => s.name === name)
  if (!found) throw new Error(`unknown step ${name}`)
  return found
}

async function layout(page: Page) {
  return page.evaluate(() => {
    const root = document.documentElement
    const vw = root.clientWidth
    // Outermost elements that extend past the viewport (where the width is introduced).
    const all = Array.from(document.body.querySelectorAll('*'))
    const out = new Set(all.filter((el) => {
      const r = el.getBoundingClientRect()
      return (r.width > 0 || r.height > 0) && (r.right > vw + 1 || r.left < -1)
    }))
    const offenders = Array.from(out)
      .filter((el) => !(el.parentElement && out.has(el.parentElement)))
      .slice(0, 3)
      .map((el) => `${el.tagName.toLowerCase()}.${(el.getAttribute('class') ?? '').slice(0, 60)} right=${Math.round(el.getBoundingClientRect().right)}`)
    // Inner horizontal scrollers (the Listening transcript became one in T5 / F3).
    const horizontalScrollers = all
      .filter((el) => /(auto|scroll)/.test(getComputedStyle(el).overflowX) && el.scrollWidth > el.clientWidth + 1)
      .map((el) => `${el.tagName.toLowerCase()} ${el.scrollWidth}>${el.clientWidth}`)
    const main = document.querySelector('main')
    return {
      viewport: vw,
      scrollWidth: root.scrollWidth,
      offenders,
      horizontalScrollers,
      // Guard against masking: no clipping on the page scrollers or the page container.
      clipping: [root, document.body, document.getElementById('root'), main]
        .filter((el): el is HTMLElement => !!el)
        .map((el) => getComputedStyle(el).overflowX)
        .filter((value) => value !== 'visible'),
    }
  })
}

async function expectFits(page: Page, label: string) {
  const data = await layout(page)
  expect.soft(data.scrollWidth, `${label}: document scrollWidth ${data.scrollWidth} > ${data.viewport}; offenders ${data.offenders.join(' | ')}`).toBeLessThanOrEqual(data.viewport + 1)
  expect.soft(data.horizontalScrollers, `${label}: inner horizontal scrollers`).toEqual([])
  expect.soft(data.clipping, `${label}: page containers must not clip horizontally (no overflow hidden masking)`).toEqual([])
}

// Every long token that is rendered must be fully inside the viewport (wrapped, not clipped).
async function expectLongTokensVisible(page: Page, label: string) {
  const rects = await page.getByRole('button', { name: LONG_WORD }).evaluateAll((els) => els
    .filter((el) => el.getClientRects().length > 0)
    .map((el) => {
      const vw = document.documentElement.clientWidth
      const parts = Array.from(el.getClientRects())
      return { left: Math.min(...parts.map((r) => r.left)), right: Math.max(...parts.map((r) => r.right)), vw }
    }))
  for (const r of rects) {
    expect.soft(r.right, `${label}: long token right edge inside viewport`).toBeLessThanOrEqual(r.vw + 1)
    expect.soft(r.left, `${label}: long token left edge inside viewport`).toBeGreaterThanOrEqual(-1)
  }
}

// overflow-wrap: anywhere must only break the long tokens, never squeeze short labels such as
// "Save" / "Saved" into one letter per line next to a long text.
async function expectSingleLine(locator: ReturnType<Page['locator']>, label: string) {
  const lines = await locator.evaluateAll((els) => els.map((el) => {
    const range = document.createRange()
    range.selectNodeContents(el)
    const tops = new Set(Array.from(range.getClientRects()).map((r) => Math.round(r.top)))
    return { text: el.textContent, lines: tops.size }
  }))
  expect(lines.length, `${label}: Save/Saved controls rendered`).toBeGreaterThan(0)
  for (const l of lines) expect.soft(l.lines, `${label}: "${l.text}" stays on one line`).toBe(1)
}

async function open(page: Page, s: Step) {
  await page.goto('/')
  await expect(nav(page)).toBeVisible()
  await s.open(page)
  await page.waitForLoadState('networkidle')
}

async function sweep(page: Page, isMobile: boolean, s: Step, extra?: (label: string) => Promise<void>) {
  await open(page, s)
  const widths = isMobile ? [page.viewportSize()!.width] : WIDTHS
  for (const width of widths) {
    if (!isMobile) await page.setViewportSize({ width, height: HEIGHT })
    await page.waitForTimeout(100)
    const label = `${s.name} @${width}`
    await expectFits(page, label)
    if (extra) await extra(label)
  }
}


test.beforeAll(async ({ request }) => { await seed(request) })

test.beforeEach(async ({ page }) => {
  await page.addInitScript(([key, id]) => { window.localStorage.setItem(key, id) }, [LEARNER_KEY, LEARNER_ID])
})

test('F1 Speaking setup fits 320-1440px, including saved target chunks', async ({ page, isMobile }) => {
  await sweep(page, isMobile, step('Speaking'), async (label) => {
    // Every setup control stays inside its column and the viewport.
    const boxes = await page.locator('main select').evaluateAll((els) => els.map((el) => {
      const r = el.getBoundingClientRect()
      const parent = el.parentElement!.getBoundingClientRect()
      return { name: el.getAttribute('aria-label'), right: r.right, parentRight: parent.right, vw: document.documentElement.clientWidth }
    }))
    expect(boxes.length, 'Speaking setup selects rendered').toBeGreaterThanOrEqual(5)
    for (const box of boxes) {
      expect.soft(box.right, `${label}: ${box.name} select inside its label`).toBeLessThanOrEqual(box.parentRight + 1)
      expect.soft(box.right, `${label}: ${box.name} select inside viewport`).toBeLessThanOrEqual(box.vw + 1)
    }
  })
})

test('F2 Shadowing workspace fits with plain text and long tokens', async ({ page, isMobile }) => {
  await sweep(page, isMobile, step('Shadowing (workspace, plain)'))
  await sweep(page, isMobile, step('Shadowing (workspace, long tokens)'))
  // The long sentence is the current one; its text must wrap inside the Reference section.
  const reference = page.getByRole('region', { name: 'Reference and recording' })
  await expect(reference).toContainText('Donaudampfschifffahrtsgesellschaftskapitän')
})

test('F3 Listening workspace fits with plain text and long tokens', async ({ page, isMobile }) => {
  // F3 needs Save/Saved labels for layout. Project only hand-authored cards into
  // this page's candidate list. The real empty API result is checked in seed().
  const response = await page.request.get('/api/study-bank/items', { params: { user_id: LEARNER_ID } })
  expect(response.ok()).toBe(true)
  const { items } = await response.json() as { items: { id: string, provenance: { library_item_id: string }[] }[] }
  await page.route('**/api/library/items/*/study-candidates?*', async route => {
    const id = new URL(route.request().url()).pathname.split('/').at(-2)
    const candidates = items.filter(item => item.provenance[0].library_item_id === id).map(item => ({
      ...item, candidate_id: item.id, study_item_id: item.id, already_saved: true,
      provenance: item.provenance[0], quality: 'review', quality_reasons: [],
    }))
    await route.fulfill({ json: { candidates } })
  })
  await sweep(page, isMobile, step('Listening (workspace, plain)'))
  await sweep(page, isMobile, step('Listening (workspace, long tokens)'), async (label) => {
    await expectLongTokensVisible(page, label)
    await expectSingleLine(page.getByRole('region', { name: 'Words & Chunks' }).getByText(/^Saved?$/), label)
  })
})

test('F5 Today language filter fits at 320px', async ({ page, isMobile }) => {
  await sweep(page, isMobile, step('Today'), async (label) => {
    const buttons = await page.getByRole('group', { name: 'Today language filter' }).or(page.locator('[aria-label="Today language filter"]')).first()
      .getByRole('button').evaluateAll((els) => els.map((el) => ({ right: el.getBoundingClientRect().right, vw: document.documentElement.clientWidth })))
    expect(buttons).toHaveLength(3)
    for (const b of buttons) expect.soft(b.right, `${label}: filter button inside viewport`).toBeLessThanOrEqual(b.vw + 1)
  })
})

test('no horizontal overflow on the other main learning pages (unchanged in T5, kept green)', async ({ page, isMobile }) => {
  for (const name of ['Learn', 'Listening (home)', 'Shadowing (home)', 'Daily Review', 'Daily Review (session)', 'My Library', 'Words & Chunks']) {
    await sweep(page, isMobile, step(name))
  }
})

// F4 (joint acceptance with #110): with a long token in the sentence, the mobile layout
// viewport must not be inflated, and the dictionary popover / sheet must be inside the
// visual viewport. Desktop projects resize to phone widths and check the same.
test('F4 dictionary popover stays inside the visual viewport with long tokens', async ({ page, isMobile }) => {
  await open(page, step('Listening (workspace, long tokens)'))
  const widths = isMobile ? [page.viewportSize()!.width] : [320, 390, 768, 1280]
  for (const width of widths) {
    if (!isMobile) await page.setViewportSize({ width, height: HEIGHT })
    const word = page.getByRole('button', { name: LONG_WORD }).first()
    await word.scrollIntoViewIfNeeded()
    await waitForScrollIdle(page)
    if (isMobile) await word.tap()
    else await word.click()
    const dialog = page.getByRole('dialog').first()
    await expect(dialog, `@${width}: popover opens`).toBeVisible()
    await page.waitForTimeout(300)
    const geo = await dialog.evaluate((el) => {
      const d = el.getBoundingClientRect()
      const vv = window.visualViewport!
      return {
        top: d.top, bottom: d.bottom, left: d.left, right: d.right,
        vvWidth: vv.width, vvHeight: vv.height,
        innerWidth: window.innerWidth,
        overflowPx: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      }
    })
    const label = `@${width} ${JSON.stringify(geo)}`
    expect.soft(geo.overflowPx, `${label}: no document overflow behind the popover`).toBeLessThanOrEqual(1)
    expect.soft(Math.round(geo.innerWidth), `${label}: layout viewport not inflated`).toBeLessThanOrEqual(Math.round(geo.vvWidth) + 1)
    expect.soft(geo.top, `${label}: popover top inside visual viewport`).toBeGreaterThanOrEqual(-1)
    expect.soft(geo.bottom, `${label}: popover bottom inside visual viewport`).toBeLessThanOrEqual(geo.vvHeight + 1)
    expect.soft(geo.left, `${label}: popover left inside visual viewport`).toBeGreaterThanOrEqual(-1)
    expect.soft(geo.right, `${label}: popover right inside visual viewport`).toBeLessThanOrEqual(geo.vvWidth + 1)
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
  }
})
