import { Download, FileArchive, Filter, Layers, ShieldAlert, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useAppEvents } from '../components/Layout'
import { StoredNote } from '../components/StoredNote'
import { Alert, Button, Card, Confirm, Field, PageHeader, Segmented } from '../components/ui'
import { allRecordsUrl, api, ApiError, downloadUrl, exportUrl, isFinal, type Job, type RecordsSummary } from '../lib/api'
import { useAuth } from '../lib/auth'
import { dateShort, num, range } from '../lib/format'

type Lang = 'pt' | 'en'
const FILTER_LABELS: Record<string, string> = {
  q: 'Search', pub_type: 'Publication type', date_from: 'From', date_to: 'To', district: 'District', municipality: 'Municipality',
}

function DownloadButton({ href, children, disabled }: { href?: string; children: React.ReactNode; disabled?: boolean }) {
  return (
    <a href={disabled ? undefined : href} aria-disabled={disabled} className={disabled ? 'pointer-events-none' : ''}>
      <Button icon={<Download className="size-4" />} disabled={disabled}>{children}</Button>
    </a>
  )
}

export function Export() {
  const events = useAppEvents()
  const { user } = useAuth()
  const [params] = useSearchParams()
  const [summary, setSummary] = useState<RecordsSummary | null>(null)
  const [jobs, setJobs] = useState<Job[] | null>(null)
  const reload = () => {
    api.recordsSummary().then(setSummary).catch(() => setSummary(null))
    api.jobs().then(setJobs).catch(() => setJobs([]))
  }
  useEffect(reload, [events.version])

  const scope = params.get('scope')
  return (
    <>
      <PageHeader title="Export"
        description="Download extracted records in the scraper's exact CSV/JSON format: each record once, with the same columns, encoding and file names." />
      <StoredNote summary={summary} />
      {scope && <SelectionExport scope={scope} params={params} jobs={jobs} summary={summary} />}
      <div className="grid gap-4 xl:grid-cols-2">
        <AllRecordsExport summary={summary} />
        <JobExport jobs={jobs} />
      </div>
      <ClearAll summary={summary} isAdmin={!!user?.is_admin} username={user?.username ?? ''} onCleared={reload} />
    </>
  )
}

/** The records shown on the Extracted Records page, with its filters and sort order. */
function SelectionExport({ scope, params, jobs, summary }: {
  scope: string; params: URLSearchParams; jobs: Job[] | null; summary: RecordsSummary | null
}) {
  const query: Record<string, string> = {}
  params.forEach((v, k) => { if (k !== 'scope') query[k] = v })
  const lang = (query.lang as Lang) || 'pt'
  const filters = Object.keys(FILTER_LABELS).filter((k) => query[k])
  const job = jobs?.find((j) => j.id === scope)
  const gone = (summary?.total === 0 && !job?.running) || !!job?.records_cleared_at
  const href = (format: 'csv' | 'json') => scope === 'all'
    ? allRecordsUrl({ ...query, lang, format })
    : exportUrl(scope, { ...query, format })
  return (
    <Card className="mb-4"
      title={<span className="flex items-center gap-2"><Filter className="size-4.5 text-blue-600" aria-hidden />Your selection on Extracted Records</span>}
      description={<>
        {scope === 'all' ? 'All stored records' : <>Job <span className="font-mono">{scope}</span>{job && <> · {job.category_label} · {range(job.date_from, job.date_to)}</>}</>}
        {lang === 'en' && ' · English copy'} · {filters.length ? 'with these filters:' : 'no filters'}
      </>}
      actions={<Link to={`/records${scope === 'all' ? '' : `?job=${scope}`}`} className="text-sm font-medium text-blue-600 hover:underline dark:text-blue-400">Back to the records</Link>}>
      {filters.length > 0 && (
        <ul className="mb-4 flex flex-wrap gap-2">
          {filters.map((k) => (
            <li key={k} className="rounded-md bg-slate-100 px-2 py-1 text-xs dark:bg-slate-800">
              {FILTER_LABELS[k]}: <strong>{k.startsWith('date_') ? dateShort(query[k]) : query[k]}</strong>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap gap-2">
        <DownloadButton href={href('csv')} disabled={gone}>CSV</DownloadButton>
        <DownloadButton href={href('json')} disabled={gone}>JSON</DownloadButton>
      </div>
      {gone && <p className="hint">These records were cleared: there is nothing left to export.</p>}
    </Card>
  )
}

/** Every stored record once, optionally for a publication-date range. */
function AllRecordsExport({ summary }: { summary: RecordsSummary | null }) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [lang, setLang] = useState<Lang>('pt')
  const empty = !!summary && summary.total === 0
  const bad = !!from && !!to && from > to
  const link = (format: 'csv' | 'json') => allRecordsUrl({ format, lang, date_from: from || undefined, date_to: to || undefined })
  return (
    <Card title={<span className="flex items-center gap-2"><Layers className="size-4.5 text-blue-600" aria-hidden />All stored records</span>}
      description="Every unique record, however many jobs found it, ordered by publication date.">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Published from" htmlFor="ea-from">
          <input id="ea-from" type="date" className="input" value={from} min={summary?.date_min ?? undefined}
            max={summary?.date_max ?? undefined} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label="Published until" htmlFor="ea-to" error={bad ? 'Must be on or after the start.' : undefined}>
          <input id="ea-to" type="date" className="input" value={to} min={summary?.date_min ?? undefined}
            max={summary?.date_max ?? undefined} onChange={(e) => setTo(e.target.value)} />
        </Field>
      </div>
      <div className="mt-4 flex flex-wrap items-end gap-4">
        <div>
          <p className="label">Language</p>
          <Segmented label="Export language" value={lang} onChange={setLang}
            options={[{ value: 'pt', label: 'Portuguese' }, { value: 'en', label: 'English copy' }]} />
        </div>
        <div className="flex gap-2">
          <DownloadButton href={link('csv')} disabled={bad || empty || !summary}>CSV</DownloadButton>
          <DownloadButton href={link('json')} disabled={bad || empty || !summary}>JSON</DownloadButton>
        </div>
      </div>
      {lang === 'en' && <p className="hint">Records without an English copy are exported in Portuguese.</p>}
      {empty && <p className="hint">There are no stored records to export.</p>}
    </Card>
  )
}

/** One job's records: the files the scraper made for it, rebuilt exactly. */
function JobExport({ jobs }: { jobs: Job[] | null }) {
  const usable = (jobs ?? []).filter((j) => isFinal(j.status) && j.records > 0 && !j.records_cleared_at)
  const [id, setId] = useState('')
  const job = usable.find((j) => j.id === id) ?? usable[0]
  const english = !!job && (job.translated_files.length > 0 || !!job.records_db?.langs.includes('en'))
  return (
    <Card title={<span className="flex items-center gap-2"><FileArchive className="size-4.5 text-blue-600" aria-hidden />One job</span>}
      description="A job's records as its own files, under the scraper's file names (also on the job's page).">
      {usable.length === 0 ? (
        <p className="text-sm text-slate-500 dark:text-slate-400">No finished job has records to export.</p>
      ) : (
        <>
          <Field label="Job" htmlFor="ex-job">
            <select id="ex-job" className="input" value={job?.id ?? ''} onChange={(e) => setId(e.target.value)}>
              {usable.map((j) => (
                <option key={j.id} value={j.id}>{j.id} · {j.category_label} · {range(j.date_from, j.date_to)} ({num(j.records)})</option>
              ))}
            </select>
          </Field>
          {job?.records_db && (
            <p className="hint">{num(job.records_db.count)} records: {num(job.records_db.new ?? 0)} new, {num(job.records_db.already_stored ?? 0)} already stored by earlier jobs, {num(job.records_db.repeated ?? 0)} repeated within the job (kept once).</p>
          )}
          {job && job.status !== 'completed' && (
            <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">This job is {job.status}: its records do not cover the whole period.</p>
          )}
          {job && (
            <div className="mt-4 flex flex-wrap gap-2">
              <DownloadButton href={downloadUrl(job.id, 'csv')}>CSV</DownloadButton>
              <DownloadButton href={downloadUrl(job.id, 'json')}>JSON</DownloadButton>
              <DownloadButton href={downloadUrl(job.id, 'zip')}>ZIP (CSV + JSON + log)</DownloadButton>
              {english && <DownloadButton href={downloadUrl(job.id, 'default', 'en')}>English copy</DownloadButton>}
            </div>
          )}
        </>
      )}
    </Card>
  )
}

/** Delete every extracted record, confirmed with the admin's own user name and password. */
function ClearAll({ summary, isAdmin, username, onCleared }: {
  summary: RecordsSummary | null; isAdmin: boolean; username: string; onCleared: () => void
}) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const events = useAppEvents()
  const running = !!events?.stats?.active_job_id
  const total = summary?.total ?? 0
  const db = summary?.source === 'database'
  const close = () => { setOpen(false); setName(''); setPassword(''); setError(null) }
  const submit = async () => {
    setBusy(true); setError(null)
    try {
      const r = await api.clearRecords(name, password)
      const files = r.files ? `${num(r.files)} scraper file${r.files === 1 ? '' : 's'}` : ''
      setDone(db
        ? `Cleared: ${num(r.publications)} publication${r.publications === 1 ? '' : 's'} deleted from the database${files ? `, and ${files} left on disk` : ''}.`
        : `Cleared: ${num(total)} record${total === 1 ? '' : 's'} (${files || 'no files'}) deleted.`)
      close()
      onCleared()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="mt-6 rounded-xl border border-red-200 bg-white p-5 dark:border-red-900/60 dark:bg-slate-900" aria-labelledby="danger-title">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <h2 id="danger-title" className="flex items-center gap-2 font-semibold text-red-700 dark:text-red-400">
            <ShieldAlert className="size-4.5" aria-hidden /> Clear all extracted data
          </h2>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
            Deletes every record extracted so far{db ? ' from the database' : ''}, and any scraper files still on disk. The jobs stay in
            the Scraping History (with their logs), marked as cleared. This cannot be undone: export first if you need the data.
          </p>
          {!isAdmin && <p className="mt-2 text-xs text-slate-500">Only an admin can do this.</p>}
          {isAdmin && running && <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">A job is running: stop it or let it finish first.</p>}
        </div>
        <Button variant="danger" icon={<Trash2 className="size-4" />} disabled={!isAdmin || running || total === 0}
          onClick={() => { setDone(null); setOpen(true) }}>
          Clear all data{total ? ` (${num(total)})` : ''}
        </Button>
      </div>
      {done && <div className="mt-4"><Alert tone="green">{done}</Alert></div>}

      <Confirm open={open} title="Clear all extracted data?" tone="danger" confirmLabel="Delete everything"
        busy={busy} disabled={!name || !password} onConfirm={submit} onCancel={close}>
        <p>
          All <strong>{num(total)}</strong> unique record{total === 1 ? '' : 's'} will be deleted for good. To confirm, enter
          your user name (<strong>{username}</strong>) and password.
        </p>
        <form className="mt-4 grid gap-3" onSubmit={(e) => { e.preventDefault(); if (name && password) submit() }}>
          <Field label="User name" htmlFor="clr-user">
            <input id="clr-user" className="input" autoComplete="username" value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Password" htmlFor="clr-pass">
            <input id="clr-pass" type="password" className="input" autoComplete="current-password" value={password}
              onChange={(e) => setPassword(e.target.value)} />
          </Field>
          <button type="submit" className="hidden" aria-hidden tabIndex={-1} />
        </form>
        {error && <div className="mt-3"><Alert tone="red">{error}</Alert></div>}
      </Confirm>
    </section>
  )
}
