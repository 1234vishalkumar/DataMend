import React, { useEffect, useRef, useState } from 'react'
import * as echarts from 'echarts'
import { BarChart3, ChevronLeft, ChevronRight, Download, Sparkles } from 'lucide-react'
import { apiRequest } from '@/lib/api'
import { useApp } from '@/store/AppContext'
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  PageHeader,
  Select,
} from '@/components/ui'
import { ChartRenderer, type ChartDataPayload } from '@/components/charts/ChartRenderer'
import { DataTable } from '@/components/data/DataTable'

const CHART_TYPES = [
  { id: 'bar', label: 'Bar' },
  { id: 'horizontal_bar', label: 'Horizontal Bar' },
  { id: 'stacked_bar', label: 'Stacked Bar' },
  { id: 'combo', label: 'Combo (Bar + Line)' },
  { id: 'line', label: 'Line' },
  { id: 'area', label: 'Area' },
  { id: 'stacked_area', label: 'Stacked Area' },
  { id: 'pie', label: 'Pie' },
  { id: 'donut', label: 'Donut' },
  { id: 'scatter', label: 'Scatter' },
  { id: 'bubble', label: 'Bubble' },
  { id: 'histogram', label: 'Histogram' },
  { id: 'boxplot', label: 'Box Plot' },
  { id: 'heatmap', label: 'Heatmap' },
  { id: 'pareto', label: 'Pareto' },
  { id: 'funnel', label: 'Funnel' },
  { id: 'treemap', label: 'Treemap' },
  { id: 'radar', label: 'Radar' },
  { id: 'gauge', label: 'Gauge' },
  { id: 'kpi', label: 'KPI' },
]

export function VisualizationStudioPage() {
  const { activeDatasetId, activeDataset, toast } = useApp()
  const [cols, setCols] = useState<string[]>([])
  const [recs, setRecs] = useState<any[]>([])
  const [chartType, setChartType] = useState('bar')
  const [xCol, setXCol] = useState('')
  const [yCol, setYCol] = useState('')
  const [seriesCol, setSeriesCol] = useState('')
  const [agg, setAgg] = useState('sum')
  const [showLabels, setShowLabels] = useState(false)
  const [axisFormat, setAxisFormat] = useState<'auto' | 'currency' | 'percent' | 'compact'>('auto')
  const [chartData, setChartData] = useState<ChartDataPayload | null>(null)
  const chartRef = useRef<echarts.ECharts | null>(null)
  const recStripRef = useRef<HTMLDivElement | null>(null)

  // AI assistant state
  const [aiQ, setAiQ] = useState('')
  const [aiLoading, setAiLoading] = useState(false)
  const [aiMessages, setAiMessages] = useState<any[]>([])

  useEffect(() => {
    if (!activeDatasetId) return
    Promise.all([
      apiRequest(`/datasets/${activeDatasetId}`),
      apiRequest(`/charts/${activeDatasetId}/recommend`),
    ]).then(([ds, recRes]) => {
      const c = (ds.columns || []).map((x: any) => x.name)
      setCols(c)
      const list = recRes.recommendations || []
      setRecs(list)
      if (list[0]) {
        setChartType(list[0].chart_type)
        setXCol(list[0].x_column || c[0] || '')
        setYCol(list[0].y_column || '')
        setAgg(list[0].aggregation || 'sum')
      }
    }).catch(() => {})
  }, [activeDatasetId])

  useEffect(() => {
    if (!activeDatasetId || !chartType) return
    if (!['kpi', 'gauge', 'heatmap'].includes(chartType) && !xCol && !yCol) return
    apiRequest(`/charts/${activeDatasetId}/query`, {
      method: 'POST',
      body: JSON.stringify({
        chart_type: chartType,
        x_column: xCol || null,
        y_column: yCol || null,
        series_column: seriesCol || null,
        aggregation: agg,
      }),
    })
      .then(setChartData)
      .catch((e) => toast('Chart query error', e.message, 'error'))
  }, [activeDatasetId, chartType, xCol, yCol, seriesCol, agg])

  const exportPng = () => {
    if (!chartRef.current) return
    const url = chartRef.current.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#fff' })
    const a = document.createElement('a')
    a.href = url
    a.download = `datamend_${chartType}.png`
    a.click()
  }

  const askAi = async () => {
    if (!activeDatasetId || !aiQ.trim()) return
    const q = aiQ.trim()
    setAiQ('')
    setAiLoading(true)
    try {
      const res = await apiRequest('/ai/ask', {
        method: 'POST',
        body: JSON.stringify({ dataset_id: activeDatasetId, question: q }),
      })
      setAiMessages((prev) => [res, ...prev])
    } catch (e: any) {
      toast('Assistant error', e.message, 'error')
    } finally {
      setAiLoading(false)
    }
  }

  if (!activeDatasetId) {
    return <Card><EmptyState icon={BarChart3} title="Select a dataset" description="Choose a dataset to explore smart chart recommendations and build custom ECharts visuals." /></Card>
  }

  return (
    <div>
      <PageHeader
        title="Visualization Studio & AI Assistant"
        description={`Apache ECharts builder with type-aware recommendations for ${activeDataset?.name || ''}.`}
        actions={
          <Button variant="outline" size="sm" onClick={exportPng}>
            <Download className="h-3.5 w-3.5" /> Export PNG
          </Button>
        }
      />

      {/* Smart Recommendations Strip with scroll arrows */}
      {recs.length > 0 && (
        <div className="mb-4 relative">
          <div className="flex items-center justify-between mb-1.5">
            <div className="text-xs font-semibold text-muted-foreground">Recommended Charts (based on detected column types)</div>
            <div className="flex items-center gap-1">
              <Button variant="outline" size="icon" className="h-6 w-6" aria-label="Scroll left" onClick={() => recStripRef.current?.scrollBy({ left: -260, behavior: 'smooth' })}>
                <ChevronLeft className="h-3.5 w-3.5" />
              </Button>
              <Button variant="outline" size="icon" className="h-6 w-6" aria-label="Scroll right" onClick={() => recStripRef.current?.scrollBy({ left: 260, behavior: 'smooth' })}>
                <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
          <div ref={recStripRef} className="flex gap-2 overflow-x-auto pb-1 scroll-smooth">
            {recs.map((r, idx) => (
              <button
                key={idx}
                title={r.reason || r.title}
                onClick={() => {
                  setChartType(r.chart_type)
                  setXCol(r.x_column || '')
                  setYCol(r.y_column || '')
                  setAgg(r.aggregation || 'sum')
                }}
                className="shrink-0 text-left px-3 py-2 rounded-lg border border-border bg-card hover:border-primary/50 hover:bg-primary/5 transition-colors max-w-[230px]"
              >
                <div className="flex items-center gap-1.5">
                  <Badge variant="outline" className="uppercase text-[9px]">{r.chart_type}</Badge>
                </div>
                <div className="text-xs font-medium mt-1 truncate">{r.title}</div>
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="grid lg:grid-cols-12 gap-5 mb-6 items-start">
        {/* Compact Config Panel */}
        <Card className="lg:col-span-3">
          <CardHeader><CardTitle>Chart Configuration</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <div>
              <label className="text-xs font-medium">Chart Type</label>
              <Select value={chartType} onChange={(e) => setChartType(e.target.value)} className="mt-1">
                {CHART_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
              </Select>
            </div>
            <div>
              <label className="text-xs font-medium">X-Axis / Category</label>
              <Select value={xCol} onChange={(e) => setXCol(e.target.value)} className="mt-1">
                <option value="">(None)</option>
                {cols.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
            </div>
            <div>
              <label className="text-xs font-medium">Y-Axis / Measure</label>
              <Select value={yCol} onChange={(e) => setYCol(e.target.value)} className="mt-1">
                <option value="">(Row Count)</option>
                {cols.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
            </div>
            <div>
              <label className="text-xs font-medium">Split / Series (optional)</label>
              <Select value={seriesCol} onChange={(e) => setSeriesCol(e.target.value)} className="mt-1">
                <option value="">(None)</option>
                {cols.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
            </div>
            <div>
              <label className="text-xs font-medium">Aggregation</label>
              <Select value={agg} onChange={(e) => setAgg(e.target.value)} className="mt-1">
                <option value="sum">Sum</option>
                <option value="mean">Average</option>
                <option value="median">Median</option>
                <option value="count">Count</option>
                <option value="min">Min</option>
                <option value="max">Max</option>
                <option value="nunique">Distinct Count</option>
                <option value="corr">Correlation Matrix</option>
              </Select>
            </div>
            <div>
              <label className="text-xs font-medium">Axis Formatting</label>
              <Select value={axisFormat} onChange={(e) => setAxisFormat(e.target.value as any)} className="mt-1">
                <option value="auto">Auto (Compact)</option>
                <option value="currency">Currency ($)</option>
                <option value="percent">Percent (%)</option>
                <option value="compact">K / M / B</option>
              </Select>
            </div>
            <label className="flex items-center gap-2 text-xs pt-1 cursor-pointer">
              <input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} />
              Show data labels
            </label>
          </CardContent>
        </Card>

        {/* Live ECharts Canvas */}
        <Card className="lg:col-span-9">
          <CardHeader>
            <CardTitle>
              {CHART_TYPES.find((t) => t.id === chartType)?.label || chartType} — {yCol ? `${agg}(${yCol})` : 'Count'} {xCol ? `by ${xCol}` : ''}
            </CardTitle>
            {chartData?.total_rows !== undefined && (
              <Badge variant="outline">{chartData.total_rows.toLocaleString()} rows aggregated</Badge>
            )}
          </CardHeader>
          <CardContent>
            <ChartRenderer data={chartData} height={380} showLabels={showLabels} axisFormat={axisFormat} chartRefOut={chartRef} />
          </CardContent>
        </Card>
      </div>

      {/* AI Data Assistant Panel (Real DuckDB SQL backing every answer) */}
      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-primary" />
            <CardTitle>AI Data Assistant (SQL-Grounded, Zero Fabricated Stats)</CardTitle>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex gap-2">
            <Input
              value={aiQ}
              onChange={(e) => setAiQ(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && askAi()}
              placeholder={
                cols.length >= 2
                  ? `Ask e.g. "Top 5 ${xCol || cols[0]} by ${yCol || cols[1]}", "Average ${yCol || cols[1]}", or "Why is quality low?"`
                  : 'Ask a question about your active dataset…'
              }
            />
            <Button onClick={askAi} loading={aiLoading}>Ask</Button>
          </div>
          {aiMessages.length > 0 && (
            <div className="space-y-3">
              {aiMessages.map((m, i) => (
                <div key={i} className="p-4 rounded-xl border border-border bg-muted/20 space-y-2.5 text-xs">
                  <div className="font-semibold text-sm">Q: {m.question}</div>
                  <div className="whitespace-pre-line text-foreground">{m.answer.replace(/\*\*/g, '')}</div>
                  {m.sql && (
                    <pre className="p-2.5 rounded-lg bg-slate-950 text-blue-200 font-mono text-[11px] overflow-x-auto">
                      {m.sql}
                    </pre>
                  )}
                  {m.data_preview?.length > 0 && m.result_columns?.length > 0 && (
                    <DataTable compact columns={m.result_columns} rows={m.data_preview} />
                  )}
                  <div className="text-[11px] text-muted-foreground italic">{m.uncertainty_note}</div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
