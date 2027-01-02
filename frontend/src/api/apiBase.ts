const DEVELOPMENT_API_BASE_URL = 'http://127.0.0.1:8000'

export function resolveApiBaseUrl(
  configuredUrl: string | undefined,
  isDevelopment: boolean,
): string {
  const baseUrl = configuredUrl ?? (
    isDevelopment ? DEVELOPMENT_API_BASE_URL : ''
  )
  return baseUrl.replace(/\/$/, '')
}

export const API_BASE_URL = resolveApiBaseUrl(
  import.meta.env.VITE_API_BASE_URL,
  import.meta.env.DEV,
)

/**
 * Where the Study Bank, Daily Review, AI chunks and Topic Speaking live.
 * `local` is the FastAPI backend, as for everything else. `invalid` never falls
 * back to it: two Study Banks would drift apart unnoticed.
 */
export type StudyApi =
  | { kind: 'local' }
  | { kind: 'worker'; origin: string }
  | { kind: 'invalid'; reason: string }

function isLoopback(url: URL): boolean {
  return url.hostname === 'localhost' || url.hostname === '[::1]' || /^127(\.\d{1,3}){3}$/.test(url.hostname)
}

/** localhost, 127.0.0.1 and [::1] on one port are the same server in practice. */
function serverOf(url: URL): string {
  return isLoopback(url) ? `${url.protocol}//loopback:${url.port}` : url.origin
}

export function resolveStudyApi(
  configuredUrl: string | undefined,
  localBaseUrl: string,
  pageUrl: string,
): StudyApi {
  const value = configuredUrl?.trim() ?? ''
  if (value === '') return { kind: 'local' }
  const invalid = (reason: string): StudyApi => ({ kind: 'invalid', reason })
  let url: URL
  try {
    url = new URL(value)
  } catch {
    return invalid('不是有效的网址。')
  }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') return invalid('只支持 https 地址。')
  if (/[\s\\@?#]/.test(value) || url.pathname !== '/') {
    return invalid('只能填写协议、域名和端口，不能包含路径、用户名、密码、查询或片段。')
  }
  if (url.protocol === 'http:' && !isLoopback(url)) return invalid('http 只允许用于本机地址，其他地址必须使用 https。')
  if (serverOf(url) === serverOf(new URL(localBaseUrl || '/', pageUrl))) {
    return invalid('不能与本地后端使用同一地址。')
  }
  return { kind: 'worker', origin: url.origin }
}

export function studyApi(): StudyApi {
  return resolveStudyApi(import.meta.env.VITE_STUDY_API_BASE_URL, API_BASE_URL, location.href)
}

/** True also for an invalid setting, so that local Study Bank writes stay off until it is fixed. */
export function isStudyWorkerConfigured(): boolean {
  return studyApi().kind !== 'local'
}
