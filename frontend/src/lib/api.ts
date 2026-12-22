const rawEnvUrl = (import.meta.env.VITE_API_URL as string | undefined)?.trim().replace(/\/+$/, '')
const normalizedApiUrl = rawEnvUrl
  ? /^https?:\/\//i.test(rawEnvUrl)
    ? rawEnvUrl
    : `https://${rawEnvUrl}`
  : ''
const API_BASE = normalizedApiUrl ? `${normalizedApiUrl}/api/v1` : '/api/v1'

export function getToken(): string | null {
  return localStorage.getItem('datamend_token')
}

export function setTokens(access: string, refresh?: string) {
  localStorage.setItem('datamend_token', access)
  if (refresh) localStorage.setItem('datamend_refresh', refresh)
}

export function clearTokens() {
  localStorage.removeItem('datamend_token')
  localStorage.removeItem('datamend_refresh')
}

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

export async function apiRequest<T = any>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const token = getToken()
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string> | undefined),
  }
  if (token) headers.Authorization = `Bearer ${token}`
  if (!(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json'
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers })

  if (res.status === 401 && !path.startsWith('/auth/login')) {
    clearTokens()
    window.dispatchEvent(new Event('datamend:unauthorized'))
    throw new ApiError('Session expired. Please sign in again.', 401)
  }

  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try {
      const data = await res.json()
      msg = data.detail || data.message || msg
    } catch {
      // ignore non-json
    }
    throw new ApiError(msg, res.status)
  }

  if (res.status === 204) return undefined as T
  return res.json()
}

export async function downloadFile(path: string, filename: string, init?: RequestInit) {
  const token = getToken()
  const headers: Record<string, string> = {
    ...(init?.headers as Record<string, string> | undefined),
  }
  if (token) headers.Authorization = `Bearer ${token}`
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers })
  if (!res.ok) {
    let msg = 'Download failed'
    try {
      const j = await res.json()
      msg = j.detail || msg
    } catch {
      // ignore
    }
    throw new Error(msg)
  }
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
