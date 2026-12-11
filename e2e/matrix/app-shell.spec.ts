import { expect, test as base, type Page } from '@playwright/test'

// Smoke coverage that every matrix project must pass. It proves the harness can
// boot the real built frontend in this engine/viewport, and records the browser
// capabilities the Layout-Clamp / Scrollend work depends on. Product-behaviour
// reproductions (T1) live in their own spec files in this directory.

const VIEWS = ['Today', 'Learn', 'Listening', 'Shadowing', 'Speaking', 'Daily Review', 'My Library', 'Words & Chunks'] as const

function primaryNav(page: Page) {
  return page.getByRole('navigation', { name: 'Primary' })
}

async function horizontalOverflow(page: Page) {
  return page.evaluate(() => {
    const root = document.documentElement
    return { scrollWidth: root.scrollWidth, clientWidth: root.clientWidth }
  })
}

// Every test fails on an uncaught page error in any engine.
const test = base.extend<{ pageErrors: string[] }>({
  pageErrors: [async ({ page }, use) => {
    const errors: string[] = []
    page.on('pageerror', error => errors.push(error.message))
    await use(errors)
    expect(errors, 'uncaught page errors').toEqual([])
  }, { auto: true }],
})

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await expect(primaryNav(page)).toBeVisible()
})

test('records engine capabilities for scroll and viewport handling', async ({ page, browserName }) => {
  const caps = await page.evaluate(() => ({
    userAgent: navigator.userAgent,
    scrollend: 'onscrollend' in window,
    visualViewport: typeof window.visualViewport !== 'undefined' && window.visualViewport !== null,
    resizeObserver: typeof ResizeObserver === 'function',
    scrollBehaviorSmooth: CSS.supports('scroll-behavior', 'smooth'),
    dvh: CSS.supports('height', '100dvh'),
    touch: navigator.maxTouchPoints > 0,
    viewport: { width: window.innerWidth, height: window.innerHeight },
  }))
  test.info().annotations.push({ type: 'capabilities', description: JSON.stringify({ browserName, ...caps }) })
  // Printed so the snapshot is readable in the CI job log without downloading artifacts.
  console.log(`[matrix-capabilities] ${test.info().project.name} ${JSON.stringify({ browserName, ...caps })}`)
  await test.info().attach('capabilities.json', { body: JSON.stringify({ browserName, ...caps }, null, 2), contentType: 'application/json' })
  // Hard requirements for the current popover implementation on every supported engine.
  expect(caps.visualViewport).toBe(true)
  expect(caps.resizeObserver).toBe(true)
  // scrollend is reported, not required: a fix must feature-detect it (T3).
})

test('every primary view renders without horizontal overflow', async ({ page }) => {
  for (const view of VIEWS) {
    await primaryNav(page).getByRole('button', { name: view, exact: true }).click()
    await expect(primaryNav(page).getByRole('button', { name: view, exact: true })).toHaveAttribute('aria-current', 'page')
    const { scrollWidth, clientWidth } = await horizontalOverflow(page)
    expect.soft(scrollWidth, `${view}: document scrollWidth must not exceed clientWidth`).toBeLessThanOrEqual(clientWidth + 1)
  }
})

test('layout survives window resize across desktop and mobile widths', async ({ page, isMobile }) => {
  test.skip(isMobile, 'mobile emulation has a fixed device viewport; resize is covered on desktop projects')
  await primaryNav(page).getByRole('button', { name: 'Listening', exact: true }).click()
  for (const size of [{ width: 1280, height: 720 }, { width: 768, height: 1024 }, { width: 390, height: 844 }, { width: 1440, height: 900 }]) {
    await page.setViewportSize(size)
    await expect(primaryNav(page)).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Listening', exact: true })).toBeVisible()
    const { scrollWidth, clientWidth } = await horizontalOverflow(page)
    expect.soft(scrollWidth, `${size.width}x${size.height}: no horizontal overflow`).toBeLessThanOrEqual(clientWidth + 1)
  }
})

test('touch tap navigates on mobile projects', async ({ page, isMobile }) => {
  test.skip(!isMobile, 'touch input only on mobile projects')
  await primaryNav(page).getByRole('button', { name: 'Daily Review', exact: true }).tap()
  await expect(primaryNav(page).getByRole('button', { name: 'Daily Review', exact: true })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByRole('heading', { name: 'Daily Review', exact: true })).toBeVisible()
})
