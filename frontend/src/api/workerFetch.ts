import { apiFetch, cloudAuth } from '../auth/client'
import { readStudyToken, rejectStudyToken, studyTokenStatus } from '../session/studyWorkerToken'
import { API_BASE_URL, isStudyWorkerConfigured, studyApi } from './apiBase'

/** The message is shown to the learner. It never contains the token or a URL. */
export class StudyWorkerError extends Error {}

export const TOKEN_MISSING = '请先在页面顶部的“云端 Study Bank”中输入访问令牌。'
export const TOKEN_REJECTED = '访问令牌被拒绝。请在页面顶部的“云端 Study Bank”中重新输入。'
export const CLOUD_ACCOUNT_CONFLICT = '云端账号模式不能同时使用 VITE_STUDY_API_BASE_URL。请移除该设置后重新构建。'
export const LOCAL_WRITE_DISABLED = '已启用云端 Study Bank。此入口只能写入本机旧 Study Bank，因此已停用。'

export function configurationError(reason: string): string {
  return `VITE_STUDY_API_BASE_URL 设置有误：${reason}`
}

/**
 * Sends one request to the configured Study Worker, and to nothing else. The
 * token goes only to that exact origin, without cookies and without following
 * redirects. Responses are returned as they are, including 401, 409 and 503.
 */
export async function workerFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const api = studyApi()
  if (api.kind === 'invalid') throw new StudyWorkerError(configurationError(api.reason))
  if (api.kind === 'local') throw new StudyWorkerError('未启用云端 Study Bank。')
  if (cloudAuth.getSnapshot().status !== 'personal') throw new StudyWorkerError(CLOUD_ACCOUNT_CONFLICT)
  let url: URL | null
  try {
    url = new URL(input)
  } catch {
    url = null
  }
  // Not `url.origin`: that also matches `blob:` URLs, and ignores user info.
  if (url === null || !url.href.startsWith(`${api.origin}/`)) {
    throw new StudyWorkerError('请求目标不是已配置的云端 Study Bank，已拒绝发送。')
  }
  const token = readStudyToken(api.origin)
  if (token === null) {
    throw new StudyWorkerError(studyTokenStatus(api.origin) === 'rejected' ? TOKEN_REJECTED : TOKEN_MISSING)
  }
  const headers = new Headers(init.headers)
  headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(url.href, {
    ...init, headers, mode: 'cors', credentials: 'omit', redirect: 'error', cache: 'no-store',
  })
  if (response.status === 401) rejectStudyToken(api.origin, token)
  return response
}

/** For the modules that move to the Worker: the same path on whichever backend is configured. */
export function studyFetch(path: string, init?: RequestInit): Promise<Response> {
  const api = studyApi()
  if (api.kind === 'local') return apiFetch(`${API_BASE_URL}${path}`, init)
  return workerFetch(api.kind === 'worker' ? `${api.origin}${path}` : path, init)
}

/** Keeps the D1 Study Bank the only one that is written to, whatever the UI offers. */
export function assertLocalStudyWriteAllowed(): void {
  if (isStudyWorkerConfigured()) throw new StudyWorkerError(LOCAL_WRITE_DISABLED)
}

/** Explains setup problems of the Worker, and keeps the page's own message for everything else. */
export function studyErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof StudyWorkerError) return error.message
  const api = studyApi()
  return api.kind === 'worker' && studyTokenStatus(api.origin) === 'rejected' ? TOKEN_REJECTED : fallback
}
