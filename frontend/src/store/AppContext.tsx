import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { ApiError, apiRequest, clearTokens, getToken, setTokens } from '@/lib/api'
import type { Dataset, NotificationItem, User } from '@/lib/types'

interface ToastMessage {
  id: string
  title: string
  description?: string
  type: 'info' | 'success' | 'warning' | 'error'
}

interface AppContextValue {
  user: User | null
  authLoading: boolean
  login: (email: string, password: string) => Promise<void>
  register: (fullName: string, email: string, password: string) => Promise<void>
  logout: () => void
  theme: 'light' | 'dark'
  toggleTheme: () => void
  datasets: Dataset[]
  activeDatasetId: string | null
  activeDataset: Dataset | null
  setActiveDatasetId: (id: string | null) => void
  refreshDatasets: () => Promise<void>
  notifications: NotificationItem[]
  unreadCount: number
  refreshNotifications: () => Promise<void>
  markAllNotificationsRead: () => Promise<void>
  toast: (title: string, description?: string, type?: ToastMessage['type']) => void
}

const AppContext = createContext<AppContextValue | null>(null)

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [authLoading, setAuthLoading] = useState(true)
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    const saved = localStorage.getItem('datamend_theme')
    if (saved === 'dark' || saved === 'light') return saved
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  })
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [activeDatasetId, setActiveDatasetIdState] = useState<string | null>(
    () => localStorage.getItem('datamend_active_dataset'),
  )
  const [notifications, setNotifications] = useState<NotificationItem[]>([])
  const [unreadCount, setUnreadCount] = useState(0)
  const [toasts, setToasts] = useState<ToastMessage[]>([])

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark')
    localStorage.setItem('datamend_theme', theme)
  }, [theme])

  const toast = useCallback(
    (title: string, description?: string, type: ToastMessage['type'] = 'info') => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
      setToasts((prev) => [...prev.slice(-3), { id, title, description, type }])
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id))
      }, 4200)
    },
    [],
  )

  const setActiveDatasetId = useCallback((id: string | null) => {
    setActiveDatasetIdState(id)
    if (id) localStorage.setItem('datamend_active_dataset', id)
    else localStorage.removeItem('datamend_active_dataset')
  }, [])

  const refreshDatasets = useCallback(async () => {
    if (!getToken()) return
    try {
      const res = await apiRequest<{ datasets: Dataset[] }>('/datasets')
      setDatasets(res.datasets)
      setActiveDatasetIdState((prev) => {
        if (prev && res.datasets.some((d) => d.id === prev)) return prev
        const first = res.datasets[0]?.id ?? null
        if (first) localStorage.setItem('datamend_active_dataset', first)
        return first
      })
    } catch {
      // ignore transient
    }
  }, [])

  const refreshNotifications = useCallback(async () => {
    if (!getToken()) return
    try {
      const res = await apiRequest<{ unread_count: number; notifications: NotificationItem[] }>(
        '/admin/notifications',
      )
      setNotifications(res.notifications)
      setUnreadCount(res.unread_count)
    } catch {
      // ignore
    }
  }, [])

  const markAllNotificationsRead = useCallback(async () => {
    try {
      await apiRequest('/admin/notifications/read-all', { method: 'POST' })
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })))
      setUnreadCount(0)
    } catch {
      // ignore
    }
  }, [])

  useEffect(() => {
    const onUnauthorized = () => {
      setUser(null)
      setDatasets([])
    }
    window.addEventListener('datamend:unauthorized', onUnauthorized)
    return () => window.removeEventListener('datamend:unauthorized', onUnauthorized)
  }, [])

  useEffect(() => {
    const init = async () => {
      if (!getToken()) {
        setAuthLoading(false)
        return
      }
      try {
        const me = await apiRequest<User>('/auth/me')
        setUser(me)
        await Promise.all([refreshDatasets(), refreshNotifications()])
      } catch (err) {
        // Only wipe session on actual 401 unauthorized — never on transient 429/5xx errors
        if (err instanceof ApiError && err.status === 401) {
          clearTokens()
          setUser(null)
        }
      } finally {
        setAuthLoading(false)
      }
    }
    init()
  }, [refreshDatasets, refreshNotifications])

  const login = async (email: string, password: string) => {
    const res = await apiRequest<{ access_token: string; refresh_token: string; user: User }>(
      '/auth/login',
      { method: 'POST', body: JSON.stringify({ email, password }) },
    )
    setTokens(res.access_token, res.refresh_token)
    setUser(res.user)
    await Promise.all([refreshDatasets(), refreshNotifications()])
    toast('Welcome back', `Signed in as ${res.user.full_name}`, 'success')
  }

  const register = async (fullName: string, email: string, password: string) => {
    const res = await apiRequest<{ access_token: string; refresh_token: string; user: User }>(
      '/auth/register',
      { method: 'POST', body: JSON.stringify({ full_name: fullName, email, password }) },
    )
    setTokens(res.access_token, res.refresh_token)
    setUser(res.user)
    await Promise.all([refreshDatasets(), refreshNotifications()])
    toast('Account created', `Welcome to DataMend, ${res.user.full_name}!`, 'success')
  }

  const logout = () => {
    clearTokens()
    setUser(null)
    setDatasets([])
    setNotifications([])
    setUnreadCount(0)
    toast('Signed out', undefined, 'info')
  }

  const toggleTheme = () => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))
  const activeDataset = datasets.find((d) => d.id === activeDatasetId) ?? null

  return (
    <AppContext.Provider
      value={{
        user,
        authLoading,
        login,
        register,
        logout,
        theme,
        toggleTheme,
        datasets,
        activeDatasetId,
        activeDataset,
        setActiveDatasetId,
        refreshDatasets,
        notifications,
        unreadCount,
        refreshNotifications,
        markAllNotificationsRead,
        toast,
      }}
    >
      {children}
      {/* Toast Stack */}
      <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 w-80 pointer-events-none no-print">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`pointer-events-auto rounded-lg border p-3 shadow-lg backdrop-blur-md transition-all text-sm ${
              t.type === 'error'
                ? 'bg-rose-50/95 dark:bg-rose-950/90 border-rose-500/30 text-rose-900 dark:text-rose-100'
                : t.type === 'success'
                  ? 'bg-emerald-50/95 dark:bg-emerald-950/90 border-emerald-500/30 text-emerald-900 dark:text-emerald-100'
                  : t.type === 'warning'
                    ? 'bg-amber-50/95 dark:bg-amber-950/90 border-amber-500/30 text-amber-900 dark:text-amber-100'
                    : 'bg-card/95 border-border text-foreground'
            }`}
          >
            <div className="font-medium">{t.title}</div>
            {t.description && <div className="text-xs opacity-80 mt-0.5">{t.description}</div>}
          </div>
        ))}
      </div>
    </AppContext.Provider>
  )
}

export function useApp() {
  const ctx = useContext(AppContext)
  if (!ctx) throw new Error('useApp must be used inside AppProvider')
  return ctx
}
