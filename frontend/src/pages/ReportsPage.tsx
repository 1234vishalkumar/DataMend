import React, { useEffect, useState } from 'react'
import { Check, Download, FileSpreadsheet, FileText, Plus, Trash2 } from 'lucide-react'
import { apiRequest, downloadFile } from '@/lib/api'
import { useApp } from '@/store/AppContext'
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, PageHeader, Select } from '@/components/ui'
import { formatBytes, formatDateTime, stripExtensions } from '@/lib/utils'

const INCLUDED_SECTIONS: Record<string, string[]> = {
  audit_summary: [
    'Executive dataset summary & quality score',
    '6-dimension validation scorecard & rule results',
    'Column profiling table (missing, distinct, outliers, PII)',
    'Descriptive statistics summary',
    'Full data preparation & cleaning audit trail',
  ],
  quality_report: [
    '6-dimension quality scorecards',
    'Passed & failed custom validation rules',
    'Column profiling summary with PII flags',
    'Cleaning history audit trail',
  ],
  eda_report: [
    'Dataset profile overview',
    'Mean, median, std dev, min, max per numeric column',
    'Column types & outlier counts',
  ],
  dataset_export: [
    'Current cleaned dataset snapshot (original raw file untouched)',
    'Ready for Excel, BI tools, Python, or DuckDB',
  ],
}

export function ReportsPage() {
  const { datasets, activeDatasetId, toast } = useApp()
  const [reports, setReports] = useState<any[]>([])
  const [dsId, setDsId] = useState(activeDatasetId || '')
  const [reportType, setReportType] = useState('audit_summary')
  const [format, setFormat] = useState('html')
  const [name, setName] = useState('')
  const [generating, setGenerating] = useState(false)

  const load = async () => {
    const r = await apiRequest('/reports')
    setReports(r.reports || [])
  }

  useEffect(() => {
    load()
  }, [])

  useEffect(() => {
    if (!dsId && activeDatasetId) setDsId(activeDatasetId)
  }, [activeDatasetId, dsId])

  const generate = async (overrideType?: string, overrideFmt?: string) => {
    const target = dsId || activeDatasetId
    if (!target) {
      toast('Select a dataset', undefined, 'warning')
      return
    }
    const rType = overrideType || reportType
    const rFmt = overrideFmt || (rType === 'dataset_export' ? (format === 'html' ? 'csv' : format) : 'html')
    setGenerating(true)
    try {
      await apiRequest('/reports/generate', {
        method: 'POST',
        body: JSON.stringify({
          dataset_id: target,
          report_type: rType,
          file_format: rFmt,
          name: name || undefined,
        }),
      })
      setName('')
      toast('Report generated', 'Ready to download.', 'success')
      await load()
    } catch (e: any) {
      toast('Generation failed', e.message, 'error')
    } finally {
      setGenerating(false)
    }
  }

  return (
    <div>
      <PageHeader
        title="Reports & Export Center"
        description="Generate downloadable CSV, Excel, Parquet, JSON exports and print-ready audit/quality summary reports."
      />

      <div className="grid lg:grid-cols-12 gap-5 items-start">
        <Card className="lg:col-span-5">
          <CardHeader><CardTitle>Generate Report or Export</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <div>
              <label className="text-xs font-medium">Dataset</label>
              <Select value={dsId} onChange={(e) => setDsId(e.target.value)} className="mt-1">
                {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </Select>
            </div>
            <div>
              <label className="text-xs font-medium">Report Type</label>
              <Select
                value={reportType}
                onChange={(e) => {
                  const next = e.target.value
                  setReportType(next)
                  setFormat(next === 'dataset_export' ? 'csv' : 'html')
                }}
                className="mt-1"
              >
                <option value="audit_summary">Audit &amp; Analysis Summary</option>
                <option value="quality_report">Data Quality Assessment</option>
                <option value="eda_report">Statistical EDA Report</option>
                <option value="dataset_export">Cleaned Dataset Export</option>
              </Select>
            </div>
            <div>
              <label className="text-xs font-medium">Export Format</label>
              <Select value={format} onChange={(e) => setFormat(e.target.value)} className="mt-1">
                {reportType === 'dataset_export' ? (
                  <>
                    <option value="csv">CSV</option>
                    <option value="xlsx">Excel Workbook (XLSX)</option>
                    <option value="parquet">Parquet</option>
                    <option value="json">JSON</option>
                  </>
                ) : (
                  <option value="html">HTML (Print / Save as PDF)</option>
                )}
              </Select>
            </div>
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Report title (optional)" />

            <div className="rounded-lg border border-border bg-muted/30 p-3 space-y-1.5">
              <div className="text-[11px] font-semibold text-muted-foreground">Included in this output:</div>
              {(INCLUDED_SECTIONS[reportType] || []).map((item) => (
                <div key={item} className="flex items-start gap-1.5 text-[11px] text-foreground">
                  <Check className="h-3.5 w-3.5 text-emerald-500 shrink-0 mt-0.5" />
                  <span>{item}</span>
                </div>
              ))}
            </div>

            <Button className="w-full" onClick={() => generate()} loading={generating}>
              <Plus className="h-4 w-4" /> Generate Report
            </Button>
          </CardContent>
        </Card>

        <Card className="lg:col-span-7">
          <CardHeader><CardTitle>Generated Reports ({reports.length})</CardTitle></CardHeader>
          <CardContent className="space-y-2.5">
            {reports.length === 0 ? (
              <div className="py-10 text-center space-y-4">
                <div className="h-12 w-12 rounded-2xl bg-muted mx-auto flex items-center justify-center">
                  <FileSpreadsheet className="h-6 w-6 text-muted-foreground" />
                </div>
                <div>
                  <div className="text-sm font-semibold">No reports generated yet</div>
                  <p className="text-xs text-muted-foreground mt-1">Start with a one-click template for your active dataset:</p>
                </div>
                <div className="flex flex-wrap justify-center gap-2">
                  <Button size="sm" variant="outline" onClick={() => generate('audit_summary', 'html')}>Audit Summary</Button>
                  <Button size="sm" variant="outline" onClick={() => generate('quality_report', 'html')}>Quality Report</Button>
                  <Button size="sm" variant="outline" onClick={() => generate('dataset_export', 'csv')}>Cleaned CSV</Button>
                </div>
              </div>
            ) : (
              reports.map((r) => (
                <div key={r.id} className="p-3.5 rounded-lg border border-border flex items-center justify-between gap-3">
                  <div className="flex items-start gap-3 min-w-0">
                    <div className="h-9 w-9 rounded-lg bg-primary/10 text-primary flex items-center justify-center shrink-0">
                      <FileText className="h-4 w-4" />
                    </div>
                    <div className="min-w-0">
                      <div className="font-semibold text-sm truncate" title={r.name}>{r.name}</div>
                      <div className="text-xs text-muted-foreground flex items-center gap-2 mt-0.5 flex-wrap">
                        <Badge variant="outline" className="uppercase text-[10px]">{r.file_format}</Badge>
                        <span>{formatBytes(r.file_size_bytes)}</span>
                        <span>· {formatDateTime(r.created_at)}</span>
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => downloadFile(`/reports/${r.id}/download`, `${stripExtensions(r.name)}.${r.file_format}`)}
                    >
                      <Download className="h-3.5 w-3.5" /> Download
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Delete report ${r.name}`}
                      title="Delete report"
                      onClick={async () => {
                        await apiRequest(`/reports/${r.id}`, { method: 'DELETE' })
                        load()
                      }}
                    >
                      <Trash2 className="h-3.5 w-3.5 text-rose-500" />
                    </Button>
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
