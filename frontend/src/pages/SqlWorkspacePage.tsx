import React, { useEffect, useState } from 'react'
import { Bookmark, ChevronDown, ChevronRight, Database, Download, Play, Table2, TerminalSquare } from 'lucide-react'
import { apiRequest, downloadFile } from '@/lib/api'
import { useApp } from '@/store/AppContext'
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, PageHeader } from '@/components/ui'
import { DataTable } from '@/components/data/DataTable'
import { formatDateTime } from '@/lib/utils'

export function SqlWorkspacePage() {
  const { refreshDatasets, toast } = useApp()
  const [schema, setSchema] = useState<{ tables: any[]; views: any[] }>({ tables: [], views: [] })
  const [expandedTables, setExpandedTables] = useState<Record<string, boolean>>({})
  const [query, setQuery] = useState('')
  const [result, setResult] = useState<any | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [history, setHistory] = useState<any[]>([])
  const [savedName, setSavedName] = useState('')
  const [running, setRunning] = useState(false)
  const [savingDs, setSavingDs] = useState(false)

  const loadMeta = async () => {
    try {
      const [s, h] = await Promise.all([apiRequest('/sql/schema'), apiRequest('/sql/history')])
      setSchema(s)
      setHistory(h.history || [])
      if (!query && s.tables?.[0]) {
        setQuery(`SELECT *\nFROM "${s.tables[0].table_name}"\nLIMIT 25`)
      }
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    loadMeta()
  }, [])

  const runQuery = async (saveName?: string) => {
    if (!query.trim()) return
    setRunning(true)
    setError(null)
    try {
      const res = await apiRequest('/sql/execute', {
        method: 'POST',
        body: JSON.stringify({ query, max_rows: 1000, save_as_name: saveName || undefined }),
      })
      setResult(res)
      if (saveName) {
        setSavedName('')
        toast('Query saved & executed', saveName, 'success')
      }
      const h = await apiRequest('/sql/history')
      setHistory(h.history || [])
    } catch (e: any) {
      setError(e.message)
      setResult(null)
    } finally {
      setRunning(false)
    }
  }

  const exportCsv = () => {
    if (!query.trim()) return
    downloadFile('/sql/export', 'sql_result.csv', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, file_format: 'csv' }),
    }).catch((e) => toast('Export failed', e.message, 'error'))
  }

  const saveAsDataset = async () => {
    if (!query.trim() || !result) return
    const name = savedName.trim() || 'SQL Query Result'
    setSavingDs(true)
    try {
      const ds = await apiRequest('/sql/save-as-dataset', {
        method: 'POST',
        body: JSON.stringify({ query, name }),
      })
      await refreshDatasets()
      await loadMeta()
      toast('Saved as dataset', `${ds.name} (${ds.row_count.toLocaleString()} rows)`, 'success')
    } catch (e: any) {
      toast('Save failed', e.message, 'error')
    } finally {
      setSavingDs(false)
    }
  }

  return (
    <div>
      <PageHeader
        title="SQL Workspace (DuckDB)"
        description="Read-only analytical SQL directly across your Parquet datasets. Supports JOINs, CTEs, and window functions."
        actions={<Badge variant="success" className="py-1">Read-Only Sandboxed DuckDB</Badge>}
      />

      <div className="grid lg:grid-cols-12 gap-5 items-start">
        {/* Collapsible Schema Browser (collapsed by default to keep IDE crisp) */}
        <Card className="lg:col-span-3">
          <CardHeader><CardTitle>Tables &amp; Columns</CardTitle></CardHeader>
          <CardContent className="p-2.5 space-y-2 max-h-[640px] overflow-y-auto">
            {schema.tables.length === 0 ? (
              <div className="text-xs text-muted-foreground py-6 text-center">Upload a dataset to query it here.</div>
            ) : (
              schema.tables.map((t) => {
                const isOpen = Boolean(expandedTables[t.dataset_id])
                return (
                  <div key={t.dataset_id} className="rounded-lg border border-border overflow-hidden">
                    <div className="flex items-center justify-between gap-1 px-2.5 py-2 hover:bg-accent/40">
                      <button
                        type="button"
                        onClick={() => setExpandedTables((p) => ({ ...p, [t.dataset_id]: !p[t.dataset_id] }))}
                        className="flex items-center gap-1 text-left min-w-0 flex-1"
                        title={t.table_name}
                      >
                        {isOpen ? <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                        <Table2 className="h-3.5 w-3.5 shrink-0 text-primary" />
                        <span className="text-xs font-mono font-semibold truncate">{t.table_name}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setQuery(`SELECT *\nFROM "${t.table_name}"\nLIMIT 25`)}
                        className="text-[10px] text-primary hover:underline shrink-0"
                        title="Insert SELECT query"
                      >
                        {t.row_count.toLocaleString()}r
                      </button>
                    </div>
                    {isOpen && (
                      <div className="space-y-0.5 px-3 py-2 border-t border-border/60 bg-muted/20">
                        {t.columns.map((c: any) => (
                          <button
                            key={c.name}
                            onClick={() => setQuery((q) => `${q}${q.endsWith(' ') || q.endsWith('\n') ? '' : ' '}"${c.name}"`)}
                            className="flex items-center justify-between w-full text-[11px] font-mono hover:text-primary text-left"
                            title={`Insert "${c.name}"`}
                          >
                            <span className="truncate">{c.name}</span>
                            <span className="text-[9px] text-muted-foreground ml-1 shrink-0">{c.type}</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )
              })
            )}
          </CardContent>
        </Card>

        {/* SQL Editor + Results IDE Pane */}
        <div className="lg:col-span-9 space-y-4 min-w-0">
          <Card>
            <CardContent className="p-3 space-y-3">
              <textarea
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') runQuery()
                }}
                rows={6}
                spellCheck={false}
                placeholder='SELECT * FROM "your_table" LIMIT 25'
                className="w-full rounded-lg bg-slate-950 text-sky-100 font-mono text-xs p-3.5 border border-border focus:outline-none focus:ring-2 focus:ring-primary"
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Button onClick={() => runQuery()} loading={running}>
                    <Play className="h-3.5 w-3.5" /> Run Query (Ctrl+Enter)
                  </Button>
                  <Button variant="outline" size="sm" onClick={exportCsv} disabled={!result}>
                    <Download className="h-3.5 w-3.5" /> Export CSV
                  </Button>
                  <Button variant="outline" size="sm" onClick={saveAsDataset} disabled={!result} loading={savingDs}>
                    <Database className="h-3.5 w-3.5" /> Save as Dataset
                  </Button>
                </div>
                <div className="flex items-center gap-1.5">
                  <Input
                    className="h-8 text-xs w-44"
                    value={savedName}
                    onChange={(e) => setSavedName(e.target.value)}
                    placeholder="Name query / dataset…"
                  />
                  <Button variant="secondary" size="sm" onClick={() => savedName.trim() && runQuery(savedName.trim())}>
                    <Bookmark className="h-3.5 w-3.5" /> Save
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>

          {error && (
            <div className="p-3.5 rounded-lg border border-rose-500/30 bg-rose-500/10 text-xs font-mono text-rose-700 dark:text-rose-300">
              {error}
            </div>
          )}

          {result && (
            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs text-muted-foreground">
                <span className="flex items-center gap-2">
                  <TerminalSquare className="h-3.5 w-3.5 text-emerald-500" />
                  Returned <strong className="text-foreground">{result.row_count}</strong> rows in{' '}
                  <strong className="text-foreground">{result.duration_ms} ms</strong>
                  {result.truncated && ' (truncated to row limit)'}
                </span>
              </div>
              <DataTable compact preserveHeaderCase columns={result.columns} rows={result.rows} />
            </div>
          )}

          <Card>
            <CardHeader><CardTitle>Query History</CardTitle></CardHeader>
            <CardContent className="p-0 max-h-56 overflow-y-auto divide-y divide-border/50">
              {history.length === 0 ? (
                <div className="py-6 text-center text-xs text-muted-foreground">No queries executed yet.</div>
              ) : (
                history.map((h) => (
                  <button
                    key={h.id}
                    onClick={() => setQuery(h.query_text)}
                    className="w-full text-left px-4 py-2.5 hover:bg-accent/40 flex items-center justify-between gap-3 text-xs"
                    title={h.query_text}
                  >
                    <div className="min-w-0">
                      <div className="font-mono truncate">{h.name ? `[${h.name}] ` : ''}{h.query_text}</div>
                      <div className="text-[10px] text-muted-foreground mt-0.5">
                        {formatDateTime(h.created_at)}{h.error_message ? ` · ${h.error_message}` : ''}
                      </div>
                    </div>
                    <Badge variant={h.status === 'success' ? 'success' : 'danger'}>
                      {h.status === 'success' ? `${h.duration_ms}ms · ${h.row_count}r` : 'Error'}
                    </Badge>
                  </button>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  )
}
