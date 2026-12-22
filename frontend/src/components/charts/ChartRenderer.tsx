import React, { useEffect, useRef } from 'react'
import * as echarts from 'echarts'
import { useApp } from '@/store/AppContext'
import { formatCompact, formatNumber } from '@/lib/utils'

const PALETTE = ['#3b82f6', '#10b981', '#8b5cf6', '#f59e0b', '#ec4899', '#06b6d4', '#f97316', '#6366f1']

export interface ChartDataPayload {
  chart_type: string
  categories?: string[]
  y_categories?: string[]
  series?: { name: string; data: number[] }[]
  pie_data?: { name: string; value: number }[]
  points?: any[][]
  matrix?: any[][]
  box_data?: number[][]
  kpi_value?: number
  unit?: string
  label?: string
  x_label?: string
  y_label?: string
  total_rows?: number
  center_label?: string
  center_sublabel?: string
}

export function ChartRenderer({
  data,
  height = 280,
  title,
  showLabels = false,
  axisFormat = 'auto',
  onPointClick,
  chartRefOut,
}: {
  data: ChartDataPayload | null
  height?: number | string
  title?: string
  showLabels?: boolean
  axisFormat?: 'auto' | 'currency' | 'percent' | 'compact'
  onPointClick?: (category: string) => void
  chartRefOut?: React.MutableRefObject<echarts.ECharts | null>
}) {
  const elRef = useRef<HTMLDivElement | null>(null)
  const instRef = useRef<echarts.ECharts | null>(null)
  const { theme } = useApp()

  const isDark = theme === 'dark'
  const textColor = isDark ? '#cbd5e1' : '#334155'
  const mutedColor = isDark ? '#64748b' : '#94a3b8'
  const gridColor = isDark ? 'rgba(148,163,184,0.12)' : 'rgba(15,23,42,0.08)'

  useEffect(() => {
    if (!elRef.current || !data || data.chart_type === 'kpi') return
    if (!instRef.current) {
      instRef.current = echarts.init(elRef.current)
    }
    const chart = instRef.current
    if (chartRefOut) chartRefOut.current = chart

    const option = buildOption(data, { textColor, mutedColor, gridColor, isDark, showLabels, axisFormat, title })
    chart.setOption(option, true)

    chart.off('click')
    if (onPointClick) {
      chart.on('click', (params: any) => {
        if (params?.name) onPointClick(String(params.name))
      })
    }

    const ro = new ResizeObserver(() => chart.resize())
    ro.observe(elRef.current)
    return () => {
      ro.disconnect()
    }
  }, [data, isDark, showLabels, title, onPointClick])

  useEffect(() => {
    return () => {
      instRef.current?.dispose()
      instRef.current = null
    }
  }, [])

  if (!data) {
    return (
      <div className="flex items-center justify-center text-xs text-muted-foreground" style={{ height }}>
        No chart data loaded yet
      </div>
    )
  }

  if (data.chart_type === 'kpi') {
    const isPct = data.unit === '%' || Boolean(data.label?.includes('%'))
    const isCount = data.label === 'Row Count'
    const formatted =
      data.kpi_value === undefined
        ? '—'
        : isPct
          ? `${formatNumber(data.kpi_value, 1)}%`
          : isCount
            ? formatNumber(data.kpi_value, 0)
            : Math.abs(data.kpi_value) >= 1000
              ? formatCompact(data.kpi_value)
              : Number.isInteger(data.kpi_value)
                ? formatNumber(data.kpi_value, 0)
                : formatNumber(data.kpi_value, 2)
    return (
      <div className="flex flex-col justify-center h-full px-1 py-2">
        <div className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
          {data.label || title}
        </div>
        <div className="text-3xl font-bold tracking-tight mt-1.5 text-foreground">
          {formatted}
        </div>
        <div className="text-[11px] text-muted-foreground mt-1">
          Computed across {formatNumber(data.total_rows || 0)} filtered rows
        </div>
      </div>
    )
  }

  return <div ref={elRef} style={{ width: '100%', height }} />
}

function buildOption(
  data: ChartDataPayload,
  ctx: {
    textColor: string
    mutedColor: string
    gridColor: string
    isDark: boolean
    showLabels: boolean
    axisFormat: 'auto' | 'currency' | 'percent' | 'compact'
    title?: string
  },
): echarts.EChartsOption {
  const { textColor, mutedColor, gridColor, showLabels, axisFormat } = ctx
  const fmtAxis = (v: number) => {
    if (axisFormat === 'currency') return `$${formatCompact(v)}`
    if (axisFormat === 'percent') return `${v}%`
    if (axisFormat === 'compact') return formatCompact(v)
    return Math.abs(v) >= 1000 ? formatCompact(v) : String(v)
  }
  const baseTooltip = {
    backgroundColor: ctx.isDark ? '#0f172a' : '#ffffff',
    borderColor: ctx.isDark ? '#334155' : '#e2e8f0',
    textStyle: { color: textColor, fontSize: 12 },
  }
  const t = data.chart_type

  if (t === 'pie' || t === 'donut') {
    return {
      color: PALETTE,
      tooltip: { ...baseTooltip, trigger: 'item', formatter: '{b}: {c} ({d}%)' },
      legend: { bottom: 0, textStyle: { color: mutedColor, fontSize: 11 } },
      graphic:
        t === 'donut' && data.center_label
          ? [
              {
                type: 'text',
                left: 'center',
                top: '38%',
                style: {
                  text: data.center_label,
                  fill: textColor,
                  fontSize: 22,
                  fontWeight: 700,
                },
              },
              ...(data.center_sublabel
                ? [
                    {
                      type: 'text' as const,
                      left: 'center',
                      top: '49%',
                      style: {
                        text: data.center_sublabel,
                        fill: mutedColor,
                        fontSize: 10,
                      },
                    },
                  ]
                : []),
            ]
          : undefined,
      series: [
        {
          type: 'pie',
          radius: t === 'donut' ? ['50%', '75%'] : '70%',
          center: ['50%', '44%'],
          itemStyle: { borderRadius: 6, borderColor: ctx.isDark ? '#0f172a' : '#fff', borderWidth: 2 },
          label: { show: showLabels, color: textColor, fontSize: 11 },
          data: data.pie_data || [],
        },
      ],
    }
  }

  if (t === 'funnel') {
    return {
      color: PALETTE,
      tooltip: { ...baseTooltip, trigger: 'item' },
      series: [
        {
          type: 'funnel',
          left: '10%',
          width: '80%',
          label: { show: true, color: textColor },
          data: (data.pie_data || []).sort((a, b) => b.value - a.value),
        },
      ],
    }
  }

  if (t === 'treemap') {
    return {
      color: PALETTE,
      tooltip: { ...baseTooltip, trigger: 'item' },
      series: [
        {
          type: 'treemap',
          roam: false,
          label: { show: true, color: '#fff' },
          data: data.pie_data || [],
        },
      ],
    }
  }

  if (t === 'gauge') {
    return {
      color: PALETTE,
      series: [
        {
          type: 'gauge',
          progress: { show: true, width: 12 },
          axisLine: { lineStyle: { width: 12, color: [[1, gridColor]] } },
          axisLabel: { color: mutedColor, fontSize: 10 },
          detail: { valueAnimation: true, fontSize: 24, color: textColor, formatter: '{value}' },
          data: [{ value: Math.round((data.kpi_value || 0) * 10) / 10, name: data.label || '' }],
        },
      ],
    }
  }

  if (t === 'heatmap') {
    return {
      tooltip: { ...baseTooltip, position: 'top' },
      grid: { left: 80, right: 24, top: 18, bottom: 60 },
      xAxis: { type: 'category', data: data.categories || [], axisLabel: { color: mutedColor, rotate: 28, fontSize: 10 } },
      yAxis: { type: 'category', data: data.y_categories || [], axisLabel: { color: mutedColor, fontSize: 10 } },
      visualMap: {
        min: -1,
        max: 1,
        calculable: true,
        orient: 'horizontal',
        left: 'center',
        bottom: 0,
        textStyle: { color: mutedColor, fontSize: 10 },
        inRange: { color: ['#ef4444', '#f8fafc', '#3b82f6'] },
      },
      series: [
        {
          type: 'heatmap',
          data: data.matrix || [],
          label: { show: (data.categories?.length || 0) <= 10, fontSize: 10, color: '#0f172a' },
        },
      ],
    }
  }

  if (t === 'scatter' || t === 'bubble') {
    return {
      color: PALETTE,
      tooltip: { ...baseTooltip, trigger: 'item' },
      grid: { left: 68, right: 24, top: 24, bottom: 48 },
      xAxis: {
        name: data.x_label || '',
        nameLocation: 'middle',
        nameGap: 28,
        nameTextStyle: { color: mutedColor, fontSize: 11 },
        axisLabel: { color: mutedColor, formatter: fmtAxis },
        splitLine: { lineStyle: { color: gridColor } },
      },
      yAxis: {
        name: data.y_label || '',
        nameLocation: 'middle',
        nameGap: 48,
        nameTextStyle: { color: mutedColor, fontSize: 11 },
        axisLabel: { color: mutedColor, formatter: fmtAxis },
        splitLine: { lineStyle: { color: gridColor } },
      },
      series: [
        {
          type: 'scatter',
          symbolSize: t === 'bubble' ? (val: any) => Math.max(8, Math.min(34, Math.sqrt(Math.abs(Number(val[2] || 64))))) : 9,
          itemStyle: { opacity: 0.78 },
          data: data.points || [],
        },
      ],
    }
  }

  if (t === 'boxplot') {
    return {
      color: PALETTE,
      tooltip: { ...baseTooltip, trigger: 'item' },
      grid: { left: 48, right: 20, top: 20, bottom: 46 },
      xAxis: { type: 'category', data: data.categories || [], axisLabel: { color: mutedColor, rotate: 20 } },
      yAxis: { type: 'value', axisLabel: { color: mutedColor }, splitLine: { lineStyle: { color: gridColor } } },
      series: [{ type: 'boxplot', data: data.box_data || [], itemStyle: { borderColor: '#3b82f6', color: 'rgba(59,130,246,0.18)' } }],
    }
  }

  if (t === 'radar') {
    const firstSeries = data.series?.[0]?.data || []
    const maxV = Math.max(...firstSeries.map((v) => Math.abs(v || 0)), 1)
    return {
      color: PALETTE,
      tooltip: { ...baseTooltip },
      radar: {
        indicator: (data.categories || []).slice(0, 8).map((c) => ({ name: c, max: maxV * 1.15 })),
        axisName: { color: mutedColor, fontSize: 10 },
      },
      series: [{ type: 'radar', data: [{ value: firstSeries.slice(0, 8), name: data.series?.[0]?.name || 'Value' }], areaStyle: { opacity: 0.2 } }],
    }
  }

  if (t === 'pareto' && data.series && data.series.length >= 2) {
    return {
      color: PALETTE,
      tooltip: { ...baseTooltip, trigger: 'axis' },
      legend: { bottom: 0, textStyle: { color: mutedColor, fontSize: 11 } },
      grid: { left: 52, right: 48, top: 20, bottom: 54 },
      xAxis: { type: 'category', data: data.categories || [], axisLabel: { color: mutedColor, rotate: 20, fontSize: 10 } },
      yAxis: [
        { type: 'value', axisLabel: { color: mutedColor, fontSize: 10 }, splitLine: { lineStyle: { color: gridColor } } },
        { type: 'value', min: 0, max: 100, axisLabel: { color: mutedColor, formatter: '{value}%', fontSize: 10 }, splitLine: { show: false } },
      ],
      series: [
        { name: data.series[0].name, type: 'bar', data: data.series[0].data, itemStyle: { borderRadius: [4, 4, 0, 0] } },
        { name: data.series[1].name, type: 'line', yAxisIndex: 1, smooth: true, data: data.series[1].data, itemStyle: { color: '#f59e0b' } },
      ],
    }
  }

  const isHorizontal = t === 'horizontal_bar'
  const isStacked = t === 'stacked_bar' || t === 'stacked_area'
  const isCombo = t === 'combo'
  const isLine = t === 'line' || t === 'area' || t === 'stacked_area'
  const series: echarts.SeriesOption[] = (data.series || []).map((s, idx) =>
    isLine || (isCombo && idx > 0)
      ? {
          name: s.name,
          type: 'line' as const,
          smooth: true,
          stack: isStacked ? 'total' : undefined,
          areaStyle: t === 'area' || t === 'stacked_area' ? { opacity: 0.18 } : undefined,
          label: { show: showLabels, position: 'top' as const, fontSize: 10, color: textColor },
          data: s.data,
        }
      : {
          name: s.name,
          type: 'bar' as const,
          stack: isStacked ? 'total' : undefined,
          itemStyle: { borderRadius: isHorizontal ? [0, 4, 4, 0] : [4, 4, 0, 0] },
          label: { show: showLabels, position: (isHorizontal ? 'right' : 'top') as 'right' | 'top', fontSize: 10, color: textColor },
          data: s.data,
        },
  )

  return {
    color: PALETTE,
    tooltip: { ...baseTooltip, trigger: 'axis' },
    legend: series.length > 1 ? { bottom: 0, textStyle: { color: mutedColor, fontSize: 11 } } : undefined,
    grid: { left: isHorizontal ? 90 : 52, right: 20, top: 18, bottom: series.length > 1 ? 48 : 38 },
    xAxis: isHorizontal
      ? { type: 'value', axisLabel: { color: mutedColor, fontSize: 10 }, splitLine: { lineStyle: { color: gridColor } } }
      : { type: 'category', data: data.categories || [], axisLabel: { color: mutedColor, fontSize: 10, rotate: (data.categories?.length || 0) > 8 ? 24 : 0 } },
    yAxis: isHorizontal
      ? { type: 'category', data: data.categories || [], axisLabel: { color: mutedColor, fontSize: 10 } }
      : { type: 'value', axisLabel: { color: mutedColor, fontSize: 10 }, splitLine: { lineStyle: { color: gridColor } } },
    series,
  }
}
