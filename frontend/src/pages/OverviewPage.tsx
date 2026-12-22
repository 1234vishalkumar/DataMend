import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Activity,
  ArrowRight,
  Database,
  FileText,
  LayoutGrid,
  ShieldCheck,
  TerminalSquare,
  Upload,
  Wand2,
} from 'lucide-react'
import { apiRequest } from '@/lib/api'
import { useApp } from '@/store/AppContext'
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, PageHeader, Spinner } from '@/components/ui'
import { ChartRenderer } from '@/components/charts/ChartRenderer'
import { formatDate, formatDateTime, formatNumber, scoreBadgeClass } from '@/lib/utils'

export function OverviewPage() {
  const { setActiveDatasetId, activeDataset, toast } = useApp()
  const navigate = useNavigate()
  const [data, setData] = useState<any | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    apiRequest('/admin/overview')
      .then(setData)
      .catch((e) => toast('Failed to load overview', e.message, 'error'))
      .finally(() => setLoading(false))
  }, [toast])

  if (loading) return <Spinner label="Loading workspace overview…" />
  const kpis = data?.kpis || {}
  const qdist = data?.quality_distribution || {}

  return (
    <div>
      <PageHeader
        title="Workspace Overview"
        description="Real-time summary of your datasets, quality posture, dashboards, and recent activity."
        actions={
          <>
            <Button variant="outline" onClick={() => navigate('/sql')}>
              <TerminalSquare className="h-4 w-4" /> SQL Workspace
            </Button>
            <Button onClick={() => navigate('/data-sources')}>
              <Upload className="h-4 w-4" /> Import Dataset
            </Button>
          </>
        }
      />

      {/* KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
        {[
          { label: 'Datasets', value: formatNumber(kpis.total_datasets || 0), sub: `${formatNumber(kpis.total_rows || 0)} total rows`, icon: Database, tone: 'text-blue-500 bg-blue-500/10' },
          { label: 'Avg Quality Score', value: kpis.avg_quality_score !== null && kpis.avg_quality_score !== undefined ? `${kpis.avg_quality_score}/100` : '—', sub: `${formatNumber(kpis.active_rules || 0)} active rules`, icon: ShieldCheck, tone: 'text-emerald-500 bg-emerald-500/10' },
          { label: 'Dashboards', value: formatNumber(kpis.dashboards_count || 0), sub: 'Interactive BI layouts', icon: LayoutGrid, tone: 'text-indigo-500 bg-indigo-500/10' },
          { label: 'Exported Reports', value: formatNumber(kpis.reports_count || 0), sub: 'Audit & quality reports', icon: FileText, tone: 'text-amber-500 bg-amber-500/10' },
        ].map(({ label, value, sub, icon: Icon, tone }) => (
          <Card key={label}>
            <CardContent className="p-4 flex items-start justify-between">
              <div>
                <div className="text-xs font-medium text-muted-foreground">{label}</div>
                <div className="text-2xl font-bold tracking-tight mt-1">{value}</div>
                <div className="text-[11px] text-muted-foreground mt-1">{sub}</div>
              </div>
              <div className={`h-9 w-9 rounded-lg flex items-center justify-center ${tone}`}>
                <Icon className="h-4 w-4" />
              </div>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="grid lg:grid-cols-3 gap-5 mb-6">
        {/* Recent Datasets */}
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Recent Datasets</CardTitle>
            <Button variant="ghost" size="sm" onClick={() => navigate('/data-sources')}>
              View all <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </CardHeader>
          <CardContent className="p-0">
            <div className="divide-y divide-border/60">
              {(data?.recent_datasets || []).length === 0 ? (
                <div className="py-10 text-center text-sm text-muted-foreground">
                  No datasets yet. Import a CSV, Excel, JSON, or Parquet file to begin.
                </div>
              ) : (
                data.recent_datasets.map((d: any) => (
                  <div
                    key={d.id}
                    onClick={() => {
                      setActiveDatasetId(d.id)
                      navigate('/data-preparation')
                    }}
                    className="px-5 py-3.5 flex items-center justify-between gap-4 hover:bg-accent/40 cursor-pointer transition-colors"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-sm truncate" title={d.name}>{d.name}</span>
                        {d.is_demo && <Badge variant="secondary">DEMO</Badge>}
                        <Badge variant="outline" className="uppercase text-[10px]">{d.file_format}</Badge>
                      </div>
                      <div className="text-xs text-muted-foreground mt-0.5">
                        {d.row_count.toLocaleString()} rows × {d.column_count} cols · Updated {formatDate(d.updated_at)}
                      </div>
                    </div>
                    <span className={`px-2.5 py-1 rounded-full text-xs font-semibold border ${scoreBadgeClass(d.quality_score)}`}>
                      {d.quality_score !== null ? `${d.quality_score}%` : 'N/A'}
                    </span>
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>

        {/* Quality Distribution */}
        <Card>
          <CardHeader>
            <CardTitle>Dataset Quality Posture</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <ChartRenderer
              height={210}
              data={{
                chart_type: 'donut',
                center_label: String(kpis.total_datasets || 0),
                center_sublabel: kpis.total_datasets === 1 ? 'Dataset' : 'Datasets',
                pie_data: [
                  { name: 'Healthy (≥85)', value: qdist.healthy || 0 },
                  { name: 'Warning (65–84)', value: qdist.warning || 0 },
                  { name: 'Critical (<65)', value: qdist.critical || 0 },
                  { name: 'Unassessed', value: qdist.unassessed || 0 },
                ].filter((x) => x.value > 0),
              }}
            />
            {activeDataset && (() => {
              const activeMeta = (data?.recent_datasets || []).find((x: any) => x.id === activeDataset.id)
              return (
                <div className="rounded-lg border border-border bg-muted/40 p-3 text-xs space-y-1.5">
                  <div className="font-semibold flex items-center justify-between">
                    <span className="truncate" title={activeDataset.name}>Quick Health: {activeDataset.name}</span>
                    <Badge variant="outline">{activeDataset.quality_score ?? '—'}/100</Badge>
                  </div>
                  <div className="grid grid-cols-3 gap-2 pt-1 text-[11px] text-muted-foreground">
                    <div>Complete: <strong className="text-foreground">{activeMeta?.completeness_pct !== undefined && activeMeta?.completeness_pct !== null ? `${activeMeta.completeness_pct}%` : '—'}</strong></div>
                    <div>Dupes: <strong className="text-foreground">{activeMeta?.duplicate_pct !== undefined && activeMeta?.duplicate_pct !== null ? `${activeMeta.duplicate_pct}%` : '—'}</strong></div>
                    <div>Prep runs: <strong className="text-foreground">{kpis.pipeline_runs ?? 0}</strong></div>
                  </div>
                </div>
              )
            })()}
          </CardContent>
        </Card>
      </div>

      {/* Quick Actions & Activity */}
      <div className="grid lg:grid-cols-2 gap-5">
        <Card>
          <CardHeader>
            <CardTitle>Quick Workflows</CardTitle>
          </CardHeader>
          <CardContent className="grid sm:grid-cols-2 gap-3">
            {[
              { title: 'Clean & Prepare Data', desc: 'Auto-detect issues, impute nulls, undo/redo', icon: Wand2, path: '/data-preparation' },
              { title: 'Run Quality Audit', desc: 'Evaluate 6 dimensions & custom rules', icon: ShieldCheck, path: '/data-quality' },
              { title: 'Build Visualizations', desc: 'Smart ECharts recommendations', icon: Activity, path: '/visualizations' },
              { title: 'Open BI Dashboard', desc: 'Drag-and-drop cross-filtered canvas', icon: LayoutGrid, path: '/dashboards' },
            ].map(({ title, desc, icon: Icon, path }) => (
              <button
                key={title}
                onClick={() => navigate(path)}
                className="text-left p-3.5 rounded-lg border border-border hover:border-primary/40 hover:bg-primary/5 transition-all"
              >
                <Icon className="h-4 w-4 text-primary mb-2" />
                <div className="text-sm font-semibold">{title}</div>
                <div className="text-xs text-muted-foreground mt-0.5">{desc}</div>
              </button>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Recent Audit Activity</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            <div className="divide-y divide-border/60 max-h-60 overflow-y-auto">
              {(data?.recent_activity || []).length === 0 ? (
                <div className="py-8 text-center text-xs text-muted-foreground">No recorded activity yet.</div>
              ) : (
                data.recent_activity.map((a: any) => (
                  <div key={a.id} className="px-5 py-2.5 flex items-center justify-between gap-2 text-xs">
                    <div className="min-w-0">
                      <span className="font-mono font-medium text-primary">{a.action}</span>
                      {a.resource_name && <span className="text-foreground font-medium ml-2 truncate" title={a.resource_name}>{a.resource_name}</span>}
                      <div className="text-[10px] text-muted-foreground mt-0.5">
                        {a.actor_name || 'System'} · {a.resource_type}
                      </div>
                    </div>
                    <span className="text-muted-foreground text-[11px] shrink-0" title={a.created_at || ''}>
                      {formatDateTime(a.created_at)}
                    </span>
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
