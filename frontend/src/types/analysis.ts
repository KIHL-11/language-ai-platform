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
  if (isPreview(lesson)) return analysisLabels.mock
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
