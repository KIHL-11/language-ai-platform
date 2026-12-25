import { TranslationToggles } from '../components/AnalysisPanel'
import { useAnalysis } from '../components/useAnalysis'
import { isPreview, summary } from '../types/analysis'
import { useCallback, useState } from 'react'

import SentenceCard from '../components/SentenceCard'
import TrainingFlow from '../components/TrainingFlow'
import { API_BASE_URL } from '../api/apiBase'
import { getDevStageOverride } from '../training/devStageJump'
import { createTrainingState } from '../training/trainingMachine'
import type { TrainingSessionState } from '../training/trainingMachine'
import type { Lesson } from '../types/lesson'
import TrainingSession from './TrainingSession'

interface LessonViewerProps {
  lesson: Lesson
  libraryItemId?: string
  saveAction?: React.ReactNode
  onLessonChange?: (lesson: Lesson) => void
  initialIsTraining?: boolean
  initialTrainingState?: TrainingSessionState
  onSessionChange?: (
    isTraining: boolean,
    state: TrainingSessionState,
  ) => void
}

export default function LessonViewer({
  lesson: initialLesson, libraryItemId, onLessonChange, saveAction,
  initialIsTraining = false,
  initialTrainingState,
  onSessionChange,
}: LessonViewerProps) {
  const work = useAnalysis(initialLesson, libraryItemId, onLessonChange)
  const lesson = work.lesson
  const other = lesson.source_language === 'de' ? 'en' : 'de'
  const [visible, setVisible] = useState({ chinese: true, parallel: false })
  const devStageOverride = getDevStageOverride(
    window.location.search,
    import.meta.env.DEV,
  )
  const [isTraining, setIsTraining] = useState(
    () => initialIsTraining || devStageOverride !== null,
  )
  const [trainingState, setTrainingState] = useState(
    initialTrainingState ?? createTrainingState(lesson.training_order),
  )
  const audioUrl = lesson.audio_url
    ? `${API_BASE_URL}${lesson.audio_url}`
    : null

  const handleStateChange = useCallback((state: TrainingSessionState) => {
    setTrainingState(state)
    onSessionChange?.(true, state)
  }, [onSessionChange])

  function handleExit() {
    setIsTraining(false)
    onSessionChange?.(false, trainingState)
  }

  function handleStart() {
    setIsTraining(true)
    onSessionChange?.(true, trainingState)
  }

  if (isTraining) {
    return (
      <TrainingSession
        lesson={lesson}
        audioUrl={audioUrl}
        initialState={trainingState}
        onStateChange={handleStateChange}
        onExit={handleExit}
      />
    )
  }

  return (
    <article className="mt-10 border-t border-[#aebcb6] pt-8">
      <header className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
        <div className="min-w-0">
          <p className="text-sm text-[#66726e]">Generated lesson</p>
          <h2 className="mt-2 max-w-3xl text-2xl font-semibold leading-tight text-[#18211f] sm:text-3xl">
            {lesson.title}
          </h2>
        </div>

        <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4 lg:shrink-0">
          <div>
            <dt className="text-xs text-[#66726e]">Source</dt>
            <dd className="mt-1 text-sm font-semibold text-[#293430]">
              {lesson.source_language}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-[#66726e]">Target</dt>
            <dd className="mt-1 text-sm font-semibold text-[#293430]">
              {lesson.target_language}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-[#66726e]">Level</dt>
            <dd className="mt-1 text-sm font-semibold text-[#293430]">
              {lesson.level}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-[#66726e]">AI status</dt>
            <dd className="mt-1">
              <span className={`inline-flex px-2 py-1 text-xs font-semibold bg-[#eff3f2] text-[#24352f]`}>
                {summary(lesson)}
              </span>
            </dd>
          </div>
        </dl>
      </header>

      {saveAction && <div className="mt-5">{saveAction}</div>}
      {lesson.source === 'subtitles' && !audioUrl && (
        <p role="status" className="mt-5 border-l-4 border-[#b7791f] pl-3 text-sm text-[#293430]">
          The transcript is available for practice. Lesson and segment playback and
          reference-audio shadowing require a lesson with audio.
        </p>
      )}
      {audioUrl && (
        <section className="mt-8 border-y border-[#c9d5d0] bg-white px-5 py-5 sm:px-6" aria-labelledby="lesson-audio-title">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
            <h3 id="lesson-audio-title" className="shrink-0 text-sm font-semibold text-[#293430]">
              Lesson audio
            </h3>
            <audio className="h-10 w-full" controls preload="metadata" src={audioUrl}>
              Your browser does not support audio playback.
            </audio>
          </div>
        </section>
      )}

      <section className="mt-10" aria-labelledby="training-flow-title">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-4">
          <h3 id="training-flow-title" className="text-lg font-semibold text-[#18211f]">
            Training flow
          </h3>
          <div className="flex items-center gap-4">
            <span className="text-sm text-[#66726e]">
              {lesson.training_order.length} stages
            </span>
            <button
              type="button"
              onClick={handleStart}
              className="h-10 bg-[#176b5b] px-5 text-sm font-semibold text-white hover:bg-[#115548] focus:outline-none focus:ring-2 focus:ring-[#176b5b] focus:ring-offset-2"
            >
              Start Training
            </button>
          </div>
        </div>
        <TrainingFlow stages={lesson.training_order} />
      </section>

      <section className="mt-12" aria-labelledby="sentence-list-title">
        <div className="mb-5 flex items-baseline justify-between gap-4">
          <h3 id="sentence-list-title" className="text-xl font-semibold text-[#18211f]">
            Sentence study
          </h3>
          <span className="text-sm tabular-nums text-[#66726e]">
            {lesson.sentences.length} sentences
          </span>
        </div>

        <TranslationToggles other={other} visible={visible} toggle={key => setVisible(v => ({ ...v, [key]: !v[key] }))} />
        {work.error && <p role="alert" className="mt-3 text-red-800">{work.error}</p>}
        <div className="mt-4 space-y-5">
          {lesson.sentences.map((sentence) => (
            <SentenceCard other={other} visible={visible} retry={isPreview(lesson) ? undefined : work} key={sentence.id} sentence={sentence} analysis={lesson.analysis?.[sentence.id]} />
          ))}
        </div>
      </section>
    </article>
  )
}
