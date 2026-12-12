import { defineConfig, devices } from '@playwright/test'

// Frontend reliability browser matrix (T2). Separate from the Cloud release gate:
// it has its own config, its own testDir (./matrix) and its own workflow, so the
// required "collection" count (10 tests in ./tests) and the Chromium gate are unchanged.
//
// Target: a disposable personal-mode app (FastAPI serving frontend/dist) on loopback.
// Personal mode keeps learning data in the checkout's backend/storage, so this suite
// must never point at a learner's real personal app. Preflight below fails closed.
const baseURL = process.env.E2E_MATRIX_BASE_URL
if (process.env.E2E_MATRIX_DISPOSABLE !== 'yes') {
  throw new Error('Browser matrix requires E2E_MATRIX_DISPOSABLE=yes (a throwaway personal-mode app, never real learning data)')
}
if (!baseURL) throw new Error('Browser matrix requires E2E_MATRIX_BASE_URL, e.g. http://127.0.0.1:8765/')
const url = new URL(baseURL)
if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || url.username || url.password || url.pathname !== '/' || url.search || url.hash) {
  throw new Error('Browser matrix must target an exact http://127.0.0.1:<port>/ loopback origin')
}
if (url.port === '' || url.port === '8000') {
  // 8000 is the default port of the macOS personal desktop app, which holds real data.
  throw new Error('Browser matrix must not use port 8000 (personal desktop app); pick a disposable port')
}

export default defineConfig({
  testDir: './matrix',
  timeout: 30_000,
  expect: { timeout: 10_000 },
  retries: 0,
  workers: 1,
  forbidOnly: true,
  reporter: [['list'], ['html', { outputFolder: 'playwright-report-matrix', open: 'never' }]],
  outputDir: 'test-results-matrix',
  use: {
    baseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  // Project names are stable identifiers: the workflow, reports and later specs
  // (T1 reproduction, T3/T4 fixes, T5 overflow audit) select by them.
  projects: [
    { name: 'chromium-desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'firefox-desktop', use: { ...devices['Desktop Firefox'] } },
    { name: 'webkit-desktop', use: { ...devices['Desktop Safari'] } },
    { name: 'mobile-chromium', use: { ...devices['Pixel 7'] } },
    { name: 'mobile-webkit', use: { ...devices['iPhone 15'] } },
  ],
})
