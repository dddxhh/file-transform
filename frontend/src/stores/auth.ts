import { defineStore } from 'pinia'
import { api } from '../api/client'

export interface UserInfo {
  id: string
  username: string
  role: string
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    user: null as UserInfo | null,
    csrfToken: localStorage.getItem('csrfToken') || '',
    ready: false,
  }),
  getters: {
    isAuthenticated: (state) => Boolean(state.user),
    isAdmin: (state) => state.user?.role === 'admin',
  },
  actions: {
    async login(username: string, password: string) {
      const { data } = await api.post('/auth/login', { username, password })
      this.user = data.user
      this.csrfToken = data.csrfToken
      localStorage.setItem('csrfToken', data.csrfToken)
      this.ready = true
    },
    async load() {
      try {
        const { data } = await api.get('/auth/me')
        this.user = data.user
        this.csrfToken = data.csrfToken
        localStorage.setItem('csrfToken', data.csrfToken)
      } catch {
        this.user = null
        this.csrfToken = ''
        localStorage.removeItem('csrfToken')
      } finally {
        this.ready = true
      }
    },
    async logout() {
      try {
        await api.post('/auth/logout')
      } finally {
        this.user = null
        this.csrfToken = ''
        localStorage.removeItem('csrfToken')
      }
    },
  },
})
