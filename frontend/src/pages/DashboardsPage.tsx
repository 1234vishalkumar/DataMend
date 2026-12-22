import React, { useEffect, useRef, useState } from 'react'
import GridLayout from 'react-grid-layout'
import 'react-grid-layout/css/styles.css'
import 'react-resizable/css/styles.css'
import { Copy, Filter, LayoutGrid, Plus, Printer, Sparkles, Trash2 } from 'lucide-react'
import { apiRequest } from '@/lib/api'
import { useApp } from '@/store/AppContext'
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Input,
  Modal,
  PageHeader,
  Select,
  Spinner,
} from '@/components/ui'
import { ChartRenderer } from '@/components/charts/ChartRenderer'
import { DataTable } from '@/components/data/DataTable'

export function DashboardsPage() {
  const { datasets, activeDatasetId, activeDataset, toast } = useApp()
  const [dashboards, setDashboards] = useState<any[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [dash, setDash] = useState<any | null>(null)
  const [activePageId, setActivePageId] = useState<string | null>(null)
  const [widgetData, setWidgetData] = useState<Record<string, any>>({})
  const [editMode, setEditMode] = useState(false)
  const [loading, setLoading] = useState(true)
  const [autoGenerating, setAutoGenerating] = useState(false)
  const [autoModalOpen, setAutoModalOpen] = useState(false)
  const [deleteDashOpen, setDeleteDashOpen] = useState(false)
  const [deletePageOpen, setDeletePageOpen] = useState(false)
  const gridContainerRef = useRef<HTMLDivElement | null>(null)
  const [gridWidth, setGridWidth] = useState(1100)

  useEffect(() => {
    const el = gridContainerRef.current
    if (!el) return
    const update = () => {
      const w = el.getBoundingClientRect().width
      if (w > 200) setGridWidth(Math.floor(w))
    }
    update()
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => ro.disconnect()
  }, [dash, activePageId])

  // Cross-filter state
  const [crossFilter, setCrossFilter] = useState<{ column: string; value: string } | null>(null)

  // Modals
  const [newDashOpen, setNewDashOpen] = useState(false)
  const [newDashName, setNewDashName] = useState('')
  const [widgetOpen, setWidgetOpen] = useState(false)
  const [wTitle, setWTitle] = useState('')
  const [wType, setWType] = useState('chart')
  const [wChartType, setWChartType] = useState('bar')
  const [wDsId, setWDsId] = useState('')
  const [wX, setWX] = useState('')
  const [wY, setWY] = useState('')
  const [wAgg, setWAgg] = useState('sum')
  const [wText, setWText] = useState('')
  const [wCols, setWCols] = useState<string[]>([])

  const loadList = async () => {
    setLoading(true)
    try {
      const r = await apiRequest('/dashboards')
      setDashboards(r.dashboards || [])
      if (!selectedId && r.dashboards?.length) setSelectedId(r.dashboards[0].id)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadList()
  }, [])

  const loadDashboard = async (id: string, pageId?: string, filterOverride?: any) => {
    try {
      const d = await apiRequest(`/dashboards/${id}`)
      setDash(d)
      const pid = pageId && d.pages.some((p: any) => p.id === pageId) ? pageId : d.pages[0]?.id
      setActivePageId(pid)
      if (pid) {
        const filters = filterOverride
          ? [{ column: filterOverride.column, operator: 'eq', value: filterOverride.value }]
          : []
        const qd = await apiRequest(`/dashboards/${id}/query-data`, {
          method: 'POST',
          body: JSON.stringify({ page_id: pid, global_filters: filters }),
        })
        setWidgetData(qd.widgets || {})
      }
    } catch (e: any) {
      toast('Error loading dashboard', e.message, 'error')
    }
  }

  useEffect(() => {
    if (selectedId) loadDashboard(selectedId, activePageId || undefined, crossFilter)
  }, [selectedId, crossFilter])

  useEffect(() => {
    const id = wDsId || activeDatasetId
    if (!id) return
    apiRequest(`/datasets/${id}`).then((d) => {
      const c = (d.columns || []).map((x: any) => x.name)
      setWCols(c)
      if (!wX && c[0]) setWX(c[0])
      if (!wY && c[1]) setWY(c[1])
    }).catch(() => {})
  }, [wDsId, activeDatasetId, widgetOpen])

  const createDash = async () => {
    if (!newDashName.trim()) return
    const created = await apiRequest('/dashboards', {
      method: 'POST',
      body: JSON.stringify({ name: newDashName }),
    })
    setNewDashName('')
    setNewDashOpen(false)
    await loadList()
    setSelectedId(created.id)
    toast('Dashboard created', created.name, 'success')
  }

  const addWidget = async () => {
    if (!activePageId) return
    const ds = wDsId || activeDatasetId || datasets[0]?.id || null
    await apiRequest(`/dashboards/pages/${activePageId}/widgets`, {
      method: 'POST',
      body: JSON.stringify({
        dataset_id: wType === 'text' ? null : ds,
        widget_type: wType,
        title: wTitle || (wType === 'kpi' ? `KPI: ${wY}` : 'New Visual'),
        chart_type: wType === 'kpi' ? 'kpi' : wChartType,
        config_json: wType === 'text' ? { text: wText } : { x_column: wX, y_column: wY, aggregation: wAgg },
        layout_json: { x: 0, y: 100, w: wType === 'kpi' ? 4 : 6, h: wType === 'kpi' ? 2 : 4 },
      }),
    })
    setWidgetOpen(false)
    setWTitle('')
    if (selectedId) loadDashboard(selectedId, activePageId, crossFilter)
    toast('Widget added', undefined, 'success')
  }

  const onLayoutChange = async (layouts: GridLayout.Layout[]) => {
    if (!editMode || !selectedId) return
    const existing = dash?.pages?.find((p: any) => p.id === activePageId)?.widgets || []
    const byId = new Map<string, any>(existing.map((w: any) => [w.id, w.layout_json || {}]))
    for (const l of layouts) {
      const prev = byId.get(l.i) || {}
      if (prev.x === l.x && prev.y === l.y && prev.w === l.w && prev.h === l.h) continue
      await apiRequest(`/dashboards/widgets/${l.i}`, {
        method: 'PATCH',
        body: JSON.stringify({ layout_json: { x: l.x, y: l.y, w: l.w, h: l.h } }),
      }).catch(() => {})
    }
  }

  const runAutoGenerate = async (mode: 'replace' | 'new_page') => {
    if (!selectedId || !activeDatasetId) return
    setAutoGenerating(true)
    setAutoModalOpen(false)
    try {
      const res = await apiRequest(`/dashboards/${selectedId}/auto-generate`, {
        method: 'POST',
        body: JSON.stringify({
          dataset_id: activeDatasetId,
          page_id: activePageId,
          mode,
        }),
      })
      setCrossFilter(null)
      setDash(res.dashboard)
      setActivePageId(res.page_id)
      const qd = await apiRequest(`/dashboards/${selectedId}/query-data`, {
        method: 'POST',
        body: JSON.stringify({ page_id: res.page_id, global_filters: [] }),
      })
      setWidgetData(qd.widgets || {})
      toast(
        `Dashboard auto-generated (${res.summary?.theme || 'Overview'})`,
        `Created ${res.summary?.widgets_created || 0} live widgets from ${activeDataset?.name || 'active dataset'}.`,
        'success',
      )
    } catch (e: any) {
      toast('Auto-generate failed', e.message, 'error')
    } finally {
      setAutoGenerating(false)
    }
  }

  const handleAutoGenerateClick = () => {
    if (!activeDatasetId) {
      toast('Select a dataset first', 'Choose an active dataset from the top bar.', 'warning')
      return
    }
    const curWidgets = dash?.pages?.find((p: any) => p.id === activePageId)?.widgets || []
    if (curWidgets.length > 0) setAutoModalOpen(true)
    else runAutoGenerate('replace')
  }

  const handleDeleteDashboard = async () => {
    if (!dash) return
    try {
      await apiRequest(`/dashboards/${dash.id}`, { method: 'DELETE' })
      toast('Dashboard deleted', dash.name, 'info')
      setDeleteDashOpen(false)
      setSelectedId(null)
      setDash(null)
      setActivePageId(null)
      setWidgetData({})
      const r = await apiRequest('/dashboards')
      const list = r.dashboards || []
      setDashboards(list)
      if (list.length) setSelectedId(list[0].id)
    } catch (e: any) {
      toast('Delete failed', e.message, 'error')
    }
  }

  const handleDeletePage = async () => {
    if (!dash || !activePageId || dash.pages.length <= 1) return
    try {
      await apiRequest(`/dashboards/pages/${activePageId}`, { method: 'DELETE' })
      toast('Page deleted', undefined, 'info')
      setDeletePageOpen(false)
      await loadDashboard(dash.id)
    } catch (e: any) {
      toast('Delete page failed', e.message, 'error')
    }
  }

  const currentPage = dash?.pages?.find((p: any) => p.id === activePageId)

  if (loading) return <Spinner label="Loading dashboards…" />

  return (
    <div>
      <PageHeader
        title="Interactive Dashboards"
        description="Power BI-inspired multi-page canvas with drag-and-drop layouts, live ECharts visuals, and cross-filtering."
        actions={
          <div className="flex flex-wrap gap-2 no-print">
            <Select className="w-52 h-9" value={selectedId || ''} onChange={(e) => setSelectedId(e.target.value)}>
              {dashboards.length === 0 ? (
                <option value="">No dashboards</option>
              ) : (
                dashboards.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)
              )}
            </Select>
            <Button variant="outline" size="sm" onClick={() => setNewDashOpen(true)}>
              <Plus className="h-3.5 w-3.5" /> New Dashboard
            </Button>
            {dash && (
              <Button
                variant="outline"
                size="sm"
                className="text-rose-600 hover:bg-rose-500/10"
                aria-label="Delete dashboard"
                title="Delete current dashboard"
                onClick={() => setDeleteDashOpen(true)}
              >
                <Trash2 className="h-3.5 w-3.5" /> Delete Dashboard
              </Button>
            )}
          </div>
        }
      />

      {!dash ? (
        <Card>
          <EmptyState
            icon={LayoutGrid}
            title="No dashboards yet"
            description="Create your first interactive BI dashboard to combine KPIs, charts, and tables."
            action={<Button onClick={() => setNewDashOpen(true)}><Plus className="h-4 w-4" /> Create Dashboard</Button>}
          />
        </Card>
      ) : (
        <div className="space-y-4">
          {/* Page Tabs + Dashboard Action Toolbar */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-2.5 no-print">
            <div className="flex items-center gap-1 flex-wrap">
              {dash.pages.map((p: any) => (
                <button
                  key={p.id}
                  onClick={() => loadDashboard(dash.id, p.id, crossFilter)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                    p.id === activePageId ? 'bg-primary text-primary-foreground' : 'bg-muted hover:bg-accent text-foreground'
                  }`}
                >
                  {p.name}
                </button>
              ))}
              <button
                onClick={async () => {
                  const p = await apiRequest(`/dashboards/${dash.id}/pages`, {
                    method: 'POST',
                    body: JSON.stringify({ name: `Page ${dash.pages.length + 1}` }),
                  })
                  loadDashboard(dash.id, p.id)
                }}
                className="px-2.5 py-1.5 rounded-lg text-xs border border-dashed border-border hover:border-primary text-muted-foreground"
              >
                + Page
              </button>
              {currentPage && (
                <button
                  onClick={async () => {
                    const p = await apiRequest(`/dashboards/pages/${currentPage.id}/duplicate`, { method: 'POST' })
                    loadDashboard(dash.id, p.id)
                    toast('Page duplicated', undefined, 'success')
                  }}
                  className="p-1.5 rounded-lg text-muted-foreground hover:bg-accent"
                  title="Duplicate current page"
                  aria-label="Duplicate page"
                >
                  <Copy className="h-3.5 w-3.5" />
                </button>
              )}
              {currentPage && dash.pages.length > 1 && (
                <button
                  onClick={() => setDeletePageOpen(true)}
                  className="p-1.5 rounded-lg text-muted-foreground hover:text-rose-500 hover:bg-rose-500/10"
                  title="Delete current page"
                  aria-label="Delete page"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {crossFilter && (
                <Badge variant="default" className="gap-1.5 cursor-pointer" onClick={() => setCrossFilter(null)}>
                  <Filter className="h-3 w-3" />
                  {crossFilter.column} = {crossFilter.value} ×
                </Badge>
              )}
              <Button variant={editMode ? 'default' : 'outline'} size="sm" onClick={() => setEditMode(!editMode)}>
                {editMode ? 'Done Editing' : 'Edit Layout'}
              </Button>
              <Button variant="outline" size="sm" onClick={() => setWidgetOpen(true)}>
                <Plus className="h-3.5 w-3.5" /> Add Widget
              </Button>
              <span
                className={`inline-flex ${!activeDatasetId ? 'cursor-not-allowed' : ''}`}
                title={!activeDatasetId ? 'Select an active dataset from the top bar first' : 'Auto-build KPIs, charts, and a preview table'}
              >
                <Button
                  size="sm"
                  disabled={!activeDatasetId}
                  loading={autoGenerating}
                  onClick={handleAutoGenerateClick}
                >
                  {!autoGenerating && <Sparkles className="h-3.5 w-3.5" />} Auto-Generate Dashboard
                </Button>
              </span>
              <Button variant="outline" size="sm" onClick={() => window.print()}>
                <Printer className="h-3.5 w-3.5" /> Print / PDF
              </Button>
            </div>
          </div>

          {/* Draggable Grid Canvas */}
          {currentPage?.widgets?.length === 0 ? (
            <Card>
              <EmptyState
                icon={Sparkles}
                title="Empty dashboard page"
                description="Add a widget manually, or auto-generate KPI cards, ECharts visuals, and a preview table from your active dataset."
                action={
                  <div className="flex flex-wrap items-center justify-center gap-2">
                    <Button variant="outline" onClick={() => setWidgetOpen(true)}>
                      <Plus className="h-4 w-4" /> Add first widget
                    </Button>
                    <span
                      className={`inline-flex ${!activeDatasetId ? 'cursor-not-allowed' : ''}`}
                      title={!activeDatasetId ? 'Select an active dataset from the top bar first' : 'Auto-build KPIs, charts, and a preview table'}
                    >
                      <Button disabled={!activeDatasetId} loading={autoGenerating} onClick={handleAutoGenerateClick}>
                        {!autoGenerating && <Sparkles className="h-4 w-4" />} Auto-Generate Dashboard
                      </Button>
                    </span>
                  </div>
                }
              />
            </Card>
          ) : (
            <div ref={gridContainerRef} className="w-full overflow-hidden">
              <GridLayout
                className="layout"
                cols={12}
                rowHeight={64}
                width={gridWidth}
                isDraggable={editMode}
                isResizable={editMode}
                onDragStop={onLayoutChange}
                onResizeStop={onLayoutChange}
                layout={(currentPage?.widgets || []).map((w: any) => ({
                  i: w.id,
                  x: w.layout_json?.x ?? 0,
                  y: w.layout_json?.y ?? 0,
                  w: w.layout_json?.w ?? 6,
                  h: w.layout_json?.h ?? 4,
                }))}
              >
              {(currentPage?.widgets || []).map((w: any) => {
                const payload = widgetData[w.id]
                const xCol = w.config_json?.x_column
                return (
                  <div
                    key={w.id}
                    className={`rounded-xl border bg-card shadow-sm flex flex-col overflow-hidden ${
                      editMode ? 'border-primary/50 cursor-move' : 'border-border'
                    }`}
                  >
                    <div className="px-3.5 py-2 border-b border-border/50 flex items-center justify-between gap-2 shrink-0">
                      <span className="text-xs font-semibold truncate">{w.title}</span>
                      {editMode && (
                        <button
                          onClick={async () => {
                            await apiRequest(`/dashboards/widgets/${w.id}`, { method: 'DELETE' })
                            loadDashboard(dash.id, activePageId || undefined, crossFilter)
                          }}
                          className="text-muted-foreground hover:text-rose-500"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                    <div className="flex-1 p-3 min-h-0 overflow-hidden">
                      {w.widget_type === 'text' ? (
                        <p className="text-sm text-muted-foreground whitespace-pre-line">{w.config_json?.text}</p>
                      ) : payload?.error ? (
                        <div className="text-xs text-rose-500 p-2">{payload.error}</div>
                      ) : w.widget_type === 'table' && payload?.columns ? (
                        <DataTable compact columns={payload.columns} rows={payload.rows || []} />
                      ) : (
                        <ChartRenderer
                          data={payload || null}
                          title={w.title}
                          height="100%"
                          onPointClick={
                            xCol && !['kpi', 'line', 'area'].includes(w.chart_type)
                              ? (val) =>
                                  setCrossFilter((prev) =>
                                    prev?.column === xCol && prev?.value === val ? null : { column: xCol, value: val },
                                  )
                              : undefined
                          }
                        />
                      )}
                    </div>
                  </div>
                )
              })}
              </GridLayout>
            </div>
          )}
        </div>
      )}

      {/* Auto-Generate Confirmation Modal */}
      <Modal open={autoModalOpen} onClose={() => setAutoModalOpen(false)} title="Auto-Generate Dashboard">
        <div className="space-y-4 text-sm">
          <p className="text-muted-foreground text-xs leading-relaxed">
            This page already has <strong>{currentPage?.widgets?.length || 0} widget(s)</strong>. How would you like to auto-generate starter KPIs, charts, and a sample table from <strong>{activeDataset?.name}</strong>?
          </p>
          <div className="flex flex-col sm:flex-row justify-end gap-2 pt-2 border-t border-border">
            <Button variant="outline" onClick={() => setAutoModalOpen(false)}>Cancel</Button>
            <Button variant="secondary" onClick={() => runAutoGenerate('new_page')}>
              Add to New Page
            </Button>
            <Button variant="destructive" onClick={() => runAutoGenerate('replace')}>
              Replace Current Page
            </Button>
          </div>
        </div>
      </Modal>

      {/* Delete Dashboard Confirmation Modal */}
      <Modal open={deleteDashOpen} onClose={() => setDeleteDashOpen(false)} title="Delete Dashboard">
        <div className="space-y-4 text-sm">
          <p className="text-xs text-muted-foreground leading-relaxed">
            Permanently delete dashboard <strong>{dash?.name}</strong> and all of its pages and widgets? This cannot be undone.
          </p>
          <div className="flex justify-end gap-2 pt-2 border-t border-border">
            <Button variant="outline" onClick={() => setDeleteDashOpen(false)}>Cancel</Button>
            <Button variant="destructive" onClick={handleDeleteDashboard}>Confirm Delete</Button>
          </div>
        </div>
      </Modal>

      {/* Delete Page Confirmation Modal */}
      <Modal open={deletePageOpen} onClose={() => setDeletePageOpen(false)} title="Delete Dashboard Page">
        <div className="space-y-4 text-sm">
          <p className="text-xs text-muted-foreground leading-relaxed">
            Remove page <strong>{currentPage?.name}</strong> and all widgets on it?
          </p>
          <div className="flex justify-end gap-2 pt-2 border-t border-border">
            <Button variant="outline" onClick={() => setDeletePageOpen(false)}>Cancel</Button>
            <Button variant="destructive" onClick={handleDeletePage}>Confirm Delete Page</Button>
          </div>
        </div>
      </Modal>

      {/* New Dashboard Modal */}
      <Modal open={newDashOpen} onClose={() => setNewDashOpen(false)} title="Create Dashboard">
        <div className="space-y-3">
          <Input value={newDashName} onChange={(e) => setNewDashName(e.target.value)} placeholder="Dashboard title" />
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setNewDashOpen(false)}>Cancel</Button>
            <Button onClick={createDash}>Create</Button>
          </div>
        </div>
      </Modal>

      {/* Add Widget Modal */}
      <Modal open={widgetOpen} onClose={() => setWidgetOpen(false)} title="Add Dashboard Widget">
        <div className="space-y-3">
          <Input value={wTitle} onChange={(e) => setWTitle(e.target.value)} placeholder="Widget title" />
          <div className="grid grid-cols-2 gap-2">
            <Select value={wType} onChange={(e) => setWType(e.target.value)}>
              <option value="chart">Chart</option>
              <option value="kpi">KPI Card</option>
              <option value="table">Data Table</option>
              <option value="text">Text Note</option>
            </Select>
            {wType !== 'text' && (
              <Select value={wDsId || activeDatasetId || ''} onChange={(e) => setWDsId(e.target.value)}>
                {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </Select>
            )}
          </div>
          {wType === 'chart' && (
            <Select value={wChartType} onChange={(e) => setWChartType(e.target.value)}>
              <option value="bar">Bar Chart</option>
              <option value="horizontal_bar">Horizontal Bar</option>
              <option value="line">Line Chart</option>
              <option value="area">Area Chart</option>
              <option value="donut">Donut Chart</option>
              <option value="pareto">Pareto Chart</option>
              <option value="scatter">Scatter Plot</option>
              <option value="histogram">Histogram</option>
              <option value="treemap">Treemap</option>
            </Select>
          )}
          {(wType === 'chart' || wType === 'kpi') && (
            <div className="grid grid-cols-3 gap-2">
              {wType === 'chart' && (
                <Select value={wX} onChange={(e) => setWX(e.target.value)}>
                  {wCols.map((c) => <option key={c} value={c}>{c}</option>)}
                </Select>
              )}
              <Select value={wY} onChange={(e) => setWY(e.target.value)}>
                <option value="">(Row Count)</option>
                {wCols.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
              <Select value={wAgg} onChange={(e) => setWAgg(e.target.value)}>
                <option value="sum">Sum</option>
                <option value="mean">Average</option>
                <option value="median">Median</option>
                <option value="count">Count</option>
                <option value="nunique">Distinct Count (NUNIQUE)</option>
                <option value="max">Max</option>
                <option value="min">Min</option>
              </Select>
            </div>
          )}
          {wType === 'text' && (
            <Input value={wText} onChange={(e) => setWText(e.target.value)} placeholder="Annotation or executive summary text…" />
          )}
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" onClick={() => setWidgetOpen(false)}>Cancel</Button>
            <Button onClick={addWidget}>Add Widget</Button>
          </div>
        </div>
      </Modal>
    </div>
  )
}
