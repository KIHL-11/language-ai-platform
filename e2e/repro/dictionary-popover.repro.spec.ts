// T1 reproduction: Dictionary Popover closes on programmatic scroll / covers the clicked word.
// Encodes EXPECTED behaviour; intentionally RED on main 5bb2614 where the defect reproduces.
// Every test asserts its own preconditions first, so a failure on the final assertion is the
// defect itself, not a harness or layout accident. Do not weaken these to obtain green.
import { expect, test, type Locator, type Page } from '@playwright/test'

const HARNESS = '/harness/popover-repro.html'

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

async function open(page: Page) {
  await page.goto(HARNESS)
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

/** Scroll the transcript (and, if needed, the page) so the anchor's top sits at `y` in the viewport. */
async function placeAnchorAt(page: Page, anchor: Locator, y: number) {
  await anchor.evaluate((element, targetY) => {
    const list = element.closest('ol')!
    list.scrollTop += element.getBoundingClientRect().top - targetY
    window.scrollBy(0, element.getBoundingClientRect().top - targetY)
  }, y)
  await page.waitForTimeout(100)
}

test.describe('T1 repro: auto-follow programmatic scroll', () => {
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

  test('crossing the narrow breakpoint switches to a sheet that stays inside the viewport', async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 800 })
    await open(page)
    const anchor = rowWord(page, 1)
    await anchor.scrollIntoViewIfNeeded()
    await anchor.click()
    const panel = dialog(page)
    await expect(panel).toHaveAttribute('data-placement', /below|above/)

    await page.setViewportSize({ width: 390, height: 700 })
    await expect(panel).toHaveAttribute('data-placement', 'sheet')
    const panelBox = await box(panel)
    expect(panelBox.x).toBeGreaterThanOrEqual(0)
    expect(panelBox.x + panelBox.width).toBeLessThanOrEqual(390)
    expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(700)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal overflow').toBe(true)

    await page.setViewportSize({ width: 1024, height: 800 })
    await expect(panel).toHaveAttribute('data-placement', /below|above/)
  })
})

test.describe('T1 repro: mobile bottom sheet', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile viewport only')

  test('sheet stays inside the visual viewport and does not cover the tapped word', async ({ page }) => {
    // NOTE: "sheet must not cover the tapped word" is a proposed expectation for mobile and needs
    // product confirmation; the viewport-containment assertions are unconditional.
    await open(page)
    const anchor = rowWord(page, 2)
    const vp = await viewport(page)
    await placeAnchorAt(page, anchor, Math.round(vp.height * 0.7))
    await anchor.tap()
    const panel = dialog(page)
    await expect(panel).toHaveAttribute('data-placement', 'sheet')
    await expect(panel.getByRole('heading', { name: 'sentence' })).toBeVisible()
    const panelBox = await box(panel)
    const anchorBox = await box(anchor)
    await page.screenshot({ path: test.info().outputPath('mobile-sheet.png') })
    test.info().annotations.push({ type: 'geometry', description: JSON.stringify({ vp, anchorBox, panelBox }) })
    expect(panelBox.x).toBeGreaterThanOrEqual(0)
    expect(panelBox.x + panelBox.width).toBeLessThanOrEqual(vp.width)
    expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(vp.visualHeight)
    expect(intersects(panelBox, anchorBox), 'sheet covers the tapped word').toBe(false)
  })
})
