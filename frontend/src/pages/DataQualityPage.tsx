import React, { useEffect, useState } from 'react'
import { AlertCircle, CheckCircle2, ChevronDown, ChevronRight, Download, Play, Plus, ShieldCheck, Trash2 } from 'lucide-react'
import { apiRequest, downloadFile } from '@/lib/api'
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
  ScoreBar,
  Select,
} from '@/components/ui'
import { formatDate } from '@/lib/utils'

export function DataQualityPage() {
  const { activeDatasetId, activeDataset, refreshDatasets, toast } = useApp()
  const [rules, setRules] = useState<any[]>([])
  const [results, setResults] = useState<any[]>([])
  const [baseline, setBaseline] = useState<any | null>(null)
  const [drift, setDrift] = useState<any[]>([])
  const [expandedDrift, setExpandedDrift] = useState<Record<string, boolean>>({})
  const [columns, setColumns] = useState<string[]>([])
  const [columnTypes, setColumnTypes] = useState<Record<string, string>>({})
  const [running, setRunning] = useState(false)

  // New rule form
  const [name, setName] = useState('')
  const [dimension, setDimension] = useState('validity')
  const [ruleType, setRuleType] = useState('range')
  const [col, setCol] = useState('')
  const [minVal, setMinVal] = useState('')
  const [maxVal, setMaxVal] = useState('')
  const [pattern, setPattern] = useState('')
  const [severity, setSeverity] = useState('warning')

  const load = async (dsId: string) => {
    try {
      const [r, res, dr, ds, base] = await Promise.all([
        apiRequest(`/quality/rules?dataset_id=${dsId}`),
        apiRequest(`/quality/${dsId}/results`),
        apiRequest(`/quality/${dsId}/drift`),
        apiRequest(`/datasets/${dsId}`),
        apiRequest(`/quality/${dsId}/baseline`).catch(() => null),
      ])
      setRules(r.rules || [])
      setResults(res.results || [])
      setDrift(dr.events || [])
      setBaseline(base)
      const cols = (ds.columns || []).map((c: any) => c.name)
      const typeMap: Record<string, string> = {}
      for (const c of ds.columns || []) typeMap[c.name] = c.inferred_type
      setColumns(cols)
      setColumnTypes(typeMap)
      if (!col && cols.length) setCol(cols[0])
    } catch (e: any) {
      toast('Error loading quality data', e.message, 'error')
    }
  }

  useEffect(() => {
    if (activeDatasetId) load(activeDatasetId)
  }, [activeDatasetId])

  const runValidation = async () => {
    if (!activeDatasetId) return
    setRunning(true)
    try {
      const res = await apiRequest(`/quality/${activeDatasetId}/validate`, { method: 'POST' })
      toast('Validation completed', `Overall score: ${res.overall_score}/100 (${res.rules_passed}/${res.rules_total} passed)`, res.rules_failed ? 'warning' : 'success')
      await refreshDatasets()
      await load(activeDatasetId)
    } catch (e: any) {
      toast('Validation failed', e.message, 'error')
    } finally {
      setRunning(false)
    }
  }

  const numericColumns = columns.filter((c) => columnTypes[c] === 'integer' || columnTypes[c] === 'float')
  const selectableColumns = ruleType === 'range' ? numericColumns : columns

  useEffect(() => {
    if (ruleType === 'range' && numericColumns.length > 0 && !numericColumns.includes(col)) {
      setCol(numericColumns[0])
    } else if (ruleType !== 'range' && ruleType !== 'expression' && columns.length > 0 && !columns.includes(col)) {
      setCol(columns[0])
    }
  }, [ruleType, columns, numericColumns, col])

  const ruleValidationError: string | null = (() => {
    if (!name.trim()) return null
    if (ruleType === 'range') {
      if (numericColumns.length === 0) {
        return 'This dataset has no numeric columns available for a Numeric Range rule.'
      }
      if (minVal.trim() === '' && maxVal.trim() === '') {
        return 'Enter at least a Min value or Max value for a Numeric Range rule.'
      }
      if (minVal.trim() !== '' && maxVal.trim() !== '' && Number(minVal) > Number(maxVal)) {
        return 'Min value cannot be greater than Max value.'
      }
    }
    return null
  })()

  const canSubmitRule =
    Boolean(name.trim()) &&
    !ruleValidationError &&
    !(ruleType === 'range' && (numericColumns.length === 0 || (minVal.trim() === '' && maxVal.trim() === '')))

  const createRule = async () => {
    if (!name.trim() || !activeDatasetId || !canSubmitRule) return
    const cfg: any = {}
    if (ruleType === 'range') {
      if (minVal !== '') cfg.min = Number(minVal)
      if (maxVal !== '') cfg.max = Number(maxVal)
    } else if (ruleType === 'regex') {
      cfg.pattern = pattern
    } else if (ruleType === 'expression') {
      cfg.expression = pattern
    }
    try {
      await apiRequest('/quality/rules', {
        method: 'POST',
        body: JSON.stringify({
          dataset_id: activeDatasetId,
          name,
          dimension,
          rule_type: ruleType,
          column_name: ruleType === 'expression' ? null : col,
          config_json: cfg,
          severity,
        }),
      })
      setName('')
      setMinVal('')
      setMaxVal('')
      setPattern('')
      toast('Quality rule created', undefined, 'success')
      await load(activeDatasetId)
    } catch (e: any) {
      toast('Failed to create rule', e.message, 'error')
    }
  }

  if (!activeDatasetId) {
    return <Card><EmptyState icon={ShieldCheck} title="Select a dataset" description="Choose a dataset to validate quality across all 6 dimensions." /></Card>
  }

  const latest = results[0]
  const effectiveScores = latest || baseline
  const dims = effectiveScores?.dimension_scores || {
    completeness: 0,
    uniqueness: 0,
    validity: 0,
    consistency: 0,
    accuracy: 0,
    timeliness: 0,
  }

  return (
    <div>
      <PageHeader
        title="Data Quality Management"
        description={`6-dimension quality assessment, validation rules, and schema drift tracking for ${activeDataset?.name || ''}.`}
        actions={
          <Button onClick={runValidation} loading={running}>
            <Play className="h-4 w-4" /> Run Validation Now
          </Button>
        }
      />

      {/* 6 Dimension Scorecards */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3 mb-6">
        {Object.entries(dims).map(([k, v]: [string, any]) => (
          <Card key={k}>
            <CardContent className="p-3.5 space-y-2">
              <div className="text-[11px] font-medium text-muted-foreground capitalize">{k}</div>
              <div className="text-xl font-bold">{effectiveScores ? `${v}%` : '—'}</div>
              <ScoreBar score={effectiveScores ? Number(v) : 0} />
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="grid lg:grid-cols-12 gap-5">
        {/* Rules Builder */}
        <Card className="lg:col-span-5">
          <CardHeader><CardTitle>Create Validation Rule</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Rule name (e.g. Price > 0)" />
            <div className="space-y-2">
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Quality Dimension</label>
                <Select value={dimension} onChange={(e) => setDimension(e.target.value)} className="mt-1">
                  <option value="completeness">Completeness</option>
                  <option value="uniqueness">Uniqueness</option>
                  <option value="validity">Validity</option>
                  <option value="consistency">Consistency</option>
                  <option value="accuracy">Accuracy</option>
                  <option value="timeliness">Timeliness</option>
                </Select>
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Validation Rule Type</label>
                <Select value={ruleType} onChange={(e) => setRuleType(e.target.value)} className="mt-1">
                  <option value="not_null">Not Null</option>
                  <option value="unique">Unique</option>
                  <option value="range">Numeric Range</option>
                  <option value="regex">Regex Match</option>
                  <option value="date_valid">Valid Date</option>
                  <option value="expression">Custom Expression</option>
                </Select>
              </div>
            </div>
            {ruleType !== 'expression' && (
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">
                  {ruleType === 'range' ? 'Numeric Column' : 'Column'}
                </label>
                <Select value={col} onChange={(e) => setCol(e.target.value)} className="mt-1" disabled={selectableColumns.length === 0}>
                  {selectableColumns.length === 0 ? (
                    <option value="">No numeric columns available</option>
                  ) : (
                    selectableColumns.map((c) => (
                      <option key={c} value={c}>
                        {c}{columnTypes[c] ? ` (${columnTypes[c]})` : ''}
                      </option>
                    ))
                  )}
                </Select>
              </div>
            )}
            {ruleType === 'range' && (
              <div className="grid grid-cols-2 gap-2">
                <Input type="number" value={minVal} onChange={(e) => setMinVal(e.target.value)} placeholder="Min value" />
                <Input type="number" value={maxVal} onChange={(e) => setMaxVal(e.target.value)} placeholder="Max value" />
              </div>
            )}
            {ruleType === 'range' && (minVal.trim() === '' && maxVal.trim() === '' || ruleValidationError) && (
              <div className="text-[11px] text-amber-700 dark:text-amber-400 bg-amber-500/10 border border-amber-500/20 rounded-md px-3 py-1.5">
                {ruleValidationError || 'Enter at least one bound (Min value or Max value) to save a Numeric Range rule.'}
              </div>
            )}
            {(ruleType === 'regex' || ruleType === 'expression') && (
              <Input value={pattern} onChange={(e) => setPattern(e.target.value)} placeholder={ruleType === 'regex' ? 'e.g. ^ORD-\\d+$' : 'e.g. profit <= revenue'} />
            )}
            <Select value={severity} onChange={(e) => setSeverity(e.target.value)}>
              <option value="info">Severity: Info</option>
              <option value="warning">Severity: Warning</option>
              <option value="critical">Severity: Critical</option>
            </Select>
            <span
              className={`block ${!canSubmitRule ? 'cursor-not-allowed' : ''}`}
              title={!canSubmitRule ? (ruleValidationError || 'Enter a rule name and required bounds first') : undefined}
            >
              <Button className="w-full" onClick={createRule} disabled={!canSubmitRule}>
                <Plus className="h-4 w-4" /> Add Rule
              </Button>
            </span>

            <div className="pt-3 border-t border-border space-y-2 max-h-64 overflow-y-auto">
              <div className="text-xs font-semibold text-muted-foreground">Configured Rules ({rules.length})</div>
              {rules.map((r) => (
                <div key={r.id} className="p-2.5 rounded-lg border border-border flex items-center justify-between text-xs">
                  <div className="min-w-0">
                    <div className="font-medium truncate">{r.name}</div>
                    <div className="text-muted-foreground capitalize">{r.dimension} · {r.rule_type}{r.column_name ? ` (${r.column_name})` : ''}</div>
                  </div>
                  <button
                    aria-label={`Delete rule ${r.name}`}
                    title={`Delete rule ${r.name}`}
                    onClick={async () => {
                      await apiRequest(`/quality/rules/${r.id}`, { method: 'DELETE' })
                      load(activeDatasetId)
                    }}
                    className="p-1 text-muted-foreground hover:text-rose-500"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>

        {/* Latest Validation Results & Drift */}
        <div className="lg:col-span-7 space-y-5">
          <Card>
            <CardHeader>
              <CardTitle>Latest Validation Report</CardTitle>
              {latest && <Badge variant={latest.rules_failed ? 'warning' : 'success'}>Score: {latest.overall_score}/100</Badge>}
            </CardHeader>
            <CardContent>
              {!latest ? (
                <div className="py-10 text-center space-y-2 text-xs text-muted-foreground">
                  <div className="text-sm font-medium text-foreground">No saved validation snapshot yet</div>
                  <p className="max-w-md mx-auto">
                    Baseline 6-dimension scores above are computed live from your dataset profile. Click <strong>Run Validation Now</strong> to evaluate all configured custom rules and save a historical audit snapshot.
                  </p>
                </div>
              ) : (
                <div className="space-y-2.5">
                  {latest.details.map((d: any, i: number) => (
                    <div key={i} className="p-3 rounded-lg border border-border flex items-start justify-between gap-3 text-xs">
                      <div className="flex items-start gap-2.5">
                        {d.passed ? <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0 mt-0.5" /> : <AlertCircle className="h-4 w-4 text-rose-500 shrink-0 mt-0.5" />}
                        <div>
                          <div className="font-semibold">{d.name}</div>
                          <div className="text-muted-foreground mt-0.5">{d.message}</div>
                          {d.sample_failures?.length > 0 && (
                            <div className="font-mono text-[11px] text-rose-600 dark:text-rose-400 mt-1">
                              Sample failing values: {d.sample_failures.join(', ')}
                            </div>
                          )}
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {!d.passed && d.rule_id && (
                          <Button
                            size="sm"
                            variant="outline"
                            title="Download failing rows as CSV"
                            onClick={() => downloadFile(`/quality/${activeDatasetId}/failing-rows/${d.rule_id}`, `failing_${d.name}.csv`)}
                          >
                            <Download className="h-3 w-3" /> CSV
                          </Button>
                        )}
                        <Badge variant={d.passed ? 'success' : 'danger'}>{d.pass_rate}%</Badge>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle>Schema Drift Events ({drift.length})</CardTitle></CardHeader>
            <CardContent>
              {drift.length === 0 ? (
                <div className="py-6 text-center text-xs text-muted-foreground">No unexpected schema drift events detected across versions.</div>
              ) : (
                <div className="space-y-2">
                  {drift.map((ev) => {
                    const isOpen = Boolean(expandedDrift[ev.id])
                    const tc = ev.changes?.type_changes || []
                    const added = ev.changes?.added_columns || []
                    const removed = ev.changes?.removed_columns || []
                    return (
                      <div key={ev.id} className="rounded-lg border border-border overflow-hidden text-xs">
                        <div className="p-3 flex items-center justify-between gap-2">
                          <div>
                            <div className="font-medium">v{ev.from_version} → v{ev.to_version} ({ev.severity})</div>
                            <div className="text-muted-foreground">
                              +{added.length} added · -{removed.length} removed · {tc.length} type changed · {formatDate(ev.created_at)}
                            </div>
                          </div>
                          <div className="flex items-center gap-1.5 shrink-0">
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setExpandedDrift((prev) => ({ ...prev, [ev.id]: !prev[ev.id] }))}
                            >
                              {isOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                              View Diff
                            </Button>
                            {!ev.acknowledged ? (
                              <Button size="sm" variant="outline" onClick={async () => {
                                await apiRequest(`/quality/drift/${ev.id}/acknowledge`, { method: 'POST' })
                                load(activeDatasetId)
                              }}>Acknowledge</Button>
                            ) : <Badge variant="outline">Reviewed</Badge>}
                          </div>
                        </div>
                        {isOpen && (
                          <div className="px-3 pb-3 pt-1 border-t border-border/60 bg-muted/30 space-y-1 font-mono text-[11px]">
                            {added.length > 0 && <div className="text-emerald-600">+ Added: {added.join(', ')}</div>}
                            {removed.length > 0 && <div className="text-rose-600">- Removed: {removed.join(', ')}</div>}
                            {tc.map((c: any, i: number) => (
                              <div key={i} className="text-amber-700 dark:text-amber-400">
                                ~ {c.column}: {c.from_type} → {c.to_type}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  )
}
