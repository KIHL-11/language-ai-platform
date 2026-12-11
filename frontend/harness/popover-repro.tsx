// Test-only harness for the T1 Dictionary Popover reproduction (e2e/repro).
// Mounts the real ListeningWorkspace + DictionaryPanel with a deterministic fake media
// controller and an in-page fetch stub, so Playwright can drive real layout/scroll in
// Chromium, WebKit and Firefox without a backend, account or learning data.
// Not referenced by index.html, so `vite build` does not ship it.
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import '../src/index.css'
import { cloudAuth } from '../src/auth/client'
import type { ListeningControllerFactory } from '../src/listening/createController'
import type { MediaController, MediaControllerStatus } from '../src/listening/mediaController'
import ListeningWorkspace from '../src/pages/ListeningWorkspace'
import { dictionaryEntry } from '../src/testFixtures/dictionary'
import { libraryItem } from '../src/testFixtures/libraryItem'
import type { LibraryItem } from '../src/types/library'

const SENTENCE_COUNT = 30
// ?longToken=1: sentence 2 carries an unbreakable token that overflows narrow layouts (T5 finding F4).
const LONG_TOKEN = new URLSearchParams(location.search).has('longToken')
const template = libraryItem.lesson.sentences[0]
const item: LibraryItem = {
  ...libraryItem,
  lesson: {
    ...libraryItem.lesson,
    sentences: Array.from({ length: SENTENCE_COUNT }, (_, index) => ({
      ...template,
      id: index + 1,
      text: index === 1 && LONG_TOKEN
        ? 'Sentence 2 explains the word harbour with Donaudampfschifffahrtsgesellschaftskapitänswitwenrentenversicherungsanstalt.'
        : `Sentence ${index + 1} explains the word harbour in a longer line of context.`,
      translation: `句子 ${index + 1}。`,
      start: index * 2,
      end: index * 2 + 2,
    })),
  },
  listening_progress: { ...libraryItem.listening_progress, last_position_seconds: 0, current_sentence_id: 1 },
}

class HarnessController implements MediaController {
  time = 0
  status: MediaControllerStatus = 'ready'
  async play() {}
  pause() {}
  seek(seconds: number) { this.time = seconds }
  getCurrentTime() { return this.time }
  getDuration() { return SENTENCE_COUNT * 2 }
  setPlaybackRate(rate: number) { return rate }
  getPlaybackRate() { return 1 }
  getStatus() { return this.status }
  destroy() {}
}

const controller = new HarnessController()
const factory: ListeningControllerFactory = async () => ({ controller, kind: 'audio', message: null })

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
window.fetch = async (input: RequestInfo | URL) => {
  const url = String(input instanceof Request ? input.url : input)
  if (url.includes('/dictionary/lookup')) return json(dictionaryEntry)
  if (url.includes('/study-bank/words/status')) return json({ status: 'unsaved', item: null })
  if (url.includes('/study-candidates')) return json({ candidates: [] })
  return json({})
}

declare global {
  interface Window {
    __repro: {
      /** Move the fake playback clock; the workspace polls it every 200ms. */
      setTime(seconds: number): void
      sentenceStart(index: number): number
      scrollEvents: { target: string; time: number }[]
      geometryLog: Record<string, unknown>[]
    }
  }
}

// Same as the unit-test setup: personal (non-cloud) mode, no session bootstrap.
cloudAuth.usePersonal()

const scrollEvents: { target: string; time: number }[] = []
// Diagnostics printed by the spec when a test fails (CI artifacts are not always reachable).
const geometryLog: Record<string, unknown>[] = []
document.addEventListener('scroll', (event) => {
  const target = event.target
  const name = target instanceof Element ? target.tagName.toLowerCase() : 'document'
  scrollEvents.push({ target: name, time: performance.now() })
  const visual = window.visualViewport
  geometryLog.push({
    event: `scroll:${name}`,
    time: Math.round(performance.now()),
    scrollY: Math.round(window.scrollY),
    innerHeight: window.innerHeight,
    visualTop: visual?.offsetTop ?? null,
    visualHeight: visual?.height ?? null,
    popover: Boolean(document.querySelector('[aria-label="Contextual dictionary"]')),
  })
}, true)

// When the popover disappears, record why it might have: anchor connectivity, focus and the
// geometry of the anchor and every clipping ancestor at that moment.
let lastAnchor: Element | null = null
document.addEventListener('click', (event) => {
  if (event.target instanceof Element && event.target.closest('button[aria-label^="Look up"]')) {
    lastAnchor = event.target.closest('button')
  }
}, true)
let popoverOpen = false
new MutationObserver(() => {
  const open = Boolean(document.querySelector('[aria-label="Contextual dictionary"]'))
  if (popoverOpen && !open && lastAnchor) {
    const rect = (element: Element) => {
      const box = element.getBoundingClientRect()
      return [Math.round(box.top), Math.round(box.bottom), Math.round(box.left), Math.round(box.right)]
    }
    const clips: unknown[] = []
    for (let element = lastAnchor.parentElement; element && element !== document.body; element = element.parentElement) {
      const style = getComputedStyle(element)
      if (/(auto|scroll|hidden|clip)/.test(style.overflowX + style.overflowY)) {
        clips.push({ tag: element.tagName, overflow: `${style.overflowX}/${style.overflowY}`, rect: rect(element) })
      }
    }
    geometryLog.push({
      event: 'popover-closed',
      time: Math.round(performance.now()),
      anchorConnected: lastAnchor.isConnected,
      anchorFocused: document.activeElement === lastAnchor,
      anchor: rect(lastAnchor),
      clips,
      inner: [window.innerWidth, window.innerHeight],
      visual: [window.visualViewport?.offsetTop, window.visualViewport?.height],
    })
  }
  popoverOpen = open
}).observe(document.body, { childList: true, subtree: true })

window.__repro = {
  setTime: (seconds) => { controller.time = seconds },
  sentenceStart: (index) => index * 2 + 0.5,
  scrollEvents,
  geometryLog,
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ListeningWorkspace item={item} onBack={() => undefined} controllerFactory={factory} />
  </StrictMode>,
)
