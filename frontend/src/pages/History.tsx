import { Download, Eye, History as HistoryIcon, RotateCcw, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAppEvents } from '../components/Layout'
import { JobStatusBadge } from '../components/status'
import { Alert, Button, Card, Confirm, Empty, PageHeader, Segmented } from '../components/ui'
import { api, ApiError, downloadUrl, isFinal, type Job, type JobStatus } from '../lib/api'
import { duration, num, range, when } from '../lib/format'

type Filter = 'all' | 'completed' | 'incomplete' | 'interrupted' | 'failed'

export function History() {
  const events = useAppEvents()
  const navigate = useNavigate()
  const [jobs, setJobs] = useState<Job[] | null>(null)
  const [filter, setFilter] = useState<Filter>('all')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<Job | null>(null)
  const [deleteFiles, setDeleteFiles] = useState(false)

  const load = () => api.jobs().then(setJobs).catch((e) => setError(String(e)))
  useEffect(() => { load() }, [events.version])

  const shown = useMemo(() => (jobs ?? []).filter((j) => filter === 'all' || j.status === filter), [jobs, filter])
  const count = (s: JobStatus) => (jobs ?? []).filter((j) => j.status === s).length

  const retry = async (j: Job) => {
    setBusy(j.id); setError(null)
    const hasIncomplete = j.windows.some((w) => ['partial', 'skipped', 'interrupted', 'not_run'].includes(w.status))
    try { navigate(`/jobs/${(await api.retry(j.id, hasIncomplete ? 'incomplete' : 'all')).id}`) }
    catch (e) { setError(e instanceof ApiError ? e.message : String(e)) }
    finally { setBusy(null) }
  }
  const remove = async () => {
    if (!deleting) return
    setBusy(deleting.id)
    try { await api.deleteJob(deleting.id, deleteFiles); setDeleting(null); load(); events.refresh() }
    catch (e) { setError(e instanceof ApiError ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  return (
    <>
      <PageHeader title="Scraping History" description="Every job run from this dashboard, newest first." />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Segmented label="Filter by status" value={filter} onChange={setFilter} options={[
          { value: 'all', label: `All (${jobs?.length ?? 0})` },
          { value: 'completed', label: `Completed (${count('completed')})` },
          { value: 'incomplete', label: `Incomplete (${count('incomplete')})` },
          { value: 'interrupted', label: `Interrupted (${count('interrupted')})` },
          { value: 'failed', label: `Failed (${count('failed')})` },
        ]} />
      </div>
      {error && <div className="mb-4"><Alert tone="red">{error}</Alert></div>}
      <Card padded={false}>
        {jobs === null ? <p className="p-5 text-sm text-slate-500">Loading…</p> : shown.length === 0 ? (
          <Empty icon={<HistoryIcon className="size-5" />} title={jobs.length ? 'No job with this status' : 'No jobs yet'}
            action={!jobs.length && <Link to="/new"><Button variant="primary">New Scraping Job</Button></Link>} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <caption className="sr-only">Scraping jobs</caption>
              <thead className="bg-slate-50 text-xs text-slate-500 uppercase dark:bg-slate-800/50 dark:text-slate-400">
                <tr>
                  {['Job ID', 'Date range', 'Category', 'Area', 'Records', 'Status', 'Duration', ''].map((h, i) => (
                    <th key={i} scope="col" className={'px-4 py-3 font-medium ' + (h === 'Records' || h === 'Duration' ? 'text-right' : '')}>
                      {h || <span className="sr-only">Actions</span>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {shown.map((j) => (
                  <tr key={j.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3">
                      <Link to={`/jobs/${j.id}`} className="font-mono text-xs font-medium text-blue-700 hover:underline dark:text-blue-400">{j.id}</Link>
                      <p className="text-xs text-slate-500">{when(j.created_at)}{j.kind === 'retry' && ' · retry'}</p>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">{range(j.date_from, j.date_to)}
                      <p className="text-xs text-slate-500">{j.window_counts.complete}/{j.window_counts.total} windows complete</p></td>
                    <td className="px-4 py-3">{j.category_label}</td>
                    <td className="px-4 py-3">{j.area_label}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{num(j.records)}</td>
                    <td className="px-4 py-3"><JobStatusBadge status={j.status} waiting={j.waiting_captcha} /></td>
                    <td className="px-4 py-3 text-right whitespace-nowrap tabular-nums">{isFinal(j.status) ? duration(j.duration_seconds) : '–'}</td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-1">
                        <Link to={`/jobs/${j.id}`}><Button size="sm" variant="ghost" icon={<Eye className="size-3.5" />}>View</Button></Link>
                        {isFinal(j.status) && j.records > 0 && (
                          <a href={downloadUrl(j.id, 'default')}><Button size="sm" variant="ghost" icon={<Download className="size-3.5" />}>Download</Button></a>
                        )}
                        {isFinal(j.status) && j.status !== 'completed' && (
                          <Button size="sm" variant="ghost" icon={<RotateCcw className="size-3.5" />} loading={busy === j.id}
                            disabled={!!events.stats?.active_job_id} title={events.stats?.active_job_id ? 'A job is running' : undefined}
                            onClick={() => retry(j)}>Retry</Button>
                        )}
                        {isFinal(j.status) && (
                          <Button size="sm" variant="ghost" aria-label={`Remove job ${j.id}`} icon={<Trash2 className="size-3.5" />}
                            onClick={() => { setDeleting(j); setDeleteFiles(false) }} />
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <Confirm open={!!deleting} title="Remove this job from the history?" confirmLabel="Remove" tone="danger"
        busy={!!deleting && busy === deleting.id} onConfirm={remove} onCancel={() => setDeleting(null)}>
        <p>Job {deleting?.id} ({num(deleting?.records)} records) is removed from the list.</p>
        <label className="mt-3 flex items-center gap-2">
          <input type="checkbox" checked={deleteFiles} onChange={(e) => setDeleteFiles(e.target.checked)} />
          {deleting?.records_db ? 'Also delete its records and log' : 'Also delete its output files and log'}
        </label>
        {deleting?.records_db
          ? <p className="mt-1 text-xs text-slate-500">{deleteFiles
            ? 'Records that another job also found are kept.'
            : 'Its records stay in the database and in Export all records.'}</p>
          : !deleteFiles && <p className="mt-1 text-xs text-slate-500">The files stay in {deleting?.out_dir}.</p>}
      </Confirm>
    </>
  )
}
