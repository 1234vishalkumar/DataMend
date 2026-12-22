import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, BookOpen, ChevronDown, ChevronRight, GitBranch, History, Link2, RotateCcw, Search } from 'lucide-react'
import { apiRequest } from '@/lib/api'
import { useApp } from '@/store/AppContext'
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, PageHeader, Select } from '@/components/ui'
import { formatDateTime, humanizeLabel } from '@/lib/utils'

export function CatalogPage() {
  const { activeDatasetId, setActiveDatasetId, refreshDatasets, toast } = useApp()
  const navigate = useNavigate()
  const [tab, setTab] = useState<'catalog' | 'lineage' | 'relationships' | 'versions'>('catalog')
  const [items, setItems] = useState<any[]>([])
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const [colFilter, setColFilter] = useState('')
  const [lineage, setLineage] = useState<{ nodes: any[]; edges: any[] } | null>(null)
  const [versions, setVersions] = useState<any[]>([])
  const [suggestions, setSuggestions] = useState<any[]>([])
  const [rels, setRels] = useState<any[]>([])
  const [metrics, setMetrics] = useState<any[]>([])
  const [metricName, setMetricName] = useState('')
  const [metricExpr, setMetricExpr] = useState('')
  const [metricAgg, setMetricAgg] = useState('sum')

  const load = async () => {
    const cat = await apiRequest('/catalog')
    setItems(cat.items || [])
    if (activeDatasetId) {
      setExpanded((prev) => (Object.keys(prev).length === 0 ? { [activeDatasetId]: true } : prev))
      const [lin, ver, m] = await Promise.all([
        apiRequest(`/catalog/${activeDatasetId}/lineage`),
        apiRequest(`/datasets/${activeDatasetId}/versions`),
        apiRequest(`/relationships/metrics?dataset_id=${activeDatasetId}`),
      ])
      setLineage(lin)
      setVersions(ver.versions || [])
      setMetrics(m.metrics || [])
    }
    if (tab === 'relationships') {
      const [r, s] = await Promise.all([apiRequest('/relationships'), apiRequest('/relationships/suggest')])
      setRels(r.relationships || [])
      setSuggestions(s.suggestions || [])
    }
  }

  useEffect(() => {
    load().catch(() => {})
  }, [activeDatasetId, tab])

  const updateColMeta = async (datasetId: string, colName: string, patch: Record<string, any>) => {
    try {
      await apiRequest(`/catalog/${datasetId}/column`, {
        method: 'PATCH',
        body: JSON.stringify({ name: colName, ...patch }),
      })
      toast('Column metadata updated', colName, 'success')
      load()
    } catch (e: any) {
      toast('Update failed', e.message, 'error')
    }
  }

  return (
    <div>
      <PageHeader
        title="Data Catalog, Lineage & Semantic Layer"
        description="Discover assets, PII classifications, end-to-end lineage, dataset relationships, reusable metrics, and version history."
      />

      <div className="flex flex-nowrap overflow-x-auto gap-1 border-b border-border mb-5">
        {[
          { id: 'catalog', label: 'Catalog & Schema', icon: BookOpen },
          { id: 'lineage', label: 'Data Lineage', icon: GitBranch },
          { id: 'relationships', label: 'Relationships & Metrics', icon: Link2 },
          { id: 'versions', label: 'Version History', icon: History },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id as any)}
            className={`px-3.5 py-2 text-sm font-medium border-b-2 whitespace-nowrap shrink-0 inline-flex items-center gap-1.5 transition-colors ${
              tab === t.id ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            <t.icon className="h-3.5 w-3.5" /> {t.label}
          </button>
        ))}
      </div>

      {tab === 'catalog' && (
        <div className="space-y-3">
          <div className="relative max-w-xs">
            <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={colFilter}
              onChange={(e) => setColFilter(e.target.value)}
              placeholder="Filter columns across datasets…"
              className="pl-8 h-8 text-xs"
            />
          </div>

          {items.map((it) => {
            const isOpen = Boolean(expanded[it.id])
            const nullCols = it.columns.filter((c: any) => c.null_pct > 0).length
            const filteredCols = colFilter.trim()
              ? it.columns.filter((c: any) => c.name.toLowerCase().includes(colFilter.toLowerCase()))
              : it.columns

            return (
              <Card key={it.id} className="overflow-hidden">
                <button
                  type="button"
                  onClick={() => setExpanded((p) => ({ ...p, [it.id]: !p[it.id] }))}
                  className="w-full px-5 py-3.5 flex items-center justify-between gap-3 hover:bg-accent/40 text-left"
                >
                  <div className="flex items-center gap-2 flex-wrap min-w-0">
                    {isOpen ? <ChevronDown className="h-4 w-4 text-muted-foreground shrink-0" /> : <ChevronRight className="h-4 w-4 text-muted-foreground shrink-0" />}
                    <span className="font-semibold text-sm truncate" title={it.name}>{it.name}</span>
                    {it.is_demo && <Badge variant="secondary">DEMO</Badge>}
                    <Badge variant="outline">v{it.current_version}</Badge>
                    <Badge variant="outline">{humanizeLabel(it.classification)}</Badge>
                    {it.pii_columns?.length > 0 && <Badge variant="warning">PII: {it.pii_columns.length}</Badge>}
                    {nullCols > 0 && <Badge variant="outline">{nullCols} cols with nulls</Badge>}
                  </div>
                  <span className="text-xs text-muted-foreground shrink-0">
                    {it.row_count.toLocaleString()} rows × {it.column_count} cols
                  </span>
                </button>

                {isOpen && (
                  <CardContent className="p-0 overflow-x-auto border-t border-border/60">
                    <table className="w-full text-xs">
                      <thead className="bg-muted/50 border-b border-border text-muted-foreground">
                        <tr>
                          <th className="px-4 py-2 text-left">Column</th>
                          <th className="px-4 py-2 text-left">Type</th>
                          <th className="px-4 py-2 text-right">Null %</th>
                          <th className="px-4 py-2 text-left">PII</th>
                          <th className="px-4 py-2 text-left">Classification</th>
                          <th className="px-4 py-2 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/50">
                        {filteredCols.map((c: any) => {
                          const looksTypedHint =
                            c.inferred_type === 'string' &&
                            /(amount|price|cost|pct|percent|rate|sales|revenue|total|days|date|time|charges)/i.test(c.name)
                          return (
                            <tr key={c.name} className="hover:bg-accent/20">
                              <td className="px-4 py-1.5 font-mono font-medium">{c.name}</td>
                              <td className="px-4 py-1.5">
                                <Badge variant="outline">{humanizeLabel(c.inferred_type)}</Badge>
                              </td>
                              <td className="px-4 py-1.5 text-right">{c.null_pct}%</td>
                              <td className="px-4 py-1.5">
                                {c.is_pii ? (
                                  <Badge variant="warning">{humanizeLabel(c.pii_type || 'PII')}</Badge>
                                ) : (
                                  <span className="text-muted-foreground">—</span>
                                )}
                              </td>
                              <td className="px-4 py-1.5">
                                <Select
                                  className="h-7 text-[11px] w-32"
                                  value={c.classification || 'internal'}
                                  onChange={(e) => updateColMeta(it.id, c.name, { classification: e.target.value })}
                                >
                                  <option value="public">Public</option>
                                  <option value="internal">Internal</option>
                                  <option value="confidential">Confidential</option>
                                  <option value="restricted">Restricted</option>
                                </Select>
                              </td>
                              <td className="px-4 py-1.5 text-right">
                                {looksTypedHint && (
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    className="text-primary h-7 text-[11px]"
                                    onClick={() => {
                                      setActiveDatasetId(it.id)
                                      navigate('/data-preparation')
                                    }}
                                  >
                                    Fix Type in Prep
                                  </Button>
                                )}
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </CardContent>
                )}
              </Card>
            )
          })}
        </div>
      )}

      {tab === 'lineage' && (
        <Card>
          <CardHeader><CardTitle>End-to-End Lineage Flow</CardTitle></CardHeader>
          <CardContent>
            {!lineage?.nodes?.length ? (
              <div className="py-10 text-center text-sm text-muted-foreground">Select a dataset to view its lineage graph.</div>
            ) : (
              <div className="flex flex-wrap items-center gap-3">
                {lineage.nodes.map((n, i) => (
                  <React.Fragment key={n.id}>
                    <div className="p-3 rounded-xl border border-border bg-muted/30 min-w-[165px]">
                      <Badge variant="outline" className="uppercase text-[9px] mb-1">{n.stage}</Badge>
                      <div className="text-xs font-semibold truncate max-w-[200px]" title={n.label}>{n.label}</div>
                      <div className="text-[11px] text-muted-foreground mt-0.5">{n.meta}</div>
                    </div>
                    {i < lineage.nodes.length - 1 && i < 1 && <ArrowRight className="h-4 w-4 text-muted-foreground shrink-0" />}
                  </React.Fragment>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {tab === 'relationships' && (
        <div className="grid lg:grid-cols-2 gap-5">
          <Card>
            <CardHeader><CardTitle>Discovered Join Candidates</CardTitle></CardHeader>
            <CardContent className="space-y-2.5">
              {suggestions.length === 0 ? (
                <div className="py-8 text-center text-xs text-muted-foreground">No overlapping key columns found across datasets.</div>
              ) : (
                suggestions.map((s, idx) => (
                  <div key={idx} className="p-3 rounded-lg border border-border flex items-center justify-between gap-2 text-xs">
                    <div>
                      <div className="font-semibold">
                        {s.left_dataset_name}.{s.left_column} ↔ {s.right_dataset_name}.{s.right_column}
                      </div>
                      <div className="text-muted-foreground">
                        {humanizeLabel(s.cardinality)} · {Math.round(s.overlap_ratio * 100)}% key overlap ({s.matched_keys} keys)
                      </div>
                    </div>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={async () => {
                        await apiRequest('/relationships', {
                          method: 'POST',
                          body: JSON.stringify({
                            name: `${s.left_column} join`,
                            left_dataset_id: s.left_dataset_id,
                            left_column: s.left_column,
                            right_dataset_id: s.right_dataset_id,
                            right_column: s.right_column,
                            cardinality: s.cardinality,
                            join_type: 'left',
                          }),
                        })
                        toast('Relationship saved', undefined, 'success')
                        load()
                      }}
                    >
                      Connect
                    </Button>
                  </div>
                ))
              )}
              {rels.length > 0 && (
                <div className="pt-3 border-t border-border space-y-1.5">
                  <div className="text-xs font-semibold text-muted-foreground">Saved Relationships ({rels.length})</div>
                  {rels.map((r) => (
                    <div key={r.id} className="p-2 rounded bg-muted/40 text-xs flex justify-between">
                      <span>{r.name} ({r.left_column} = {r.right_column})</span>
                      <Badge variant="success">{humanizeLabel(r.cardinality)}</Badge>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle>Semantic Layer Metrics</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              <div className="grid sm:grid-cols-3 gap-2">
                <Input value={metricName} onChange={(e) => setMetricName(e.target.value)} placeholder="Metric name" />
                <Input value={metricExpr} onChange={(e) => setMetricExpr(e.target.value)} placeholder="e.g. profit / revenue * 100" />
                <Select value={metricAgg} onChange={(e) => setMetricAgg(e.target.value)}>
                  <option value="sum">SUM</option>
                  <option value="mean">AVG</option>
                  <option value="median">MEDIAN</option>
                </Select>
              </div>
              <Button
                size="sm"
                onClick={async () => {
                  if (!activeDatasetId || !metricName || !metricExpr) return
                  try {
                    const r = await apiRequest('/relationships/metrics', {
                      method: 'POST',
                      body: JSON.stringify({
                        dataset_id: activeDatasetId,
                        name: metricName,
                        expression: metricExpr,
                        aggregation: metricAgg,
                      }),
                    })
                    setMetricName('')
                    setMetricExpr('')
                    toast('Metric saved', `${r.name} = ${r.current_value}`, 'success')
                    load()
                  } catch (e: any) {
                    toast('Invalid metric', e.message, 'error')
                  }
                }}
              >
                Save Reusable Metric
              </Button>
              <div className="space-y-2 pt-2 border-t border-border">
                {metrics.map((m) => (
                  <div key={m.id} className="p-2.5 rounded-lg border border-border flex items-center justify-between text-xs">
                    <div>
                      <div className="font-semibold">{m.name}</div>
                      <div className="font-mono text-muted-foreground">{m.aggregation.toUpperCase()}({m.expression})</div>
                    </div>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={async () => {
                        const res = await apiRequest(`/relationships/metrics/${m.id}/evaluate`, { method: 'POST' })
                        toast(res.metric, `Current value: ${res.value}`, 'info')
                      }}
                    >
                      Evaluate
                    </Button>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {tab === 'versions' && (
        <Card>
          <CardHeader><CardTitle>Dataset Version Snapshots</CardTitle></CardHeader>
          <CardContent className="space-y-2.5">
            {versions.map((v) => (
              <div key={v.version_number} className="p-3 rounded-lg border border-border flex items-center justify-between text-xs">
                <div>
                  <div className="font-semibold">Version {v.version_number} — {v.summary}</div>
                  <div className="text-muted-foreground">{v.row_count.toLocaleString()} rows × {v.column_count} cols · {formatDateTime(v.created_at)}</div>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={async () => {
                    await apiRequest(`/datasets/${activeDatasetId}/versions/${v.version_number}/restore`, { method: 'POST' })
                    toast('Version restored', `Active version is now v${v.version_number}`, 'success')
                    await refreshDatasets()
                    load()
                  }}
                >
                  <RotateCcw className="h-3.5 w-3.5" /> Restore
                </Button>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  )
}
