// T6 independent review probes for the Dictionary Popover fix (#110).
// Written by the reviewer, not the author: checks properties the T1/T3/T4 suite does not assert.
//   P1 listener lifecycle: every scroll/scrollend/resize/wheel/touchmove/keydown/pointerdown listener
//      the popover adds on window/document/visualViewport is removed when it closes (5 cycles).
//   P2 scrollend fallback: with `onscrollend` removed from the page (engines without scrollend),
//      a scroll that keeps the word visible leaves the popover open and scrolling the word out
//      closes it after the quiet period, with focus returned to the word.
//   P3 focus: a transient hide (word scrolled out and back before scrolling settles) keeps focus
//      inside the popover (or, if the engine settles mid-gesture and closes it, on the word),
//      never on <body>.
//   P4 idle stability: once open and settled, the popover causes no further DOM mutations
//      (no render / reveal loop) and no further scroll.
// Same harness and rules as dictionary-popover.repro.spec.ts. Do not weaken to obtain green.
import { expect, test, type Page } from '@playwright/test'

const HARNESS = '/harness/popover-repro.html'
const TRACKED = ['scroll', 'scrollend', 'resize', 'wheel', 'touchmove', 'keydown', 'pointerdown']

const dialog = (page: Page) => page.locator('[role="dialog"][aria-label="Contextual dictionary"]')
const transcript = (page: Page) => page.locator('section[aria-labelledby="synchronized-transcript-title"] ol')
const rowWord = (page: Page, index: number) =>
  transcript(page).locator('li').nth(index).getByRole('button', { name: 'Look up harbour' })

async function trackListeners(page: Page) {
  await page.addInitScript((tracked: string[]) => {
    const live = new Map<string, number>()
    const name = (target: EventTarget) =>
      target === window ? 'window' : target === document ? 'document'
        : target === window.visualViewport ? 'visualViewport' : null
    const capture = (options: unknown) =>
      typeof options === 'boolean' ? options : Boolean((options as { capture?: boolean } | undefined)?.capture)
    const ids = new WeakMap<object, number>()
    let next = 1
    const id = (listener: unknown) => {
      if (!listener || typeof listener !== 'object' && typeof listener !== 'function') return 0
      if (!ids.has(listener as object)) ids.set(listener as object, next++)
      return ids.get(listener as object)!
    }
    const add = EventTarget.prototype.addEventListener
    const remove = EventTarget.prototype.removeEventListener
    EventTarget.prototype.addEventListener = function (type, listener, options) {
      const target = name(this)
      // Playwright's own injected script adds a window pointerdown hit-target listener: not the app's.
      const tooling = String(new Error().stack).includes('HitTargetInterceptor')
      if (target && tracked.includes(type) && listener && !tooling) {
        live.set(`${target}|${type}|${id(listener)}|${capture(options)}`, 1)
      }
      return add.call(this, type, listener, options)
    }
    EventTarget.prototype.removeEventListener = function (type, listener, options) {
      const target = name(this)
      if (target && tracked.includes(type) && listener) live.delete(`${target}|${type}|${id(listener)}|${capture(options)}`)
      return remove.call(this, type, listener, options)
    }
    ;(window as unknown as { __live: () => string[] }).__live = () =>
      [...live.keys()].map((key) => key.split('|').filter((_, index) => index !== 2).join('|')).sort()
  }, TRACKED)
}

async function liveListeners(page: Page): Promise<string[]> {
  return page.evaluate(() => (window as unknown as { __live: () => string[] }).__live())
}

async function open(page: Page) {
  await page.goto(HARNESS)
  await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled()
}

test.describe('T6 P1: listener lifecycle', () => {
  test('every listener added by the popover is removed on close (5 open/close cycles)', async ({ page, isMobile }) => {
    await trackListeners(page)
    await open(page)
    await page.waitForTimeout(300)
    const baseline = await liveListeners(page)
    for (let cycle = 0; cycle < 5; cycle += 1) {
      const word = rowWord(page, cycle % 3)
      await word.scrollIntoViewIfNeeded()
      await word.click()
      await expect(dialog(page)).toBeVisible()
      const whileOpen = await liveListeners(page)
      // Precondition: the probe sees the popover's own listeners.
      expect(whileOpen.length, 'precondition: popover registered tracked listeners').toBeGreaterThan(baseline.length)
      expect(whileOpen.filter((key) => key.includes('|scroll|')).length).toBeGreaterThan(0)
      await dialog(page).getByRole('button', { name: 'Close dictionary' }).click()
      await expect(dialog(page)).toHaveCount(0)
      await page.waitForTimeout(isMobile ? 200 : 100)
      expect(await liveListeners(page), `cycle ${cycle + 1}: listeners leaked after close`).toEqual(baseline)
    }
  })
})

test.describe('T6 P2: scroll-settle fallback without scrollend', () => {
  test.skip(({ isMobile }) => isMobile, 'list wheel scrolling is a desktop input')

  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      for (const target of [window, Window.prototype, Document.prototype, Element.prototype, HTMLElement.prototype]) {
        try { delete (target as unknown as Record<string, unknown>).onscrollend } catch { /* non-configurable */ }
      }
    })
  })

  test('without scrollend: small scroll keeps it open, scrolling the word out closes it and restores focus', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await open(page)
    expect(await page.evaluate(() => 'onscrollend' in window), 'precondition: scrollend unsupported').toBe(false)
    const list = transcript(page)
    const anchor = rowWord(page, 0)
    await anchor.click()
    await expect(dialog(page)).toBeVisible()
    const listBox = (await list.boundingBox())!
    await page.mouse.move(listBox.x + 40, listBox.y + 20)
    await page.mouse.wheel(0, 30)
    await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
    await page.waitForTimeout(400)
    await expect(dialog(page), 'small scroll must not close the popover').toBeVisible()
    await page.mouse.wheel(0, 800)
    await expect(dialog(page)).toHaveCount(0)
    await expect(anchor).toBeFocused()
  })

  test('without scrollend: auto-follow smooth scroll keeps a visible word\'s popover open', async ({ page }) => {
    await open(page)
    expect(await page.evaluate(() => 'onscrollend' in window)).toBe(false)
    const list = transcript(page)
    const anchor = rowWord(page, 1)
    await anchor.scrollIntoViewIfNeeded()
    await anchor.click()
    await expect(dialog(page)).toBeVisible()
    const before = await list.evaluate((element) => element.scrollTop)
    let scrolled = false
    for (let sentence = 1; sentence < 12 && !scrolled; sentence += 1) {
      await page.evaluate((index) => window.__repro.setTime(window.__repro.sentenceStart(index)), sentence)
      await page.waitForTimeout(900)
      scrolled = (await list.evaluate((element) => element.scrollTop)) !== before
    }
    expect(scrolled, 'precondition: auto-follow scrolled the transcript').toBe(true)
    const listBox = (await list.boundingBox())!
    const anchorBox = (await anchor.boundingBox())!
    expect(anchorBox.y, 'precondition: word still visible').toBeGreaterThanOrEqual(listBox.y)
    await expect(dialog(page)).toBeVisible()
  })
})

test.describe('T6 P3: focus across a transient hide', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop popover; the mobile sheet does not hide on scroll')

  test('word scrolled out and back before scrolling settles: popover reappears with focus inside it', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await open(page)
    const list = transcript(page)
    const anchor = rowWord(page, 0)
    await anchor.click()
    const panel = dialog(page)
    await expect(panel).toBeVisible()
    await expect(panel.getByRole('button', { name: 'Close dictionary' })).toBeFocused()
    // One smooth scroll out, reversed mid-animation: scrolling never settles with the word hidden.
    const hiddenMidway = await list.evaluate(async (element) => {
      element.scrollBy({ top: 700, behavior: 'smooth' })
      const panel = document.querySelector('[aria-label="Contextual dictionary"]')!
      const start = performance.now()
      while (performance.now() - start < 400 && panel.getAttribute('data-anchor-hidden') !== 'true') {
        await new Promise(requestAnimationFrame)
      }
      const hidden = panel.getAttribute('data-anchor-hidden') === 'true'
      element.scrollTo({ top: 0, behavior: 'smooth' })
      return hidden
    })
    expect(hiddenMidway, 'precondition: the popover was hidden mid-scroll').toBe(true)
    await page.waitForTimeout(1000)
    // WebKit may deliver scrollend when the reversal interrupts the first smooth scroll, while
    // the word is still out of view: the popover then closes, which is correct if focus
    // returns to the word. Either outcome is acceptable; losing focus to <body> is not.
    if (await panel.count() === 0) {
      await expect(rowWord(page, 0), 'closed mid-gesture: focus must return to the word').toBeFocused()
      return
    }
    await expect(panel).toBeVisible()
    await expect(panel).not.toHaveAttribute('data-anchor-hidden', 'true')
    const focusInside = await panel.evaluate((element) => element.contains(document.activeElement))
    const active = await page.evaluate(() => document.activeElement?.tagName ?? null)
    expect(focusInside, `focus must stay in the popover (activeElement=${active})`).toBe(true)
  })
})

test.describe('T6 P4: idle stability', () => {
  test('after opening and settling, the popover causes no further mutations or scrolls', async ({ page, isMobile }) => {
    await open(page)
    const anchor = rowWord(page, isMobile ? 6 : 1)
    if (!isMobile) await anchor.scrollIntoViewIfNeeded()
    await anchor.click()
    await expect(dialog(page).getByRole('heading', { name: 'sentence' })).toBeVisible()
    await page.waitForTimeout(1000)
    const counts = await page.evaluate(() => new Promise<{ mutations: number; scrolls: number }>((resolve) => {
      let mutations = 0
      let scrolls = 0
      const observer = new MutationObserver((records) => { mutations += records.length })
      observer.observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true })
      const onScroll = () => { scrolls += 1 }
      document.addEventListener('scroll', onScroll, true)
      setTimeout(() => {
        observer.disconnect()
        document.removeEventListener('scroll', onScroll, true)
        resolve({ mutations, scrolls })
      }, 1500)
    }))
    await expect(dialog(page)).toBeVisible()
    expect(counts, 'popover must be idle once settled').toEqual({ mutations: 0, scrolls: 0 })
  })
})
