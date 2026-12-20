import type { Lesson } from './lesson'

export const analysisLabels = {
  unconfigured: '尚未配置 AI',
  pending: '正在分析',
  real_success: '真实分析已完成',
  mock: '模拟数据 · 仅供演示，不能入库',
  failed: '分析失败',
}

export type AIStatus = keyof typeof analysisLabels

export interface AIEnvelope {
  status: AIStatus
  data: string | Record<string, unknown>[] | null
  failure_reason: string | null
  error_message: string | null
  meta: {
    provider: string | null
    model: string | null
    prompt_version: string
    latency_ms: number
    cached: boolean
    retry_after_sec: number | null
    analyzed_at: string | null
    request_id: string
  }
}

export interface Dimensions {
  translations: Partial<Record<'de' | 'en' | 'zh-CN', AIEnvelope>>
  chunks: AIEnvelope
  keywords: AIEnvelope
  grammar: AIEnvelope
}

export type AISettings = {
  enabled: boolean
  external_requests: boolean
  external_allowed: boolean
  providers: string[]
  credential_scope: 'owner_scope'
  quota_scope: 'owner_scope'
  disabled_reason: string | null
  batch_size: number
  tasks: ['translation', 'language_intelligence']
} & (
  | {mode: 'personal', connection_options: ['ollama', 'local_free_key']}
  | {mode: 'user_connected', connection_options: ['openrouter_pkce', 'byok']}
)

export function dimensionEntries(d: Dimensions) {
  return Object.entries({...d.translations, Chunks: d.chunks, Keywords: d.keywords, Grammar: d.grammar})
}

export function isPreview(lesson: Lesson) {
  return lesson.ai.provider.toLowerCase().startsWith('mock') ||
    Object.values(lesson.analysis ?? {}).some(d =>
      dimensionEntries(d).some(([,v]) => v.status === 'mock'))
}

export function summary(lesson: Lesson) {
  if (isPreview(lesson)) return lesson.analysis ? analysisLabels.mock : '历史分析 · 来源未经验证 · ' + analysisLabels.mock
  if (!lesson.analysis) return lesson.ai.provider === 'none' && lesson.ai.status === 'failed'
    ? '仅有原文 · 无 AI 分析' : '历史分析 · 来源未经验证'
  const states = lesson.sentences.flatMap(s => {
    const dims = lesson.analysis?.[s.id]
    return dims ? dimensionEntries(dims).map(([,v]) => v.status) : ['failed' as const]
  })
  if (!states.length) return analysisLabels.unconfigured
  if (new Set(states).size === 1) return analysisLabels[states[0]]
  return '已完成 ' + states.filter(s => s === 'real_success').length + '/' + states.length + ' 项分析'
}

export type Language = 'zh-CN' | 'en' | 'de'
export type Dimension = Language | 'chunks' | 'keywords' | 'grammar'

export function fieldOf(d: Dimensions, name: Dimension) {
  return name === 'chunks' || name === 'keywords' || name === 'grammar' ? d[name] : d.translations[name]
}

export function real(e?: AIEnvelope) {
  return e?.status === 'real_success' && !!e.meta.provider && !e.meta.provider.toLowerCase().startsWith('mock')
    && !!e.meta.model && !!e.meta.analyzed_at && !!e.meta.request_id && e.data != null
}

export function verifiedLesson(lesson: Lesson) {
  const other = lesson.source_language === 'de' ? 'en' : 'de'
  return lesson.ai.status === 'complete' && lesson.ai.provider !== 'none' && !isPreview(lesson) && lesson.sentences.length > 0 &&
    lesson.sentences.every(s => {
      const d = lesson.analysis?.[s.id]
      return d && real(d.translations['zh-CN']) && real(d.translations[other]) &&
        real(d.chunks) && real(d.keywords) && real(d.grammar)
    })
}

export function canSaveLesson(lesson: Lesson) {
  if (verifiedLesson(lesson)) return true
  return lesson.ai.provider === 'none' && lesson.ai.status === 'failed' && lesson.sentences.length > 0 &&
    lesson.sentences.every(s => {
      const d = lesson.analysis?.[s.id]
      return d && dimensionEntries(d).every(([, v]) => ['unconfigured', 'failed'].includes(v.status) && v.data == null)
        && s.ai_status === 'failed' && !s.translation && !s.chunks.length && !s.keywords.length && !s.grammar
    })
}

export function translationOf(d: Dimensions | undefined, lang: Language, legacy = '') {
  if (!d) return lang === 'zh-CN' ? legacy : ''
  const item = d.translations[lang]
  return item && (real(item) || item.status === 'mock') && typeof item.data === 'string' ? item.data : ''
}
