import React, { useMemo } from 'react'
import { flexRender, getCoreRowModel, useReactTable, type ColumnDef } from '@tanstack/react-table'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight } from 'lucide-react'
import { Button } from '@/components/ui'

export function DataTable({
  columns,
  rows,
  page = 1,
  totalPages = 1,
  totalRows,
  sortBy,
  sortDir,
  onSort,
  onPageChange,
  compact = false,
  emptyMessage,
  highlightCol,
  changedCells,
  highlightTone,
  preserveHeaderCase = false,
}: {
  columns: string[]
  rows: Record<string, any>[]
  page?: number
  totalPages?: number
  totalRows?: number
  sortBy?: string | null
  sortDir?: 'asc' | 'desc'
  onSort?: (col: string) => void
  onPageChange?: (p: number) => void
  compact?: boolean
  emptyMessage?: string
  highlightCol?: string | null
  changedCells?: string[][]
  highlightTone?: 'before' | 'after'
  preserveHeaderCase?: boolean
}) {
  const colDefs = useMemo<ColumnDef<Record<string, any>>[]>(
    () =>
      columns.map((col) => ({
        accessorKey: col,
        header: col,
        cell: (info) => {
          const val = info.getValue()
          if (val === null || val === undefined || val === '') {
            return <span className="italic text-muted-foreground/60 text-[11px]">null</span>
          }
          if (typeof val === 'boolean') return String(val)
          let strVal = String(val)
          // Clean midnight ISO timestamps like "2020-04-12T00:00:00" -> "2020-04-12"
          if (/^\d{4}-\d{2}-\d{2}T00:00:00(?:\.0+)?(?:Z)?$/.test(strVal)) {
            strVal = strVal.slice(0, 10)
          }
          return <span className="truncate block max-w-[260px]" title={strVal}>{strVal}</span>
        },
      })),
    [columns],
  )

  const table = useReactTable({
    data: rows,
    columns: colDefs,
    getCoreRowModel: getCoreRowModel(),
  })

  if (!columns.length) {
    return <div className="text-sm text-muted-foreground py-8 text-center">No columns to display.</div>
  }

  return (
    <div className="flex flex-col border border-border rounded-lg overflow-hidden bg-card relative">
      <div className="pointer-events-none absolute top-0 bottom-0 right-0 w-6 bg-gradient-to-l from-background/60 to-transparent z-20" />
      <div className="overflow-x-auto max-h-[520px]">
        <table className="w-full text-left border-collapse">
          <thead className="sticky top-0 z-10 bg-muted/95 backdrop-blur border-b border-border">
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((header) => {
                  const colName = header.id
                  const isSorted = sortBy === colName
                  const isTarget = Boolean(highlightCol && colName === highlightCol)
                  return (
                    <th
                      key={header.id}
                      onClick={() => onSort?.(colName)}
                      title={colName}
                      className={`font-semibold text-[11px] whitespace-nowrap select-none ${
                        preserveHeaderCase ? '' : 'uppercase tracking-wider'
                      } ${
                        isTarget ? 'bg-primary/15 text-primary' : 'text-muted-foreground'
                      } ${
                        compact ? 'px-2.5 py-2' : 'px-3.5 py-2.5'
                      } ${onSort ? 'cursor-pointer hover:text-foreground' : ''}`}
                    >
                      <div className="inline-flex items-center gap-1">
                        <span>{flexRender(header.column.columnDef.header, header.getContext())}</span>
                        {isSorted &&
                          (sortDir === 'desc' ? (
                            <ArrowDown className="h-3 w-3 text-primary" />
                          ) : (
                            <ArrowUp className="h-3 w-3 text-primary" />
                          ))}
                      </div>
                    </th>
                  )
                })}
              </tr>
            ))}
          </thead>
          <tbody className="divide-y divide-border/60 text-xs font-mono">
            {table.getRowModel().rows.length === 0 ? (
              <tr>
                <td colSpan={columns.length} className="px-4 py-10 text-center text-muted-foreground font-sans text-sm">
                  {emptyMessage || 'No matching rows found.'}
                </td>
              </tr>
            ) : (
              table.getRowModel().rows.map((row, rowIdx) => (
                <tr key={row.id} className="hover:bg-accent/40 transition-colors">
                  {row.getVisibleCells().map((cell) => {
                    const colId = cell.column.id
                    const isChanged = Boolean(changedCells?.[rowIdx]?.includes(colId))
                    const cellTone = isChanged
                      ? highlightTone === 'after'
                        ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-semibold'
                        : 'bg-amber-500/15 text-amber-800 dark:text-amber-300 font-semibold'
                      : ''
                    return (
                      <td
                        key={cell.id}
                        className={`${compact ? 'px-2.5 py-1.5' : 'px-3.5 py-2'} whitespace-nowrap ${cellTone}`}
                      >
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </td>
                    )
                  })}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {onPageChange && (
        <div className="flex items-center justify-between px-3.5 py-2 border-t border-border bg-muted/30 text-xs text-muted-foreground">
          <span>
            Page <strong className="text-foreground">{page}</strong> of{' '}
            <strong className="text-foreground">{totalPages}</strong>
            {totalRows !== undefined && ` • ${totalRows.toLocaleString()} total rows`}
          </span>
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1}
              onClick={() => onPageChange(page - 1)}
            >
              <ChevronLeft className="h-3.5 w-3.5" /> Prev
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= totalPages}
              onClick={() => onPageChange(page + 1)}
            >
              Next <ChevronRight className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
