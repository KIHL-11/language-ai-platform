// T1 reproduction tests (Frontend Reliability, Layout-Clamp and Scrollend Remediation).
// These encode the EXPECTED behaviour and are intentionally RED on main 5bb2614.
// jsdom cannot lay out or scroll, so these tests model the browser contract explicitly:
// - window.visualViewport is stubbed (iOS soft keyboard / pinch-zoom / Safari toolbars),
// - scrollIntoView is stubbed to emit the `scroll` event a real browser emits on the
//   transcript scroll container. Real-engine evidence lives in e2e/repro (Playwright).
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ListeningControllerFactory } from '../listening/createController'
import type { MediaController, MediaControllerStatus } from '../listening/mediaController'
import ListeningWorkspace from '../pages/ListeningWorkspace'
import { dictionaryEntry } from '../testFixtures/dictionary'
import { libraryItem } from '../testFixtures/libraryItem'
import DictionaryPanel from './DictionaryPanel'


const response = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })
const fetchMock = vi.fn((url: string) => {
  const value = String(url)
  if (value.includes('/dictionary/lookup')) return Promise.resolve(response(dictionaryEntry))
  if (value.includes('/study-bank/words/status')) return Promise.resolve(response({ status: 'unsaved', item: null }))
  if (value.includes('/study-candidates')) return Promise.resolve(response({ candidates: [] }))
  return Promise.resolve(response({}))
})

class FakeVisualViewport extends EventTarget {
  width: number
  height: number
  offsetTop = 0
  offsetLeft = 0
  pageTop = 0
  pageLeft = 0
  scale = 1
  constructor(width: number, height: number) {
    super()
    this.width = width
    this.height = height
  }
}

const original = {
  innerWidth: Object.getOwnPropertyDescriptor(window, 'innerWidth'),
  innerHeight: Object.getOwnPropertyDescriptor(window, 'innerHeight'),
  visualViewport: Object.getOwnPropertyDescriptor(window, 'visualViewport'),
  scrollIntoView: Element.prototype.scrollIntoView,
}

function setLayoutViewport(width: number, height: number, visual?: FakeVisualViewport) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: width })
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: height })
  Object.defineProperty(window, 'visualViewport', { configurable: true, value: visual ?? null })
}

const anchors: HTMLElement[] = []

function createAnchor(top = 100) {
  const anchor = document.createElement('button')
  anchors.push(anchor)
  anchor.textContent = 'word'
  document.body.appendChild(anchor)
  vi.spyOn(anchor, 'getBoundingClientRect').mockReturnValue({
    top, right: 160, bottom: top + 24, left: 100, width: 60, height: 24,
    x: 100, y: top, toJSON: () => ({}),
  })
  return anchor
}

/** Bottom edge of the panel in layout-viewport coordinates, as the browser would place it. */
function panelBottomEdge(panel: HTMLElement): number {
  const style = panel.style
  if (style.bottom) return window.innerHeight - parseFloat(style.bottom)
  const assumedHeight = Math.min(420, parseFloat(style.maxHeight))
  return parseFloat(style.top) + assumedHeight
}

beforeEach(() => {
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  for (const key of ['innerWidth', 'innerHeight', 'visualViewport'] as const) {
    const descriptor = original[key]
    if (descriptor) Object.defineProperty(window, key, descriptor)
    else delete (window as unknown as Record<string, unknown>)[key]
  }
  Element.prototype.scrollIntoView = original.scrollIntoView
  anchors.splice(0).forEach((anchor) => anchor.remove())
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('T1 repro: popover vs visualViewport (mobile keyboard / zoom)', () => {
  it('keeps the narrow bottom sheet above an open soft keyboard', async () => {
    // iPhone-class layout viewport 390x844; soft keyboard shrinks the visual viewport to 400px.
    setLayoutViewport(390, 844, new FakeVisualViewport(390, 400))
    render(<DictionaryPanel selection={{ word: 'Sentence', sentence: 'Sentence 2.', language: 'en' }} anchor={createAnchor()} onClose={vi.fn()} />)
    const panel = await screen.findByLabelText('Contextual dictionary')
    expect(panel).toHaveAttribute('data-placement', 'sheet')
    // main: style.bottom = 12 relative to the 844px layout viewport -> bottom edge at 832, behind the keyboard.
    expect(panelBottomEdge(panel)).toBeLessThanOrEqual(400)
  })

  it('repositions when only the visual viewport resizes (keyboard opens after the popover)', async () => {
    const visual = new FakeVisualViewport(1024, 800)
    setLayoutViewport(1024, 800, visual)
    render(<DictionaryPanel selection={{ word: 'Sentence', sentence: 'Sentence 2.', language: 'en' }} anchor={createAnchor(100)} onClose={vi.fn()} />)
    const panel = await screen.findByLabelText('Contextual dictionary')
    const before = panel.getAttribute('style')
    act(() => {
      visual.height = 450
      visual.dispatchEvent(new Event('resize'))
    })
    // main listens to window.resize only, so the panel keeps a 776px max-height in a 450px visible area.
    await waitFor(() => expect(panel.getAttribute('style')).not.toBe(before))
    expect(panelBottomEdge(panel)).toBeLessThanOrEqual(450)
  })
})

class FakeController implements MediaController {
  time = libraryItem.listening_progress.last_position_seconds
  status: MediaControllerStatus = 'ready'
  play = vi.fn(async () => undefined)
  pause = vi.fn()
  seek = vi.fn((seconds: number) => { this.time = seconds })
  getCurrentTime = vi.fn(() => this.time)
  getDuration = vi.fn(() => 3)
  setPlaybackRate = vi.fn((rate: number) => rate)
  getPlaybackRate = vi.fn(() => 1)
  getStatus = vi.fn(() => this.status)
  destroy = vi.fn()
}

describe('T1 repro: auto-follow programmatic scroll vs dictionary popover', () => {
  it('keeps a transcript-word popover open when playback auto-follows to the next sentence', async () => {
    // A real browser fires `scroll` on the transcript <ol> while scrollIntoView({behavior:'smooth'}) runs.
    Element.prototype.scrollIntoView = function scrollIntoView(this: Element) {
      this.closest('ol')?.dispatchEvent(new Event('scroll'))
    }
    const fake = new FakeController()
    const factory: ListeningControllerFactory = vi.fn().mockResolvedValue({ controller: fake, kind: 'audio', message: null })
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<ListeningWorkspace item={libraryItem} onBack={vi.fn()} controllerFactory={factory} />)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Play' })).toBeEnabled())

    // Open the popover on a word in the synchronized transcript (sentence 1, not the active row).
    const transcript = screen.getByRole('heading', { name: 'Synchronized transcript' }).closest('section')!
    const rows = within(transcript).getAllByRole('listitem')
    fireEvent.click(within(rows[0]).getByRole('button', { name: 'Look up Sentence' }))
    expect(await screen.findByLabelText('Contextual dictionary')).toBeInTheDocument()

    // Playback advances from sentence 2 to sentence 3 -> auto-follow scrolls the transcript.
    fake.time = 2.2
    await act(async () => { vi.advanceTimersByTime(250) })
    expect(screen.getByText(/CURRENT SENTENCE 03 \/ 03/)).toBeInTheDocument()

    // main: DictionaryPanel closes on ANY capture-phase scroll outside the panel.
    expect(screen.queryByLabelText('Contextual dictionary')).toBeInTheDocument()
  })
})

describe('R4: mobile sheet owns scrolling while open', () => {
  it('pauses auto-follow while the sheet is open and resumes on the next sentence after it closes', async () => {
    setLayoutViewport(390, 844, new FakeVisualViewport(390, 844))
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    const fake = new FakeController()
    const factory: ListeningControllerFactory = vi.fn().mockResolvedValue({ controller: fake, kind: 'audio', message: null })
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<ListeningWorkspace item={libraryItem} onBack={vi.fn()} controllerFactory={factory} />)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Play' })).toBeEnabled())
    const transcript = screen.getByRole('heading', { name: 'Synchronized transcript' }).closest('section')!
    fireEvent.click(within(within(transcript).getAllByRole('listitem')[0]).getByRole('button', { name: 'Look up Sentence' }))
    const panel = await screen.findByLabelText('Contextual dictionary')
    expect(panel).toHaveAttribute('data-placement', 'sheet')
    scrollIntoView.mockClear()
    const seeksBefore = fake.seek.mock.calls.length

    fake.time = 2.2
    await act(async () => { vi.advanceTimersByTime(250) })
    expect(screen.getByText(/CURRENT SENTENCE 03 \/ 03/)).toBeInTheDocument()
    expect(scrollIntoView).not.toHaveBeenCalled()
    // Playback state is untouched by the pause.
    expect(fake.seek).toHaveBeenCalledTimes(seeksBefore)

    // Closing does not add its own scroll jump; auto-follow resumes on the next sentence change.
    fireEvent.click(screen.getByRole('button', { name: 'Close dictionary' }))
    expect(screen.queryByLabelText('Contextual dictionary')).not.toBeInTheDocument()
    expect(scrollIntoView).not.toHaveBeenCalled()
    fake.time = 0.5
    await act(async () => { vi.advanceTimersByTime(250) })
    expect(screen.getByText(/CURRENT SENTENCE 01 \/ 03/)).toBeInTheDocument()
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
    expect(fake.seek).toHaveBeenCalledTimes(seeksBefore)
  })
})

describe('opening on a partly clipped word', () => {
  it('reveals the word minimally instead of closing immediately', async () => {
    const anchor = createAnchor(-20) // mostly above the viewport
    const rect = vi.mocked(anchor.getBoundingClientRect)
    anchor.scrollIntoView = vi.fn(() => {
      rect.mockReturnValue({ top: 12, right: 160, bottom: 36, left: 100, width: 60, height: 24, x: 100, y: 12, toJSON: () => ({}) })
    })
    const onClose = vi.fn()
    render(<DictionaryPanel selection={{ word: 'Sentence', sentence: 'Sentence 2.', language: 'en' }} anchor={anchor} onClose={onClose} />)
    expect(await screen.findByLabelText('Contextual dictionary')).toBeInTheDocument()
    expect(anchor.scrollIntoView).toHaveBeenCalledWith({ block: 'nearest', inline: 'nearest', behavior: 'instant' })
    expect(onClose).not.toHaveBeenCalled()
  })
})
