# Frontend browser matrix (Frontend Reliability T2)

Non-required cross-browser suite for layout, scroll, popover and responsive behaviour.
Separate from the Cloud release gate in `../tests` (its config, required counts and
checks are untouched).

| Project | Engine | Device | Touch |
|---|---|---|---|
| `chromium-desktop` | Chromium | Desktop Chrome 1280×720 | no |
| `firefox-desktop` | Firefox | Desktop Firefox 1280×720 | no |
| `webkit-desktop` | WebKit | Desktop Safari 1280×720 | no |
| `mobile-chromium` | Chromium | Pixel 7 412×839 | yes |
| `mobile-webkit` | WebKit | iPhone 15 393×659 | yes |

Firefox has no mobile emulation in Playwright, so there is no `mobile-firefox`.
Playwright WebKit is not Safari: Safari/iOS behaviour still needs REAL-MAC VERIFIED (T6).

## Target and safety

The suite runs against a **disposable** personal-mode app (FastAPI serving `frontend/dist`)
on `http://127.0.0.1:<port>/` with `AI_MODE=mock`. Personal mode stores data in the
checkout's `backend/storage`, so the config refuses to run unless
`E2E_MATRIX_DISPOSABLE=yes`, refuses any non-loopback or HTTPS origin, and refuses port
8000 (the macOS personal desktop app with real learning data).

## Run locally

```bash
npm --prefix frontend ci && npm --prefix frontend run build
cd backend && AI_MODE=mock python -m uvicorn app:app --host 127.0.0.1 --port 8765 &
cd e2e && npm ci && npx playwright install chromium firefox webkit
E2E_MATRIX_DISPOSABLE=yes E2E_MATRIX_BASE_URL=http://127.0.0.1:8765/ npm run test:matrix -- --project=webkit-desktop
```

Use a fresh clone or worktree, never the checkout that holds your real personal data.

## Adding specs (T1 / T3 / T4 / T5)

- Put `*.spec.ts` files in this directory; every project runs them.
- Use `test.skip(isMobile, ...)` / `browserName` checks only with a written reason.
- `app-shell.spec.ts` is the smoke baseline: app boots, no uncaught page errors, no
  horizontal overflow on each primary view, resize 1280→768→390→1440, touch tap, and a
  recorded capability snapshot (`scrollend`, `visualViewport`, `ResizeObserver`, `dvh`).
- `responsive-audit.spec.ts` (T5) is **report-only**: it seeds synthetic lessons, measures
  overflow / scroll containers / touch targets / popover placement on the main learning
  pages at 320–1440px and prints `[t5-audit] <json>` lines to the job log. It fails only if
  a page cannot be opened. Findings: `docs/frontend-reliability/T5-RESPONSIVE-AUDIT.md`.
- `responsive-layout.spec.ts` (T7) is the **hard-assertion** counterpart: T5 findings F1
  (Speaking), F2 (Shadowing), F3 (Listening), F5 (Today) and F4 (dictionary popover inside
  `visualViewport` with long tokens) at 320–1440px and on Pixel 7 / iPhone 15, with plain
  and long-token lessons. It also fails on inner horizontal scrollers, on `overflow-x`
  clipping of the page containers (no masking with `overflow: hidden`), and on short
  controls broken one letter per line. Shared seed data lives in `t5-fixtures.ts`.
  Report: `docs/frontend-reliability/T7-RESPONSIVE-REMEDIATION.md`.
