import { AlertTriangle, CalendarRange, ChevronDown, Info, MapPin, Play, Settings as SettingsIcon, Settings2, ShieldCheck, Tags } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAppEvents } from '../components/Layout'
import { Alert, Button, Card, cx, Field, PageHeader, Segmented, Spinner, Toggle } from '../components/ui'
import { api, ApiError, type JobRequest, type Preview } from '../lib/api'
import { dateShort, num, range, roughDuration } from '../lib/format'
import { useDebounced, useMeta } from '../lib/hooks'

const today = () => new Date().toISOString().slice(0, 10)
const daysAgo = (n: number) => new Date(Date.now() - n * 864e5).toISOString().slice(0, 10)

const DEFAULT: JobRequest = {
  period: '30d', date_from: daysAgo(29), date_to: today(), pub_type: 'all', district: '', nipc: '', entity: '',
  language: 'en', browser: 'chrome', profile: '', output_format: 'both', translate: false, translate_content: false,
  window_days: 10, captcha_timeout: 0,
}

export function NewJob() {
  const meta = useMeta()
  const events = useAppEvents()
  const navigate = useNavigate()
  const loc = useLocation()
  const [form, setForm] = useState<JobRequest>(() => ({ ...DEFAULT, ...(loc.state as Partial<JobRequest> | null) }))
  const [preview, setPreview] = useState<Preview | null>(null)
  const [previewing, setPreviewing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [submitErrors, setSubmitErrors] = useState<string[]>([])
  const [settingsError, setSettingsError] = useState<string | null>(null)
  const [settingsLoaded, setSettingsLoaded] = useState(false)
  const requestId = useRef(crypto.randomUUID())

  // Browser, profile, site language and output format always come from Settings (also when running a job again).
  // The translation switches are only defaults: a job run again keeps its own.
  useEffect(() => {
    api.settings().then((s) => {
      setForm((f) => ({ ...f, browser: s.browser, profile: s.profile, language: s.language, output_format: s.output_format,
        ...(loc.state ? {} : { translate: s.translate, translate_content: s.translate_content }) }))
      setSettingsLoaded(true)
    }).catch((e) => setSettingsError(e instanceof ApiError ? e.errors.join(' ') : String(e)))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const set = <K extends keyof JobRequest>(k: K, v: JobRequest[K]) => setForm((f) => ({ ...f, [k]: v }))
  const debounced = useDebounced(form, 250)
  useEffect(() => {
    let live = true
    setPreviewing(true)
    api.preview(debounced).then((p) => live && setPreview(p))
      .catch((e: ApiError) => live && setPreview({ errors: e.errors, period_label: '', category_label: '' }))
      .finally(() => live && setPreviewing(false))
    return () => { live = false }
  }, [debounced])

  const dateError = form.period === 'custom' && form.date_from && form.date_to && form.date_from > form.date_to
    ? 'The start date must be on or before the end date.' : undefined
  const busyJob = events?.stats?.active_job_id
  const errors = preview?.errors ?? []
  const canStart = settingsLoaded && !busyJob && !errors.length && !dateError && !previewing && !!preview?.windows

  const start = async () => {
    setSubmitting(true)
    setSubmitErrors([])
    try {
      const job = await api.createJob({ ...form, client_request_id: requestId.current })
      requestId.current = crypto.randomUUID()
      navigate(`/jobs/${job.id}`)
    } catch (e) {
      setSubmitErrors(e instanceof ApiError ? e.errors : [String(e)])
    } finally {
      setSubmitting(false)
    }
  }

  const category = meta?.categories.find((c) => c.value === form.pub_type)

  return (
    <>
      <PageHeader title="New Scraping Job"
        description="Choose what to search for on publicacoes.mj.pt. You will solve one CAPTCHA per search window in the browser that opens." />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,65fr)_minmax(0,35fr)]">
        <div className="space-y-6">
          {/* A. Time period */}
          <Card title={<span className="flex items-center gap-2"><CalendarRange className="size-4.5 text-blue-600" aria-hidden />Time period</span>}
            description={`The site searches at most ${meta?.max_window_days ?? 10} days at a time, so longer periods are split into search windows.`}>
            <Segmented label="Time period" value={form.period} onChange={(v) => set('period', v)}
              options={(meta?.periods ?? []).map((p) => ({ value: p.value as JobRequest['period'], label: p.label }))} />
            {form.period === 'custom' && (
              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                <Field label="Start date" htmlFor="from" error={dateError}>
                  <input id="from" type="date" className="input" max={today()} value={form.date_from ?? ''}
                    onChange={(e) => set('date_from', e.target.value)} aria-invalid={!!dateError} />
                </Field>
                <Field label="End date" htmlFor="to">
                  <input id="to" type="date" className="input" max={today()} value={form.date_to ?? ''}
                    onChange={(e) => set('date_to', e.target.value)} />
                </Field>
              </div>
            )}
            {preview?.windows && (
              <dl className="mt-4 grid grid-cols-3 gap-3 rounded-lg bg-slate-50 p-3 text-center dark:bg-slate-800/60">
                <div><dt className="text-xs text-slate-500 dark:text-slate-400">Selected days</dt>
                  <dd className="text-lg font-semibold tabular-nums">{num(preview.total_days)}</dd></div>
                <div><dt className="text-xs text-slate-500 dark:text-slate-400">Search windows</dt>
                  <dd className="text-lg font-semibold tabular-nums">{preview.windows.length}</dd></div>
                <div><dt className="text-xs text-slate-500 dark:text-slate-400">Estimated duration</dt>
                  <dd className="text-lg font-semibold">{roughDuration(preview.estimate?.expected_seconds)}</dd></div>
              </dl>
            )}
          </Card>

          {/* B. Category */}
          <Card title={<span className="flex items-center gap-2"><Tags className="size-4.5 text-blue-600" aria-hidden />Publication category</span>}
            description="The categories the scraper supports (its --type values).">
            <div role="radiogroup" aria-label="Publication category" className="grid gap-2 sm:grid-cols-2">
              {(meta?.categories ?? []).map((c) => (
                <button key={c.value} type="button" role="radio" aria-checked={form.pub_type === c.value}
                  onClick={() => set('pub_type', c.value)}
                  className={cx('rounded-lg border p-3 text-left transition-colors',
                    form.pub_type === c.value
                      ? 'border-blue-500 bg-blue-50 ring-1 ring-blue-500 dark:border-blue-500 dark:bg-blue-950/40'
                      : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800/60')}>
                  <span className="block text-sm font-medium text-slate-900 dark:text-white">{c.label}</span>
                  <span className="mt-0.5 block text-xs text-slate-500 dark:text-slate-400">{c.description}</span>
                </button>
              ))}
            </div>
          </Card>

          {/* C. Geographic area */}
          <Card title={<span className="flex items-center gap-2"><MapPin className="size-4.5 text-blue-600" aria-hidden />Geographic area</span>}
            description="Optional. The portal's search form filters by district only.">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Region" htmlFor="district" hint="A district or island, exactly as the portal lists them.">
                <select id="district" className="input" value={form.district} onChange={(e) => set('district', e.target.value)}>
                  <option value="">All Portugal</option>
                  {(meta?.districts ?? []).map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </Field>
              <Field label={<>Municipality <span className="font-normal text-slate-500">(after extraction)</span></>} htmlFor="mun"
                hint="The portal cannot search by municipality. Each publication names its municipality, so filter by it in Extracted Records once the data is in.">
                <input id="mun" className="input" disabled placeholder="Available in Extracted Records" />
              </Field>
              <Field label="NIF/NIPC" htmlFor="nipc" hint="Optional: one company only."
                error={form.nipc && !/^\d+$/.test(form.nipc) ? 'Digits only.' : undefined}>
                <input id="nipc" className="input" inputMode="numeric" value={form.nipc} maxLength={15}
                  onChange={(e) => set('nipc', e.target.value.trim())} placeholder="e.g. 503808059" />
              </Field>
              <Field label="Entity name" htmlFor="entity" hint="Optional: part of the entity's name.">
                <input id="entity" className="input" value={form.entity} onChange={(e) => set('entity', e.target.value)} />
              </Field>
            </div>
          </Card>

          {/* D. Additional settings */}
          <Card title={<span className="flex items-center gap-2"><Settings2 className="size-4.5 text-blue-600" aria-hidden />Additional settings</span>}>
            <div className="grid gap-5 sm:grid-cols-2">
              <div className="space-y-4 sm:col-span-2">
                <Toggle checked={form.translate} onChange={(v) => setForm((f) => ({ ...f, translate: v, translate_content: v && f.translate_content }))}
                  label="Translate extracted data"
                  description="After scraping, also save an English copy: publication types and legal forms via a built-in glossary (offline). The Portuguese files are kept." />
                <div className="pl-12">
                  <Toggle checked={form.translate_content} disabled={!form.translate} onChange={(v) => set('translate_content', v)}
                    label="Translate publication content"
                    description="Also translate the publication text with Google Translate (sends the public text online; slower)." />
                </div>
              </div>
            </div>
            <details className="group mt-5 rounded-lg border border-slate-200 dark:border-slate-700">
              <summary className="flex cursor-pointer list-none items-center justify-between px-4 py-3 text-sm font-medium">
                Advanced options <ChevronDown className="size-4 transition-transform group-open:rotate-180" aria-hidden />
              </summary>
              <div className="grid gap-4 border-t border-slate-200 p-4 sm:grid-cols-2 dark:border-slate-700">
                <Field label="Days per search window" htmlFor="wd"
                  hint={`The site returns at most ${meta?.site_result_limit ?? 200} results per search. Use fewer days for busy periods so nothing is cut off (more CAPTCHAs).`}>
                  <input id="wd" type="number" min={1} max={meta?.max_window_days ?? 10} className="input" value={form.window_days}
                    onChange={(e) => set('window_days', Math.max(1, Math.min(meta?.max_window_days ?? 10, Number(e.target.value) || 1)))} />
                </Field>
                <Field label="CAPTCHA wait limit (seconds)" htmlFor="ct" hint="0 = wait as long as needed. When it runs out, the search page is reloaded so you can try again.">
                  <input id="ct" type="number" min={0} step={60} className="input" value={form.captcha_timeout}
                    onChange={(e) => set('captcha_timeout', Math.max(0, Number(e.target.value) || 0))} />
                </Field>
              </div>
            </details>
          </Card>
        </div>

        {/* Summary (sticky on desktop) */}
        <div>
          <div className="space-y-4 lg:sticky lg:top-8">
            <Card title="Job configuration" actions={previewing && <Spinner className="text-slate-400" />}>
              <dl className="space-y-3 text-sm">
                <Row k="Period" v={preview?.date_from ? range(preview.date_from, preview.date_to) : '–'}
                  sub={preview?.period_label} />
                <Row k="Category" v={category?.label ?? form.pub_type} />
                <Row k="Region" v={form.district || 'All Portugal'}
                  sub={[form.nipc && `NIF ${form.nipc}`, form.entity && `“${form.entity}”`].filter(Boolean).join(' · ') || undefined} />
                <Row k="Search windows" v={preview?.windows ? `${preview.windows.length} × up to ${form.window_days} day${form.window_days > 1 ? 's' : ''}` : '–'} />
                <Row k="Output" v={{ csv: 'CSV', json: 'JSON', both: 'CSV + JSON' }[form.output_format]}
                  sub={form.translate ? `+ English copy${form.translate_content ? ' (with content)' : ''}` : undefined} />
                <Row k="Browser" v={`${meta?.browsers.find((b) => b.value === form.browser)?.label ?? form.browser}`}
                  sub={form.profile ? `Profile: ${form.profile}` : 'Clean profile'} />
                <Row k="Site language" v={form.language === 'pt' ? 'Portuguese' : 'English'} />
              </dl>
              <p className="mt-3 flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
                <SettingsIcon className="size-3.5 shrink-0" aria-hidden />
                <span>Browser, profile, site language and output format are set in{' '}
                  <Link to="/settings" className="font-medium text-blue-600 underline hover:text-blue-700 dark:text-blue-400">Settings</Link>.</span>
              </p>
              {settingsError && (
                <div className="mt-4"><Alert tone="red" icon={<AlertTriangle className="size-4" />} title="Could not load Settings">
                  {settingsError} Reload the page to try again.
                </Alert></div>
              )}
              <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 dark:border-amber-900 dark:bg-amber-950/30">
                <p className="flex items-center gap-2 text-sm font-semibold text-amber-900 dark:text-amber-200">
                  <ShieldCheck className="size-4" aria-hidden />CAPTCHA: manual verification
                </p>
                <p className="mt-1 text-xs text-amber-900/80 dark:text-amber-200/80">
                  {preview?.windows ? `${preview.windows.length} CAPTCHA${preview.windows.length > 1 ? 's' : ''}, one per search window.` : ''}{' '}
                  You solve each one in the browser and press Search; the app never solves or bypasses it.
                </p>
              </div>
              {preview?.estimate && (
                <div className="mt-4">
                  <p className="text-xs font-medium tracking-wide text-slate-500 uppercase dark:text-slate-400">Estimated duration</p>
                  <p className="mt-1 text-2xl font-semibold tracking-tight">{roughDuration(preview.estimate.expected_seconds)}</p>
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    {preview.estimate.expected_records_is_cap
                      ? `Assumes every window is full (up to ${num(preview.estimate.max_records)} records)`
                      : `About ${num(preview.estimate.expected_records)} records expected`}
                    {' · '}~{preview.estimate.seconds_per_record}s per record, ~{preview.estimate.captcha_seconds}s per CAPTCHA
                    {' · '}{preview.estimate.basis === 'history'
                      ? `based on ${preview.estimate.history_windows} past window${preview.estimate.history_windows > 1 ? 's' : ''}`
                      : 'default figures until you have run a job'}.
                  </p>
                </div>
              )}
              {preview?.windows && preview.windows.length > 1 && (
                <details className="mt-4 text-sm">
                  <summary className="cursor-pointer text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white">
                    Show the {preview.windows.length} search windows
                  </summary>
                  <ol className="mt-2 max-h-48 space-y-1 overflow-y-auto text-xs text-slate-600 tabular-nums dark:text-slate-400">
                    {preview.windows.map((w, i) => <li key={i}>{i + 1}. {dateShort(w.date_from)} – {dateShort(w.date_to)}</li>)}
                  </ol>
                </details>
              )}
              {[...errors, ...submitErrors].length > 0 && (
                <div className="mt-4"><Alert tone="red" icon={<AlertTriangle className="size-4" />} title="Please check the configuration">
                  <ul className="list-disc pl-4">{[...new Set([...errors, ...submitErrors])].map((e) => <li key={e}>{e}</li>)}</ul>
                </Alert></div>
              )}
              {busyJob && (
                <div className="mt-4"><Alert tone="blue" icon={<Info className="size-4" />} title="A job is already running">
                  Only one job runs at a time (the CAPTCHA needs you at the browser).{' '}
                  <Link className="font-medium underline" to={`/jobs/${busyJob}`}>Open it</Link>
                </Alert></div>
              )}
              <Button variant="primary" size="lg" className="mt-5 w-full" icon={<Play className="size-4.5" />}
                disabled={!canStart} loading={submitting} onClick={start}>
                Start Scraping
              </Button>
              <p className="mt-2 text-center text-xs text-slate-500 dark:text-slate-400">
                A browser window opens with the search pre-filled.
              </p>
            </Card>
          </div>
        </div>
      </div>
    </>
  )
}

function Row({ k, v, sub }: { k: string; v: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[7.5rem_1fr] gap-2">
      <dt className="text-slate-500 dark:text-slate-400">{k}</dt>
      <dd className="min-w-0 font-medium text-slate-900 dark:text-white">
        {v}{sub && <span className="block text-xs font-normal text-slate-500 dark:text-slate-400">{sub}</span>}
      </dd>
    </div>
  )
}
