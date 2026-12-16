import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useReducer,
  useRef,
  useState,
  type SyntheticEvent,
} from 'react'
import { createPortal } from 'react-dom'

import { lookupDictionary, PronunciationSynthesisError, synthesizePronunciation } from '../api/dictionary'
import {
  getContextualWordStatus,
  saveContextualWord,
  updateStudyItem,
} from '../api/studyBank'
import { isAnchorVisible, observeScrollLifecycle, revealAnchorAboveSheet } from '../dictionary/anchorTracking'
import {
  calculateDictionaryPopoverPosition,
  currentVisibleViewport,
  type DictionaryPopoverPosition,
} from '../dictionary/popoverPosition'
import type { DictionaryLookup, DictionaryPronunciation, DictionarySelection } from '../types/dictionary'
import type { StudyItem } from '../types/studyBank'


interface DictionaryPanelProps {
  selection: DictionarySelection
  anchor: HTMLElement
  onClose: () => void
  onStudyItemSaved?: (item: StudyItem) => void
  /** Reports 'sheet' while the mobile bottom sheet is shown, so the host can pause auto-scrolling. */
  onPlacementChange?: (placement: DictionaryPopoverPosition['placement']) => void
}

type SaveState = 'checking' | 'unsaved' | 'saving' | 'saved' | 'previously-saved' |
  'archived' | 'status-error' | 'save-error' | 'restoring' | 'restore-error'

function contextualSelection(selection: DictionarySelection): selection is DictionarySelection & {
  libraryItemId: string
  sentenceId: number
  learnerId: string
} {
  return Boolean(selection.libraryItemId && selection.sentenceId && selection.learnerId)
}

function Explanation({ value }: { value: DictionaryLookup['explanations']['monolingual'] }) {
  if (value.status === 'unavailable' || !value.value) {
    return <p className="text-sm text-[#66726e]">This source does not provide this explanation.</p>
  }
  return <>
    <p className="text-sm leading-5">{value.value}</p>
    <p className="mt-1 text-[11px] text-[#66726e]">{value.kind === 'dictionary_translation' ? 'Dictionary translation' : 'Dictionary definition'} · {value.source}</p>
  </>
}

// Resize events arrive continuously while rotating or dragging; act once they stop.
const RESIZE_SETTLE_MS = 150

const SCROLL_KEYS = new Set(['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '])

function samePosition(a: DictionaryPopoverPosition, b: DictionaryPopoverPosition) {
  if (a.placement !== b.placement) return false
  const keys = new Set([...Object.keys(a.style), ...Object.keys(b.style)]) as Set<keyof typeof a.style>
  for (const key of keys) {
    if (a.style[key] !== b.style[key]) return false
  }
  return true
}

function SentenceWithWord({ sentence, word }: { sentence: string; word: string }) {
  const index = sentence.indexOf(word)
  if (index < 0) return <>{sentence}</>
  return <>{sentence.slice(0, index)}<mark className="bg-[#e2eee9] font-semibold">{word}</mark>{sentence.slice(index + word.length)}</>
}

function levelLabels(language: 'en' | 'de') {
  return language === 'de'
    ? ['01 Deutsch → Deutsch', '02 Deutsch → English', '03 Deutsch → 中文']
    : ['01 English → English', '02 English → Deutsch', '03 English → 中文']
}

function DictionaryPanelContent({ selection, anchor, onClose, onStudyItemSaved, onPlacementChange }: DictionaryPanelProps) {
  const [entry, setEntry] = useState<DictionaryLookup | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [playing, setPlaying] = useState<string | null>(null)
  const [pronunciationError, setPronunciationError] = useState<string | null>(null)
  const [moreLoading, setMoreLoading] = useState(false)
  const [moreLoaded, setMoreLoaded] = useState(false)
  const [moreError, setMoreError] = useState<string | null>(null)
  const [saveState, setSaveState] = useState<SaveState>('checking')
  const [studyItem, setStudyItem] = useState<StudyItem | null>(null)
  const [position, setPosition] = useState<DictionaryPopoverPosition>(() =>
    calculateDictionaryPopoverPosition(
      anchor.getBoundingClientRect(), 0, window.innerWidth, window.innerHeight, currentVisibleViewport(),
    ))
  const [anchorHidden, setAnchorHidden] = useState(false)
  const [contextFallback, setContextFallback] = useState(false)
  // Scroll state shared by the tracking effect and the sheet reveal.
  const scrollingRef = useRef(false)
  const userScrolledRef = useRef(false)
  // True while the viewport is being resized (rotation, keyboard, window drag): like scrolling,
  // an out-of-view word only hides the popover until the geometry has settled.
  const resizingRef = useRef(false)
  const hiddenRef = useRef(false)
  const focusInsideBeforeHideRef = useRef(false)
  const [layoutVersion, bumpLayoutVersion] = useReducer((value: number) => value + 1, 0)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const moreControllerRef = useRef<AbortController | null>(null)
  const panelRef = useRef<HTMLElement | null>(null)
  const closeRef = useRef<HTMLButtonElement | null>(null)
  const headingId = useId()

  const closeAndRestoreFocus = useCallback(() => {
    onClose()
    if (anchor.isConnected) anchor.focus({ preventScroll: true })
  }, [anchor, onClose])

  useEffect(() => {
    const controller = new AbortController()
    void lookupDictionary(selection, controller.signal).then(setEntry).catch((reason) => {
      if ((reason as { name?: string }).name !== 'AbortError') setError('Dictionary lookup failed. Listening is still available.')
    })
    return () => controller.abort()
  }, [selection])

  const loadSaveStatus = useCallback((signal?: AbortSignal) => {
    if (!contextualSelection(selection)) return
    void getContextualWordStatus(
      selection.libraryItemId,
      selection.learnerId,
      selection.sentenceId,
      selection.word,
      signal,
    ).then((result) => {
      setStudyItem(result.item)
      setSaveState(result.status === 'saved' ? 'previously-saved' : result.status)
    }).catch((reason) => {
      if ((reason as { name?: string }).name !== 'AbortError') setSaveState('status-error')
    })
  }, [selection])

  function retrySaveStatus() {
    setSaveState('checking')
    loadSaveStatus()
  }

  useEffect(() => {
    if (!entry || !['found', 'ambiguous'].includes(entry.status) || !contextualSelection(selection)) return
    const controller = new AbortController()
    loadSaveStatus(controller.signal)
    return () => controller.abort()
  }, [entry, loadSaveStatus, selection])

  useEffect(() => {
    closeRef.current?.focus({ preventScroll: true })
    return () => {
      const moreController = moreControllerRef.current
      moreControllerRef.current = null
      moreController?.abort()
      audioRef.current?.pause()
      audioRef.current = null
    }
  }, [])

  // Anchor tracking: the popover follows its word through scrolling (user or programmatic,
  // e.g. Listening auto-follow), resizes and visual-viewport changes. While a scroll is in
  // progress and the word is out of view the popover is hidden; once scrolling settles
  // (scrollend, or a short fallback where unsupported) it closes if the word is still out of view.
  useLayoutEffect(() => {
    let frame: number | null = null
    let opening = true
    const update = () => {
      frame = null
      if (!anchor.isConnected) {
        onClose()
        return
      }
      const visible = currentVisibleViewport()
      let anchorVisible = isAnchorVisible(anchor, visible)
      if (opening && !anchorVisible) {
        // A word tapped while partly clipped (edge of the transcript list): reveal it minimally
        // instead of treating it as "scrolled out of view".
        anchor.scrollIntoView?.({ block: 'nearest', inline: 'nearest', behavior: 'instant' })
        anchorVisible = isAnchorVisible(anchor, visible)
      }
      opening = false
      if (!anchorVisible && !scrollingRef.current && !resizingRef.current) {
        closeAndRestoreFocus()
        return
      }
      if (!anchorVisible && !hiddenRef.current) {
        // visibility:hidden drops focus to <body> in Chromium/Firefox; remember to restore it.
        focusInsideBeforeHideRef.current = Boolean(panelRef.current?.contains(document.activeElement))
      }
      hiddenRef.current = !anchorVisible
      setAnchorHidden(!anchorVisible)
      const next = calculateDictionaryPopoverPosition(
        anchor.getBoundingClientRect(),
        panelRef.current?.scrollHeight ?? 0,
        window.innerWidth,
        window.innerHeight,
        visible,
      )
      setPosition((previous) => samePosition(previous, next) ? previous : next)
      if (next.placement === 'sheet' && !scrollingRef.current && !resizingRef.current && !userScrolledRef.current) {
        bumpLayoutVersion()
      }
    }
    const schedule = () => {
      if (frame !== null) return
      if (typeof window.requestAnimationFrame !== 'function') update()
      else frame = window.requestAnimationFrame(update)
    }
    // A new viewport geometry (rotation, soft keyboard, window resize) re-enables the sheet reveal.
    let resizeTimer: number | undefined
    const viewportChanged = () => {
      userScrolledRef.current = false
      resizingRef.current = true
      schedule()
      window.clearTimeout(resizeTimer)
      resizeTimer = window.setTimeout(() => {
        resizingRef.current = false
        update()
      }, RESIZE_SETTLE_MS)
    }
    // User-initiated scrolling takes priority: after it, the sheet never scrolls the page on its own.
    const userScrolled = (event: Event) => {
      if (event.target instanceof Node && panelRef.current?.contains(event.target)) return
      if (event instanceof KeyboardEvent && !SCROLL_KEYS.has(event.key)) return
      userScrolledRef.current = true
    }
    update()
    window.addEventListener('resize', viewportChanged)
    const visualViewport = window.visualViewport
    visualViewport?.addEventListener('resize', viewportChanged)
    document.addEventListener('wheel', userScrolled, { capture: true, passive: true })
    document.addEventListener('touchmove', userScrolled, { capture: true, passive: true })
    document.addEventListener('keydown', userScrolled, { capture: true })
    visualViewport?.addEventListener('scroll', schedule)
    const stopScrollObservation = observeScrollLifecycle({
      ignore: (target) => target instanceof Node && Boolean(panelRef.current?.contains(target)),
      onScroll: () => {
        scrollingRef.current = true
        schedule()
      },
      onSettled: () => {
        scrollingRef.current = false
        if (frame !== null) window.cancelAnimationFrame?.(frame)
        update()
      },
    })
    const resizeObserver = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(schedule)
    if (panelRef.current) resizeObserver?.observe(panelRef.current)
    resizeObserver?.observe(anchor)
    // Detects anchor removal and layout shifts from re-renders; coalesced to one update per frame.
    const mutationObserver = new MutationObserver(schedule)
    mutationObserver.observe(document.body, { childList: true, subtree: true })
    return () => {
      if (frame !== null) window.cancelAnimationFrame?.(frame)
      window.clearTimeout(resizeTimer)
      resizingRef.current = false
      window.removeEventListener('resize', viewportChanged)
      visualViewport?.removeEventListener('resize', viewportChanged)
      document.removeEventListener('wheel', userScrolled, { capture: true })
      document.removeEventListener('touchmove', userScrolled, { capture: true })
      document.removeEventListener('keydown', userScrolled, { capture: true })
      visualViewport?.removeEventListener('scroll', schedule)
      stopScrollObservation()
      resizeObserver?.disconnect()
      mutationObserver.disconnect()
    }
  }, [anchor, onClose, closeAndRestoreFocus])

  // When the popover reappears after its word scrolled back into view, give focus back to it if
  // it was inside before hiding and the browser moved it to <body> meanwhile (T6-F1).
  useLayoutEffect(() => {
    if (anchorHidden || !focusInsideBeforeHideRef.current) return
    focusInsideBeforeHideRef.current = false
    const active = document.activeElement
    if (!active || active === document.body) closeRef.current?.focus({ preventScroll: true })
  }, [anchorHidden])

  useLayoutEffect(() => {
    onPlacementChange?.(position.placement)
  }, [onPlacementChange, position.placement])

  // Mobile sheet: after every committed layout (content loaded, keyboard, rotation), make sure the
  // tapped word is visible above the sheet with the smallest scroll; no-op when already visible,
  // while any scroll is in progress, or after the user has scrolled.
  useLayoutEffect(() => {
    const panel = panelRef.current
    if (position.placement !== 'sheet' || !panel || !anchor.isConnected) {
      setContextFallback(false)
      return
    }
    if (scrollingRef.current || resizingRef.current || userScrolledRef.current) return
    // The word's sentence is its ClickableText container.
    const result = revealAnchorAboveSheet(
      anchor, panel.getBoundingClientRect().top, currentVisibleViewport(), anchor.parentElement,
    )
    setContextFallback(result === 'fallback')
  }, [anchor, position, layoutVersion])

  useEffect(() => {
    const closeFromKeyboard = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      closeAndRestoreFocus()
    }
    const closeFromOutside = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Node)) return
      if (panelRef.current?.contains(target) || anchor.contains(target)) return
      closeAndRestoreFocus()
    }
    document.addEventListener('keydown', closeFromKeyboard)
    document.addEventListener('pointerdown', closeFromOutside)
    return () => {
      document.removeEventListener('keydown', closeFromKeyboard)
      document.removeEventListener('pointerdown', closeFromOutside)
    }
  }, [anchor, closeAndRestoreFocus])

  async function play(pronunciation: DictionaryPronunciation) {
    if (!entry) return
    setPronunciationError(null)
    setPlaying(pronunciation.accent)
    try {
      const audioUrl = pronunciation.tts_fallback
        ? (await synthesizePronunciation(
            entry.lemma ?? entry.surface_form,
            pronunciation.accent as 'en-US' | 'en-GB' | 'de-DE',
          )).audioUrl
        : pronunciation.audio_url
      if (!audioUrl) throw new Error('No audio source')
      audioRef.current?.pause()
      const audio = new Audio(audioUrl)
      audioRef.current = audio
      audio.addEventListener('ended', () => setPlaying(null), { once: true })
      audio.addEventListener('error', () => {
        setPlaying(null)
        setPronunciationError(pronunciation.tts_fallback
          ? 'The synthesized pronunciation could not be played in this browser.'
          : 'The dictionary recording could not be played. Try another pronunciation source.')
      }, { once: true })
      await audio.play()
    } catch (error) {
      setPlaying(null)
      if (!pronunciation.tts_fallback) {
        setPronunciationError('The dictionary recording could not be played. Try another pronunciation source.')
      } else if (error instanceof PronunciationSynthesisError) {
        const messages: Record<string, string> = {
          tts_upstream_rejected: 'The pronunciation service rejected the request. Try again later.',
          tts_upstream_unavailable: 'The pronunciation service is unreachable. Check your connection and try again.',
          tts_upstream_timeout: 'The pronunciation service timed out. Try again.',
          tts_no_audio: 'The pronunciation service returned no audio. Try another pronunciation.',
          tts_upstream_error: 'The pronunciation service returned an unexpected response. Try again later.',
          tts_api_unreachable: 'The local pronunciation API is unreachable. Check that Language AI is running.',
          tts_invalid_response: 'The local pronunciation API returned an invalid response.',
        }
        setPronunciationError(messages[error.code] ?? 'Pronunciation synthesis failed. Try again later.')
      } else {
        setPronunciationError('The synthesized pronunciation could not be played in this browser.')
      }
    }
  }

  async function saveWord() {
    if (!contextualSelection(selection) || saveState === 'saving') return
    setSaveState('saving')
    try {
      const result = await saveContextualWord(
        selection.libraryItemId,
        selection.learnerId,
        selection.sentenceId,
        selection.word,
      )
      setStudyItem(result.item)
      if (!result.item.active) {
        setSaveState('archived')
      } else {
        setSaveState('saved')
        onStudyItemSaved?.(result.item)
      }
    } catch {
      setSaveState('save-error')
    }
  }

  async function restoreWord() {
    if (!contextualSelection(selection) || !studyItem || saveState === 'restoring') return
    setSaveState('restoring')
    try {
      const restored = await updateStudyItem(selection.learnerId, studyItem.id, {
        active: true,
        ...(studyItem.revision ? { expected_revision: studyItem.revision } : {}),
      })
      setStudyItem(restored)
      setSaveState('saved')
      onStudyItemSaved?.(restored)
    } catch {
      setSaveState('restore-error')
    }
  }

  function loadInflectionsWhenOpened(event: SyntheticEvent<HTMLDetailsElement>) {
    if (!event.currentTarget.open) {
      const controller = moreControllerRef.current
      moreControllerRef.current = null
      controller?.abort()
      setMoreLoading(false)
      return
    }
    if (!entry || moreLoaded || moreLoading) return
    const controller = new AbortController()
    moreControllerRef.current?.abort()
    moreControllerRef.current = controller
    setMoreLoading(true)
    setMoreError(null)
    void lookupDictionary(selection, controller.signal, true).then((detailedEntry) => {
      setEntry(detailedEntry)
      setMoreLoaded(true)
    }).catch((reason) => {
      if ((reason as { name?: string }).name !== 'AbortError') {
        setMoreError('Inflections are unavailable. Other dictionary details remain available.')
      }
    }).finally(() => {
      if (moreControllerRef.current === controller) {
        moreControllerRef.current = null
        setMoreLoading(false)
      }
    })
  }

  const labels = levelLabels(selection.language)
  return <aside
    ref={panelRef}
    role="dialog"
    aria-modal="false"
    aria-labelledby={headingId}
    aria-label="Contextual dictionary"
    data-placement={position.placement}
    data-anchor-hidden={anchorHidden ? 'true' : undefined}
    data-context-fallback={contextFallback ? 'true' : undefined}
    style={anchorHidden ? { ...position.style, visibility: 'hidden' } : position.style}
    className="z-[100] overflow-y-auto rounded-xl border border-[#8fa69d] bg-white p-4 shadow-[0_16px_48px_rgba(23,33,31,0.22)]"
  >
    <div className="flex items-start justify-between gap-3">
      <div className="min-w-0">
        <p className="text-[10px] font-semibold tracking-wider text-[#66726e]">DICTIONARY · {selection.language === 'de' ? 'GERMAN' : 'ENGLISH'}</p>
        <h2 id={headingId} className="mt-1 truncate text-xl font-semibold">{entry?.lemma ?? selection.word}</h2>
        {entry && <p className="mt-0.5 text-xs text-[#596560]">{entry.part_of_speech ?? 'Part of speech unavailable'}{entry.lemma && entry.lemma !== entry.surface_form ? ` · ${entry.surface_form}` : ''}</p>}
      </div>
      <button ref={closeRef} type="button" onClick={closeAndRestoreFocus} aria-label="Close dictionary" className="h-8 shrink-0 rounded-md border border-[#aebcb6] px-2 text-xs">Close</button>
    </div>

    {contextFallback && <p aria-label="Source sentence" className="mt-2 rounded-md bg-[#f2f6f4] px-3 py-2 text-sm leading-5">
      <SentenceWithWord sentence={selection.sentence} word={selection.word} />
    </p>}

    {!entry && !error && <p role="status" className="mt-3 text-sm">Looking up {selection.word}…</p>}
    {error && <p role="alert" className="mt-3 text-sm text-[#8f1d14]">{error}</p>}
    {entry?.status === 'not_configured' && <p role="status" className="mt-3 text-sm">Local dictionary data is not installed.</p>}
    {entry?.status === 'not_found' && <p role="status" className="mt-3 text-sm">No dictionary entry was found for “{selection.word}”.</p>}

    {entry && (entry.status === 'found' || entry.status === 'ambiguous') && <>
      {entry.status === 'ambiguous' && <p className="mt-3 rounded-md bg-[#fff8e8] px-3 py-2 text-xs">Ambiguous lookup. The first source sense is shown.</p>}
      <div className="mt-3 flex flex-wrap gap-1.5" aria-label="Pronunciation">
        {entry.pronunciations.filter((value) => value.audio_available).map((value, index) => <button
          key={`${value.accent}-${index}`}
          type="button"
          disabled={playing !== null}
          onClick={() => void play(value)}
          className="min-h-8 rounded-md border border-[#176b5b] px-2 text-xs disabled:border-[#9aaba5]"
        >{playing === value.accent ? 'Playing…' : `🔊 ${value.accent}`}{value.ipa ? ` ${value.ipa}` : ''} <span className="sr-only">{value.tts_fallback ? 'TTS' : 'dictionary recording'}</span></button>)}
        {entry.pronunciations.every((value) => !value.audio_available) && <span className="text-xs text-[#66726e]">Pronunciation unavailable</span>}
      </div>
      {pronunciationError && <p role="alert" className="mt-2 text-xs text-[#8f1d14]">{pronunciationError}</p>}

      {contextualSelection(selection) && <div className="mt-3 border-t border-[#dfe7e3] pt-3" aria-live="polite">
        {saveState === 'checking' && <p role="status" className="text-xs text-[#66726e]">Checking saved status…</p>}
        {saveState === 'unsaved' && <button type="button" onClick={() => void saveWord()} className="h-9 rounded-md bg-[#176b5b] px-3 text-sm font-semibold text-white">Save Word</button>}
        {saveState === 'saving' && <button type="button" disabled className="h-9 rounded-md bg-[#9aaba5] px-3 text-sm font-semibold text-white">Saving…</button>}
        {saveState === 'saved' && <p className="text-sm font-semibold text-[#176b5b]">Saved</p>}
        {saveState === 'previously-saved' && <p className="text-sm font-semibold text-[#176b5b]">Previously Saved</p>}
        {saveState === 'archived' && <div className="flex flex-wrap items-center gap-2"><span className="text-sm">Previously saved · Archived</span><button type="button" onClick={() => void restoreWord()} className="h-8 rounded-md border border-[#176b5b] px-2 text-xs font-semibold">Restore</button></div>}
        {saveState === 'restoring' && <button type="button" disabled className="h-8 rounded-md border border-[#9aaba5] px-2 text-xs">Restoring…</button>}
        {saveState === 'status-error' && <div><p role="alert" className="text-xs text-[#8f1d14]">Saved status unavailable.</p><button type="button" onClick={retrySaveStatus} className="mt-1 text-xs font-semibold text-[#176b5b]">Retry status</button></div>}
        {saveState === 'save-error' && <div><p role="alert" className="text-xs text-[#8f1d14]">Save Failed</p><button type="button" onClick={() => void saveWord()} className="mt-1 text-xs font-semibold text-[#176b5b]">Retry</button></div>}
        {saveState === 'restore-error' && <div><p role="alert" className="text-xs text-[#8f1d14]">Restore failed.</p><button type="button" onClick={() => void restoreWord()} className="mt-1 text-xs font-semibold text-[#176b5b]">Retry Restore</button></div>}
      </div>}

      <div className="mt-3 space-y-1">
        <details open className="border-t border-[#dfe7e3] py-2"><summary className="cursor-pointer text-sm font-semibold">{labels[0]}</summary><div className="mt-1.5"><Explanation value={entry.explanations.monolingual} /></div></details>
        <details className="border-t border-[#dfe7e3] py-2"><summary className="cursor-pointer text-sm font-semibold">{labels[1]}</summary><div className="mt-1.5"><Explanation value={entry.explanations.cross_language} /></div></details>
        <details className="border-t border-[#dfe7e3] py-2"><summary className="cursor-pointer text-sm font-semibold">{labels[2]}</summary><div className="mt-1.5"><Explanation value={entry.explanations.chinese} /></div></details>
      </div>

      <details className="border-t border-[#dfe7e3] py-2" onToggle={loadInflectionsWhenOpened}>
        <summary className="cursor-pointer text-sm font-semibold">More</summary>
        <div className="mt-2 space-y-3 text-sm">
          <div><p className="text-[10px] font-semibold tracking-wider text-[#66726e]">SOURCE CONTEXT</p><p className="mt-1">{entry.context.source_sentence}</p></div>
          {entry.examples.length > 0 && <div><h3 className="font-semibold">Examples</h3><p className="mt-1">{entry.examples[0]}</p></div>}
          {moreLoading && <p role="status" className="text-xs text-[#66726e]">Loading inflections…</p>}
          {moreError && <p role="status" className="text-xs text-[#8f1d14]">{moreError}</p>}
          {entry.inflections.length > 0 && <div><h3 className="font-semibold">Inflections</h3><p className="mt-1">{entry.inflections.join(' · ')}</p></div>}
          {moreLoaded && entry.inflections.length === 0 && <p className="text-xs text-[#66726e]">
            {entry.inflections_message ?? 'Inflections unavailable from this source.'}
          </p>}
          {entry.alternate_senses.length > 0 && <div><h3 className="font-semibold">Alternative meanings</h3><ul className="mt-1 list-disc space-y-1 pl-5">{entry.alternate_senses.map((sense, index) => <li key={`${index}-${sense.definition}`}>{sense.definition}</li>)}</ul></div>}
          {entry.source_attribution.map((source) => <p key={source.source_url} className="text-xs text-[#66726e]">Source: <a href={source.source_url} target="_blank" rel="noreferrer" className="underline">{source.source}</a> · {source.license}</p>)}
        </div>
      </details>
    </>}
  </aside>
}

export default function DictionaryPanel(props: DictionaryPanelProps) {
  const { selection } = props
  return createPortal(
    <DictionaryPanelContent
      key={`${selection.language}:${selection.libraryItemId ?? ''}:${selection.sentenceId ?? ''}:${selection.word}:${selection.sentence}`}
      {...props}
    />,
    document.body,
  )
}
