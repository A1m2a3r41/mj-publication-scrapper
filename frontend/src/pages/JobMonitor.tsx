import {
  AlertTriangle, CheckCircle2, Database, Download, FileText, History as HistoryIcon, OctagonX, Pause, Pencil, Play,
  PlusCircle, RotateCcw, ShieldAlert, SkipForward, Square, Terminal, XCircle,
} from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useAppEvents } from '../components/Layout'
import { LogViewer } from '../components/LogViewer'
import { JobStatusBadge, WindowsTable } from '../components/status'
import { Alert, Button, Card, Confirm, PageHeader, ProgressBar, Spinner, Stepper } from '../components/ui'
import { api, ApiError, downloadUrl, isFinal, logUrl, type Job } from '../lib/api'
import { dateShort, duration, num, range, roughDuration, when } from '../lib/format'
import { useJobStream, useTicker } from '../lib/hooks'

const SITE_LIMIT = 200
const MAX_PAGES = 10

export function JobMonitor({ id: propId, embedded }: { id?: string; embedded?: boolean }) {
  const params = useParams()
  const id = propId ?? params.id
  const { job, lines, connected, error, setJob } = useJobStream(id)
  const navigate = useNavigate()
  const events = useAppEvents()
  const [busy, setBusy] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<'stop' | 'skip' | 'force' | null>(null)
  const [showLogs, setShowLogs] = useState(false)
  const logsRef = useRef<HTMLDivElement>(null)
  const running = !!job?.running
  const elapsed = useTicker(job?.elapsed_seconds, running && !job?.paused)

  if (error) return <Alert tone="red" title="This job could not be loaded">{error}</Alert>
  if (!job) return <div className="flex items-center gap-2 text-slate-500"><Spinner /> Loading the job…</div>

  const act = async (action: Parameters<typeof api.action>[1]) => {
    setBusy(action); setActionError(null)
    try { setJob(await api.action(job.id, action)) }
    catch (e) { setActionError(e instanceof ApiError ? e.message : String(e)) }
    finally { setBusy(null); setConfirm(null) }
  }
  const retry = async (mode: 'incomplete' | 'capped' | 'all') => {
    setBusy('retry'); setActionError(null)
    try { navigate(`/jobs/${(await api.retry(job.id, mode)).id}`) }
    catch (e) { setActionError(e instanceof ApiError ? e.message : String(e)) }
    finally { setBusy(null) }
  }
  const openLogs = () => {
    setShowLogs(true)
    setTimeout(() => logsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50)
  }

  const final = isFinal(job.status)
  const c = job.window_counts
  const cur = job.current_window != null ? job.windows[job.current_window] : null
  const scraping = job.stage === 'scrape' && running
  const incompleteWindows = job.windows.filter((w) => ['partial', 'skipped', 'interrupted', 'not_run'].includes(w.status))
  const cappedWindows = job.windows.filter((w) => w.status === 'capped')
  const finalTone = job.status === 'completed' ? 'ok' : job.status === 'failed' ? 'bad' : 'warn'
  const cleared = !!job.records_cleared_at
  const canDownload = final && job.records > 0 && !cleared
  const stopping = running && job.stop_requested
  const otherActive = events?.stats?.active_job_id && events.stats.active_job_id !== job.id ? events.stats.active_job_id : null
  const repeated = job.records_db?.repeated ?? 0
  const unique = job.records_db ? job.records - repeated : job.records
  const nothingCollected = final && job.records === 0 && c.complete === 0

  return (
    <>
      {!embedded && (
        <PageHeader title={`Job ${job.id}`}
          description={<>{job.category_label} · {job.area_label} · {range(job.date_from, job.date_to)}
            {job.parent_id && <> · retry of <Link className="underline" to={`/jobs/${job.parent_id}`}>{job.parent_id}</Link></>}</>}
          actions={<JobStatusBadge status={job.status} waiting={job.waiting_captcha} stopping={stopping} />} />
      )}
      {embedded && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-slate-500 dark:text-slate-400">
            <Link className="font-medium text-slate-900 underline-offset-2 hover:underline dark:text-white" to={`/jobs/${job.id}`}>Job {job.id}</Link>
            {' · '}{job.category_label} · {job.area_label} · {range(job.date_from, job.date_to)}
          </p>
          <JobStatusBadge status={job.status} waiting={job.waiting_captcha} stopping={stopping} />
        </div>
      )}

      {stopping && (
        <div className="mb-4" aria-live="polite">
          <Alert tone="amber" icon={<Spinner />} title="Stopping the job…">
            The scraper is saving the records collected so far and closing the browser. This page updates by itself when
            it has stopped; you can then retry, run the job again or start a new one.
          </Alert>
        </div>
      )}

      {!connected && running && (
        <div className="mb-4"><Alert tone="amber" title="Reconnecting to the server…">The figures below may be out of date for a moment.</Alert></div>
      )}

      {/* Manual verification */}
      {job.waiting_captcha && running && (
        <section aria-live="assertive" className="mb-6 rounded-xl border-2 border-amber-400 bg-amber-50 p-5 dark:border-amber-600 dark:bg-amber-950/40">
          <div className="flex flex-wrap items-start gap-4">
            <span className="grid size-11 shrink-0 place-items-center rounded-full bg-amber-400 text-white dark:bg-amber-600">
              <ShieldAlert className="size-6" aria-hidden />
            </span>
            <div className="min-w-0 flex-1">
              <h2 className="text-lg font-semibold text-amber-950 dark:text-amber-100">Manual Verification Required</h2>
              <p className="mt-1 text-sm text-amber-900 dark:text-amber-200">
                Go to the browser window that opened on this computer, tick <strong>“I'm not a robot”</strong>, complete any
                image challenge, then press <strong>Search</strong>. The job continues by itself as soon as the results appear.
              </p>
              {cur && (
                <p className="mt-3 text-sm text-amber-950 dark:text-amber-100">
                  Search window <strong>{cur.index + 1} of {c.total}</strong>: {dateShort(cur.date_from)} – {dateShort(cur.date_to)}
                  {cur.captcha_attempts > 1 && <> · attempt {cur.captcha_attempts}</>}
                </p>
              )}
              <p className="mt-2 flex items-center gap-2 text-xs text-amber-800 dark:text-amber-300">
                <Spinner /> Waiting for the search results… The app never solves the CAPTCHA for you.
              </p>
            </div>
            <Button variant="secondary" icon={<SkipForward className="size-4" />} onClick={() => setConfirm('skip')}
              loading={busy === 'skip-window'}>Skip Window</Button>
          </div>
        </section>
      )}

      {/* Progress */}
      <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card title="Progress" actions={running && <span className="text-sm text-slate-500 dark:text-slate-400">{job.phase}</span>}>
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              {final ? (
                // a finished job's headline is its coverage: never "100%" unless every window was read completely
                <p className="text-4xl font-semibold tracking-tight tabular-nums">
                  {c.complete}<span className="text-2xl text-slate-400"> / {c.total} windows complete</span>
                </p>
              ) : (
                <p className="text-4xl font-semibold tracking-tight tabular-nums">
                  ≈{job.percent}<span className="text-2xl text-slate-400">%</span>
                </p>
              )}
              <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                {final ? finalSentence(job) : job.paused ? 'Paused at a safe point' : job.pause_requested ? 'Pausing at the next safe point…' : job.phase}
              </p>
            </div>
            {running && (
              <div className="text-right text-sm">
                <p className="text-slate-500 dark:text-slate-400">Estimated time left</p>
                <p className="text-lg font-semibold">{job.waiting_captcha ? 'waiting for you' : job.eta_seconds != null ? roughDuration(job.eta_seconds) : '–'}</p>
              </div>
            )}
          </div>
          <div className="mt-4">
            <ProgressBar value={final ? (c.total ? (c.complete / c.total) * 100 : 0) : job.percent}
              label={final ? 'Search windows complete' : 'Overall progress'}
              tone={job.status === 'failed' ? 'red' : final && job.status !== 'completed' ? 'amber' : job.paused ? 'violet' : job.waiting_captcha ? 'amber' : final ? 'green' : 'blue'} />
          </div>
          <div className="mt-4"><Stepper steps={job.stages} current={job.stage} attention={job.waiting_captcha} final={finalTone} /></div>

          {scraping && cur && (
            <div className="mt-5 rounded-lg border border-slate-200 p-4 dark:border-slate-800">
              <div className="flex flex-wrap justify-between gap-2 text-sm">
                <span className="font-medium">Window {cur.index + 1}: {dateShort(cur.date_from)} – {dateShort(cur.date_to)}</span>
                <span className="text-slate-500 tabular-nums dark:text-slate-400">
                  {num(job.window_records)} of up to {SITE_LIMIT} · page {job.page || 1} of up to {MAX_PAGES}
                </span>
              </div>
              <div className="mt-2"><ProgressBar size="sm" value={((job.window_records ?? 0) / SITE_LIMIT) * 100} label="Current window progress" /></div>
            </div>
          )}

          <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
            <Stat k="Windows complete" v={`${c.complete} / ${c.total}`}
              sub={c.incomplete ? `${c.incomplete} incomplete` : c.finished > c.complete ? undefined : undefined} warn={c.incomplete > 0} />
            <Stat k="Records extracted" v={num(job.records)}
              sub={final && repeated > 0 ? `${num(unique)} unique · ${num(repeated)} repeated` : undefined} />
            <Stat k="Current window" v={cur ? `${cur.index + 1} of ${c.total}` : '–'} />
            <Stat k="Current page" v={scraping ? `${job.page || 1}` : '–'} />
            <Stat k="Elapsed" v={duration(final ? job.duration_seconds : elapsed)} />
            <Stat k="Time left" v={running && job.eta_seconds != null ? roughDuration(job.eta_seconds) : '–'} />
            <Stat k="CAPTCHAs pending" v={num(job.captcha_pending)} sub={job.waiting_captcha ? 'one waiting now' : undefined} warn={job.waiting_captcha} />
            <Stat k="Started" v={when(job.started_at ?? job.created_at)} />
          </dl>
        </Card>

        {/* Controls */}
        <div className="space-y-4">
          {final && (
            <NextSteps job={job} busy={busy} otherActive={otherActive} incomplete={incompleteWindows.length} capped={cappedWindows.length}
              onRetry={retry} onEdit={() => navigate('/new', { state: job.request })} />
          )}

          <Card title={final ? 'Job' : 'Controls'}>
            <div className="grid grid-cols-2 gap-2">
              {final ? null : job.paused || job.pause_requested ? (
                <Button variant="primary" icon={<Play className="size-4" />} disabled={!running || job.stop_requested}
                  loading={busy === 'resume'} onClick={() => act('resume')}>Resume</Button>
              ) : (
                <Button icon={<Pause className="size-4" />} disabled={!running || job.stop_requested || job.stage !== 'captcha' && job.stage !== 'scrape' && job.stage !== 'prepare'}
                  loading={busy === 'pause'} onClick={() => act('pause')}>Pause</Button>
              )}
              {!final && (
                <Button variant="danger" icon={<Square className="size-4" />} disabled={!running || job.stop_requested}
                  loading={busy === 'stop'} onClick={() => setConfirm('stop')}>{job.stop_requested ? 'Stopping…' : 'Stop'}</Button>
              )}
              <Button icon={<Terminal className="size-4" />} onClick={openLogs}>View Logs</Button>
              <Link to={`/records?job=${job.id}`} className="contents">
                <Button icon={<Database className="size-4" />}>Records</Button>
              </Link>
            </div>
            {job.force_stop_available && (
              <div className="mt-3"><Alert tone="red" icon={<OctagonX className="size-4" />} title="The scraper has not stopped yet"
                actions={<Button size="sm" variant="danger" loading={busy === 'force-stop'} onClick={() => setConfirm('force')}>Force stop</Button>}>
                It may be stuck in the browser. Force stop ends it and the browser immediately.
              </Alert></div>
            )}
            <p className={final ? 'hidden' : 'mt-3 text-xs text-slate-500 dark:text-slate-400'}>
              Pause and Stop act at a safe point: between two publications or between search windows. Records already
              collected are always saved.
            </p>
            {actionError && <div className="mt-3"><Alert tone="red">{actionError}</Alert></div>}
          </Card>

          {job.paused && (
            <Alert tone="violet" icon={<Pause className="size-4" />} title="Paused">
              The browser stays open. If you pause for long, the site's session can expire; the current window is then
              reported as stopped early so you can retry it.
            </Alert>
          )}

          {final && cleared && (
            <Alert tone="neutral" title="Records cleared">
              Every extracted record was cleared on {when(job.records_cleared_at)} (Export page), so this job has nothing left to
              download. Its figures and log are kept.
            </Alert>
          )}
          {final && !nothingCollected && !cleared && (
            <Card title="Download">
              <div className="grid grid-cols-2 gap-2">
                <a href={canDownload ? downloadUrl(job.id, 'csv') : undefined} aria-disabled={!canDownload} className={!canDownload ? 'pointer-events-none' : ''}>
                  <Button className="w-full" icon={<Download className="size-4" />} disabled={!canDownload}>CSV</Button></a>
                <a href={canDownload ? downloadUrl(job.id, 'json') : undefined} aria-disabled={!canDownload} className={!canDownload ? 'pointer-events-none' : ''}>
                  <Button className="w-full" icon={<Download className="size-4" />} disabled={!canDownload}>JSON</Button></a>
                <a href={downloadUrl(job.id, 'zip')} className="col-span-2">
                  <Button className="w-full" icon={<FileText className="size-4" />}>CSV + JSON + log (ZIP)</Button></a>
                {(job.translated_files.length > 0 || job.records_db?.langs.includes('en')) && (
                  <a href={downloadUrl(job.id, 'default', 'en')} className="col-span-2">
                    <Button className="w-full" icon={<Download className="size-4" />}>English copy</Button></a>
                )}
              </div>
              <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
                {job.records_db ? 'From the database' : "From the scraper's files"}, in the scraper's exact file format, each
                record once.
              </p>
              {job.status !== 'completed' && job.records > 0 && (
                <p className="mt-3 text-xs text-amber-700 dark:text-amber-400">
                  These files are not complete for the period: see the incomplete windows below.
                </p>
              )}
            </Card>
          )}
        </div>
      </div>

      {/* Outcome */}
      {final && (
        <div className="mt-6 space-y-4">
          {job.status === 'completed' && (
            <Alert tone="green" icon={<CheckCircle2 className="size-5" />} title="Completed">
              Every search window was read{cappedWindows.length ? ' as far as the site allows' : ' completely'}: {num(unique)} unique record{unique === 1 ? '' : 's'} for {range(job.date_from, job.date_to)}
              {repeated > 0 && <> ({num(repeated)} repeated row{repeated === 1 ? '' : 's'} among the {num(job.records)} read, kept once)</>}.
            </Alert>
          )}
          {cappedWindows.length > 0 && job.status !== 'failed' && (
            <Alert tone="amber" icon={<AlertTriangle className="size-4" />}
              title={`Site limit reached in ${cappedWindows.length} search window${cappedWindows.length > 1 ? 's' : ''}`}>
              The site shows at most {SITE_LIMIT} results per search, and {cappedWindows.length > 1 ? 'these windows' : 'this window'} returned
              exactly that many ({cappedWindows.map((w) => `${dateShort(w.date_from)} – ${dateShort(w.date_to)}`).join('; ')}).
              Everything the site showed was read and stored{repeated > 0 && <>, {num(repeated)} repeated row{repeated === 1 ? '' : 's'} included once</>};
              the site gives no way to see past {SITE_LIMIT} in one search, so further publications for {cappedWindows.length > 1 ? 'those periods' : 'that period'} may exist.
              To look for them, use <strong>Search capped windows day by day</strong> under <em>What next</em> (optional).
            </Alert>
          )}
          {(job.status === 'incomplete' || job.status === 'interrupted') && (
            <Alert tone="amber" icon={<AlertTriangle className="size-5" />}
              title={nothingCollected ? 'Stopped before anything was collected'
                : job.status === 'incomplete' ? 'Finished, but the results are incomplete' : 'Interrupted: the results are partial'}>
              {nothingCollected
                ? <>The job was stopped before any search window was read, so there is nothing to download. Use <strong>What next</strong> to start it again.</>
                : <>{c.complete} of {c.total} search windows are complete. {num(job.records)} records were read
                  {repeated > 0 && <> ({num(unique)} unique, {num(repeated)} repeated)</>}.
                  {' '}<strong>Why:</strong> {incompleteWindows.length} window{incompleteWindows.length > 1 ? 's were' : ' was'} skipped,
                  stopped early or not run. Retry reads {incompleteWindows.length > 1 ? 'them' : 'it'} again.</>}
            </Alert>
          )}
          {job.status === 'failed' && (
            <Alert tone="red" icon={<XCircle className="size-5" />} title="The job failed"
              actions={<Button size="sm" icon={<Terminal className="size-4" />} onClick={openLogs}>View Logs</Button>}>
              {job.error || 'The scraper stopped with an error.'}
            </Alert>
          )}
          {repeated > 0 && (
            <Alert tone="blue" icon={<Database className="size-4" />} title={`${num(repeated)} of the ${num(job.records)} records are repeats`}>
              The site listed {num(repeated)} publication{repeated === 1 ? '' : 's'} on more than one result page. A record is a
              repeat only when all ten fields are identical. Each is stored once: {num(unique)} unique record{unique === 1 ? '' : 's'}
              in the database. Repeats do not affect the job's status.
            </Alert>
          )}
          {job.note && <Alert tone="neutral">{job.note}</Alert>}
          {job.warnings.length > 0 && (
            <Alert tone="amber" icon={<AlertTriangle className="size-4" />} title="Warnings">
              <ul className="list-disc space-y-1 pl-4">{job.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
            </Alert>
          )}
          {job.summary && <SummaryCard job={job} />}
        </div>
      )}

      <Card className="mt-6" title="Search windows" description="Each window needs one CAPTCHA. Only completely read windows count as complete." padded={false}>
        <div className="px-5 pb-2"><WindowsTable windows={job.windows} current={running ? job.current_window : null} /></div>
      </Card>

      <div ref={logsRef} className="mt-6 scroll-mt-6">
        <Card title="Logs" actions={<Button size="sm" variant="ghost" onClick={() => setShowLogs((v) => !v)}>{showLogs ? 'Hide' : 'Show'}</Button>}>
          {showLogs || job.status === 'failed' ? <LogViewer lines={lines} downloadHref={logUrl(job.id)} /> : (
            <p className="text-sm text-slate-500 dark:text-slate-400">{lines.length} line{lines.length === 1 ? '' : 's'} of console output. <button className="font-medium text-blue-600 hover:underline dark:text-blue-400" onClick={() => setShowLogs(true)}>Show the logs</button></p>
          )}
        </Card>
      </div>

      <Confirm open={confirm === 'stop'} title="Stop this job?" confirmLabel="Stop the job" tone="danger"
        busy={busy === 'stop'} onConfirm={() => act('stop')} onCancel={() => setConfirm(null)}>
        The scraper stops at the next safe point, saves every record collected so far and closes the browser. The
        windows not finished are marked incomplete so you can retry them later.
      </Confirm>
      <Confirm open={confirm === 'skip'} title="Skip this search window?" confirmLabel="Skip window"
        busy={busy === 'skip-window'} onConfirm={() => act('skip-window')} onCancel={() => setConfirm(null)}>
        {cur && <>{dateShort(cur.date_from)} – {dateShort(cur.date_to)} will not be searched. </>}
        The job continues with the next window and is reported as incomplete; you can retry the skipped window later.
      </Confirm>
      <Confirm open={confirm === 'force'} title="Force stop?" confirmLabel="Force stop" tone="danger"
        busy={busy === 'force-stop'} onConfirm={() => act('force-stop')} onCancel={() => setConfirm(null)}>
        The scraper and the browser are ended immediately. Records already written to the output file are kept; the last page
        may be missing from the JSON.
      </Confirm>
    </>
  )
}

function NextSteps({ job, busy, otherActive, incomplete, capped, onRetry, onEdit }: {
  job: Job; busy: string | null; otherActive: string | null; incomplete: number; capped: number
  onRetry: (mode: 'incomplete' | 'capped' | 'all') => void; onEdit: () => void
}) {
  const blocked = !!otherActive
  return (
    <Card title="What next" description={job.status === 'completed' ? 'This job is finished.' : 'This job has ended. Start it again or begin a new one.'}>
      <div className="grid gap-2">
        {incomplete > 0 && (
          <Button variant="primary" icon={<RotateCcw className="size-4" />} disabled={blocked} loading={busy === 'retry'}
            onClick={() => onRetry('incomplete')}>
            Retry the {incomplete} incomplete window{incomplete > 1 ? 's' : ''}
          </Button>
        )}
        {capped > 0 && (
          <Button variant={incomplete > 0 ? 'secondary' : 'primary'} icon={<RotateCcw className="size-4" />} disabled={blocked}
            loading={busy === 'retry'} onClick={() => onRetry('capped')}>
            Search capped window{capped > 1 ? 's' : ''} day by day
          </Button>
        )}
        <Button variant={incomplete > 0 || capped > 0 ? 'secondary' : 'primary'} icon={<RotateCcw className="size-4" />} disabled={blocked}
          loading={busy === 'retry'} onClick={() => onRetry('all')}>
          {job.status === 'completed' ? 'Run again' : 'Restart the whole period'}
        </Button>
        <div className="grid grid-cols-2 gap-2">
          <Button icon={<Pencil className="size-4" />} disabled={blocked} onClick={onEdit}>Edit &amp; run</Button>
          <Link to="/new" className="contents"><Button icon={<PlusCircle className="size-4" />} disabled={blocked}>New job</Button></Link>
        </div>
        <Link to="/history" className="contents"><Button variant="ghost" icon={<HistoryIcon className="size-4" />}>Scraping history</Button></Link>
      </div>
      {blocked ? (
        <p className="mt-3 text-xs text-amber-700 dark:text-amber-400">
          Another job is running (<Link className="underline" to={`/jobs/${otherActive}`}>{otherActive}</Link>): only one job runs at a time.
        </p>
      ) : (
        <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
          {capped > 0 ? 'Searching day by day is optional: it looks for publications beyond the site’s 200-result limit. ' : ''}
          {incomplete > 0 ? 'Retry redoes only the windows not read completely, as a new job; ' : 'A restart runs as a new job; '}
          this job and its records are kept.
        </p>
      )}
    </Card>
  )
}

function finalSentence(job: Job) {
  return {
    completed: `Completed in ${duration(job.duration_seconds)}`,
    incomplete: 'Finished with incomplete windows',
    interrupted: 'Stopped before the end',
    failed: 'Failed',
  }[job.status as 'completed'] ?? job.phase
}

function Stat({ k, v, sub, warn }: { k: string; v: React.ReactNode; sub?: string; warn?: boolean }) {
  return (
    <div>
      <dt className="text-xs text-slate-500 dark:text-slate-400">{k}</dt>
      <dd className="mt-0.5 text-lg font-semibold tabular-nums">{v}</dd>
      {sub && <dd className={warn ? 'text-xs text-amber-700 dark:text-amber-400' : 'text-xs text-slate-500'}>{sub}</dd>}
    </div>
  )
}

function SummaryCard({ job }: { job: Job }) {
  const s = job.summary!
  return (
    <Card title="Output" description={job.records_db
      ? `Stored in the database: ${num(job.records_db.count)} records (${num(job.records_db.new ?? 0)} new, ${num(job.records_db.already_stored ?? 0)} already stored by earlier jobs, ${num(job.records_db.repeated ?? 0)} repeated within this job and kept once).${job.files_removed_at ? " The scraper's temporary files were removed." : ''}`
      : `Saved in ${job.out_dir}`}>
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-5">
        <Stat k="Records" v={num(s.records)} />
        <Stat k="Distinct NIF" v={num(s.unique_nif)} />
        <Stat k="With details" v={num(s.with_details)} />
        <Stat k="With content" v={num(s.with_content)} />
        <Stat k="Dates found" v={s.date_min ? `${dateShort(s.date_min)} – ${dateShort(s.date_max)}` : '–'} />
      </dl>
      {s.top_types.length > 0 && (
        <div className="mt-4 flex flex-wrap gap-2">
          {s.top_types.map(([t, n]) => (
            <span key={t} className="rounded-md bg-slate-100 px-2 py-1 text-xs dark:bg-slate-800">{t} <strong className="tabular-nums">{num(n)}</strong></span>
          ))}
        </div>
      )}
      <ul className="mt-4 divide-y divide-slate-100 text-sm dark:divide-slate-800">
        {s.files.map((f) => (
          <li key={f.path} className="flex flex-wrap justify-between gap-2 py-2">
            <span className="min-w-0 truncate font-mono text-xs" title={f.path}>{f.path.split(/[\\/]/).pop()}</span>
            <span className="text-xs text-slate-500 tabular-nums">{f.kind} · {num(f.records)} records · {f.size}
              {job.files_removed_at ? ' · removed after storing' : ''}</span>
          </li>
        ))}
      </ul>
      {s.issues.length > 0 && (
        <div className="mt-3"><Alert tone="amber" title="Checks">
          <ul className="list-disc pl-4">{s.issues.map((i) => <li key={i}>{i}</li>)}</ul>
        </Alert></div>
      )}
    </Card>
  )
}
