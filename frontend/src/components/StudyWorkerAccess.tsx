import { useRef, useState, useSyncExternalStore } from 'react'
import type { FormEvent, ReactNode } from 'react'

import { studyApi } from '../api/apiBase'
import { CLOUD_ACCOUNT_CONFLICT, TOKEN_MISSING, TOKEN_REJECTED, configurationError } from '../api/workerFetch'
import { cloudAuth } from '../auth/client'
import { clearStudyToken, saveStudyToken, studyTokenStatus, subscribeStudyToken } from '../session/studyWorkerToken'

const control = 'rounded border border-[#176b5b] px-3 py-2 text-sm text-[#176b5b]'

function useTokenStatus(origin: string) {
  return useSyncExternalStore(subscribeStudyToken, () => studyTokenStatus(origin))
}

/** Token entry for the Study Worker. Renders nothing unless a Worker is configured. */
export default function StudyWorkerAccess() {
  const api = studyApi()
  const auth = useSyncExternalStore(cloudAuth.subscribe, cloudAuth.getSnapshot)
  if (api.kind === 'local') return null
  const problem = api.kind === 'invalid' ? configurationError(api.reason)
    : auth.status === 'personal' ? null : CLOUD_ACCOUNT_CONFLICT
  return <section aria-label="云端 Study Bank" className="mx-auto max-w-5xl px-5 pb-3 text-sm sm:px-8">
    {api.kind === 'invalid' || problem !== null
      ? <p role="alert" className="text-[#8f1d14]">{problem}</p>
      : <TokenForm origin={api.origin} />}
  </section>
}

function TokenForm({ origin }: { origin: string }) {
  const status = useTokenStatus(origin)
  const [error, setError] = useState<string | null>(null)
  // Uncontrolled, so the token never becomes React state.
  const input = useRef<HTMLInputElement>(null)

  function save(event: FormEvent) {
    event.preventDefault()
    const field = input.current
    if (!field) return
    const result = saveStudyToken(origin, field.value)
    field.value = ''
    setError(result === 'saved' ? null : result === 'invalid'
      ? '令牌为空或包含不支持的字符，请重新输入。'
      : '浏览器禁止使用会话存储，无法保存令牌。')
    if (result !== 'saved') field.focus()
  }

  return <form onSubmit={save} autoComplete="off" className="flex flex-wrap items-center gap-2">
    <label htmlFor="study-worker-token" className="font-semibold">云端 Study Bank 访问令牌</label>
    <input ref={input} id="study-worker-token" type="password" autoComplete="off" spellCheck={false}
      data-1p-ignore="true" data-lpignore="true" aria-describedby="study-worker-token-status"
      className="min-w-0 max-w-full rounded border border-[#aebcb6] p-2" />
    <button type="submit" className={control}>保存令牌</button>
    <button type="button" disabled={status !== 'ready'} className={`${control} disabled:opacity-50`}
      onClick={() => { clearStudyToken(origin); setError(null); input.current?.focus() }}>清除令牌</button>
    <p id="study-worker-token-status" role={error !== null || status === 'rejected' ? 'alert' : 'status'}
      className={error !== null || status === 'rejected' ? 'text-[#8f1d14]' : 'text-[#66726e]'}>
      {error ?? (status === 'ready' ? '已保存到本标签页，关闭标签页后失效。'
        : status === 'rejected' ? '访问令牌被拒绝，请重新输入。' : '尚未输入令牌，云端功能暂不可用。')}
    </p>
  </form>
}

interface GateProps {
  children: ReactNode
  /** For pages that were opened from another one and have no entry in the navigation. */
  onBack?: () => void
}

/** Shows pages that need the Worker only once a request could succeed. */
export function StudyWorkerGate({ children, onBack }: GateProps) {
  const api = studyApi()
  if (api.kind === 'local') return children
  if (api.kind === 'invalid') return <Blocked message={configurationError(api.reason)} onBack={onBack} />
  return <TokenGate origin={api.origin} onBack={onBack}>{children}</TokenGate>
}

function TokenGate({ origin, children, onBack }: GateProps & { origin: string }) {
  const status = useTokenStatus(origin)
  if (status === 'ready') return children
  return <Blocked message={status === 'rejected' ? TOKEN_REJECTED : TOKEN_MISSING} onBack={onBack} />
}

function Blocked({ message, onBack }: { message: string; onBack?: () => void }) {
  return <main className="mx-auto max-w-5xl px-5 py-10 sm:px-8">
    {onBack && <button type="button" onClick={onBack}>← Back</button>}
    <p role="status" className="mt-4 border-y border-[#ccd6d1] bg-white p-6">{message}</p>
  </main>
}

/** One line about old local data. Renders nothing unless a Worker is configured. */
export function LocalStudyDataNotice({ children }: { children: ReactNode }) {
  if (studyApi().kind === 'local') return null
  return <p role="note" className="mt-4 border-l-2 border-[#8a5b00] pl-3 text-sm text-[#8a5b00]">{children}</p>
}
