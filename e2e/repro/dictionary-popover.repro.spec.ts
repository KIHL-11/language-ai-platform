// T1 reproduction: Dictionary Popover closes on programmatic scroll / covers the clicked word.
// Encodes EXPECTED behaviour; intentionally RED on main 5bb2614 where the defect reproduces.
// Every test asserts its own preconditions first, so a failure on the final assertion is the
// defect itself, not a harness or layout accident. Do not weaken these to obtain green.
import { expect, test, type Locator, type Page } from '@playwright/test'

const HARNESS = '/harness/popover-repro.html'

// On failure, print the harness geometry log so CI logs explain engine-specific behaviour.
test.afterEach(async ({ page }, testInfo) => {
  if (testInfo.status === testInfo.expectedStatus) return
  const log = await page.evaluate(() => window.__repro?.geometryLog ?? []).catch(() => [])
  console.log(`[geometry ${testInfo.project.name}] ${testInfo.title}: ${JSON.stringify(log.slice(-15))}`)
})

interface Box { x: number; y: number; width: number; height: number }

function intersects(a: Box, b: Box) {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height
}

async function box(locator: Locator): Promise<Box> {
  const value = await locator.boundingBox()
  if (!value) throw new Error('element has no layout box')
  return value
}

async function viewport(page: Page) {
  return page.evaluate(() => ({
    width: window.innerWidth,
    height: window.innerHeight,
    visualHeight: window.visualViewport?.height ?? window.innerHeight,
  }))
}

async function open(page: Page, query = '') {
  await page.goto(HARNESS + query)
  await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled()
}

function transcript(page: Page) {
  return page.locator('section[aria-labelledby="synchronized-transcript-title"] ol')
}

function rowWord(page: Page, rowIndex: number) {
  return transcript(page).locator('li').nth(rowIndex).getByRole('button', { name: 'Look up harbour' })
}

// The dialog's accessible name comes from aria-labelledby (the headword), so match the aria-label attribute.
const dialog = (page: Page) => page.locator('[role="dialog"][aria-label="Contextual dictionary"]')

/**
 * Bring the anchor into view, then move it to `y` (viewport px): page scroll first, then the
 * transcript list for the remainder. Asserts the word really is visible inside the list afterwards.
 */
async function placeAnchorAt(page: Page, anchor: Locator, y: number) {
  await anchor.evaluate((element, targetY) => {
    element.scrollIntoView({ block: 'center', behavior: 'instant' })
    window.scrollBy({ top: element.getBoundingClientRect().top - targetY, behavior: 'instant' })
    const list = element.closest('ol')!
    list.scrollTo({ top: list.scrollTop + element.getBoundingClientRect().top - targetY, behavior: 'instant' })
  }, y)
  await page.waitForTimeout(100)
  const listBox = await box(transcript(page))
  const anchorBox = await box(anchor)
  expect(anchorBox.y, 'precondition: word inside the transcript box').toBeGreaterThanOrEqual(listBox.y - 0.5)
  expect(anchorBox.y + anchorBox.height).toBeLessThanOrEqual(listBox.y + listBox.height + 0.5)
}

test.describe('T1 repro: auto-follow programmatic scroll', () => {
  // On mobile the sheet pauses auto-follow while open (Owner decision for R4); covered by the R4 tests.
  test.skip(({ isMobile }) => isMobile, 'mobile: auto-follow is paused while the sheet is open (see R4 tests)')

  test('popover on a still-visible transcript word stays open while playback auto-follows', async ({ page }) => {
    await open(page)
    const list = transcript(page)
    const anchor = rowWord(page, 1)
    await anchor.scrollIntoViewIfNeeded()
    await anchor.click()
    await expect(dialog(page)).toBeVisible()
    await page.screenshot({ path: test.info().outputPath('01-popover-open.png') })

    const before = await list.evaluate((element) => element.scrollTop)
    // Advance playback one sentence at a time until auto-follow actually scrolls the transcript.
    let scrolled = false
    for (let sentence = 1; sentence < 12 && !scrolled; sentence += 1) {
      await page.evaluate((index) => window.__repro.setTime(window.__repro.sentenceStart(index)), sentence)
      await expect(page.getByText(new RegExp(`CURRENT SENTENCE ${String(sentence + 1).padStart(2, '0')} /`))).toBeVisible()
      await page.waitForTimeout(900) // let a smooth scroll run to completion
      scrolled = (await list.evaluate((element) => element.scrollTop)) !== before
    }

    // Preconditions: a programmatic scroll happened, and the clicked word is still on screen.
    expect(scrolled, 'auto-follow must have scrolled the transcript').toBe(true)
    const events = await page.evaluate(() => window.__repro.scrollEvents.map((event) => event.target))
    expect(events, 'a programmatic scroll event must have fired').toContain('ol')
    const listBox = await box(list)
    const anchorBox = await box(anchor)
    const vp = await viewport(page)
    expect(anchorBox.y, 'anchor must still be inside the transcript box').toBeGreaterThanOrEqual(listBox.y)
    expect(anchorBox.y + anchorBox.height).toBeLessThanOrEqual(listBox.y + listBox.height)
    expect(anchorBox.y + anchorBox.height).toBeLessThanOrEqual(vp.height)
    await page.screenshot({ path: test.info().outputPath('02-after-auto-follow.png') })

    // Expected: the popover survives a programmatic scroll that leaves its word visible.
    await expect(dialog(page)).toBeVisible()
  })
})

test.describe('T3: user scroll behaviour', () => {
  test.skip(({ isMobile }) => isMobile, 'wheel scrolling is a desktop input')

  test('a small user scroll keeps the popover attached to its word', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await open(page)
    const list = transcript(page)
    const anchor = rowWord(page, 2)
    await anchor.click()
    const panel = dialog(page)
    await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
    const listBox = await box(list)
    await page.mouse.move(listBox.x + 40, listBox.y + 20)
    await page.mouse.wheel(0, 60)
    await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
    await page.waitForTimeout(400)
    await expect(panel).toBeVisible()
    const anchorBox = await box(anchor)
    const panelBox = await box(panel)
    expect(intersects(panelBox, anchorBox)).toBe(false)
    // Attached: 8px gap on the chosen side.
    const gap = panelBox.y >= anchorBox.y ? panelBox.y - (anchorBox.y + anchorBox.height) : anchorBox.y - (panelBox.y + panelBox.height)
    expect(Math.abs(gap - 8)).toBeLessThanOrEqual(1)
  })

  test('scrolling the word out of view closes the popover once scrolling ends', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await open(page)
    const list = transcript(page)
    const anchor = rowWord(page, 0)
    await anchor.click()
    await expect(dialog(page)).toBeVisible()
    const listBox = await box(list)
    await page.mouse.move(listBox.x + 40, listBox.y + listBox.height - 20)
    await page.mouse.wheel(0, 800)
    await expect(dialog(page)).toHaveCount(0)
    await expect(anchor).toBeFocused()
  })
})

test.describe('T6-F1: focus across a hide/reappear within one scroll', () => {
  test.skip(({ isMobile }) => isMobile, 'wheel scrolling is a desktop input')

  test('focus stays with the popover (or returns to the word if it closed)', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await open(page)
    const list = transcript(page)
    const anchor = rowWord(page, 0)
    await anchor.click()
    const panel = dialog(page)
    await expect(panel.getByRole('button', { name: 'Close dictionary' })).toBeFocused()
    // One smooth scroll out, reversed mid-animation (same probe as T6 P3 on #113).
    const hiddenMidway = await list.evaluate(async (element) => {
      element.scrollBy({ top: 700, behavior: 'smooth' })
      const popover = document.querySelector('[aria-label="Contextual dictionary"]')!
      const start = performance.now()
      while (performance.now() - start < 400 && popover.getAttribute('data-anchor-hidden') !== 'true') {
        await new Promise(requestAnimationFrame)
      }
      const hidden = popover.getAttribute('data-anchor-hidden') === 'true'
      element.scrollTo({ top: 0, behavior: 'smooth' })
      return hidden
    })
    expect(hiddenMidway, 'precondition: the popover was hidden mid-scroll').toBe(true)
    await page.waitForTimeout(1000)
    if (await panel.count() > 0) {
      await expect(panel).toBeVisible()
      expect(await panel.evaluate((element) => element.contains(document.activeElement)), 'focus inside the popover').toBe(true)
    } else {
      await expect(anchor).toBeFocused()
    }
  })
})

test.describe('T1 repro: layout clamp covers the clicked word', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop popover placement; mobile uses the bottom sheet')

  for (const size of [{ width: 1024, height: 500 }, { width: 1280, height: 560 }]) {
    test(`popover does not cover its word at ${size.width}x${size.height}`, async ({ page }) => {
      await page.setViewportSize(size)
      await open(page)
      const anchor = rowWord(page, 2)
      await placeAnchorAt(page, anchor, Math.round(size.height * 0.46))
      await anchor.click()
      const panel = dialog(page)
      await expect(panel).toBeVisible()
      await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
      await page.waitForTimeout(150) // ResizeObserver re-measure after the lookup renders
      const anchorBox = await box(anchor)
      const panelBox = await box(panel)
      await page.screenshot({ path: test.info().outputPath('clamp.png') })
      test.info().annotations.push({ type: 'geometry', description: JSON.stringify({ size, anchorBox, panelBox, placement: await panel.getAttribute('data-placement') }) })

      // Precondition: the popover itself fits in the viewport (so overlap is a placement choice).
      expect(panelBox.y).toBeGreaterThanOrEqual(0)
      expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(size.height)
      // Expected: the clicked word stays visible and uncovered.
      expect(intersects(panelBox, anchorBox), 'popover overlaps the clicked word').toBe(false)
    })
  }
})

test.describe('T1 repro: resize boundaries', () => {
  test.skip(({ isMobile }) => isMobile, 'window resize is a desktop scenario')

  test('shrinking the window height keeps the popover in view without covering its word', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await open(page)
    const anchor = rowWord(page, 2)
    await placeAnchorAt(page, anchor, 300)
    await anchor.click()
    const panel = dialog(page)
    await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
    expect(intersects(await box(panel), await box(anchor)), 'precondition: no overlap before resize').toBe(false)

    await page.setViewportSize({ width: 1280, height: 520 })
    await page.waitForTimeout(150)
    await expect(panel).toBeVisible()
    const panelBox = await box(panel)
    const anchorBox = await box(anchor)
    await page.screenshot({ path: test.info().outputPath('resize-short.png') })
    expect(panelBox.y).toBeGreaterThanOrEqual(0)
    expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(520)
    // Only meaningful while the word itself is still on screen after the resize.
    if (anchorBox.y + anchorBox.height <= 520) {
      expect(intersects(panelBox, anchorBox), 'popover overlaps the clicked word after resize').toBe(false)
    }
  })

  test('crossing the narrow breakpoint with the word still visible switches to a sheet inside the viewport', async ({ page }) => {
    await page.setViewportSize({ width: 700, height: 900 })
    await open(page)
    const anchor = rowWord(page, 1)
    await placeAnchorAt(page, anchor, 250)
    await anchor.click()
    const panel = dialog(page)
    await expect(panel).toHaveAttribute('data-placement', /below|above/)

    await page.setViewportSize({ width: 600, height: 900 })
    const anchorBox = await box(anchor)
    expect(anchorBox.y + anchorBox.height, 'precondition: word still on screen after resize').toBeLessThanOrEqual(900)
    expect(anchorBox.y).toBeGreaterThanOrEqual(0)
    await expect(panel).toHaveAttribute('data-placement', 'sheet')
    const panelBox = await box(panel)
    expect(panelBox.x).toBeGreaterThanOrEqual(0)
    expect(panelBox.x + panelBox.width).toBeLessThanOrEqual(600)
    expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(900)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal overflow').toBe(true)
    expect(intersects(panelBox, await box(anchor)), 'sheet covers the clicked word').toBe(false)

    await page.setViewportSize({ width: 700, height: 900 })
    await expect(panel).toHaveAttribute('data-placement', /below|above/)
  })

  test('a resize that reflows the word out of view closes the popover and returns focus to the word', async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 800 })
    await open(page)
    const anchor = rowWord(page, 1)
    await anchor.scrollIntoViewIfNeeded()
    await anchor.click()
    await expect(dialog(page)).toBeVisible()

    await page.setViewportSize({ width: 390, height: 700 })
    // Defined behaviour: the word left the visible area without a scroll in progress -> close safely.
    await expect(dialog(page)).toHaveCount(0)
    await expect(anchor).toBeFocused()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal overflow').toBe(true)
  })
})

test.describe('R4: mobile bottom sheet keeps the tapped word visible', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile viewport only')

  async function scrollPositions(page: Page) {
    return page.evaluate(() => ({
      list: document.querySelector('section[aria-labelledby="synchronized-transcript-title"] ol')!.scrollTop,
      page: document.scrollingElement!.scrollTop,
    }))
  }

  async function aboveSheet(anchor: Locator, panel: Locator) {
    const anchorBox = await box(anchor)
    const panelBox = await box(panel)
    return anchorBox.y >= 0 && anchorBox.y + anchorBox.height <= panelBox.y
  }

  test('a word the sheet would cover is scrolled into view above the sheet', async ({ page }) => {
    await open(page)
    const anchor = rowWord(page, 2)
    const vp = await viewport(page)
    await placeAnchorAt(page, anchor, Math.round(vp.height * 0.7))
    await anchor.tap()
    const panel = dialog(page)
    await expect(panel).toHaveAttribute('data-placement', 'sheet')
    await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
    await page.waitForTimeout(300)
    const panelBox = await box(panel)
    const anchorBox = await box(anchor)
    await page.screenshot({ path: test.info().outputPath('mobile-sheet.png') })
    test.info().annotations.push({ type: 'geometry', description: JSON.stringify({ vp, anchorBox, panelBox }) })
    // The sheet stays a bottom sheet inside the visible viewport ...
    expect(panelBox.x).toBeGreaterThanOrEqual(0)
    expect(panelBox.x + panelBox.width).toBeLessThanOrEqual(vp.width)
    expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(vp.visualHeight)
    expect(vp.visualHeight - (panelBox.y + panelBox.height), 'pinned to the bottom').toBeLessThanOrEqual(13)
    // ... and does not cover the tapped word.
    expect(intersects(panelBox, anchorBox), 'sheet covers the tapped word').toBe(false)
    expect(anchorBox.y).toBeGreaterThanOrEqual(0)
    // Where space permits, the whole sentence is visible above the sheet too.
    const sentenceBox = await box(anchor.locator('xpath=..'))
    expect(sentenceBox.y).toBeGreaterThanOrEqual(0)
    expect(sentenceBox.y + sentenceBox.height).toBeLessThanOrEqual(panelBox.y)
    await expect(panel).not.toHaveAttribute('data-context-fallback', 'true')
  })

  test('an already visible word does not scroll anything', async ({ page }) => {
    await open(page)
    const anchor = rowWord(page, 4)
    // The sheet takes at most 60% of the visible height, so a word in the upper quarter is free.
    await placeAnchorAt(page, anchor, Math.round((await viewport(page)).visualHeight * 0.25))
    const before = await scrollPositions(page)
    await anchor.tap()
    const panel = dialog(page)
    await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
    await page.waitForTimeout(300)
    expect(await aboveSheet(anchor, panel)).toBe(true)
    expect(await scrollPositions(page)).toEqual(before)
  })

  test('auto-follow pauses while the sheet is open and resumes after it closes', async ({ page }) => {
    await open(page)
    const anchor = rowWord(page, 4)
    await placeAnchorAt(page, anchor, 230)
    await anchor.tap()
    const panel = dialog(page)
    await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
    await page.waitForTimeout(300)
    const before = await scrollPositions(page)
    await page.evaluate(() => window.__repro.setTime(window.__repro.sentenceStart(12)))
    await expect(page.getByText(/CURRENT SENTENCE 13 \//)).toBeAttached()
    await page.waitForTimeout(900)
    // Programmatic scrolling neither closes the sheet nor competes with it.
    await expect(panel).toBeVisible()
    expect(await scrollPositions(page)).toEqual(before)
    expect(await aboveSheet(anchor, panel)).toBe(true)

    // Closing adds no scroll jump; auto-follow resumes on the next sentence change.
    await panel.getByRole('button', { name: 'Close dictionary' }).tap()
    await expect(panel).toHaveCount(0)
    await page.waitForTimeout(600)
    expect(await scrollPositions(page), 'no scroll jump on close').toEqual(before)
    await page.evaluate(() => window.__repro.setTime(window.__repro.sentenceStart(13)))
    await expect(page.getByText(/CURRENT SENTENCE 14 \//)).toBeAttached()
    await expect.poll(async () => (await scrollPositions(page)).list).not.toBe(before.list)
  })

  test('user scrolling wins: the sheet does not scroll back after the user moves the page', async ({ page }) => {
    await open(page)
    const anchor = rowWord(page, 4)
    await placeAnchorAt(page, anchor, 230)
    await anchor.tap()
    const panel = dialog(page)
    await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
    await page.waitForTimeout(300)
    // Model a touch scroll gesture: touchmove (user intent) followed by the resulting scroll.
    await page.evaluate(() => {
      const list = document.querySelector('section[aria-labelledby="synchronized-transcript-title"] ol')!
      list.dispatchEvent(new Event('touchmove', { bubbles: true }))
      window.scrollBy({ top: -120, behavior: 'instant' })
    })
    await page.waitForTimeout(600)
    const after = await scrollPositions(page)
    await page.waitForTimeout(600)
    expect(await scrollPositions(page), 'no programmatic scroll after the user scrolled').toEqual(after)
    await expect(panel).toBeVisible()
  })

  test('a viewport too small for word and sheet shows the sentence inside the sheet', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 160 })
    await open(page)
    const anchor = rowWord(page, 2)
    await placeAnchorAt(page, anchor, 40)
    await anchor.tap()
    const panel = dialog(page)
    await expect(panel).toHaveAttribute('data-placement', 'sheet')
    await expect(panel).toHaveAttribute('data-context-fallback', 'true')
    await expect(panel.getByLabel('Source sentence')).toContainText('Sentence 3 explains the word harbour')
    await page.screenshot({ path: test.info().outputPath('tiny-fallback.png') })
    const panelBox = await box(panel)
    expect(panelBox.y).toBeGreaterThanOrEqual(0)
    expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(160)
  })

  test('rotating to landscape keeps the word uncovered or closes safely', async ({ page }) => {
    await open(page)
    const anchor = rowWord(page, 2)
    const vp = await viewport(page)
    await placeAnchorAt(page, anchor, Math.round(vp.height * 0.4))
    await anchor.tap()
    const panel = dialog(page)
    await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
    await page.setViewportSize({ width: vp.height, height: vp.width })
    await page.waitForTimeout(400)
    await page.screenshot({ path: test.info().outputPath('rotated.png') })
    if (await panel.count() === 0) {
      await expect(anchor).toBeFocused()
      return
    }
    const panelBox = await box(panel)
    expect(panelBox.y).toBeGreaterThanOrEqual(0)
    expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(vp.width)
    expect(intersects(panelBox, await box(anchor)), 'popover covers the word after rotation').toBe(false)
  })

  test('an overflowing long token (layout viewport wider than the screen) keeps the sheet on screen', async ({ page }) => {
    // T5 finding F4: a long unbreakable token widens the layout viewport beyond the visual viewport.
    await open(page, '?longToken=1')
    const anchor = rowWord(page, 1)
    await placeAnchorAt(page, anchor, Math.round((await viewport(page)).visualHeight * 0.6))
    await anchor.tap()
    const panel = dialog(page)
    await expect(panel).toHaveAttribute('data-placement', 'sheet')
    await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
    await page.waitForTimeout(300)
    const geometry = await panel.evaluate((element) => {
      const visual = window.visualViewport!
      const rect = element.getBoundingClientRect()
      return {
        layout: { width: window.innerWidth, height: window.innerHeight },
        visual: { top: visual.offsetTop, left: visual.offsetLeft, width: visual.width, height: visual.height },
        panel: { top: rect.top, left: rect.left, right: rect.right, bottom: rect.bottom },
      }
    })
    test.info().annotations.push({ type: 'geometry', description: JSON.stringify(geometry) })
    await page.screenshot({ path: test.info().outputPath('long-token.png') })
    const { visual, panel: box2 } = geometry
    expect(box2.top).toBeGreaterThanOrEqual(visual.top)
    expect(box2.bottom).toBeLessThanOrEqual(visual.top + visual.height + 0.5)
    expect(box2.left).toBeGreaterThanOrEqual(visual.left)
    expect(box2.right).toBeLessThanOrEqual(visual.left + visual.width + 0.5)
    expect(intersects(await box(panel), await box(anchor)), 'sheet covers the tapped word').toBe(false)
  })
})
