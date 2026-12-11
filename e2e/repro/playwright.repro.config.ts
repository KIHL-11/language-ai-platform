// T1 Dictionary Popover reproduction suite (Frontend Reliability).
// Runs against a local Vite dev server serving frontend/harness/popover-repro.html:
// no backend, no account, no cloud sandbox, no learning data. Independent of the
// Cloud E2E config (../playwright.config.ts) and of the required checks.
import { fileURLToPath } from 'node:url'

import { defineConfig, devices } from '@playwright/test'

const port = Number(process.env.REPRO_PORT ?? 5179)
// Optional: point Chromium at a preinstalled binary (e.g. a sandbox without browser downloads).
const chromiumExecutable = process.env.PW_CHROMIUM_EXECUTABLE
const chromiumLaunch = chromiumExecutable ? { launchOptions: { executablePath: chromiumExecutable } } : {}

export default defineConfig({
  testDir: '.',
  testMatch: '*.repro.spec.ts',
  timeout: 30_000,
  expect: { timeout: 5_000 },
  retries: 0,
  workers: 1,
  reporter: [['list'], ['json', { outputFile: 'repro-results/results.json' }], ['html', { outputFolder: 'repro-report', open: 'never' }]],
  outputDir: 'repro-results/artifacts',
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: {
    command: `npx vite --host 127.0.0.1 --port ${port} --strictPort`,
    cwd: fileURLToPath(new URL('../../frontend', import.meta.url)),
    url: `http://127.0.0.1:${port}/harness/popover-repro.html`,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'], ...chromiumLaunch } },
    { name: 'firefox', use: { ...devices['Desktop Firefox'] } },
    { name: 'webkit', use: { ...devices['Desktop Safari'] } },
    { name: 'mobile-chromium', use: { ...devices['Pixel 7'], ...chromiumLaunch } },
    { name: 'mobile-webkit', use: { ...devices['iPhone 14'] } },
  ],
})
