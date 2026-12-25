import { analysisLabels, fieldOf, real, translationOf, type Dimensions, type Dimension, type Language } from '../types/analysis'
import type { Retry } from './useAnalysis'

const names = { 'zh-CN': '中文', de: '德语', en: '英语', chunks: 'Chunks', keywords: 'Keywords', grammar: 'Grammar' }
const tones = {
  unconfigured: 'bg-slate-100 text-slate-700', pending: 'bg-blue-50 text-blue-900',
  real_success: 'bg-emerald-50 text-emerald-900', mock: 'bg-amber-50 text-amber-900',
  failed: 'bg-red-50 text-red-900',
}
export type Visibility = { chinese: boolean, parallel: boolean }
export function TranslationToggles({ other, visible, toggle }: {
  other: 'en' | 'de', visible: Visibility, toggle: (key: keyof Visibility) => void
}) {
  return <div role="group" aria-label="平行译文" className="flex flex-wrap gap-2">
    {(['chinese', 'parallel'] as const).map(key =>
      <button key={key} type="button" aria-pressed={visible[key]} onClick={() => toggle(key)}
        className="min-h-10 rounded border border-[#176b5b] px-3 text-sm text-[#176b5b] aria-pressed:bg-[#176b5b] aria-pressed:text-white">
        {key === 'chinese' ? '中文译文' : names[other] + '译文'}
      </button>)}
  </div>
}

export function Translations({ d, other, visible, legacy }: {
  d?: Dimensions, other: 'en' | 'de', visible: Visibility, legacy: string
}) {
  const langs: Language[] = []
  if (visible.chinese) langs.push('zh-CN')
  if (visible.parallel) langs.push(other)
  return <>{langs.map(lang => {
    const text = translationOf(d, lang, legacy)
    return text && <p key={lang} lang={lang} className="mt-2 border-l-2 border-[#87bbaa] pl-3 text-[#34413d]">{text}</p>
  })}</>
}

function EvidenceText({ text, item }: { text: string, item: Record<string, unknown> }) {
  // Python offsets count Unicode code points. JS string indices count UTF-16 units.
  const source = Array.from(text)
  const spans = item.evidence_spans ?? item.spans
  if (!Array.isArray(spans) || !spans.length) return null
  let cursor = 0
  const parts = []
  const quotes = item.evidence_texts
  if (Array.isArray(quotes) && quotes.length !== spans.length) return null
  for (const [index, span] of spans.entries()) {
    if (!span || !Number.isInteger(span.start) || !Number.isInteger(span.end) ||
      span.start < cursor || span.end <= span.start || span.end > source.length) return null
    const quote = source.slice(span.start, span.end).join('')
    if (Array.isArray(quotes) && quote !== quotes[index]) return null
    parts.push(source.slice(cursor, span.start).join(''),
      <mark className="bg-[#fbe6a0] text-[#18211f]" key={span.start}>{quote}</mark>)
    cursor = span.end
  }
  return <p className="mt-2 leading-6" aria-label="原文证据">{parts}{source.slice(cursor).join('')}</p>
}

function label(value: unknown) {
  return typeof value === 'string' ? value : ''
}

export function AnalysisPanel({ d, id, text, other, retry, showEvidence = true }: {
  d: Dimensions, id: number, text: string, other: 'en' | 'de', retry?: Retry, showEvidence?: boolean
}) {
  const fields: Dimension[] = ['zh-CN', other, 'chunks', 'keywords', 'grammar']
  return <div className="mt-5 space-y-4 wrap-anywhere">
    <div className="flex flex-wrap gap-2 text-xs" aria-live="polite">
      {fields.map(name => {
        const value = fieldOf(d, name)
        if (!value) return null
        const status = retry?.pending?.id === id && retry.pending.field === name ? 'pending' : value.status
        return <div key={name} className={'flex flex-wrap items-center gap-1 rounded px-2 py-1 ' + tones[status]}>
          <span>{names[name]} · {analysisLabels[status]}{value.meta.cached ? ' · 缓存' : ''}</span>
          {status === 'failed' && <span>{value.failure_reason}{value.meta.retry_after_sec ? ' · ' + value.meta.retry_after_sec + 's' : ''}</span>}
          {retry && (status === 'failed' || status === 'unconfigured') &&
            <button type="button" disabled={!!retry.pending} onClick={() => retry.retry(id, name)}
              aria-label={`重试${names[name]} · 第${id}句`} className="min-h-8 px-1 font-semibold underline disabled:opacity-50">重试</button>}
        </div>
      })}
    </div>
    {(['chunks', 'keywords', 'grammar'] as const).map(name => {
      const value = d[name]
      if (!real(value) && value.status !== 'mock') return null
      return <section key={name} className="border-t border-[#dfe7e3] pt-3">
        <h4 className="text-sm font-semibold text-[#176b5b]">{names[name]} · {value.status === 'mock' ? '模拟数据' : 'AI 分析'}</h4>
        {typeof value.data === 'string' && <p className="mt-2">{value.data}</p>}
        {Array.isArray(value.data) && (value.data.length ? <ul className="mt-2 space-y-3">
          {value.data.map((item, index) => <li key={index} className="rounded border border-[#dfe7e3] p-3 text-sm">
            <strong>{label(item.canonical_form ?? item.pattern ?? item.text ?? item.word)}</strong>
            <span className="ml-2">{label(item.meaning)}</span>
            {showEvidence && <EvidenceText text={text} item={item} />}
            {label(item.usage) && <p className="mt-1 text-[#536662]">{label(item.usage)}</p>}
            {label(item.example ?? item.ai_example) && <p className="mt-2"><strong>AI 例句</strong> · {label(item.example ?? item.ai_example)}</p>}
          </li>)}
        </ul> : <p className="mt-2 text-sm">本句没有适合的条目。</p>)}
      </section>
    })}
  </div>
}
