import { useEffect, useRef, useState } from 'react'
import { apiFetch } from '../auth/client'
import { API_BASE_URL } from '../api/apiBase'
import { createPersonalSession } from '../session/personalSession'
import { fieldOf, isPreview, type Dimension } from '../types/analysis'
import type { Lesson } from '../types/lesson'

export interface Retry {
  pending: { id: number, field: Dimension } | null
  retry: (id: number, field: Dimension) => void
  error: string | null
}

export function useAnalysis(initial: Lesson, libraryItemId?: string, onChange?: (lesson: Lesson) => void) {
  const [lesson, setLesson] = useState(initial)
  const [pending, setPending] = useState<Retry['pending']>(null)
  const [error, setError] = useState<string | null>(null)
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])

  async function retry(id: number, field: Dimension) {
    const d = lesson.analysis?.[id]
    const before = d && fieldOf(d, field)
    if (active.current || isPreview(lesson) || !before || !['failed', 'unconfigured'].includes(before.status)) return
    const request = new AbortController()
    active.current = request
    setPending({ id, field })
    setError(null)
    try {
      const { analysis: _analysis, ...snapshot } = lesson
      const response = await apiFetch(API_BASE_URL + '/api/v2/ai/retry', {
        signal: request.signal, method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...(libraryItemId ? { library_item_id: libraryItemId } : { lesson: snapshot }),
          lesson_id: lesson.id, sentence_id: id, dimension: field, request_id: before.meta.request_id,
        }),
      })
      if (!response.ok) {
        setError(response.status === 422 ? '请先在 AI 设置中连接服务，或检查课程来源。' : '重试未完成，请重新打开课程后再试。')
        return
      }
      const next = createPersonalSession(await response.json()).lesson
      const updated = next.analysis?.[id]
      if (next.id !== lesson.id || !updated || !fieldOf(updated, field) || isPreview(next)
        || next.sentences.length !== lesson.sentences.length || next.sentences.some((s, i) =>
          s.id !== lesson.sentences[i].id || s.text !== lesson.sentences[i].text)) throw new Error()
      if (request.signal.aborted) return
      setLesson(next)
      onChange?.(next)
    } catch { setError('重试未完成，已保留原有分析。') }
    finally { active.current = null; setPending(null) }
  }
  return { lesson, retry, pending, error }
}
