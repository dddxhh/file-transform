import axios from 'axios'

export const api = axios.create({
  baseURL: '/api/v1',
  withCredentials: true,
  timeout: 0,
})

api.interceptors.request.use((config) => {
  const csrf = localStorage.getItem('csrfToken')
  if (csrf) {
    config.headers = config.headers || {}
    config.headers['X-CSRF-Token'] = csrf
  }
  return config
})

export function apiError(error: any): string {
  const payload = error?.response?.data
  if (payload?.error?.message) return payload.error.message
  if (payload?.detail) return typeof payload.detail === 'string' ? payload.detail : JSON.stringify(payload.detail)
  return error?.message || '请求失败'
}

export function apiErrorCode(error: any): string | undefined {
  return error?.response?.data?.error?.code
}

export function apiErrorPayload(error: any): any {
  return error?.response?.data?.error
}

export function sse(path: string): EventSource {
  return new EventSource(`/api/v1${path}`, { withCredentials: true })
}
