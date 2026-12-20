import type { Lesson } from '../types/lesson'

import type { AIEnvelope } from '../types/analysis'

export function syntheticEnvelope(data: AIEnvelope['data']): AIEnvelope {
  return {
    status: 'real_success', data, failure_reason: null, error_message: null,
    meta: {
      provider: 'synthetic-fixture', model: 'test', prompt_version: '2.1', latency_ms: 10,
      cached: false, retry_after_sec: null, analyzed_at: '2026-10-17T08:00:00Z', request_id: 'sample',
    },
  }
}

export const personalLesson: Lesson = {
  id: 'personal-lesson',
  title: 'Daily lesson',
  source_url: 'https://www.youtube.com/watch?v=personal',
  source_language: 'en',
  target_language: 'zh-CN',
  level: 'B2',
  audio_url: '/media/personal.mp3',
  source: 'subtitles',
  sentences: [1, 2, 3].map((id) => ({
    id,
    text: `Sentence ${id}.`,
    translation: `句子 ${id}。`,
    start: id - 1,
    end: id,
    keywords: [],
    chunks: [],
    grammar: '',
    training: {
      blind_listening: true,
      dictation: true,
      shadowing: true,
      retell: true,
    },
    ai_status: 'ok',
  })),
  analysis: Object.fromEntries([1, 2, 3].map(id => [id, {
    translations: { 'zh-CN': syntheticEnvelope(`句子 ${id}。`), de: syntheticEnvelope(`Satz ${id}.`) },
    chunks: syntheticEnvelope([]), keywords: syntheticEnvelope([]), grammar: syntheticEnvelope('Fixture grammar'),
  }])),
  training_plan: {
    active_recall: { enabled: true, count: 5 },
    blind_listening: { enabled: true },
    comprehension: { enabled: true },
    mini_dictation: { enabled: true },
    shadowing: { enabled: true },
    retell: { enabled: true },
    live_dialogue: { enabled: true },
  },
  training_order: [
    'active_recall',
    'blind_listening',
    'comprehension',
    'mini_dictation',
    'shadowing',
    'retell',
    'live_dialogue',
  ],
  ai: { provider: 'synthetic-fixture', status: 'complete' },
}
