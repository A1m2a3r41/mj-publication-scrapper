import type { JobStatus, JobWindow, WindowStatus } from '../lib/api'
import { dateShort, duration, num } from '../lib/format'
import { Badge, cx, type Tone } from './ui'

const JOB: Record<JobStatus, { label: string; tone: Tone; help: string }> = {
  running: { label: 'Running', tone: 'blue', help: 'Scraping is in progress.' },
  paused: { label: 'Paused', tone: 'violet', help: 'Paused at a safe point.' },
  translating: { label: 'Translating', tone: 'blue', help: 'Creating the English copy.' },
  completed: { label: 'Completed', tone: 'green', help: 'Every search window was read completely.' },
  incomplete: { label: 'Incomplete', tone: 'amber',
    help: 'Finished, but some windows hit the site’s result limit, were skipped or stopped early.' },
  interrupted: { label: 'Interrupted', tone: 'amber', help: 'Stopped before the end; the records collected are saved.' },
  failed: { label: 'Failed', tone: 'red', help: 'The scraper could not run. See the logs.' },
}

export function JobStatusBadge({ status, waiting, stopping }: { status: JobStatus; waiting?: boolean; stopping?: boolean }) {
  if (stopping && !['completed', 'incomplete', 'interrupted', 'failed'].includes(status)) return <Badge tone="red" dot>Stopping…</Badge>
  if (waiting && (status === 'running')) return <Badge tone="amber" dot>Waiting for CAPTCHA</Badge>
  const s = JOB[status] ?? { label: status, tone: 'neutral' as Tone, help: '' }
  return <span title={s.help}><Badge tone={s.tone} dot>{s.label}</Badge></span>
}

const WIN: Record<WindowStatus, { label: string; tone: Tone }> = {
  pending: { label: 'Pending', tone: 'neutral' },
  captcha: { label: 'Waiting for CAPTCHA', tone: 'amber' },
  scraping: { label: 'Scraping', tone: 'blue' },
  completed: { label: 'Complete', tone: 'green' },
  empty: { label: 'No publications', tone: 'green' },
  capped: { label: 'Complete · site limit (200)', tone: 'amber' },
  partial: { label: 'Stopped early', tone: 'amber' },
  skipped: { label: 'Skipped', tone: 'amber' },
  interrupted: { label: 'Interrupted', tone: 'red' },
  not_run: { label: 'Not run', tone: 'neutral' },
}

export const windowStatusLabel = (s: WindowStatus) => WIN[s]?.label ?? s

export function WindowStatusBadge({ status }: { status: WindowStatus }) {
  const s = WIN[status] ?? { label: status, tone: 'neutral' as Tone }
  return <Badge tone={s.tone}>{s.label}</Badge>
}

export function WindowsTable({ windows, current }: { windows: JobWindow[]; current: number | null }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">Search windows and what happened in each</caption>
        <thead className="text-xs text-slate-500 uppercase dark:text-slate-400">
          <tr className="border-b border-slate-200 dark:border-slate-800">
            <th scope="col" className="py-2 pr-3 font-medium">#</th>
            <th scope="col" className="py-2 pr-3 font-medium">Dates</th>
            <th scope="col" className="py-2 pr-3 font-medium">Status</th>
            <th scope="col" className="py-2 pr-3 text-right font-medium">Records</th>
            <th scope="col" className="py-2 pr-3 text-right font-medium">Pages</th>
            <th scope="col" className="py-2 pr-3 text-right font-medium">CAPTCHA</th>
            <th scope="col" className="py-2 font-medium">Notes</th>
          </tr>
        </thead>
        <tbody>
          {windows.map((w) => (
            <tr key={w.index} className={cx('border-b border-slate-100 last:border-0 dark:border-slate-800/70',
              w.index === current && 'bg-blue-50/60 dark:bg-blue-950/30')}>
              <td className="py-2 pr-3 text-slate-500 tabular-nums">{w.index + 1}</td>
              <td className="py-2 pr-3 whitespace-nowrap">
                {w.date_from === w.date_to ? dateShort(w.date_from) : `${dateShort(w.date_from)} – ${dateShort(w.date_to)}`}
              </td>
              <td className="py-2 pr-3"><WindowStatusBadge status={w.status} /></td>
              <td className="py-2 pr-3 text-right tabular-nums">{num(w.records)}</td>
              <td className="py-2 pr-3 text-right tabular-nums">{w.pages || '–'}</td>
              <td className="py-2 pr-3 text-right whitespace-nowrap tabular-nums">
                {w.captcha_seconds != null ? duration(w.captcha_seconds) : '–'}
                {w.captcha_attempts > 1 && <span className="text-xs text-slate-500"> ({w.captcha_attempts} tries)</span>}
              </td>
              <td className="py-2 text-xs text-slate-500 dark:text-slate-400">{w.note}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
