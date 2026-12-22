import React, { useEffect, useState } from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import {
  BarChart3,
  Bell,
  BookOpen,
  Database,
  FileText,
  LayoutDashboard,
  LayoutGrid,
  LogOut,
  Menu,
  Moon,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  Sun,
  TerminalSquare,
  TrendingUp,
  Wand2,
  X,
} from 'lucide-react'
import { useApp } from '@/store/AppContext'
import { apiRequest } from '@/lib/api'
import { Badge, Select } from '@/components/ui'

const NAV_ITEMS = [
  { to: '/', label: 'Overview', icon: LayoutDashboard },
  { to: '/data-sources', label: 'Data Sources', icon: Database },
  { to: '/data-preparation', label: 'Data Preparation', icon: Wand2 },
  { to: '/data-quality', label: 'Data Quality', icon: ShieldCheck },
  { to: '/data-analysis', label: 'Data Analysis', icon: TrendingUp },
  { to: '/visualizations', label: 'Visualization Studio', icon: BarChart3 },
  { to: '/dashboards', label: 'Dashboards', icon: LayoutGrid },
  { to: '/sql', label: 'SQL Workspace', icon: TerminalSquare },
  { to: '/reports', label: 'Reports', icon: FileText },
  { to: '/catalog', label: 'Data Catalog', icon: BookOpen },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export function AppShell({ children }: { children: React.ReactNode }) {
  const {
    user,
    logout,
    theme,
    toggleTheme,
    datasets,
    activeDatasetId,
    setActiveDatasetId,
    notifications,
    unreadCount,
    markAllNotificationsRead,
  } = useApp()
  const navigate = useNavigate()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [notifOpen, setNotifOpen] = useState(false)
  const [searchQ, setSearchQ] = useState('')
  const [searchResults, setSearchResults] = useState<any[]>([])
  const [searchOpen, setSearchOpen] = useState(false)

  useEffect(() => {
    if (!searchQ.trim()) {
      setSearchResults([])
      return
    }
    const timer = setTimeout(async () => {
      try {
        const res = await apiRequest<{ results: any[] }>(`/catalog/search?q=${encodeURIComponent(searchQ)}`)
        setSearchResults(res.results)
      } catch {
        setSearchResults([])
      }
    }, 250)
    return () => clearTimeout(timer)
  }, [searchQ])

  const SidebarContent = (
    <div className="flex flex-col h-full bg-card border-r border-border w-60 select-none">
      <div className="h-14 px-4 flex items-center gap-2.5 border-b border-border/70">
        <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-blue-600 to-indigo-600 flex items-center justify-center shadow-sm">
          <Sparkles className="h-4 w-4 text-white" />
        </div>
        <div>
          <div className="font-bold text-sm leading-none tracking-tight">DataMend</div>
          <div className="text-[10px] text-muted-foreground mt-0.5">Analytics &amp; Quality Studio</div>
        </div>
      </div>

      <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-0.5">
        {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === '/'}
            onClick={() => setMobileOpen(false)}
            className={({ isActive }) =>
              `flex items-center gap-2.5 px-3 py-2 rounded-lg text-[13px] font-medium transition-colors ${
                isActive
                  ? 'bg-primary/10 text-primary'
                  : 'text-muted-foreground hover:bg-accent hover:text-foreground'
              }`
            }
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span className="truncate">{label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="p-3 border-t border-border/70">
        <div className="flex items-center gap-2.5 px-2 py-1.5 rounded-lg bg-muted/50">
          <div className="h-8 w-8 rounded-full bg-primary/15 text-primary flex items-center justify-center text-xs font-bold shrink-0">
            {user?.full_name?.slice(0, 2).toUpperCase() || 'DM'}
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-xs font-semibold truncate">{user?.full_name}</div>
            <div className="text-[10px] text-muted-foreground truncate capitalize">{user?.role}</div>
          </div>
          <button
            onClick={logout}
            className="p-1.5 rounded-md text-muted-foreground hover:text-rose-500 hover:bg-accent"
            title="Sign out"
          >
            <LogOut className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  )

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:block shrink-0">{SidebarContent}</aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/50" onClick={() => setMobileOpen(false)} />
          <div className="relative z-10 flex">{SidebarContent}</div>
        </div>
      )}

      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* Topbar */}
        <header className="h-14 border-b border-border bg-card/85 backdrop-blur px-4 flex items-center justify-between gap-3 shrink-0 z-20">
          <div className="flex items-center gap-3 flex-1 min-w-0">
            <button
              className="lg:hidden p-1.5 rounded-md hover:bg-accent"
              onClick={() => setMobileOpen(!mobileOpen)}
              aria-label="Toggle menu"
            >
              {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>

            {/* Global search */}
            <div className="relative w-full max-w-xs hidden sm:block">
              <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
              <input
                value={searchQ}
                onChange={(e) => {
                  setSearchQ(e.target.value)
                  setSearchOpen(true)
                }}
                onFocus={() => setSearchOpen(true)}
                onBlur={() => setTimeout(() => setSearchOpen(false), 180)}
                placeholder="Search datasets, dashboards…"
                className="w-full h-8 pl-8 pr-3 rounded-lg bg-muted/60 border border-border/70 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
              />
              {searchOpen && searchResults.length > 0 && (
                <div className="absolute top-10 left-0 right-0 rounded-lg border border-border bg-card shadow-xl py-1 z-40">
                  {searchResults.map((r) => (
                    <button
                      key={`${r.type}-${r.id}`}
                      onMouseDown={() => {
                        if (r.type === 'dataset') setActiveDatasetId(r.id)
                        navigate(r.path)
                        setSearchQ('')
                      }}
                      className="w-full text-left px-3 py-2 hover:bg-accent flex items-center justify-between text-xs"
                    >
                      <div className="min-w-0">
                        <div className="font-medium truncate">{r.title}</div>
                        <div className="text-[10px] text-muted-foreground">{r.subtitle}</div>
                      </div>
                      <Badge variant="outline" className="capitalize text-[10px]">{r.type}</Badge>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2">
            {/* Active dataset selector */}
            <div className="hidden md:flex items-center gap-1.5">
              <span className="text-[11px] text-muted-foreground font-medium">Dataset:</span>
              <Select
                className="h-8 text-xs w-48"
                value={activeDatasetId || ''}
                onChange={(e) => setActiveDatasetId(e.target.value || null)}
              >
                {datasets.length === 0 ? (
                  <option value="">No datasets yet</option>
                ) : (
                  datasets.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name} ({d.row_count.toLocaleString()} rows)
                    </option>
                  ))
                )}
              </Select>
            </div>

            <button
              onClick={toggleTheme}
              className="p-2 rounded-lg hover:bg-accent text-muted-foreground hover:text-foreground"
              aria-label="Toggle theme"
              title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
            >
              {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>

            <div className="relative">
              <button
                onClick={() => setNotifOpen(!notifOpen)}
                className="p-2 rounded-lg hover:bg-accent text-muted-foreground hover:text-foreground relative"
                aria-label="Notifications"
              >
                <Bell className="h-4 w-4" />
                {unreadCount > 0 && (
                  <span className="absolute top-1.5 right-1.5 h-2 w-2 rounded-full bg-rose-500" />
                )}
              </button>
              {notifOpen && (
                <div className="absolute right-0 top-10 w-80 rounded-xl border border-border bg-card shadow-2xl z-40 overflow-hidden">
                  <div className="px-3.5 py-2.5 border-b border-border flex items-center justify-between">
                    <span className="text-xs font-semibold">Notifications</span>
                    {unreadCount > 0 && (
                      <button
                        onClick={markAllNotificationsRead}
                        className="text-[11px] text-primary hover:underline"
                      >
                        Mark all read
                      </button>
                    )}
                  </div>
                  <div className="max-h-72 overflow-y-auto divide-y divide-border/60">
                    {notifications.length === 0 ? (
                      <div className="py-8 text-center text-xs text-muted-foreground">No notifications yet.</div>
                    ) : (
                      notifications.map((n) => (
                        <div key={n.id} className={`p-3 text-xs ${n.is_read ? 'opacity-70' : 'bg-primary/5'}`}>
                          <div className="font-medium">{n.title}</div>
                          <div className="text-muted-foreground mt-0.5">{n.message}</div>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        </header>

        <main className="flex-1 overflow-y-auto p-5 lg:p-6">
          <div className="max-w-[1440px] mx-auto">{children}</div>
        </main>
      </div>
    </div>
  )
}
