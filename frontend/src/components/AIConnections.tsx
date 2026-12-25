import { useEffect, useRef, useState } from 'react'
import { apiFetch } from '../auth/client'
import { API_BASE_URL } from '../api/apiBase'
import type { AISettings } from '../types/analysis'

const base = API_BASE_URL + '/api/v2/ai/'
const control = 'rounded border border-[#176b5b] px-3 py-2 text-sm text-[#176b5b] disabled:opacity-50'

async function request(data?: Record<string, unknown>) {
  const response = await apiFetch(base + (data ? 'connection' : 'capabilities'), {
    method: data ? 'POST' : 'GET', cache: 'no-store', redirect: 'error',
    headers: { 'Content-Type': 'application/json' },
    body: data ? JSON.stringify(data) : undefined,
  })
  if (!response.ok) throw new Error('Connection unavailable')
  return response.json()
}

// Capture once, before the cloud workspace re-mounts during session bootstrap.
function readReturn() {
  if (typeof location === 'undefined' || location.pathname !== '/ai-connect') return null
  const params = new URLSearchParams(location.search)
  history.replaceState(null, '', '/')
  return { action: 'finish', state: params.get('state'), code: params.get('code') }
}
let callback = readReturn()
let completion: Promise<AISettings> | undefined

export default function AIConnections({ cloud = false }: { cloud?: boolean }) {
  const [open, setOpen] = useState(Boolean(cloud && (callback || completion)))
  const [settings, setSettings] = useState<AISettings>()
  const [busy, setBusy] = useState(open)
  const [error, setError] = useState(false)
  const [consent, setConsent] = useState(false)
  const [provider, setProvider] = useState('gemini')
  const key = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!open) return
    let active = true
    if (callback && cloud) {
      completion = request(callback)
      callback = null
    }
    const pending = completion ?? request()
    pending.then(value => { if (active) setSettings(value) })
      .catch(() => { if (active) setError(true) })
      .finally(() => {
        if (completion === pending) completion = undefined
        if (active) setBusy(false)
      })
    return () => { active = false }
  }, [open, cloud])

  async function change(action: string, name?: string, secret?: string) {
    setBusy(true)
    setError(false)
    if (key.current) key.current.value = ''
    try {
      const result = await request({ action, provider: name, key: secret, consent, free_only: consent })
      if (action === 'start') {
        const url = new URL(result.url)
        if (url.origin !== 'https://openrouter.ai' || url.pathname !== '/auth') throw new Error()
        location.assign(url.href)
      } else {
        setSettings(result)
        setConsent(false)
      }
    } catch { setError(true) }
    finally { setBusy(false) }
  }

  return <section aria-label="AI 设置" className="mx-auto max-w-5xl px-5 pb-3 sm:px-8">
    <button className={control} disabled={busy} type="button" aria-expanded={open}
      onClick={() => {
        setBusy(!open)
        setError(false)
        setOpen(!open)
        setConsent(false)
        setSettings(undefined)
      }}>AI 设置</button>
    {open && <div className="mt-3 space-y-3 rounded border border-[#ccd6d1] bg-white p-4 text-sm">
      {busy && <p role="status">正在检查连接…</p>}
      {error && <p role="alert">操作未确认。请检查授权、免费账户限制和会话，再重新打开设置。</p>}
      {settings && <>
        <p role="status">{settings.enabled ? '已授权 · ' + settings.providers.join(' → ') : '未连接'}
          {settings.external_requests ? ' · 已允许外发原文' : ' · 未开启外发'}</p>
        <h2 className="font-semibold">{settings.mode === 'personal'
          ? '我的个人环境（Ollama / 本地免费 Key）' : '使用我自己的 AI 账号（Connect with OpenRouter / 自定义 Key）'}</h2>
        {settings.mode === 'personal' && <>
          <p>仅供本机 Owner。请先运行 Ollama 并准备 qwen2.5:7b。启用免费 Key 后，本地不可用时才会外发。</p>
          <button type="button" className={control} disabled={busy || settings.disabled_reason === 'mock_mode'}
            onClick={() => void change('connect', 'ollama')}>仅用本机 Ollama</button>
        </>}
        {!settings.external_allowed && <p>服务端已关闭外发，无法连接外部账号。</p>}
        {settings.external_allowed && <p>Gemini 和 Groq 仅接受已核验关闭计费的 Key 指纹。OpenRouter 仅允许免费路由。</p>}
        <label className="flex items-start gap-2"><input type="checkbox" checked={consent}
          disabled={!settings.external_allowed || busy} onChange={event => setConsent(event.target.checked)} />
          我确认只使用未开通计费的免费账号，同意将课程原文发给已连接的服务（含备用服务）。</label>
        {settings.mode === 'personal'
          ? <button className={control} type="button" disabled={!consent || busy} onClick={() => void change('connect', 'local_free_key')}>Ollama 优先 + 本地免费 Key</button>
          : <div className="flex flex-wrap gap-2">
            <button type="button" className={control} disabled={!consent || busy} onClick={() => void change('start')}>Connect with OpenRouter</button>
            <select aria-label="自定义 Key 服务" value={provider} disabled={busy} onChange={e => {
              setProvider(e.target.value)
              if (key.current) key.current.value = ''
            }}>
              <option value="gemini">Gemini</option><option value="groq">Groq</option><option value="openrouter">OpenRouter Free</option>
            </select>
            <input ref={key} type="password" autoComplete="off" disabled={!consent || busy} aria-label="自定义 Key"
              placeholder="自定义 Key" className="min-w-0 max-w-full rounded border p-2" />
            <button type="button" className={control} disabled={!consent || busy}
              onClick={() => void change('connect', provider, key.current?.value)}>连接我的 Key</button>
          </div>}
        <p>授权最长 30 分钟。断开会清除本次服务会话中的凭证，不删除本机环境变量，也不会撤销服务商账号上的 Key。</p>
      </>}
      <button type="button" className={control} disabled={busy} onClick={() => void change('disconnect')}>断开并清除本地凭证</button>
    </div>}
  </section>
}
