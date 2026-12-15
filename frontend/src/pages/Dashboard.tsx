import { AlertTriangle, ArrowRight, CheckCircle2, Database, Layers, Loader, PlusCircle, ShieldAlert, XCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAppEvents } from '../components/Layout'
import { JobStatusBadge } from '../components/status'
import { Alert, Button, Card, Empty, PageHeader, ProgressBar, StatCard } from '../components/ui'
import { api, type Job } from '../lib/api'
import { num, range, when } from '../lib/format'

export function Dashboard() {
  const events = useAppEvents()
  const [jobs, setJobs] = useState<Job[] | null>(null)
  useEffect(() => { api.jobs().then(setJobs).catch(() => setJobs([])) }, [events.version])
  const s = events.stats
  const a = events.active

  return (
    <>
      <PageHeader title="Dashboard" description="Scraping jobs for publicacoes.mj.pt at a glance."
        actions={<Link to="/new"><Button variant="primary" icon={<PlusCircle className="size-4" />}>New Scraping Job</Button></Link>} />

      {a && (
        <div className="mb-6">
          {a.waiting_captcha ? (
            <Alert tone="amber" icon={<ShieldAlert className="size-5" />} title="Manual verification required"
              actions={<Link to={`/jobs/${a.id}`}><Button variant="warning" size="sm">Open the job</Button></Link>}>
              Job {a.id} is waiting for you to solve the CAPTCHA in the browser window on this computer.
            </Alert>
          ) : (
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="min-w-0">
                  <p className="text-sm text-slate-500 dark:text-slate-400">{a.paused ? 'Paused' : 'Running now'} · {a.id}</p>
                  <p className="mt-0.5 font-medium">{a.phase}</p>
                </div>
                <Link to={`/jobs/${a.id}`}><Button size="sm" icon={<ArrowRight className="size-4" />}>Monitor</Button></Link>
              </div>
              <div className="mt-3 flex items-center gap-3">
                <ProgressBar value={a.percent ?? 0} label="Running job progress" tone={a.paused ? 'violet' : 'blue'} />
                <span className="w-24 text-right text-sm font-semibold tabular-nums">≈{a.percent ?? 0}%</span>
              </div>
            </Card>
          )}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCard label="Total jobs" value={num(s?.total_jobs)} icon={<Layers className="size-4" />} />
        <StatCard label="Currently running" value={num(s?.running_jobs)} tone="blue" icon={<Loader className="size-4" />}
          hint={s?.running_jobs ? 'One job runs at a time' : 'Nothing running'} />
        <StatCard label="Records extracted" value={num(s?.records)} tone="violet" icon={<Database className="size-4" />}
          hint="Across all jobs, retries included" />
        <StatCard label="Completed jobs" value={num(s?.completed_jobs)} tone="green" icon={<CheckCircle2 className="size-4" />}
          hint={s?.incomplete_jobs ? `+ ${s.incomplete_jobs} finished incomplete` : 'Every window read completely'} />
        <StatCard label="Failed / interrupted" value={num(s?.failed_jobs)} tone="red" icon={<XCircle className="size-4" />}
          hint="Records collected are kept" />
      </div>

      <Card className="mt-6" title="Recent activity" padded={false}
        actions={<Link to="/history" className="text-sm font-medium text-blue-600 hover:underline dark:text-blue-400">View all history</Link>}>
        {jobs === null ? <p className="p-5 text-sm text-slate-500">Loading…</p> : jobs.length === 0 ? (
          <Empty icon={<Layers className="size-5" />} title="No jobs yet"
            action={<Link to="/new"><Button variant="primary">Start your first job</Button></Link>}>
            Create a scraping job to collect publications for a period and category.
          </Empty>
        ) : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {jobs.slice(0, 8).map((j) => (
              <li key={j.id}>
                <Link to={`/jobs/${j.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3 hover:bg-slate-50 dark:hover:bg-slate-800/50">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-slate-900 dark:text-white">
                      {j.category_label} · {j.area_label}
                      {j.kind === 'retry' && <span className="ml-2 text-xs font-normal text-slate-500">retry</span>}
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">{range(j.date_from, j.date_to)} · started {when(j.created_at)}</p>
                  </div>
                  <span className="text-sm text-slate-600 tabular-nums dark:text-slate-300">{num(j.records)} records</span>
                  {j.status === 'incomplete' && <AlertTriangle className="size-4 text-amber-500" aria-label="Incomplete" />}
                  <JobStatusBadge status={j.status} waiting={j.waiting_captcha} />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  )
}
