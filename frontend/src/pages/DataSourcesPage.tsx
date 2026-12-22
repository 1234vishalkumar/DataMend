import React, { useEffect, useRef, useState } from 'react'
import {
  Database,
  Download,
  Eye,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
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
  Modal,
  PageHeader,
  Select,
  Spinner,
} from '@/components/ui'
import { DataTable } from '@/components/data/DataTable'
import { formatBytes, formatDate, formatDateTime, scoreBadgeClass, stripExtensions } from '@/lib/utils'

export function DataSourcesPage() {
  const { datasets, activeDatasetId, setActiveDatasetId, refreshDatasets, toast } = useApp()
  const [tab, setTab] = useState<'datasets' | 'explorer' | 'connectors'>('datasets')
  const [search, setSearch] = useState('')
  const [uploadOpen, setUploadOpen] = useState(false)
  const [multiMode, setMultiMode] = useState(false)
  const [files, setFiles] = useState<File[]>([])
  const [dsName, setDsName] = useState('')
  const [project, setProject] = useState('General')
  const [preview, setPreview] = useState<any | null>(null)
  const [sheetName, setSheetName] = useState('')
  const [delimiter, setDelimiter] = useState('')
  const [hasHeader, setHasHeader] = useState(true)
  const [uploading, setUploading] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<{ id: string; name: string } | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  // Explorer state
  const [rowsData, setRowsData] = useState<any | null>(null)
  const [page, setPage] = useState(1)
  const [rowSearch, setRowSearch] = useState('')
  const [activeRowSearch, setActiveRowSearch] = useState('')
  const [rowSearchCol, setRowSearchCol] = useState('')
  const [sortBy, setSortBy] = useState<string | null>(null)
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc')
  const [profile, setProfile] = useState<any | null>(null)

  // Connectors state
  const [connectors, setConnectors] = useState<any[]>([])
  const [connName, setConnName] = useState('')
  const [connType, setConnType] = useState('postgresql')
  const [connHost, setConnHost] = useState('')

  const filteredDatasets = datasets.filter(
    (d) =>
      d.name.toLowerCase().includes(search.toLowerCase()) ||
      d.source_filename.toLowerCase().includes(search.toLowerCase()),
  )

  const loadExplorer = async (
    id: string,
    p = 1,
    sb = sortBy,
    sd = sortDir,
    q = activeRowSearch,
    sc = rowSearchCol,
  ) => {
    try {
      const qs = new URLSearchParams({
        page: String(p),
        page_size: '50',
        sort_dir: sd,
      })
      if (sb) qs.set('sort_by', sb)
      if (q.trim()) qs.set('search', q.trim())
      if (q.trim() && sc) qs.set('search_column', sc)
      const [rows, prof] = await Promise.all([
        apiRequest(`/datasets/${id}/rows?${qs.toString()}`),
        apiRequest(`/profiling/${id}/profile`),
      ])
      setRowsData(rows)
      setProfile(prof.profile)
    } catch (e: any) {
      toast('Error loading dataset', e.message, 'error')
    }
  }

  useEffect(() => {
    if (tab === 'explorer' && activeDatasetId) loadExplorer(activeDatasetId, page)
    if (tab === 'connectors') {
      apiRequest('/connectors').then((r) => setConnectors(r.connectors)).catch(() => {})
    }
  }, [tab, activeDatasetId, page, sortBy, sortDir])

  const handleFilePick = async (picked: FileList | null) => {
    if (!picked || picked.length === 0) return
    const list = Array.from(picked)
    setFiles(list)
    if (!dsName) setDsName(stripExtensions(list[0].name))
    if (!multiMode && list.length === 1) {
      const fd = new FormData()
      fd.append('file', list[0])
      fd.append('has_header', String(hasHeader))
      try {
        const info = await apiRequest('/datasets/preview', { method: 'POST', body: fd })
        setPreview(info)
        if (info.selected_sheet) setSheetName(info.selected_sheet)
        if (info.detected_delimiter) setDelimiter(info.detected_delimiter)
      } catch (e: any) {
        toast('Preview failed', e.message, 'error')
        setPreview(null)
      }
    } else {
      setPreview(null)
    }
  }

  const handleUpload = async () => {
    if (!files.length) return
    setUploading(true)
    const ctrl = new AbortController()
    abortRef.current = ctrl
    try {
      const fd = new FormData()
      if (multiMode && files.length > 1) {
        files.forEach((f) => fd.append('files', f))
        fd.append('name', dsName || 'Merged Dataset')
        fd.append('project_name', project)
        const created = await apiRequest('/datasets/upload-multi-merge', {
          method: 'POST',
          body: fd,
          signal: ctrl.signal,
        })
        toast('Datasets merged & imported', `${created.row_count.toLocaleString()} rows ready`, 'success')
        setActiveDatasetId(created.id)
      } else {
        fd.append('file', files[0])
        fd.append('name', dsName || files[0].name)
        fd.append('project_name', project)
        fd.append('has_header', String(hasHeader))
        if (sheetName) fd.append('sheet_name', sheetName)
        if (delimiter) fd.append('delimiter', delimiter)
        const created = await apiRequest('/datasets/upload', {
          method: 'POST',
          body: fd,
          signal: ctrl.signal,
        })
        toast('Dataset uploaded & profiled', `Quality score: ${created.quality_score}/100`, 'success')
        setActiveDatasetId(created.id)
      }
      await refreshDatasets()
      setUploadOpen(false)
      setFiles([])
      setPreview(null)
      setDsName('')
    } catch (e: any) {
      if (e.name === 'AbortError') toast('Upload cancelled', undefined, 'warning')
      else toast('Upload failed', e.message, 'error')
    } finally {
      setUploading(false)
      abortRef.current = null
    }
  }

  const confirmDelete = async () => {
    if (!deleteTarget) return
    try {
      await apiRequest(`/datasets/${deleteTarget.id}`, { method: 'DELETE' })
      await refreshDatasets()
      toast('Dataset deleted', deleteTarget.name, 'info')
    } catch (e: any) {
      toast('Delete failed', e.message, 'error')
    } finally {
      setDeleteTarget(null)
    }
  }

  const handleAddConnector = async () => {
    if (!connName.trim()) return
    try {
      await apiRequest('/connectors', {
        method: 'POST',
        body: JSON.stringify({
          name: connName,
          connector_type: connType,
          config_json: { host: connHost },
        }),
      })
      setConnName('')
      setConnHost('')
      const r = await apiRequest('/connectors')
      setConnectors(r.connectors)
      toast('Connector registered', 'Saved connection profile for future syncs.', 'success')
    } catch (e: any) {
      toast('Error', e.message, 'error')
    }
  }

  return (
    <div>
      <PageHeader
        title="Data Sources & Explorer"
        description="Upload CSV, Excel, JSON, or Parquet datasets, inspect profiles, manage versions, and configure connectors."
        actions={
          <Button onClick={() => setUploadOpen(true)}>
            <Upload className="h-4 w-4" /> Upload Dataset
          </Button>
        }
      />

      {/* Tabs */}
      <div className="flex items-center gap-1 border-b border-border mb-5">
        {[
          { id: 'datasets', label: `Datasets (${datasets.length})` },
          { id: 'explorer', label: 'Data Explorer & Profile' },
          { id: 'connectors', label: 'Connector Registry' },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id as any)}
            className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
              tab === t.id ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'datasets' && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 max-w-sm">
            <div className="relative flex-1">
              <Search className="h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
              <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Filter datasets…" className="pl-9" />
            </div>
            <Button variant="outline" size="icon" onClick={refreshDatasets} title="Refresh">
              <RefreshCw className="h-4 w-4" />
            </Button>
          </div>

          {filteredDatasets.length === 0 ? (
            <Card>
              <EmptyState
                icon={Database}
                title="No datasets found"
                description="Upload a CSV, XLSX, XLS, JSON, or Parquet file to automatically convert it to Parquet and profile its quality."
                action={<Button onClick={() => setUploadOpen(true)}><Upload className="h-4 w-4" /> Upload first dataset</Button>}
              />
            </Card>
          ) : (
            <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4">
              {filteredDatasets.map((d) => (
                <Card key={d.id} className={d.id === activeDatasetId ? 'ring-2 ring-primary/40' : ''}>
                  <CardContent className="p-4 flex flex-col gap-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <h3 className="font-semibold text-sm truncate max-w-[200px]" title={d.name}>{d.name}</h3>
                          {d.is_demo && <Badge variant="secondary">DEMO</Badge>}
                        </div>
                        <div className="text-[11px] text-muted-foreground truncate mt-0.5" title={d.source_filename}>{d.source_filename}</div>
                      </div>
                      <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border shrink-0 ${scoreBadgeClass(d.quality_score)}`}>
                        {d.quality_score !== null ? `${d.quality_score}%` : '—'}
                      </span>
                    </div>

                    <div className="grid grid-cols-3 gap-2 text-center bg-muted/40 rounded-lg p-2">
                      <div>
                        <div className="text-[10px] text-muted-foreground">Rows</div>
                        <div className="text-xs font-semibold">{d.row_count.toLocaleString()}</div>
                      </div>
                      <div>
                        <div className="text-[10px] text-muted-foreground">Cols</div>
                        <div className="text-xs font-semibold">{d.column_count}</div>
                      </div>
                      <div>
                        <div className="text-[10px] text-muted-foreground">Size</div>
                        <div className="text-xs font-semibold">{formatBytes(d.file_size_bytes)}</div>
                      </div>
                    </div>

                    <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                      <span>v{d.current_version} · {d.file_format.toUpperCase()}</span>
                      <span title={d.updated_at || ''}>{formatDateTime(d.updated_at)}</span>
                    </div>

                    <div className="flex items-center gap-1.5 pt-1 border-t border-border/60">
                      <Button
                        size="sm"
                        variant="secondary"
                        className="flex-1"
                        onClick={() => {
                          setActiveDatasetId(d.id)
                          setTab('explorer')
                        }}
                      >
                        <Eye className="h-3.5 w-3.5" /> Inspect
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        aria-label={`Download ${d.name} as CSV`}
                        onClick={() => downloadFile(`/datasets/${d.id}/download?file_format=csv`, `${stripExtensions(d.name)}.csv`)}
                        title="Download processed CSV"
                      >
                        <Download className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        aria-label={`Delete ${d.name}`}
                        className="text-rose-600 hover:bg-rose-500/10"
                        onClick={() => setDeleteTarget({ id: d.id, name: d.name })}
                        title="Delete dataset"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === 'explorer' && (
        !activeDatasetId ? (
          <Card><EmptyState icon={Database} title="Select a dataset" description="Choose a dataset from the top bar switcher to inspect its records and profiling metrics." /></Card>
        ) : !rowsData ? (
          <Spinner label="Loading rows and profile…" />
        ) : (
          <div className="space-y-5">
            {profile && (
              <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
                {[
                  { k: 'Rows', v: profile.total_rows.toLocaleString() },
                  { k: 'Fields', v: profile.total_columns },
                  { k: 'Completeness', v: `${profile.completeness_pct}%` },
                  { k: 'Duplicates', v: `${profile.duplicate_rows} (${profile.duplicate_pct}%)` },
                  { k: 'Outliers (IQR)', v: profile.outlier_count },
                  { k: 'PII Columns', v: profile.pii_columns?.length || 0 },
                ].map((m) => (
                  <Card key={m.k}>
                    <CardContent className="p-3">
                      <div className="text-[11px] text-muted-foreground">{m.k}</div>
                      <div className="text-lg font-bold mt-0.5">{m.v}</div>
                    </CardContent>
                  </Card>
                ))}
              </div>
            )}

            <div className="flex items-center justify-between gap-3 flex-wrap">
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  const fd = new FormData(e.currentTarget)
                  const q = String(fd.get('explorer_search') ?? rowSearch).trim()
                  setRowSearch(q)
                  setActiveRowSearch(q)
                  setPage(1)
                  loadExplorer(activeDatasetId, 1, sortBy, sortDir, q, rowSearchCol)
                }}
                className="flex items-center gap-2 flex-wrap"
              >
                <div className="relative">
                  <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none" />
                  <Input
                    name="explorer_search"
                    value={rowSearch}
                    onChange={(e) => {
                      const v = e.target.value
                      setRowSearch(v)
                      if (v === '' && activeRowSearch !== '') {
                        setActiveRowSearch('')
                        setPage(1)
                        loadExplorer(activeDatasetId, 1, sortBy, sortDir, '', rowSearchCol)
                      }
                    }}
                    placeholder="Search across dataset…"
                    className="w-60 pl-8 pr-8"
                  />
                  {(rowSearch || activeRowSearch) && (
                    <button
                      type="button"
                      onClick={() => {
                        setRowSearch('')
                        setActiveRowSearch('')
                        setRowSearchCol('')
                        setPage(1)
                        loadExplorer(activeDatasetId, 1, sortBy, sortDir, '', '')
                      }}
                      aria-label="Clear search"
                      title="Clear search"
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
                <Select
                  value={rowSearchCol}
                  onChange={(e) => {
                    const nextCol = e.target.value
                    setRowSearchCol(nextCol)
                    if (activeRowSearch) {
                      setPage(1)
                      loadExplorer(activeDatasetId, 1, sortBy, sortDir, activeRowSearch, nextCol)
                    }
                  }}
                  className="w-40"
                >
                  <option value="">All columns</option>
                  {(rowsData.columns || []).map((c: string) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </Select>
                <Button type="submit" variant="outline" size="sm">
                  <Search className="h-3 w-3" /> Search
                </Button>
                {activeRowSearch && (
                  <>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setRowSearch('')
                        setActiveRowSearch('')
                        setRowSearchCol('')
                        setPage(1)
                        loadExplorer(activeDatasetId, 1, sortBy, sortDir, '', '')
                      }}
                    >
                      Clear search
                    </Button>
                    <Badge variant="secondary">
                      {rowsData.total_rows.toLocaleString()} / {(rowsData.unfiltered_total ?? rowsData.total_rows).toLocaleString()} rows
                    </Badge>
                  </>
                )}
              </form>
              <div className="flex items-center gap-1.5">
                {['csv', 'xlsx', 'parquet', 'json'].map((fmt) => (
                  <Button
                    key={fmt}
                    variant="outline"
                    size="sm"
                    onClick={() => downloadFile(`/datasets/${activeDatasetId}/download?file_format=${fmt}`, `dataset.${fmt}`)}
                  >
                    <Download className="h-3 w-3" /> {fmt.toUpperCase()}
                  </Button>
                ))}
              </div>
            </div>

            <DataTable
              columns={rowsData.columns}
              rows={rowsData.rows}
              page={rowsData.page}
              totalPages={rowsData.total_pages}
              totalRows={rowsData.total_rows}
              sortBy={sortBy}
              sortDir={sortDir}
              onSort={(col) => {
                if (sortBy === col) setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))
                else {
                  setSortBy(col)
                  setSortDir('asc')
                }
              }}
              onPageChange={(p) => setPage(p)}
            />

            {profile && (
              <Card>
                <CardHeader>
                  <CardTitle>Column Profiling Summary</CardTitle>
                </CardHeader>
                <CardContent className="p-0 overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="bg-muted/60 border-b border-border text-muted-foreground">
                      <tr>
                        <th className="px-4 py-2 text-left">Column</th>
                        <th className="px-4 py-2 text-left">Type</th>
                        <th className="px-4 py-2 text-right">Missing</th>
                        <th className="px-4 py-2 text-right">Distinct</th>
                        <th className="px-4 py-2 text-right">Min / Max</th>
                        <th className="px-4 py-2 text-right">Mean / Median</th>
                        <th className="px-4 py-2 text-right">Outliers</th>
                        <th className="px-4 py-2 text-left">Flags</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/50">
                      {profile.columns.map((c: any) => (
                        <tr key={c.name} className="hover:bg-accent/30">
                          <td className="px-4 py-2 font-mono font-medium">{c.name}</td>
                          <td className="px-4 py-2"><Badge variant="outline">{c.logical_type}</Badge></td>
                          <td className="px-4 py-2 text-right">{c.missing_count} ({c.missing_pct}%)</td>
                          <td className="px-4 py-2 text-right">{c.distinct_count}</td>
                          <td className="px-4 py-2 text-right font-mono">{c.min !== undefined ? `${c.min} / ${c.max}` : '—'}</td>
                          <td className="px-4 py-2 text-right font-mono">{c.mean !== undefined ? `${c.mean} / ${c.median}` : '—'}</td>
                          <td className="px-4 py-2 text-right">{c.outlier_count || 0}</td>
                          <td className="px-4 py-2">
                            <div className="flex gap-1">
                              {c.is_pii && <Badge variant="warning">PII: {c.pii_type}</Badge>}
                              {c.mixed_types && <Badge variant="danger">Mixed types</Badge>}
                              {c.whitespace_issues > 0 && <Badge variant="secondary">Whitespace</Badge>}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </CardContent>
              </Card>
            )}
          </div>
        )
      )}

      {tab === 'connectors' && (
        <div className="grid lg:grid-cols-3 gap-5">
          <Card>
            <CardHeader><CardTitle>Register External Connector</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              <p className="text-xs text-muted-foreground">
                Extensible connector architecture for PostgreSQL, MySQL, SQLite, and REST APIs.
              </p>
              <Input value={connName} onChange={(e) => setConnName(e.target.value)} placeholder="Connection name (e.g. Prod Warehouse)" />
              <Select value={connType} onChange={(e) => setConnType(e.target.value)}>
                <option value="postgresql">PostgreSQL</option>
                <option value="mysql">MySQL</option>
                <option value="sqlite">SQLite</option>
                <option value="rest_api">REST API</option>
              </Select>
              <Input value={connHost} onChange={(e) => setConnHost(e.target.value)} placeholder="Host / Endpoint URL" />
              <Button className="w-full" onClick={handleAddConnector}><Plus className="h-4 w-4" /> Save Connector</Button>
            </CardContent>
          </Card>
          <Card className="lg:col-span-2">
            <CardHeader><CardTitle>Configured Connectors</CardTitle></CardHeader>
            <CardContent>
              {connectors.length === 0 ? (
                <div className="py-10 text-center text-sm text-muted-foreground">No external connectors configured yet.</div>
              ) : (
                <div className="space-y-2">
                  {connectors.map((c) => (
                    <div key={c.id} className="p-3 rounded-lg border border-border flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="font-medium text-sm truncate" title={c.name}>{c.name}</div>
                        <div className="text-xs text-muted-foreground uppercase">{c.connector_type} · {c.status}</div>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={async () => {
                            try {
                              const r = await apiRequest(`/connectors/${c.id}/test`, { method: 'POST' })
                              toast(r.ok ? 'Connection check passed' : 'Connection check failed', r.message, r.ok ? 'success' : 'warning')
                              const list = await apiRequest('/connectors')
                              setConnectors(list.connectors)
                            } catch (e: any) {
                              toast('Test failed', e.message, 'error')
                            }
                          }}
                        >
                          Test Connection
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={`Delete connector ${c.name}`}
                          title="Delete connector"
                          onClick={async () => {
                            await apiRequest(`/connectors/${c.id}`, { method: 'DELETE' })
                            setConnectors((p) => p.filter((x) => x.id !== c.id))
                          }}
                        >
                          <Trash2 className="h-4 w-4 text-rose-500" />
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      <Modal open={Boolean(deleteTarget)} onClose={() => setDeleteTarget(null)} title="Delete Dataset">
        <div className="space-y-4 text-sm">
          <p className="text-xs text-muted-foreground leading-relaxed">
            Permanently delete <strong>{deleteTarget?.name}</strong> and all versioned Parquet snapshots? This action cannot be undone.
          </p>
          <div className="flex justify-end gap-2 pt-2 border-t border-border">
            <Button variant="outline" onClick={() => setDeleteTarget(null)}>Cancel</Button>
            <Button variant="destructive" onClick={confirmDelete}>Delete Permanently</Button>
          </div>
        </div>
      </Modal>

      {/* Upload Modal */}
      <Modal open={uploadOpen} onClose={() => !uploading && setUploadOpen(false)} title="Upload Dataset(s)" wide>
        <div className="space-y-4">
          <div className="flex items-center gap-4 text-xs">
            <label className="flex items-center gap-2 cursor-pointer">
              <input type="checkbox" checked={multiMode} onChange={(e) => setMultiMode(e.target.checked)} />
              <span>Merge multiple CSV/data files into one dataset</span>
            </label>
            <label className="flex items-center gap-2 cursor-pointer">
              <input type="checkbox" checked={hasHeader} onChange={(e) => setHasHeader(e.target.checked)} />
              <span>First row contains headers</span>
            </label>
          </div>

          <label className="block border-2 border-dashed border-border hover:border-primary/60 rounded-xl p-6 text-center cursor-pointer transition-colors bg-muted/20">
            <input
              type="file"
              multiple={multiMode}
              accept=".csv,.tsv,.txt,.xlsx,.xls,.json,.parquet"
              className="hidden"
              onChange={(e) => handleFilePick(e.target.files)}
            />
            <Upload className="h-7 w-7 mx-auto text-primary mb-2" />
            <div className="text-sm font-medium">
              {files.length ? `${files.length} file(s) selected: ${files.map((f) => f.name).join(', ')}` : 'Click to choose CSV, XLSX, XLS, JSON, or Parquet'}
            </div>
            <div className="text-xs text-muted-foreground mt-1">Magic-byte signature validated &amp; automatically converted to Parquet</div>
          </label>

          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium">Dataset Name</label>
              <Input value={dsName} onChange={(e) => setDsName(e.target.value)} placeholder="e.g. Q4 Sales Orders" className="mt-1" />
            </div>
            <div>
              <label className="text-xs font-medium">Project Folder</label>
              <Input value={project} onChange={(e) => setProject(e.target.value)} placeholder="General" className="mt-1" />
            </div>
          </div>

          {preview?.sheets?.length > 0 && (
            <div className="max-w-xs">
              <label className="text-xs font-medium">Excel Worksheet</label>
              <Select value={sheetName} onChange={(e) => setSheetName(e.target.value)} className="mt-1">
                {preview.sheets.map((s: string) => <option key={s} value={s}>{s}</option>)}
              </Select>
            </div>
          )}

          {preview && (
            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs text-muted-foreground">
                <span>
                  Preview ({preview.preview_count} rows · {preview.columns.length} cols · Encoding: {preview.detected_encoding}
                  {preview.file_format === 'csv' && ` · Delimiter: "${preview.detected_delimiter}"`})
                </span>
              </div>
              <DataTable
                compact
                columns={preview.columns.map((c: any) => c.name)}
                rows={preview.preview_rows.slice(0, 6)}
              />
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-border">
            {uploading && (
              <Button variant="destructive" size="sm" onClick={() => abortRef.current?.abort()}>
                <X className="h-3.5 w-3.5" /> Cancel Upload
              </Button>
            )}
            <Button variant="outline" onClick={() => setUploadOpen(false)} disabled={uploading}>Close</Button>
            <Button onClick={handleUpload} loading={uploading} disabled={!files.length}>
              Import &amp; Profile
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  )
}
