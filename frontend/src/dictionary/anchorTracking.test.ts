import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  isAnchorVisible,
  observeScrollLifecycle,
  revealAnchorAboveSheet,
  SCROLL_SETTLE_FALLBACK_MS,
  SCROLL_SETTLE_SAFETY_MS,
} from './anchorTracking'

const viewport = { top: 0, left: 0, width: 1000, height: 800 }

function rect(top: number, left = 100, height = 24, width = 60): DOMRect {
  return { top, left, bottom: top + height, right: left + width, height, width, x: left, y: top, toJSON: () => ({}) }
}

afterEach(() => {
  document.body.innerHTML = ''
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('isAnchorVisible', () => {
  it('is clipped by scrolling ancestors and by the visible viewport', () => {
    const list = document.createElement('ol')
    list.style.overflowY = 'auto'
    const word = document.createElement('button')
    list.appendChild(word)
    document.body.appendChild(list)
    vi.spyOn(list, 'getBoundingClientRect').mockReturnValue(rect(100, 0, 300, 500))
    const wordRect = vi.spyOn(word, 'getBoundingClientRect')

    wordRect.mockReturnValue(rect(200))
    expect(isAnchorVisible(word, viewport)).toBe(true)
    wordRect.mockReturnValue(rect(395)) // only 5px inside the list
    expect(isAnchorVisible(word, viewport)).toBe(false)
    wordRect.mockReturnValue(rect(60)) // above the list, inside the viewport
    expect(isAnchorVisible(word, viewport)).toBe(false)
    wordRect.mockReturnValue(rect(200))
    expect(isAnchorVisible(word, { ...viewport, height: 150 })).toBe(false) // under the soft keyboard
  })
})

describe('observeScrollLifecycle', () => {
  it('settles on scrollend only after every scrolling container has ended', () => {
    const onScroll = vi.fn()
    const onSettled = vi.fn()
    const list = document.createElement('div')
    document.body.appendChild(list)
    const stop = observeScrollLifecycle({ ignore: () => false, onScroll, onSettled })
    list.dispatchEvent(new Event('scroll'))
    document.dispatchEvent(new Event('scroll'))
    list.dispatchEvent(new Event('scrollend'))
    expect(onSettled).not.toHaveBeenCalled()
    document.dispatchEvent(new Event('scrollend'))
    expect(onSettled).toHaveBeenCalledOnce()
    expect(onScroll).toHaveBeenCalledTimes(2)
    stop()
  })

  it('falls back to a quiet period when scrollend is unsupported', () => {
    vi.useFakeTimers()
    const descriptor = Object.getOwnPropertyDescriptor(window, 'onscrollend')
      ?? Object.getOwnPropertyDescriptor(Object.getPrototypeOf(window), 'onscrollend')
    // Simulate an engine without scrollend.
    const proto = Object.getPrototypeOf(window)
    const owner = Object.prototype.hasOwnProperty.call(window, 'onscrollend') ? window : proto
    delete (owner as unknown as Record<string, unknown>).onscrollend
    try {
      expect('onscrollend' in window).toBe(false)
      const onSettled = vi.fn()
      const stop = observeScrollLifecycle({ ignore: () => false, onScroll: vi.fn(), onSettled })
      document.dispatchEvent(new Event('scroll'))
      vi.advanceTimersByTime(SCROLL_SETTLE_FALLBACK_MS - 10)
      document.dispatchEvent(new Event('scroll'))
      vi.advanceTimersByTime(SCROLL_SETTLE_FALLBACK_MS - 10)
      expect(onSettled).not.toHaveBeenCalled()
      vi.advanceTimersByTime(20)
      expect(onSettled).toHaveBeenCalledOnce()
      stop()
    } finally {
      if (descriptor) Object.defineProperty(owner, 'onscrollend', descriptor)
    }
  })

  it('ignores scrolls the caller excludes (inside the popover)', () => {
    const inside = document.createElement('div')
    document.body.appendChild(inside)
    const onScroll = vi.fn()
    const stop = observeScrollLifecycle({ ignore: (target) => target === inside, onScroll, onSettled: vi.fn() })
    inside.dispatchEvent(new Event('scroll'))
    expect(onScroll).not.toHaveBeenCalled()
    stop()
  })
})

describe('revealAnchorAboveSheet (R4)', () => {
  function setup(wordTop: number) {
    const list = document.createElement('ol')
    list.style.overflowY = 'auto'
    const word = document.createElement('button')
    list.appendChild(word)
    document.body.appendChild(list)
    let scrollTop = 0
    Object.defineProperty(list, 'scrollHeight', { configurable: true, value: 3000 })
    Object.defineProperty(list, 'clientHeight', { configurable: true, value: 600 })
    Object.defineProperty(list, 'scrollTop', { configurable: true, get: () => scrollTop, set: (value: number) => { scrollTop = value } })
    list.scrollTo = ((options: ScrollToOptions) => { scrollTop = options.top ?? scrollTop }) as typeof list.scrollTo
    vi.spyOn(word, 'getBoundingClientRect').mockImplementation(() => rect(wordTop - scrollTop))
    const listRect = vi.spyOn(list, 'getBoundingClientRect').mockReturnValue(rect(0, 0, 844, 390))
    return { list, word, listRect, scrollTop: () => scrollTop }
  }
  const phone = { top: 0, left: 0, width: 390, height: 844 }

  it('does not scroll when the word is already visible above the sheet', () => {
    const { word, scrollTop } = setup(200)
    expect(revealAnchorAboveSheet(word, 500, phone)).toBe('visible')
    expect(scrollTop()).toBe(0)
  })

  it('scrolls the word container the minimum needed to show the word and one line of context', () => {
    const { word, scrollTop } = setup(600) // covered by a sheet starting at 500
    expect(revealAnchorAboveSheet(word, 500, phone)).toBe('scrolled')
    // word bottom 624 + 24 context -> must end at 492 (sheet top - 8): scroll by exactly 156
    expect(scrollTop()).toBe(156)
  })

  it('reveals the whole sentence when it fits above the sheet', () => {
    const { list, word, scrollTop } = setup(600)
    const sentence = document.createElement('span')
    list.appendChild(sentence)
    sentence.appendChild(word)
    vi.spyOn(sentence, 'getBoundingClientRect').mockImplementation(() => rect(570 - scrollTop(), 20, 84, 300))
    expect(revealAnchorAboveSheet(word, 500, phone, sentence)).toBe('scrolled')
    // sentence bottom 654 must end at 492: scroll by exactly 162 (word + sentence tail)
    expect(scrollTop()).toBe(162)
  })

  it('falls back to word plus one line when the sentence is taller than the free area', () => {
    const { list, word, scrollTop } = setup(600)
    const sentence = document.createElement('span')
    list.appendChild(sentence)
    sentence.appendChild(word)
    vi.spyOn(sentence, 'getBoundingClientRect').mockImplementation(() => rect(100 - scrollTop(), 20, 900, 300))
    expect(revealAnchorAboveSheet(word, 500, phone, sentence)).toBe('scrolled')
    expect(scrollTop()).toBe(156)
  })

  it('never scrolls the word above its own container; the page takes the rest', () => {
    // Container visible from y=228 (seen in mobile WebKit); the word must stay inside it.
    const { word, listRect, scrollTop } = setup(300)
    listRect.mockReturnValue(rect(228, 0, 498, 390))
    let pageTop = 0
    const page = document.documentElement
    Object.defineProperty(document, 'scrollingElement', { configurable: true, value: page })
    Object.defineProperty(page, 'scrollHeight', { configurable: true, value: 3000 })
    Object.defineProperty(page, 'clientHeight', { configurable: true, value: 844 })
    Object.defineProperty(page, 'scrollTop', { configurable: true, get: () => pageTop, set: (value: number) => { pageTop = value } })
    page.scrollTo = ((options: ScrollToOptions) => { pageTop = options.top ?? pageTop }) as typeof page.scrollTo
    const wordRect = vi.mocked(word.getBoundingClientRect)
    wordRect.mockImplementation(() => rect(300 - scrollTop() - pageTop))
    listRect.mockImplementation(() => rect(228 - pageTop, 0, 498, 390))
    try {
      // Sheet at 260: the word (300..324) must move up 96, but the list may only move it 48
      // before it would leave the list's top edge; the page scrolls the other 48.
      expect(revealAnchorAboveSheet(word, 260, phone)).toBe('scrolled')
      expect(scrollTop()).toBe(48)
      expect(pageTop).toBe(48)
      expect(300 - scrollTop() - pageTop + 24 + 24).toBeLessThanOrEqual(252)
      expect(300 - scrollTop() - pageTop - 24).toBeGreaterThanOrEqual(228 - pageTop)
    } finally {
      delete (page as unknown as Record<string, unknown>).scrollTop
      delete (page as unknown as Record<string, unknown>).scrollHeight
      delete (page as unknown as Record<string, unknown>).clientHeight
      delete (document as unknown as Record<string, unknown>).scrollingElement
    }
  })

  it('reports a fallback when the area above the sheet cannot hold the word', () => {
    const { word, scrollTop } = setup(100)
    expect(revealAnchorAboveSheet(word, 40, { ...phone, height: 200 })).toBe('fallback')
    expect(scrollTop()).toBe(0)
  })

  it('reports a fallback when the containers cannot scroll far enough', () => {
    const { list, word } = setup(600)
    Object.defineProperty(list, 'scrollHeight', { configurable: true, value: 650 }) // only 50px of scroll room
    expect(revealAnchorAboveSheet(word, 500, phone)).toBe('fallback')
  })
})

describe('observeScrollLifecycle safety net', () => {
  it('settles after the safety period when an engine never delivers scrollend', () => {
    vi.useFakeTimers()
    const onSettled = vi.fn()
    const stop = observeScrollLifecycle({ ignore: () => false, onScroll: vi.fn(), onSettled })
    document.dispatchEvent(new Event('scroll'))
    vi.advanceTimersByTime(SCROLL_SETTLE_SAFETY_MS - 1)
    expect(onSettled).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(onSettled).toHaveBeenCalledOnce()
    stop()
  })

  it('treats a viewport scrollend dispatched to window like one dispatched to document', () => {
    expect('onscrollend' in window).toBe(true)
    const onSettled = vi.fn()
    const stop = observeScrollLifecycle({ ignore: () => false, onScroll: vi.fn(), onSettled })
    document.dispatchEvent(new Event('scroll'))
    window.dispatchEvent(new Event('scrollend'))
    expect(onSettled).toHaveBeenCalledOnce()
    stop()
  })
})
