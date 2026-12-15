import { ArrowDown, ArrowUp, Database, Download, Info, Search, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useAppEvents } from '../components/Layout'
import { Pagination } from '../components/Pagination'
import { StoredNote } from '../components/StoredNote'
import { Alert, Badge, Button, Card, cx, Drawer, Empty, PageHeader, Segmented, Spinner, Toggle } from '../components/ui'
import { api, qs, type Job, type PublicationRecord, type RecordsPage, type RecordsSummary } from '../lib/api'
import { dateShort, label, num, range, when } from '../lib/format'
import { useDebounced } from '../lib/hooks'

const ALL = 'all'
const DERIVED = ['district', 'municipality', 'parish', 'publication_reference']

type Filters = { q: string; pub_type: string; date_from: string; date_to: string; district: string; municipality: string }
const NO_FILTERS: Filters = { q: '', pub_type: '', date_from: '', date_to: '', district: '', municipality: '' }

export function Records() {
  const events = useAppEvents()
  const [params, setParams] = useSearchParams()
  const [jobs, setJobs] = useState<Job[] | null>(null)
  const [summary, setSummary] = useState<RecordsSummary | null>(null)
  const scope = params.get('job') || ALL          // 'all' or a job id
  const jobId = scope === ALL ? '' : scope
  const [filters, setFilters] = useState<Filters>(NO_FILTERS)
  const [sort, setSort] = useState<{ key: string; order: 'asc' | 'desc' }>({ key: 'publication_date', order: 'desc' })
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(25)
  const [lang, setLang] = useState<'pt' | 'en'>('pt')
  const [withRetries, setWithRetries] = useState(true)
  const [hideDuplicates, setHideDuplicates] = useState(true)
  const [data, setData] = useState<RecordsPage | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<PublicationRecord | null>(null)

  useEffect(() => { api.jobs().then(setJobs).catch(() => setJobs([])) }, [events.version])
  useEffect(() => { api.recordsSummary().then(setSummary).catch(() => setSummary(null)) }, [events.version])
  useEffect(() => { setFilters(NO_FILTERS); setPage(1); setLang('pt'); setData(null) }, [scope])

  const q = useDebounced(filters.q, 300)
  const query = useMemo(() => ({
    ...filters, q, sort: sort.key, order: sort.order, lang,
    ...(jobId ? { with_retries: withRetries, hide_duplicates: hideDuplicates } : {}),
  }), [filters.pub_type, filters.date_from, filters.date_to, filters.district, filters.municipality, q, sort, lang, withRetries, hideDuplicates, jobId]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setPage(1), [query, pageSize])

  // filters, sorting and pages are applied by the server: only the rows of the page shown are sent
  const running = data?.running
  useEffect(() => {
    let live = true
    const load = () => {
      setLoading(true)
      const p = { ...query, page, page_size: pageSize }
      ;(jobId ? api.records(jobId, p) : api.allRecords(p))
        .then((d) => { if (live) { setData(d); setError(null); if (d.page !== page) setPage(d.page) } })
        .catch((e) => live && setError(e.message))
        .finally(() => live && setLoading(false))
    }
    load()
    // while the job is running, new records arrive in the output file: refresh every few seconds
    const id = running ? window.setInterval(load, 5000) : undefined
    return () => { live = false; window.clearInterval(id) }
  }, [jobId, query, page, pageSize, running, events.version])

  const job = jobs?.find((j) => j.id === jobId)
  const set = (k: keyof Filters, v: string) => setFilters((f) => ({ ...f, [k]: v }))
  const activeFilters = Object.entries(filters).filter(([, v]) => v).length
  const en = lang === 'en'
  const typeKey = en && data?.columns.includes('publication_type_en') ? 'publication_type_en' : 'publication_type'
  const inDb = summary?.source === 'database'
  const columns: { key: string; label: string; className?: string; sortable?: boolean }[] = [
    { key: 'publication_date', label: 'Date', className: 'whitespace-nowrap' },
    { key: typeKey, label: 'Publication type' },
    { key: 'entity_name', label: 'Entity' },
    { key: 'nif_nipc', label: 'NIF/NIPC', className: 'whitespace-nowrap' },
    { key: 'municipality', label: 'Municipality' },
    { key: 'district', label: 'District' },
    ...(jobId ? (job?.records_db ? [{ key: '_stored', label: 'Stored', sortable: false }] : [])
      : [{ key: '_job', label: 'First found by', sortable: false, className: 'whitespace-nowrap' }]),
  ]
  const toggleSort = (key: string) => setSort((s) => ({ key, order: s.key === key && s.order === 'desc' ? 'asc' : 'desc' }))
  const exportHref = `/export?${qs({ scope, ...query })}`

  const withRecords = (jobs ?? []).filter((j) => (j.records > 0 && !j.records_cleared_at) || j.id === jobId)
  const nothing = summary && summary.total === 0 && !withRecords.some((j) => j.running)

  return (
    <>
      <PageHeader title="Extracted Records"
        description="Publications as scraped, filtered and paged on the server. Values stay in Portuguese; the English copy is shown only where translation was enabled."
        actions={data && data.total > 0 && (
          <Link to={exportHref}><Button icon={<Download className="size-4" />}>Export these records…</Button></Link>
        )} />

      <StoredNote summary={summary} />

      {jobs && nothing ? (
        <Card><Empty icon={<Database className="size-5" />} title="No records yet"
          action={<Link to="/new"><Button variant="primary">New Scraping Job</Button></Link>}>
          Records appear here as soon as a job starts collecting them.
        </Empty></Card>
      ) : (
        <>
          <Card className="mb-4">
            <div className="grid gap-4 md:grid-cols-[minmax(0,1.3fr)_minmax(0,2fr)]">
              <div>
                <label className="label" htmlFor="job">Show</label>
                <select id="job" className="input" value={scope} onChange={(e) => setParams(e.target.value === ALL ? {} : { job: e.target.value })}>
                  <option value={ALL}>All stored records{summary ? ` (${num(summary.total)} unique)` : ''}</option>
                  <optgroup label="One job">
                    {withRecords.map((j) => (
                      <option key={j.id} value={j.id}>
                        {j.id} · {j.category_label} · {range(j.date_from, j.date_to)} ({num(j.records)}){j.kind === 'retry' ? ' · retry' : ''}
                      </option>
                    ))}
                  </optgroup>
                </select>
                {!jobId && (
                  <p className="mt-1.5 text-xs text-slate-500 dark:text-slate-400">
                    Each publication once, however many jobs found it{inDb ? ', straight from the database' : ''}.
                  </p>
                )}
                {job?.records_db && (
                  <p className="mt-1.5 text-xs text-slate-600 dark:text-slate-300">
                    This job found {num(job.records_db.count)} records: <strong>{num(job.records_db.new ?? 0)} new</strong>,{' '}
                    <strong>{num(job.records_db.already_stored ?? 0)} already stored</strong> by earlier jobs and{' '}
                    <strong>{num(job.records_db.repeated ?? 0)} repeated</strong> within the job (the site lists some publications on several pages; each is kept once).
                  </p>
                )}
                {job?.records_cleared_at && (
                  <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-400">The records of this job were cleared on {when(job.records_cleared_at)}.</p>
                )}
                {job && !job.records_cleared_at && job.status !== 'completed' && (
                  <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-400">
                    {job.running ? 'Still running: records are added as they are scraped.'
                      : `This job is ${job.status}: ${job.window_counts.complete} of ${job.window_counts.total} search windows are complete, so these records do not cover the whole period.`}
                  </p>
                )}
              </div>
              <div>
                <label className="label" htmlFor="q">Search</label>
                <div className="relative">
                  <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" aria-hidden />
                  <input id="q" type="search" className="input pl-9" placeholder="Entity, NIF, company name, content…"
                    value={filters.q} onChange={(e) => set('q', e.target.value)} />
                </div>
              </div>
            </div>
            <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
              <div>
                <label className="label" htmlFor="type">Publication type</label>
                <select id="type" className="input" value={filters.pub_type} onChange={(e) => set('pub_type', e.target.value)}>
                  <option value="">All types</option>
                  {data?.facets.publication_type.map((f) => <option key={f.value} value={f.value}>{f.value} ({f.count})</option>)}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="df">From</label>
                <input id="df" type="date" className="input" value={filters.date_from} min={data?.facets.date_min ?? undefined}
                  max={data?.facets.date_max ?? undefined} onChange={(e) => set('date_from', e.target.value)} />
              </div>
              <div>
                <label className="label" htmlFor="dt">To</label>
                <input id="dt" type="date" className="input" value={filters.date_to} min={data?.facets.date_min ?? undefined}
                  max={data?.facets.date_max ?? undefined} onChange={(e) => set('date_to', e.target.value)} />
              </div>
              <div>
                <label className="label" htmlFor="district">District</label>
                <select id="district" className="input" value={filters.district} onChange={(e) => set('district', e.target.value)}>
                  <option value="">All districts</option>
                  {data?.facets.district.map((f) => <option key={f.value} value={f.value}>{f.value} ({f.count})</option>)}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="mun">Municipality</label>
                <select id="mun" className="input" value={filters.municipality} onChange={(e) => set('municipality', e.target.value)}>
                  <option value="">All municipalities</option>
                  {data?.facets.municipality.map((f) => <option key={f.value} value={f.value}>{f.value} ({f.count})</option>)}
                </select>
              </div>
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-3">
              {data?.translation_available && (
                <div className="flex items-center gap-2">
                  <span className="text-sm text-slate-600 dark:text-slate-300">Values</span>
                  <Segmented label="Language of the values" value={lang} onChange={setLang}
                    options={[{ value: 'pt', label: 'Portuguese (original)' }, { value: 'en', label: 'English copy' }]} />
                </div>
              )}
              {!!jobId && !!data?.retries.length && (
                <Toggle checked={withRetries} onChange={setWithRetries} label={`Include ${data.retries.length} retry job${data.retries.length > 1 ? 's' : ''}`} />
              )}
              {!!jobId && (data?.facets.duplicates ?? 0) > 0 && (
                <Toggle checked={hideDuplicates} onChange={setHideDuplicates} label={`Hide ${data!.facets.duplicates} exact duplicate${data!.facets.duplicates > 1 ? 's' : ''}`} />
              )}
              {activeFilters > 0 && (
                <Button size="sm" variant="ghost" icon={<X className="size-3.5" />} onClick={() => setFilters(NO_FILTERS)}>Clear filters</Button>
              )}
            </div>
            <p className="mt-3 flex items-start gap-1.5 text-xs text-slate-500 dark:text-slate-400">
              <Info className="mt-px size-3.5 shrink-0" aria-hidden />
              District, municipality and parish are read from each publication's text (“Distrito: … Concelho: … Freguesia: …”).
              Publications that do not state them are not matched by these filters.
            </p>
          </Card>

          {error && <div className="mb-4"><Alert tone="red">{error}</Alert></div>}

          <Card padded={false}>
            <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-3 text-sm dark:border-slate-800">
              <span className="text-slate-600 dark:text-slate-300" role="status">
                {data ? <>{num(data.total)} record{data.total === 1 ? '' : 's'}{data.total !== data.total_unfiltered && <> match, of {num(data.total_unfiltered)}</>}
                  {!!data.stored_earlier && <> · {num(data.stored_earlier)} stored earlier by another job</>}</> : ' '}
              </span>
              {loading && <Spinner className="text-slate-400" />}
            </div>
            {data && data.items.length === 0 ? (
              <Empty icon={<Search className="size-5" />} title={data.total_unfiltered ? 'No record matches these filters' : jobId ? 'No records in this job' : 'No records stored yet'} />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <caption className="sr-only">Extracted publications, sortable by column</caption>
                  <thead className="bg-slate-50 text-xs text-slate-500 uppercase dark:bg-slate-800/50 dark:text-slate-400">
                    <tr>
                      {columns.map((c) => (
                        <th key={c.key} scope="col" className="px-4 py-3 font-medium"
                          aria-sort={c.sortable === false ? undefined : sort.key === c.key ? (sort.order === 'asc' ? 'ascending' : 'descending') : 'none'}>
                          {c.sortable === false ? c.label : (
                            <button className="inline-flex items-center gap-1 uppercase hover:text-slate-900 dark:hover:text-white" onClick={() => toggleSort(c.key)}>
                              {c.label}
                              {sort.key === c.key && (sort.order === 'asc' ? <ArrowUp className="size-3" aria-hidden /> : <ArrowDown className="size-3" aria-hidden />)}
                            </button>
                          )}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {data?.items.map((r) => (
                      <tr key={`${r._job}-${r._row}`} tabIndex={0} onClick={() => setSelected(r)}
                        onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), setSelected(r))}
                        className={cx('cursor-pointer hover:bg-blue-50/60 focus:bg-blue-50 focus:outline-none dark:hover:bg-slate-800/60 dark:focus:bg-slate-800',
                          r._duplicate_of != null && 'opacity-60')}>
                        {columns.map((c) => (
                          <td key={c.key} className={cx('max-w-xs truncate px-4 py-2.5', c.className)}>
                            {c.key === 'publication_date' ? dateShort(String(r[c.key] ?? '')) :
                              c.key === 'entity_name' ? (r.entity_name || r.company_name || '–') :
                              c.key === '_stored' ? (r._stored_by
                                ? <span title={`Already stored by job ${r._stored_by}`}><Badge tone="neutral">Stored earlier</Badge></span>
                                : <Badge tone="green">New</Badge>) :
                              c.key === '_job' ? <span className="font-mono text-xs text-slate-500">{r._job || '–'}</span> :
                              (r[c.key] || '–')}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {data && data.total > 0 && (
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={pageSize}
                onPage={setPage} onPageSize={setPageSize} />
            )}
          </Card>
        </>
      )}

      <Drawer open={!!selected} onClose={() => setSelected(null)}
        title={selected ? String(selected.entity_name || selected.company_name || 'Publication') : ''}>
        {selected && <RecordDetails r={selected} columns={data?.columns ?? []} allScope={!jobId} />}
      </Drawer>
    </>
  )
}

function RecordDetails({ r, columns, allScope }: { r: PublicationRecord; columns: string[]; allScope: boolean }) {
  const long = ['publication_content', 'publication_content_en']
  const fields = columns.filter((c) => !long.includes(c))
  const derived = DERIVED.filter((k) => r[k] && !columns.includes(k))
  return (
    <div className="space-y-6">
      {r._stored_by && (
        <Alert tone="blue">Already in the database: job {r._stored_by} stored this publication first. It is stored and exported once.</Alert>
      )}
      {r._duplicate_of != null && (
        <Alert tone="amber">This record is an exact duplicate of another one in the list (row {r._duplicate_of}).</Alert>
      )}
      <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
        {fields.map((k) => (
          <div key={k} className={k === 'registered_office' || k === 'entity_name' ? 'sm:col-span-2' : ''}>
            <dt className="text-xs text-slate-500 dark:text-slate-400">{label(k)}</dt>
            <dd className="text-sm break-words text-slate-900 dark:text-slate-100">{String(r[k] ?? '') || '–'}</dd>
          </div>
        ))}
      </dl>
      {derived.length > 0 && (
        <div>
          <p className="mb-2 text-xs font-medium tracking-wide text-slate-500 uppercase">Read from the publication text</p>
          <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
            {derived.map((k) => (
              <div key={k}><dt className="text-xs text-slate-500 dark:text-slate-400">{label(k)}</dt>
                <dd className="text-sm">{String(r[k])}</dd></div>
            ))}
          </dl>
        </div>
      )}
      {long.filter((k) => columns.includes(k)).map((k) => (
        <div key={k}>
          <p className="mb-2 text-xs font-medium tracking-wide text-slate-500 uppercase">{label(k)}</p>
          <div className="max-h-[50vh] overflow-y-auto rounded-lg bg-slate-50 p-4 text-sm leading-relaxed whitespace-pre-wrap dark:bg-slate-800/60">
            {String(r[k] ?? '') || <span className="text-slate-500">No content was extracted for this publication.</span>}
          </div>
        </div>
      ))}
      <p className="text-xs text-slate-500">{allScope ? <>First found by job {r._job || '–'}</> : <>Job {r._job} · row {r._row}</>}</p>
    </div>
  )
}
