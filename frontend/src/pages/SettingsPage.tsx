import React, { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, Moon, Play, Plus, Search, Shield, Sun, Trash2, Workflow } from 'lucide-react'
import { apiRequest } from '@/lib/api'
import { useApp } from '@/store/AppContext'
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, PageHeader, Select } from '@/components/ui'
import { formatDateTime, humanizeLabel } from '@/lib/utils'

export function SettingsPage() {
  const { user, theme, toggleTheme, datasets, activeDatasetId, toast } = useApp()
  const [settings, setSettings] = useState<any | null>(null)
  const [logs, setLogs] = useState<any[]>([])
  const [logSearch, setLogSearch] = useState('')
  const [logActionFilter, setLogActionFilter] = useState('')
  const [logPage, setLogPage] = useState(1)
  const [workflows, setWorkflows] = useState<any[]>([])
  const [wfName, setWfName] = useState('')
  const [wfTarget, setWfTarget] = useState(activeDatasetId || '')
  const [wfTrigger, setWfTrigger] = useState('manual')

  const load = async () => {
    const [s, l, w] = await Promise.all([
      apiRequest('/admin/settings'),
      apiRequest('/admin/audit-logs'),
      apiRequest('/workflows'),
    ])
    setSettings(s)
    setLogs(l.logs || [])
    setWorkflows(w.workflows || [])
  }

  useEffect(() => {
    load().catch(() => {})
  }, [])

  const createWf = async () => {
    if (!wfName.trim()) return
    await apiRequest('/workflows', {
      method: 'POST',
      body: JSON.stringify({
        name: wfName,
        trigger_type: wfTrigger,
        target_dataset_id: wfTarget || activeDatasetId || null,
        actions_json: ['validate_quality', 'refresh_profile'],
      }),
    })
    setWfName('')
    toast('Workflow created', undefined, 'success')
    load()
  }

  const actionTypes = Array.from(new Set(logs.map((l) => l.action))).sort()
  const filteredLogs = logs.filter((l) => {
    if (logActionFilter && l.action !== logActionFilter) return false
    if (logSearch.trim()) {
      const s = logSearch.toLowerCase()
      return (
        String(l.action).toLowerCase().includes(s) ||
        String(l.resource_name || '').toLowerCase().includes(s) ||
        String(l.actor_name || '').toLowerCase().includes(s)
      )
    }
    return true
  })
  const pageSize = 10
  const totalLogPages = Math.max(1, Math.ceil(filteredLogs.length / pageSize))
  const pagedLogs = filteredLogs.slice((logPage - 1) * pageSize, logPage * pageSize)

  return (
    <div>
      <PageHeader title="Settings, Automation & Security" description="Manage preferences, automated validation workflows, AI mode, and audit logs." />

      <div className="grid lg:grid-cols-2 gap-5 mb-5">
        <Card>
          <CardHeader><CardTitle>Account &amp; Appearance</CardTitle></CardHeader>
          <CardContent className="space-y-3 text-sm">
            <div className="flex justify-between py-1.5 border-b border-border/50">
              <span className="text-muted-foreground">Name</span>
              <span className="font-medium">{user?.full_name}</span>
            </div>
            <div className="flex justify-between py-1.5 border-b border-border/50">
              <span className="text-muted-foreground">Email</span>
              <span className="font-mono text-xs">{user?.email}</span>
            </div>
            <div className="flex justify-between py-1.5 border-b border-border/50">
              <span className="text-muted-foreground">Role</span>
              <Badge>{humanizeLabel(user?.role)}</Badge>
            </div>
            <div className="flex items-center justify-between pt-2">
              <span className="text-muted-foreground">Theme</span>
              <Button variant="outline" size="sm" onClick={toggleTheme}>
                {theme === 'dark' ? <><Sun className="h-3.5 w-3.5" /> Light Mode</> : <><Moon className="h-3.5 w-3.5" /> Dark Mode</>}
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div className="flex items-center gap-2"><Shield className="h-4 w-4 text-emerald-500" /><CardTitle>Runtime &amp; Security Configuration</CardTitle></div>
            <Badge variant="outline" className="text-[10px]">Read-only (env)</Badge>
          </CardHeader>
          <CardContent className="space-y-2.5 text-xs">
            <div className="flex justify-between"><span>Storage Backend</span><Badge variant="outline">{humanizeLabel(settings?.storage_backend || 'local')}</Badge></div>
            <div className="flex justify-between"><span>Max Upload Size</span><strong>{settings?.max_upload_size_mb || 100} MB</strong></div>
            <div className="flex justify-between"><span>DuckDB Row Cap</span><strong>{settings?.sql_max_rows?.toLocaleString() || '10,000'} rows</strong></div>
            <div className="flex justify-between"><span>AI Assistant Mode</span><Badge variant="success">{humanizeLabel(settings?.ai?.provider || 'local_deterministic')}</Badge></div>
            <p className="text-muted-foreground pt-1">{settings?.ai?.description}</p>
          </CardContent>
        </Card>
      </div>

      {/* Automation Workflows */}
      <Card className="mb-5">
        <CardHeader>
          <div className="flex items-center gap-2"><Workflow className="h-4 w-4 text-primary" /><CardTitle>Automated Workflows</CardTitle></div>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid sm:grid-cols-12 gap-2">
            <Input className="sm:col-span-5" value={wfName} onChange={(e) => setWfName(e.target.value)} placeholder="Workflow name (e.g. Nightly Quality Check)" />
            <Select className="sm:col-span-3" value={wfTarget} onChange={(e) => setWfTarget(e.target.value)}>
              {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </Select>
            <Select className="sm:col-span-2" value={wfTrigger} onChange={(e) => setWfTrigger(e.target.value)}>
              <option value="manual">Manual</option>
              <option value="on_upload">On Upload</option>
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
            </Select>
            <Button className="sm:col-span-2" onClick={createWf}><Plus className="h-4 w-4" /> Create</Button>
          </div>
          {workflows.length > 0 && (
            <div className="space-y-2 pt-2">
              {workflows.map((w) => (
                <div key={w.id} className="p-3 rounded-lg border border-border flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div>
                    <div className="font-semibold flex items-center gap-2">
                      {w.name}
                      <Badge variant={w.enabled ? 'success' : 'outline'}>{w.enabled ? 'Enabled' : 'Disabled'}</Badge>
                      <Badge variant="outline">{humanizeLabel(w.trigger_type)}</Badge>
                    </div>
                    <div className="text-muted-foreground mt-0.5">
                      Actions: {w.actions.map(humanizeLabel).join(', ')} · Last run: {formatDateTime(w.last_run_at)}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={async () => {
                        await apiRequest(`/workflows/${w.id}`, {
                          method: 'PATCH',
                          body: JSON.stringify({ enabled: !w.enabled }),
                        })
                        load()
                      }}
                    >
                      {w.enabled ? 'Disable' : 'Enable'}
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={async () => {
                        const res = await apiRequest(`/workflows/${w.id}/run`, { method: 'POST' })
                        toast(`Workflow ${res.status}`, res.logs?.[0] || res.error || '', res.status === 'success' ? 'success' : 'error')
                        load()
                      }}
                    >
                      <Play className="h-3.5 w-3.5" /> Run Now
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Delete workflow ${w.name}`}
                      onClick={async () => {
                        await apiRequest(`/workflows/${w.id}`, { method: 'DELETE' })
                        load()
                      }}
                    >
                      <Trash2 className="h-3.5 w-3.5 text-rose-500" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Enriched Searchable, Paginated Audit Logs */}
      <Card>
        <CardHeader>
          <CardTitle>Security &amp; Audit Log ({filteredLogs.length})</CardTitle>
          <div className="flex items-center gap-2 flex-wrap">
            <div className="relative">
              <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={logSearch}
                onChange={(e) => { setLogSearch(e.target.value); setLogPage(1) }}
                placeholder="Search actor or dataset…"
                className="h-8 pl-8 text-xs w-44"
              />
            </div>
            <Select
              value={logActionFilter}
              onChange={(e) => { setLogActionFilter(e.target.value); setLogPage(1) }}
              className="h-8 text-xs w-40"
            >
              <option value="">All actions</option>
              {actionTypes.map((a) => <option key={a} value={a}>{a}</option>)}
            </Select>
          </div>
        </CardHeader>
        <CardContent className="p-0 overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-muted/50 border-b border-border text-muted-foreground">
              <tr>
                <th className="px-4 py-2 text-left">Action</th>
                <th className="px-4 py-2 text-left">Resource / Target</th>
                <th className="px-4 py-2 text-left">Actor</th>
                <th className="px-4 py-2 text-right">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/50">
              {pagedLogs.map((l) => (
                <tr key={l.id} className="hover:bg-accent/20">
                  <td className="px-4 py-2 font-mono text-primary font-medium">{l.action}</td>
                  <td className="px-4 py-2">
                    <span className="capitalize text-muted-foreground">{l.resource_type}</span>
                    {l.resource_name && <span className="font-medium ml-1.5">{l.resource_name}</span>}
                  </td>
                  <td className="px-4 py-2 text-muted-foreground">{l.actor_name || 'System'}</td>
                  <td className="px-4 py-2 text-right text-muted-foreground whitespace-nowrap">{formatDateTime(l.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center justify-between px-4 py-2 border-t border-border bg-muted/20 text-xs text-muted-foreground">
            <span>Page <strong className="text-foreground">{logPage}</strong> of <strong className="text-foreground">{totalLogPages}</strong></span>
            <div className="flex gap-1">
              <Button size="sm" variant="outline" disabled={logPage <= 1} onClick={() => setLogPage((p) => p - 1)}>
                <ChevronLeft className="h-3.5 w-3.5" /> Prev
              </Button>
              <Button size="sm" variant="outline" disabled={logPage >= totalLogPages} onClick={() => setLogPage((p) => p + 1)}>
                Next <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
