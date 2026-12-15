import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from 'lucide-react'
import { num } from '../lib/format'
import { cx } from './ui'

/** At most `max` page numbers around the current page, e.g. 3 4 [5] 6 7. */
export function pageWindow(page: number, pages: number, max = 5): number[] {
  const count = Math.min(max, pages)
  const start = Math.min(Math.max(1, page - Math.floor(count / 2)), pages - count + 1)
  return Array.from({ length: count }, (_, i) => start + i)
}

const btn = 'inline-flex h-8 min-w-8 items-center justify-center rounded-md px-2 text-sm tabular-nums transition-colors ' +
  'disabled:pointer-events-none disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-blue-600'

export function Pagination({ page, pages, total, pageSize, onPage, onPageSize, sizes = [25, 50, 100] }: {
  page: number; pages: number; total: number; pageSize: number
  onPage: (p: number) => void; onPageSize?: (n: number) => void; sizes?: number[]
}) {
  const first = total ? (page - 1) * pageSize + 1 : 0
  const last = Math.min(page * pageSize, total)
  const go = (p: number) => onPage(Math.min(Math.max(1, p), pages))
  return (
    <nav aria-label="Pages" className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-5 py-3 text-sm dark:border-slate-800">
      <div className="flex items-center gap-3 text-slate-500 dark:text-slate-400">
        <span role="status">{num(first)}–{num(last)} of {num(total)}</span>
        {onPageSize && (
          <label className="flex items-center gap-1.5">
            <span className="sr-only sm:not-sr-only">Rows per page</span>
            <select className="input h-8 w-auto py-0 pr-8 text-sm" value={pageSize} onChange={(e) => onPageSize(Number(e.target.value))}>
              {sizes.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
        )}
      </div>
      {pages > 1 && (
        <div className="flex items-center gap-1">
          <button className={cx(btn, 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800')}
            disabled={page <= 1} onClick={() => go(1)} aria-label="First page" title="First page"><ChevronsLeft className="size-4" /></button>
          <button className={cx(btn, 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800')}
            disabled={page <= 1} onClick={() => go(page - 1)} aria-label="Previous page" title="Previous page"><ChevronLeft className="size-4" /></button>
          {pageWindow(page, pages).map((p) => (
            <button key={p} onClick={() => go(p)} aria-label={`Page ${p}`} aria-current={p === page ? 'page' : undefined}
              className={cx(btn, p === page
                ? 'bg-blue-600 font-semibold text-white'
                : 'text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800')}>
              {p}
            </button>
          ))}
          <button className={cx(btn, 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800')}
            disabled={page >= pages} onClick={() => go(page + 1)} aria-label="Next page" title="Next page"><ChevronRight className="size-4" /></button>
          <button className={cx(btn, 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800')}
            disabled={page >= pages} onClick={() => go(pages)} aria-label="Last page" title="Last page"><ChevronsRight className="size-4" /></button>
          <span className="ml-2 hidden text-slate-500 sm:inline dark:text-slate-400">Page {num(page)} of {num(pages)}</span>
        </div>
      )}
    </nav>
  )
}
