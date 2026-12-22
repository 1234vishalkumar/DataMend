import React, { useEffect, useState } from 'react'
import {
  AlertTriangle,
  BookmarkPlus,
  CheckCircle2,
  Eye,
  Play,
  Redo2,
  Search,
  Sparkles,
  Undo2,
  Wand2,
  X,
} from 'lucide-react'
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
  Modal,
  PageHeader,
  Select,
  Spinner,
} from '@/components/ui'
import { DataTable } from '@/components/data/DataTable'
import { scoreBadgeClass } from '@/lib/utils'

const OP_DEFS = [
  { id: 'fill_missing', label: 'Fill Missing Values' },
  { id: 'remove_duplicates', label: 'Remove Duplicates' },
  { id: 'drop_missing_rows', label: 'Drop Missing Rows' },
  { id: 'drop_columns', label: 'Drop Column' },
  { id: 'trim_text', label: 'Trim Whitespace' },
  { id: 'standardize_case', label: 'Standardize Case' },
  { id: 'cast_type', label: 'Convert Data Type' },
  { id: 'cap_outliers', label: 'Cap Outliers (IQR/Z-score)' },
  { id: 'find_replace', label: 'Find & Replace' },
  { id: 'standardize_column_names', label: 'Standardize Headers (snake_case)' },
  { id: 'calculated_column', label: 'Calculated Column (Formula)' },
  { id: 'filter_rows', label: 'Filter Rows (Formula)' },
  { id: 'extract_date_part', label: 'Extract Date Part' },
  { id: 'rename_column', label: 'Rename Column' },
]

export function DataPreparationPage() {
  const { activeDatasetId, activeDataset, refreshDatasets, toast } = useApp()
  const [loading, setLoading] = useState(false)
  const [searching, setSearching] = useState(false)
  const [rowsData, setRowsData] = useState<any | null>(null)
  const [columnTypes, setColumnTypes] = useState<Record<string, string>>({})
  const [columnMissing, setColumnMissing] = useState<Record<string, number>>({})
  const [issues, setIssues] = useState<any[]>([])
  const [history, setHistory] = useState<any[]>([])
  const [pipelines, setPipelines] = useState<any[]>([])
  const [page, setPage] = useState(1)
  const [searchInput, setSearchInput] = useState('')
  const [activeSearch, setActiveSearch] = useState('')
  const [searchCol, setSearchCol] = useState('')
  const [sortBy, setSortBy] = useState<string | null>(null)
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc')

  // Manual step composer
  const [opType, setOpType] = useState('fill_missing')
  const [col, setCol] = useState('')
  const [strategy, setStrategy] = useState('median')
  const [targetType, setTargetType] = useState('float')
  const [caseMode, setCaseMode] = useState('title')
  const [paramA, setParamA] = useState('')
  const [paramB, setParamB] = useState('')

  // Preview modal
  const [previewModal, setPreviewModal] = useState<{ open: boolean; op: string; params: any; data: any } | null>(null)
  const [recipeName, setRecipeName] = useState('')

  const selectedColType = columnTypes[col] || ''
  const isNumericCol = selectedColType === 'integer' || selectedColType === 'float'
  const selectedMissingCount = col && col in columnMissing ? columnMissing[col] : undefined

  useEffect(() => {
    if (opType === 'fill_missing' && col && selectedColType && !isNumericCol && (strategy === 'mean' || strategy === 'median')) {
      setStrategy('mode')
    }
  }, [opType, col, selectedColType, isNumericCol, strategy])

  const stepValidationError: string | null = (() => {
    if (!col && ['fill_missing', 'drop_columns', 'trim_text', 'standardize_case', 'cast_type', 'cap_outliers', 'find_replace', 'extract_date_part', 'rename_column'].includes(opType)) {
      return 'Please select a target column.'
    }
    if (opType === 'fill_missing') {
      if ((strategy === 'mean' || strategy === 'median') && selectedColType && !isNumericCol) {
        return `Cannot apply '${strategy}' to non-numeric column '${col}' (${selectedColType}). Use Mode, Constant Value, or Drop Missing Rows instead.`
      }
      if (selectedMissingCount === 0) {
        return `No missing values found in '${col}' — no changes needed.`
      }
    }
    if (opType === 'drop_missing_rows' && col && selectedMissingCount === 0) {
      return `No missing values found in '${col}' — no changes needed.`
    }
    return null
  })()

  const buildRowsUrl = (p: number, q = activeSearch, sc = searchCol, sb = sortBy, sd = sortDir) => {
    const qs = new URLSearchParams({ page: String(p), page_size: '40', sort_dir: sd })
    if (q.trim()) qs.set('search', q.trim())
    if (q.trim() && sc) qs.set('search_column', sc)
    if (sb) qs.set('sort_by', sb)
    return qs.toString()
  }

  const fetchRowsOnly = async (
    dsId: string,
    p: number,
    q = activeSearch,
    sc = searchCol,
    sb = sortBy,
    sd = sortDir,
  ) => {
    setSearching(true)
    try {
      const rows = await apiRequest(`/datasets/${dsId}/rows?${buildRowsUrl(p, q, sc, sb, sd)}`)
      setRowsData(rows)
    } catch (e: any) {
      toast('Search failed', e.message, 'error')
    } finally {
      setSearching(false)
    }
  }

  const loadAll = async (
    dsId: string,
    p = page,
    q = activeSearch,
    sc = searchCol,
    sb = sortBy,
    sd = sortDir,
  ) => {
    setLoading(true)
    try {
      const [rows, iss, hist, pipes, dsMeta, profRes] = await Promise.all([
        apiRequest(`/datasets/${dsId}/rows?${buildRowsUrl(p, q, sc, sb, sd)}`),
        apiRequest(`/cleaning/${dsId}/issues`),
        apiRequest(`/cleaning/${dsId}/history`),
        apiRequest('/cleaning/pipelines/list'),
        apiRequest(`/datasets/${dsId}`),
        apiRequest(`/profiling/${dsId}/profile`).catch(() => null),
      ])
      setRowsData(rows)
      setIssues(iss.issues || [])
      setHistory(hist.operations || [])
      setPipelines(pipes.pipelines || [])
      const typeMap: Record<string, string> = {}
      for (const c of dsMeta.columns || []) {
        typeMap[c.name] = c.inferred_type
      }
      const missMap: Record<string, number> = {}
      for (const c of profRes?.profile?.columns || []) {
        missMap[c.name] = Number(c.missing_count ?? 0)
        if (!typeMap[c.name] && c.logical_type) typeMap[c.name] = c.logical_type
      }
      setColumnTypes(typeMap)
      setColumnMissing(missMap)
      const cols: string[] = rows.columns || []
      setCol((prev) => (prev && cols.includes(prev) ? prev : cols[0] || ''))
    } catch (e: any) {
      toast('Error loading preparation workspace', e.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (activeDatasetId) {
      setSearchInput('')
      setActiveSearch('')
      setSearchCol('')
      setSortBy(null)
      setSortDir('asc')
      setPage(1)
      loadAll(activeDatasetId, 1, '', '', null, 'asc')
    }
  }, [activeDatasetId])

  const applySearch = (q = searchInput, sc = searchCol) => {
    if (!activeDatasetId) return
    const trimmed = q.trim()
    setActiveSearch(trimmed)
    setPage(1)
    fetchRowsOnly(activeDatasetId, 1, trimmed, sc, sortBy, sortDir)
  }

  const clearSearch = () => {
    if (!activeDatasetId) return
    setSearchInput('')
    setActiveSearch('')
    setSearchCol('')
    setPage(1)
    fetchRowsOnly(activeDatasetId, 1, '', '', sortBy, sortDir)
  }

  const buildParams = () => {
    switch (opType) {
      case 'fill_missing': return { column: col, strategy, value: paramA }
      case 'remove_duplicates': return { keep: 'first' }
      case 'drop_missing_rows': return { columns: col ? [col] : [] }
      case 'drop_columns': return { columns: [col] }
      case 'trim_text': return { column: col, collapse_spaces: true }
      case 'standardize_case': return { column: col, case: caseMode }
      case 'cast_type': return { column: col, target_type: targetType }
      case 'cap_outliers': return { column: col, method: 'iqr' }
      case 'find_replace': return { column: col, find: paramA, replace: paramB }
      case 'calculated_column': return { new_column: paramA, expression: paramB }
      case 'filter_rows': return { expression: paramA }
      case 'extract_date_part': return { column: col, part: paramA || 'month' }
      case 'rename_column': return { column: col, new_name: paramA }
      default: return {}
    }
  }

  const runPreview = async (op: string, params: any) => {
    if (!activeDatasetId) return
    try {
      const data = await apiRequest(`/cleaning/${activeDatasetId}/preview`, {
        method: 'POST',
        body: JSON.stringify({ op_type: op, params }),
      })
      setPreviewModal({ open: true, op, params, data })
    } catch (e: any) {
      toast('Preview failed', e.message, 'error')
    }
  }

  const applyOp = async (op: string, params: any) => {
    if (!activeDatasetId) return
    try {
      const res = await apiRequest(`/cleaning/${activeDatasetId}/apply`, {
        method: 'POST',
        body: JSON.stringify({ op_type: op, params }),
      })
      if (res.no_op) {
        toast('No changes needed', res.message || res.stats.summary, 'info')
        setPreviewModal(null)
        return
      }
      toast('Transformation applied', `${res.stats.summary} (v${res.version})`, 'success')
      setPreviewModal(null)
      await refreshDatasets()
      await loadAll(activeDatasetId, 1)
    } catch (e: any) {
      toast('Operation failed', e.message, 'error')
    }
  }

  const handleUndo = async () => {
    if (!activeDatasetId) return
    try {
      await apiRequest(`/cleaning/${activeDatasetId}/undo`, { method: 'POST' })
      toast('Undid last step', 'Restored previous dataset version', 'info')
      await refreshDatasets()
      await loadAll(activeDatasetId, 1)
    } catch (e: any) {
      toast('Undo unavailable', e.message, 'warning')
    }
  }

  const handleRedo = async () => {
    if (!activeDatasetId) return
    try {
      await apiRequest(`/cleaning/${activeDatasetId}/redo`, { method: 'POST' })
      toast('Redid step', undefined, 'info')
      await refreshDatasets()
      await loadAll(activeDatasetId, 1)
    } catch (e: any) {
      toast('Redo unavailable', e.message, 'warning')
    }
  }

  const saveRecipe = async () => {
    const applied = history.filter((h) => h.status === 'applied' && h.op_type !== 'pipeline')
    if (!recipeName.trim() || applied.length === 0) {
      toast('Provide a recipe name', 'Apply at least one cleaning step first.', 'warning')
      return
    }
    try {
      await apiRequest('/cleaning/pipelines', {
        method: 'POST',
        body: JSON.stringify({
          name: recipeName,
          source_dataset_id: activeDatasetId,
          steps: applied.map((h) => ({ op_type: h.op_type, label: h.summary, params: h.params })),
        }),
      })
      setRecipeName('')
      toast('Recipe saved', 'You can now replay this pipeline on any dataset.', 'success')
      const pipes = await apiRequest('/cleaning/pipelines/list')
      setPipelines(pipes.pipelines || [])
    } catch (e: any) {
      toast('Failed to save recipe', e.message, 'error')
    }
  }

  if (!activeDatasetId) {
    return (
      <Card>
        <EmptyState icon={Wand2} title="No dataset selected" description="Select or upload a dataset to open the Power Query preparation studio." />
      </Card>
    )
  }

  return (
    <div>
      <PageHeader
        title="Data Preparation Studio"
        description={`Power Query-style editor for ${activeDataset?.name || ''} · Original source remains immutable.`}
        actions={
          <>
            {activeDataset && (
              <span className={`px-2.5 py-1 rounded-full text-xs font-semibold border ${scoreBadgeClass(activeDataset.quality_score)}`}>
                v{activeDataset.current_version} · Quality {activeDataset.quality_score ?? '—'}/100
              </span>
            )}
            <Button variant="outline" size="sm" onClick={handleUndo}>
              <Undo2 className="h-3.5 w-3.5" /> Undo
            </Button>
            <Button variant="outline" size="sm" onClick={handleRedo}>
              <Redo2 className="h-3.5 w-3.5" /> Redo
            </Button>
          </>
        }
      />

      {loading && !rowsData ? (
        <Spinner label="Analyzing dataset for quality issues…" />
      ) : (
        <div className="grid xl:grid-cols-12 gap-5">
          {/* Left + Center Workspace */}
          <div className="xl:col-span-8 space-y-5 min-w-0">
            {/* Automated Issue Recommendations */}
            <Card>
              <CardHeader>
                <div className="flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-primary" />
                  <CardTitle>Detected Issues &amp; Recommendations ({issues.length})</CardTitle>
                </div>
              </CardHeader>
              <CardContent className="max-h-60 overflow-y-auto space-y-2 p-3">
                {issues.length === 0 ? (
                  <div className="flex items-center gap-2 text-emerald-600 text-xs py-4 justify-center">
                    <CheckCircle2 className="h-4 w-4" /> No automated cleaning issues detected!
                  </div>
                ) : (
                  issues.map((iss) => (
                    <div key={iss.id} className="p-3 rounded-lg border border-border bg-muted/20 flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <AlertTriangle className={`h-3.5 w-3.5 shrink-0 ${iss.severity === 'critical' ? 'text-rose-500' : iss.severity === 'warning' ? 'text-amber-500' : 'text-blue-500'}`} />
                          <span className="text-xs font-semibold truncate">{iss.title}</span>
                        </div>
                        <div className="text-[11px] text-muted-foreground mt-0.5">{iss.description}</div>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <Button size="sm" variant="outline" onClick={() => runPreview(iss.recommended_op, iss.recommended_params)}>
                          <Eye className="h-3 w-3" /> Preview
                        </Button>
                        <Button size="sm" onClick={() => applyOp(iss.recommended_op, iss.recommended_params)}>
                          Apply
                        </Button>
                      </div>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            {/* Manual Transformation Builder */}
            <Card>
              <CardHeader><CardTitle>Add Transformation Step</CardTitle></CardHeader>
              <CardContent className="space-y-3">
                <div className="grid sm:grid-cols-3 gap-2.5">
                  <Select value={opType} onChange={(e) => setOpType(e.target.value)}>
                    {OP_DEFS.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
                  </Select>
                  {!['remove_duplicates', 'standardize_column_names', 'calculated_column', 'filter_rows'].includes(opType) && (
                    <Select value={col} onChange={(e) => setCol(e.target.value)}>
                      {(rowsData?.columns || []).map((c: string) => (
                        <option key={c} value={c}>
                          {c}{columnTypes[c] ? ` (${columnTypes[c]})` : ''}
                        </option>
                      ))}
                    </Select>
                  )}
                  {opType === 'fill_missing' && (
                    <Select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
                      <option value="median" disabled={Boolean(selectedColType) && !isNumericCol}>
                        Median{Boolean(selectedColType) && !isNumericCol ? ' (numeric only)' : ''}
                      </option>
                      <option value="mean" disabled={Boolean(selectedColType) && !isNumericCol}>
                        Mean{Boolean(selectedColType) && !isNumericCol ? ' (numeric only)' : ''}
                      </option>
                      <option value="mode">Mode</option>
                      <option value="ffill">Forward Fill</option>
                      <option value="bfill">Backward Fill</option>
                      <option value="constant">Constant Value</option>
                    </Select>
                  )}
                  {opType === 'cast_type' && (
                    <Select value={targetType} onChange={(e) => setTargetType(e.target.value)}>
                      <option value="float">Float (numeric)</option>
                      <option value="integer">Integer</option>
                      <option value="datetime">Datetime</option>
                      <option value="boolean">Boolean</option>
                      <option value="string">String</option>
                    </Select>
                  )}
                  {opType === 'standardize_case' && (
                    <Select value={caseMode} onChange={(e) => setCaseMode(e.target.value)}>
                      <option value="title">Title Case</option>
                      <option value="upper">UPPERCASE</option>
                      <option value="lower">lowercase</option>
                    </Select>
                  )}
                </div>

                {opType === 'fill_missing' && selectedColType && !isNumericCol && (
                  <div className="text-[11px] text-amber-700 dark:text-amber-400 bg-amber-500/10 border border-amber-500/20 rounded-md px-3 py-1.5">
                    Column <strong>{col}</strong> has type <span className="font-mono">{selectedColType}</span>. Mean and median imputation are disabled for non-numeric columns — use <strong>Mode</strong>, <strong>Constant Value</strong>, or <strong>Drop Missing Rows</strong> instead.
                  </div>
                )}

                {stepValidationError && !(opType === 'fill_missing' && selectedColType && !isNumericCol && (strategy === 'mean' || strategy === 'median')) && (
                  <div className="text-[11px] text-amber-700 dark:text-amber-400 bg-amber-500/10 border border-amber-500/20 rounded-md px-3 py-1.5">
                    {stepValidationError}
                  </div>
                )}

                {opType === 'fill_missing' && strategy === 'constant' && (
                  <Input value={paramA} onChange={(e) => setParamA(e.target.value)} placeholder="Replacement value" />
                )}
                {opType === 'find_replace' && (
                  <div className="grid grid-cols-2 gap-2">
                    <Input value={paramA} onChange={(e) => setParamA(e.target.value)} placeholder="Find text" />
                    <Input value={paramB} onChange={(e) => setParamB(e.target.value)} placeholder="Replace with" />
                  </div>
                )}
                {opType === 'calculated_column' && (
                  <div className="grid sm:grid-cols-2 gap-2">
                    <Input value={paramA} onChange={(e) => setParamA(e.target.value)} placeholder="New column name (e.g. margin_pct)" />
                    <Input value={paramB} onChange={(e) => setParamB(e.target.value)} placeholder="Formula (e.g. (profit / revenue) * 100)" />
                  </div>
                )}
                {opType === 'filter_rows' && (
                  <Input value={paramA} onChange={(e) => setParamA(e.target.value)} placeholder="Condition (e.g. revenue > 500)" />
                )}
                {opType === 'rename_column' && (
                  <Input value={paramA} onChange={(e) => setParamA(e.target.value)} placeholder="New column name" />
                )}
                {opType === 'extract_date_part' && (
                  <Select value={paramA || 'month'} onChange={(e) => setParamA(e.target.value)}>
                    <option value="year">Year</option>
                    <option value="month">Month</option>
                    <option value="day">Day</option>
                    <option value="quarter">Quarter</option>
                    <option value="weekday">Weekday</option>
                  </Select>
                )}

                <div className="flex gap-2">
                  <span
                    className={`inline-flex ${stepValidationError ? 'cursor-not-allowed' : ''}`}
                    title={stepValidationError || undefined}
                  >
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={Boolean(stepValidationError)}
                      onClick={() => runPreview(opType, buildParams())}
                    >
                      <Eye className="h-3.5 w-3.5" /> Preview Changes
                    </Button>
                  </span>
                  <span
                    className={`inline-flex ${stepValidationError ? 'cursor-not-allowed' : ''}`}
                    title={stepValidationError || undefined}
                  >
                    <Button
                      size="sm"
                      disabled={Boolean(stepValidationError)}
                      onClick={() => applyOp(opType, buildParams())}
                    >
                      <Play className="h-3.5 w-3.5" /> Apply Step
                    </Button>
                  </span>
                </div>
              </CardContent>
            </Card>

            {/* In-Dataset Search & Live Spreadsheet Grid */}
            {rowsData && (
              <div className="space-y-2.5">
                <form
                  onSubmit={(e) => {
                    e.preventDefault()
                    const fd = new FormData(e.currentTarget)
                    const formVal = String(fd.get('dataset_search') ?? searchInput)
                    setSearchInput(formVal)
                    applySearch(formVal, searchCol)
                  }}
                  className="flex flex-wrap items-center justify-between gap-2"
                >
                  <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[260px]">
                    <div className="relative flex-1 min-w-[200px] max-w-sm">
                      <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none" />
                      <Input
                        name="dataset_search"
                        value={searchInput}
                        onChange={(e) => {
                          const val = e.target.value
                          setSearchInput(val)
                          if (val === '' && activeSearch !== '') {
                            setActiveSearch('')
                            setPage(1)
                            if (activeDatasetId) fetchRowsOnly(activeDatasetId, 1, '', searchCol, sortBy, sortDir)
                          }
                        }}
                        placeholder="Search inside dataset…"
                        className="pl-8 pr-8 h-8 text-xs"
                      />
                      {(searchInput || activeSearch) && (
                        <button
                          type="button"
                          onClick={clearSearch}
                          aria-label="Clear search"
                          title="Clear search"
                          className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                    <Select
                      value={searchCol}
                      onChange={(e) => {
                        const nextCol = e.target.value
                        setSearchCol(nextCol)
                        if (activeSearch) applySearch(activeSearch, nextCol)
                      }}
                      className="h-8 text-xs w-44"
                    >
                      <option value="">All columns</option>
                      {(rowsData.columns || []).map((c: string) => (
                        <option key={c} value={c}>{c}</option>
                      ))}
                    </Select>
                    <Button type="submit" variant="outline" size="sm" loading={searching}>
                      {!searching && <Search className="h-3 w-3" />} Search
                    </Button>
                    {activeSearch && (
                      <Button type="button" variant="ghost" size="sm" onClick={clearSearch}>
                        Clear search
                      </Button>
                    )}
                  </div>
                  {activeSearch && (
                    <Badge variant="secondary" className="text-[11px]">
                      {rowsData.total_rows.toLocaleString()} of {(rowsData.unfiltered_total ?? rowsData.total_rows).toLocaleString()} rows match
                    </Badge>
                  )}
                </form>

                <div className={searching ? 'opacity-60 transition-opacity' : 'transition-opacity'}>
                  <DataTable
                    compact
                    preserveHeaderCase
                    columns={rowsData.columns}
                    rows={rowsData.rows}
                    page={rowsData.page}
                    totalPages={rowsData.total_pages}
                    totalRows={rowsData.total_rows}
                    sortBy={sortBy}
                    sortDir={sortDir}
                    emptyMessage={
                      activeSearch
                        ? `No matching rows found for "${activeSearch}"${searchCol ? ` in column "${searchCol}"` : ''}.`
                        : 'No rows found in this dataset.'
                    }
                    onSort={(c) => {
                      const nextDir = sortBy === c && sortDir === 'asc' ? 'desc' : 'asc'
                      setSortBy(c)
                      setSortDir(nextDir)
                      setPage(1)
                      if (activeDatasetId) fetchRowsOnly(activeDatasetId, 1, activeSearch, searchCol, c, nextDir)
                    }}
                    onPageChange={(p) => {
                      setPage(p)
                      if (activeDatasetId) fetchRowsOnly(activeDatasetId, p, activeSearch, searchCol, sortBy, sortDir)
                    }}
                  />
                </div>
              </div>
            )}
          </div>

          {/* Right Rail: Applied Steps & Recipes (Power Query style) */}
          <div className="xl:col-span-4 space-y-5">
            <Card>
              <CardHeader><CardTitle>Applied Steps ({history.length})</CardTitle></CardHeader>
              <CardContent className="space-y-2 max-h-80 overflow-y-auto p-3">
                <div className="p-2.5 rounded-lg border border-border bg-muted/40 text-xs">
                  <div className="font-semibold">1. Source (v1)</div>
                  <div className="text-muted-foreground">{activeDataset?.source_filename}</div>
                </div>
                {history.map((h, i) => (
                  <div
                    key={h.id}
                    className={`p-2.5 rounded-lg border text-xs ${
                      h.status === 'reverted'
                        ? 'border-border/50 opacity-50 line-through'
                        : 'border-primary/25 bg-primary/5'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold">{i + 2}. {h.summary}</span>
                      <Badge variant={h.status === 'applied' ? 'default' : 'outline'}>v{h.version_to}</Badge>
                    </div>
                    <div className="text-[11px] text-muted-foreground mt-0.5">
                      {h.rows_affected} rows affected · {h.op_type}
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Transformation Recipes</CardTitle>
                {history.filter((h) => h.status === 'applied').length > 0 && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const applied = history.filter((h) => h.status === 'applied')
                      const blob = new Blob([JSON.stringify({ dataset: activeDataset?.name, steps: applied }, null, 2)], { type: 'application/json' })
                      const url = URL.createObjectURL(blob)
                      const a = document.createElement('a')
                      a.href = url
                      a.download = `pipeline_${activeDataset?.name || 'recipe'}.json`
                      a.click()
                      URL.revokeObjectURL(url)
                    }}
                    title="Export pipeline recipe as JSON"
                  >
                    Export JSON
                  </Button>
                )}
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex gap-2">
                  <Input value={recipeName} onChange={(e) => setRecipeName(e.target.value)} placeholder="Recipe name…" />
                  <Button size="sm" onClick={saveRecipe}><BookmarkPlus className="h-3.5 w-3.5" /> Save</Button>
                </div>
                <div className="space-y-2 max-h-56 overflow-y-auto">
                  {pipelines.length === 0 ? (
                    <div className="text-xs text-muted-foreground text-center py-4">No saved recipes yet.</div>
                  ) : (
                    pipelines.map((p) => (
                      <div key={p.id} className="p-2.5 rounded-lg border border-border flex items-center justify-between gap-2 text-xs">
                        <div className="min-w-0">
                          <div className="font-semibold truncate">{p.name}</div>
                          <div className="text-muted-foreground">{p.steps.length} step(s)</div>
                        </div>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={async () => {
                            try {
                              await apiRequest(`/cleaning/pipelines/${p.id}/apply/${activeDatasetId}`, { method: 'POST' })
                              toast('Recipe applied', p.name, 'success')
                              await refreshDatasets()
                              await loadAll(activeDatasetId, 1)
                            } catch (e: any) {
                              toast('Recipe failed', e.message, 'error')
                            }
                          }}
                        >
                          Run
                        </Button>
                      </div>
                    ))
                  )}
                </div>
              </CardContent>
            </Card>
          </div>
        </div>
      )}

      {/* Before/After Preview Modal */}
      <Modal
        open={Boolean(previewModal?.open)}
        onClose={() => setPreviewModal(null)}
        title="Before & After Transformation Preview"
        wide
      >
        {previewModal?.data && (
          <div className="space-y-4">
            <div className="p-3 rounded-lg bg-primary/5 border border-primary/20 text-xs flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">{previewModal.data.stats.summary}</span>
              <span>
                Rows: {previewModal.data.stats.rows_before} → <strong>{previewModal.data.stats.rows_after}</strong> · Affected: <strong>{previewModal.data.stats.rows_affected}</strong>
              </span>
            </div>
            {(previewModal.data.stats.no_op || previewModal.data.stats.rows_affected === 0) && (
              <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/25 text-xs text-amber-800 dark:text-amber-300">
                {previewModal.data.stats.message || 'No missing values found in this column — no changes needed.'}
              </div>
            )}
            {previewModal.data.showing_affected_only && (
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                <Badge variant="default">
                  Showing {previewModal.data.before_rows.length} of {previewModal.data.stats.rows_affected} affected row(s)
                </Badge>
                {previewModal.data.target_column && (
                  <Badge variant="outline">
                    Target column pinned: {previewModal.data.target_column}
                  </Badge>
                )}
                <span>Changed cells are highlighted in <strong className="text-amber-600 dark:text-amber-400">amber (before)</strong> and <strong className="text-emerald-600 dark:text-emerald-400">emerald (after)</strong>.</span>
              </div>
            )}
            <div className="grid lg:grid-cols-2 gap-4">
              <div>
                <div className="text-xs font-semibold mb-1.5 text-muted-foreground">
                  Before {previewModal.data.showing_affected_only ? '(affected rows)' : '(sample)'}
                </div>
                <DataTable
                  compact
                  preserveHeaderCase
                  columns={previewModal.data.before_columns}
                  rows={previewModal.data.before_rows}
                  highlightCol={previewModal.data.target_column}
                  changedCells={previewModal.data.changed_cells}
                  highlightTone="before"
                />
              </div>
              <div>
                <div className="text-xs font-semibold mb-1.5 text-emerald-600">
                  After {previewModal.data.showing_affected_only ? '(preview of changes)' : '(preview)'}
                </div>
                <DataTable
                  compact
                  preserveHeaderCase
                  columns={previewModal.data.after_columns}
                  rows={previewModal.data.after_rows}
                  highlightCol={previewModal.data.target_column}
                  changedCells={previewModal.data.changed_cells}
                  highlightTone="after"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2 border-t border-border">
              <Button variant="outline" onClick={() => setPreviewModal(null)}>Cancel</Button>
              <Button
                disabled={Boolean(previewModal.data.stats.no_op) || previewModal.data.stats.rows_affected === 0}
                onClick={() => applyOp(previewModal.op, previewModal.params)}
              >
                Approve &amp; Apply
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}
