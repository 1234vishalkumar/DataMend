import React, { useEffect, useState } from 'react'
import { BrainCircuit, Play, TrendingUp } from 'lucide-react'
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
import { ChartRenderer } from '@/components/charts/ChartRenderer'

export function DataAnalysisPage() {
  const { activeDatasetId, activeDataset, toast } = useApp()
  const [tab, setTab] = useState<'descriptive' | 'correlation' | 'hypothesis' | 'trend' | 'pareto' | 'ml'>('descriptive')
  const [cols, setCols] = useState<{ name: string; inferred_type: string }[]>([])

  // Results
  const [desc, setDesc] = useState<any[]>([])
  const [corr, setCorr] = useState<any | null>(null)
  const [corrMethod, setCorrMethod] = useState('pearson')
  const [hypType, setHypType] = useState('two_sample_t')
  const [colA, setColA] = useState('')
  const [colB, setColB] = useState('')
  const [hypRes, setHypRes] = useState<any | null>(null)
  const [trendRes, setTrendRes] = useState<any | null>(null)
  const [paretoRes, setParetoRes] = useState<any | null>(null)

  // ML state
  const [mlTask, setMlTask] = useState('regression')
  const [mlAlgo, setMlAlgo] = useState('random_forest')
  const [mlTarget, setMlTarget] = useState('')
  const [mlFeatures, setMlFeatures] = useState<string[]>([])
  const [mlName, setMlName] = useState('')
  const [mlModels, setMlModels] = useState<any[]>([])
  const [mlLoading, setMlLoading] = useState(false)

  const numCols = cols.filter((c) => c.inferred_type === 'integer' || c.inferred_type === 'float').map((c) => c.name)
  const catCols = cols.filter((c) => c.inferred_type === 'category' || c.inferred_type === 'string').map((c) => c.name)
  const dateCols = cols.filter((c) => c.inferred_type === 'datetime' || c.name.toLowerCase().includes('date')).map((c) => c.name)

  useEffect(() => {
    if (!activeDatasetId) return
    apiRequest(`/datasets/${activeDatasetId}`).then((d) => {
      const c = d.columns || []
      setCols(c)
      const nums = c.filter((x: any) => x.inferred_type === 'integer' || x.inferred_type === 'float').map((x: any) => x.name)
      const cats = c.filter((x: any) => x.inferred_type === 'category' || x.inferred_type === 'string').map((x: any) => x.name)
      if (nums.length) {
        setColA(nums[0])
        setMlTarget(nums[0])
        setMlFeatures(nums.slice(1, 4))
      }
      if (cats.length) setColB(cats[0])
    })
    apiRequest(`/analysis/${activeDatasetId}/descriptive`, { method: 'POST', body: JSON.stringify({}) })
      .then((r) => setDesc(r.columns || []))
      .catch(() => {})
    apiRequest(`/ml/models?dataset_id=${activeDatasetId}`).then((r) => setMlModels(r.models || [])).catch(() => {})
  }, [activeDatasetId])

  useEffect(() => {
    if (tab === 'correlation' && activeDatasetId) {
      apiRequest(`/analysis/${activeDatasetId}/correlation`, {
        method: 'POST',
        body: JSON.stringify({ method: corrMethod }),
      })
        .then(setCorr)
        .catch((e) => toast('Correlation failed', e.message, 'error'))
    }
  }, [tab, corrMethod, activeDatasetId])

  const runHyp = async () => {
    if (!activeDatasetId) return
    try {
      const r = await apiRequest(`/analysis/${activeDatasetId}/hypothesis`, {
        method: 'POST',
        body: JSON.stringify({ test_type: hypType, column_a: colA, column_b: colB || null }),
      })
      setHypRes(r)
    } catch (e: any) {
      toast('Hypothesis test failed', e.message, 'error')
    }
  }

  const runTrend = async () => {
    if (!activeDatasetId || !dateCols[0] || !colA) return
    try {
      const r = await apiRequest(`/analysis/${activeDatasetId}/trend`, {
        method: 'POST',
        body: JSON.stringify({ date_column: colB || dateCols[0], value_column: colA, frequency: 'month', aggregation: 'sum' }),
      })
      setTrendRes(r)
    } catch (e: any) {
      toast('Trend failed', e.message, 'error')
    }
  }

  const runPareto = async () => {
    if (!activeDatasetId || !colB || !colA) return
    try {
      const r = await apiRequest(`/analysis/${activeDatasetId}/pareto`, {
        method: 'POST',
        body: JSON.stringify({ category_column: colB, value_column: colA }),
      })
      setParetoRes(r)
    } catch (e: any) {
      toast('Pareto failed', e.message, 'error')
    }
  }

  const trainMl = async () => {
    if (!activeDatasetId || !mlFeatures.length) {
      toast('Select features', 'Choose at least one feature column.', 'warning')
      return
    }
    setMlLoading(true)
    try {
      await apiRequest('/ml/train', {
        method: 'POST',
        body: JSON.stringify({
          dataset_id: activeDatasetId,
          name: mlName || `${mlTask} — ${mlAlgo}`,
          task_type: mlTask,
          algorithm: mlAlgo,
          feature_columns: mlFeatures,
          target_column: mlTask === 'clustering' ? null : mlTarget,
        }),
      })
      toast('Model trained & evaluated', 'Saved leakage-safe metrics.', 'success')
      const r = await apiRequest(`/ml/models?dataset_id=${activeDatasetId}`)
      setMlModels(r.models || [])
    } catch (e: any) {
      toast('Training failed', e.message, 'error')
    } finally {
      setMlLoading(false)
    }
  }

  if (!activeDatasetId) {
    return <Card><EmptyState icon={TrendingUp} title="Select a dataset" description="Pick a dataset to run statistical analysis, business analytics, and predictive ML." /></Card>
  }

  return (
    <div>
      <PageHeader
        title="Data Analysis & Predictive ML"
        description={`Exploratory statistics, hypothesis testing, business analytics, and scikit-learn modeling on ${activeDataset?.name || ''}.`}
      />

      <div className="flex flex-nowrap overflow-x-auto gap-1 border-b border-border mb-5">
        {[
          { id: 'descriptive', label: 'Descriptive Stats' },
          { id: 'correlation', label: 'Correlation Matrix' },
          { id: 'hypothesis', label: 'Hypothesis Testing' },
          { id: 'trend', label: 'Trend Analysis' },
          { id: 'pareto', label: 'Pareto / ABC' },
          { id: 'ml', label: 'Predictive ML' },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id as any)}
            className={`px-3.5 py-2 text-sm font-medium border-b-2 whitespace-nowrap shrink-0 transition-colors ${
              tab === t.id ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'descriptive' && (
        <Card>
          <CardHeader><CardTitle>Numeric Column Summary (with 95% Confidence Intervals)</CardTitle></CardHeader>
          <CardContent className="p-0 overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-muted/60 border-b border-border text-muted-foreground whitespace-nowrap">
                <tr>
                  <th className="px-3.5 py-2 text-left">Column</th>
                  <th className="px-3.5 py-2 text-right">Count</th>
                  <th className="px-3.5 py-2 text-right">Mean</th>
                  <th className="px-3.5 py-2 text-right">Median</th>
                  <th className="px-3.5 py-2 text-right">Std Dev</th>
                  <th className="px-3.5 py-2 text-right">Min</th>
                  <th className="px-3.5 py-2 text-right">Q1 / Q3</th>
                  <th className="px-3.5 py-2 text-right">Max</th>
                  <th className="px-3.5 py-2 text-right">95% CI</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50 font-mono whitespace-nowrap">
                {desc.map((r) => {
                  const fmt = (v: any) =>
                    v === null || v === undefined
                      ? '—'
                      : Number(v).toLocaleString('en-US', {
                          maximumFractionDigits: Math.abs(Number(v)) >= 1000 ? 0 : 2,
                        })
                  return (
                    <tr key={r.column} className="hover:bg-accent/30">
                      <td className="px-3.5 py-2 font-semibold">{r.column}</td>
                      <td className="px-3.5 py-2 text-right">{fmt(r.count)}</td>
                      <td className="px-3.5 py-2 text-right">{fmt(r.mean)}</td>
                      <td className="px-3.5 py-2 text-right">{fmt(r.median)}</td>
                      <td className="px-3.5 py-2 text-right">{fmt(r.std)}</td>
                      <td className="px-3.5 py-2 text-right">{fmt(r.min)}</td>
                      <td className="px-3.5 py-2 text-right">{fmt(r.q1)} / {fmt(r.q3)}</td>
                      <td className="px-3.5 py-2 text-right">{fmt(r.max)}</td>
                      <td className="px-3.5 py-2 text-right text-muted-foreground">[{fmt(r.ci_95_low)}, {fmt(r.ci_95_high)}]</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}

      {tab === 'correlation' && (
        <div className="grid lg:grid-cols-3 gap-5">
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Correlation Heatmap</CardTitle>
              <Select className="w-36 h-8 text-xs" value={corrMethod} onChange={(e) => setCorrMethod(e.target.value)}>
                <option value="pearson">Pearson r</option>
                <option value="spearman">Spearman ρ</option>
              </Select>
            </CardHeader>
            <CardContent>
              {corr?.columns?.length >= 2 ? (
                <ChartRenderer
                  height={360}
                  data={{ chart_type: 'heatmap', categories: corr.columns, y_categories: corr.columns, matrix: corr.matrix }}
                />
              ) : (
                <div className="py-16 text-center text-sm text-muted-foreground">Need at least 2 numeric columns for correlation analysis.</div>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Strongest Pairs</CardTitle></CardHeader>
            <CardContent className="space-y-2">
              {(corr?.top_pairs || []).map((p: any, idx: number) => (
                <div key={idx} className="p-2.5 rounded-lg border border-border flex items-center justify-between text-xs">
                  <span className="font-mono truncate">{p.column_a} × {p.column_b}</span>
                  <Badge variant={Math.abs(p.correlation) >= 0.7 ? 'default' : 'outline'}>{p.correlation}</Badge>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      )}

      {tab === 'hypothesis' && (
        <Card>
          <CardHeader><CardTitle>Statistical Hypothesis Testing</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <div className="grid sm:grid-cols-4 gap-2.5">
              <Select value={hypType} onChange={(e) => setHypType(e.target.value)}>
                <option value="two_sample_t">Welch's Two-Sample t-test</option>
                <option value="anova">One-Way ANOVA</option>
                <option value="chi_square">Chi-Square Independence</option>
                <option value="one_sample_t">One-Sample t-test</option>
              </Select>
              <Select value={colA} onChange={(e) => setColA(e.target.value)}>
                {cols.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
              </Select>
              {hypType !== 'one_sample_t' && (
                <Select value={colB} onChange={(e) => setColB(e.target.value)}>
                  {cols.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
                </Select>
              )}
              <Button onClick={runHyp}><Play className="h-4 w-4" /> Run Test</Button>
            </div>
            {hypRes && (
              <div className="p-4 rounded-xl border border-border bg-muted/30 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-sm">{hypRes.test_type}</span>
                  <Badge variant={hypRes.significant_005 ? 'success' : 'secondary'}>
                    {hypRes.significant_005 ? 'Significant (p < 0.05)' : 'Not Significant'}
                  </Badge>
                </div>
                <div className="text-xs text-muted-foreground">H₀: {hypRes.null_hypothesis}</div>
                <div className="flex gap-6 text-xs font-mono pt-1">
                  <span>Statistic: <strong>{hypRes.statistic}</strong></span>
                  <span>p-value: <strong>{hypRes.p_value}</strong></span>
                </div>
                <div className="text-sm font-medium pt-1">{hypRes.interpretation}</div>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {tab === 'trend' && (
        <Card>
          <CardHeader><CardTitle>Time-Series Trend Analysis</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <div className="grid sm:grid-cols-3 gap-2.5">
              <Select value={colB} onChange={(e) => setColB(e.target.value)}>
                {(dateCols.length ? dateCols : cols.map((c) => c.name)).map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
              <Select value={colA} onChange={(e) => setColA(e.target.value)}>
                {numCols.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
              <Button onClick={runTrend}><Play className="h-4 w-4" /> Compute Trend</Button>
            </div>
            {trendRes && (
              <>
                <div className="text-xs text-muted-foreground">{trendRes.formula_note}</div>
                <ChartRenderer
                  height={320}
                  data={{
                    chart_type: 'area',
                    categories: trendRes.series.map((s: any) => s.period),
                    series: [{ name: trendRes.value_column, data: trendRes.series.map((s: any) => s.value) }],
                  }}
                />
              </>
            )}
          </CardContent>
        </Card>
      )}

      {tab === 'pareto' && (
        <Card>
          <CardHeader><CardTitle>Pareto &amp; ABC Concentration Analysis</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <div className="grid sm:grid-cols-3 gap-2.5">
              <Select value={colB} onChange={(e) => setColB(e.target.value)}>
                {catCols.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
              <Select value={colA} onChange={(e) => setColA(e.target.value)}>
                {numCols.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
              <Button onClick={runPareto}><Play className="h-4 w-4" /> Run Pareto</Button>
            </div>
            {paretoRes && (
              <>
                <div className="text-xs text-muted-foreground">{paretoRes.formula_note}</div>
                <ChartRenderer
                  height={320}
                  data={{
                    chart_type: 'pareto',
                    categories: paretoRes.items.map((x: any) => x.category),
                    series: [
                      { name: paretoRes.value_column, data: paretoRes.items.map((x: any) => x.value) },
                      { name: 'Cumulative %', data: paretoRes.items.map((x: any) => x.cumulative_pct) },
                    ],
                  }}
                />
              </>
            )}
          </CardContent>
        </Card>
      )}

      {tab === 'ml' && (
        <div className="grid lg:grid-cols-12 gap-5">
          <Card className="lg:col-span-5">
            <CardHeader>
              <div className="flex items-center gap-2"><BrainCircuit className="h-4 w-4 text-primary" /><CardTitle>Train Predictive Model</CardTitle></div>
            </CardHeader>
            <CardContent className="space-y-3">
              <Input value={mlName} onChange={(e) => setMlName(e.target.value)} placeholder="Model name (optional)" />
              <div className="grid grid-cols-2 gap-2">
                <Select value={mlTask} onChange={(e) => setMlTask(e.target.value)}>
                  <option value="regression">Regression</option>
                  <option value="classification">Classification</option>
                  <option value="clustering">Clustering (K-Means)</option>
                  <option value="forecast">Time-Series Forecast</option>
                </Select>
                <Select value={mlAlgo} onChange={(e) => setMlAlgo(e.target.value)}>
                  {mlTask === 'regression' && <><option value="random_forest">Random Forest</option><option value="linear_regression">Linear Regression</option><option value="decision_tree">Decision Tree</option></>}
                  {mlTask === 'classification' && <><option value="random_forest">Random Forest</option><option value="logistic_regression">Logistic Regression</option><option value="decision_tree">Decision Tree</option></>}
                  {mlTask === 'clustering' && <option value="kmeans">K-Means</option>}
                  {mlTask === 'forecast' && <option value="linear_trend">Linear Trend</option>}
                </Select>
              </div>
              {mlTask !== 'clustering' && (
                <div>
                  <label className="text-xs font-medium">Target Column</label>
                  <Select value={mlTarget} onChange={(e) => setMlTarget(e.target.value)} className="mt-1">
                    {cols.map((c) => <option key={c.name} value={c.name}>{c.name} ({c.inferred_type})</option>)}
                  </Select>
                </div>
              )}
              <div>
                <label className="text-xs font-medium">Feature Columns (check to include)</label>
                <div className="mt-1 max-h-40 overflow-y-auto border border-border rounded-lg p-2 space-y-1">
                  {cols.filter((c) => c.name !== mlTarget || mlTask === 'clustering').map((c) => (
                    <label key={c.name} className="flex items-center gap-2 text-xs cursor-pointer">
                      <input
                        type="checkbox"
                        checked={mlFeatures.includes(c.name)}
                        onChange={(e) =>
                          setMlFeatures((prev) =>
                            e.target.checked ? [...prev, c.name] : prev.filter((x) => x !== c.name),
                          )
                        }
                      />
                      <span className="font-mono">{c.name}</span>
                      <span className="text-muted-foreground">({c.inferred_type})</span>
                    </label>
                  ))}
                </div>
              </div>
              <Button className="w-full" onClick={trainMl} loading={mlLoading}>
                Train &amp; Evaluate (Leakage-Safe Split)
              </Button>
            </CardContent>
          </Card>

          <Card className="lg:col-span-7">
            <CardHeader><CardTitle>Trained Models ({mlModels.length})</CardTitle></CardHeader>
            <CardContent className="space-y-4">
              {mlModels.length === 0 ? (
                <div className="py-10 text-center text-sm text-muted-foreground">Select a prediction target &amp; features to train your first model.</div>
              ) : (
                mlModels.map((m) => (
                  <div key={m.id} className="p-4 rounded-xl border border-border space-y-3">
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="font-semibold text-sm">{m.name}</div>
                        <div className="text-xs text-muted-foreground capitalize">{m.task_type} · {m.algorithm} {m.target_column ? `→ ${m.target_column}` : ''}</div>
                      </div>
                      <Badge variant="outline">{m.feature_columns?.length || 0} features</Badge>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {Object.entries(m.metrics || {}).map(([k, v]: [string, any]) => (
                        <div key={k} className="px-2.5 py-1.5 rounded-lg bg-muted/60 text-xs font-mono">
                          <span className="text-muted-foreground">{k}: </span><strong>{String(v)}</strong>
                        </div>
                      ))}
                    </div>
                    {m.details?.feature_importance?.length > 0 && (
                      <ChartRenderer
                        height={180}
                        data={{
                          chart_type: 'horizontal_bar',
                          categories: m.details.feature_importance.slice(0, 6).map((f: any) => f.feature),
                          series: [{ name: 'Importance', data: m.details.feature_importance.slice(0, 6).map((f: any) => f.importance) }],
                        }}
                      />
                    )}
                    {m.details?.limitations && (
                      <div className="text-[11px] text-muted-foreground italic">Note: {m.details.limitations}</div>
                    )}
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  )
}
