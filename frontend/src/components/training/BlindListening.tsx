import { useState } from 'react'

import { AnalysisPanel, TranslationToggles, Translations } from '../AnalysisPanel'
import type { Dimensions } from '../../types/analysis'
import type { LessonSentence } from '../../types/lesson'
import SegmentPlayer from './SegmentPlayer'

interface BlindListeningProps {
  analysis?: Dimensions
  other?: 'de' | 'en'
  sentence: LessonSentence
  sentenceIndex: number
  sentenceCount: number
  audioUrl: string | null
  onNext: () => void
}

export default function BlindListening({
  sentence, analysis, other = 'de',
  sentenceIndex,
  sentenceCount,
  audioUrl,
  onNext,
}: BlindListeningProps) {
  const [revealedSentenceId, setRevealedSentenceId] = useState<number | null>(null)
  const [visible, setVisible] = useState({ chinese: true, parallel: false })
  const isRevealed = revealedSentenceId === sentence.id
  const isFinalSentence = sentenceIndex === sentenceCount - 1

  return (
    <section aria-labelledby="blind-listening-title">
      <div className="mb-5">
        <p className="text-sm tabular-nums text-[#66726e]">
          Sentence {sentenceIndex + 1} of {sentenceCount}
        </p>
        <h2 id="blind-listening-title" className="mt-1 text-2xl font-semibold text-[#18211f]">
          Listen before you read
        </h2>
      </div>

      <SegmentPlayer audioUrl={audioUrl} start={sentence.start} end={sentence.end} />

      <div className="mt-6 min-h-32 border border-[#c9d5d0] bg-white p-5 sm:p-6">
        {isRevealed ? (
          <div aria-live="polite">
            <p className="text-lg font-semibold leading-8 text-[#18211f]">
              {sentence.text}
            </p>
            <TranslationToggles other={other} visible={visible} toggle={key => setVisible(v => ({ ...v, [key]: !v[key] }))} />
            <Translations d={analysis} other={other} legacy={sentence.translation} visible={visible} />
            {analysis && <AnalysisPanel d={analysis} id={sentence.id} text={sentence.text} other={other} />}
          </div>
        ) : (
          <p className="text-sm leading-6 text-[#66726e]">
            The transcript stays hidden until you choose to reveal it.
          </p>
        )}
      </div>

      <div className="mt-5 flex flex-wrap justify-end gap-3">
        <button
          type="button"
          onClick={() => setRevealedSentenceId(isRevealed ? null : sentence.id)}
          className="h-10 border border-[#176b5b] bg-white px-4 text-sm font-semibold text-[#176b5b] hover:bg-[#edf5f2] focus:outline-none focus:ring-2 focus:ring-[#176b5b] focus:ring-offset-2 disabled:cursor-default disabled:border-[#c9d5d0] disabled:text-[#84908b]"
        >
          {isRevealed ? 'Hide again' : 'Reveal transcript'}
        </button>
        <button
          type="button"
          onClick={onNext}
          disabled={!isRevealed}
          className="h-10 bg-[#176b5b] px-5 text-sm font-semibold text-white hover:bg-[#115548] focus:outline-none focus:ring-2 focus:ring-[#176b5b] focus:ring-offset-2 disabled:cursor-not-allowed disabled:bg-[#9aaba5]"
        >
          {isFinalSentence ? 'Complete stage' : 'Next sentence'}
        </button>
      </div>
    </section>
  )
}
