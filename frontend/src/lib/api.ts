// Typed client for the FastAPI backend (mj_web/api.py).

export type JobStatus = 'running' | 'paused' | 'translating' | 'completed' | 'incomplete' | 'interrupted' | 'failed'
export type WindowStatus =
  | 'pending' | 'captcha' | 'scraping' | 'completed' | 'empty' | 'capped' | 'partial' | 'skipped'
  | 'interrupted' | 'not_run'

export interface Option { value: string; label: string; description?: string }

export interface Meta {
  periods: Option[]
  categories: Option[]
  districts: string[]
  geography: { district: boolean; municipality: string }
  browsers: Option[]
  languages: Option[]
  profiles: Record<string, Option[]>
  default_browser: string
  max_window_days: number
  site_result_limit: number
}

export interface JobRequest {
  period: '7d' | '30d' | '6m' | '1y' | 'custom'
  date_from?: string | null
  date_to?: string | null
  pub_type: string
  district: string
  nipc: string
  entity: string
  language: 'en' | 'pt'
  browser: 'chrome' | 'edge' | 'firefox'
  profile: string
  output_format: 'csv' | 'json' | 'both'
  translate: boolean
  translate_content: boolean
  window_days: number
  captcha_timeout: number
  client_request_id?: string
}

export interface Estimate {
  captcha_solves: number
  expected_records: number
  expected_records_is_cap: boolean
  max_records: number
  expected_seconds: number
  max_seconds: number
  seconds_per_record: number
  captcha_seconds: number
  basis: 'history' | 'defaults'
  history_windows: number
}

export interface Preview {
  errors: string[]
  period_label: string
  category_label: string
  date_from?: string
  date_to?: string
  total_days?: number
  windows?: { date_from: string; date_to: string }[]
  estimate?: Estimate
  command?: string
}

export interface JobWindow {
  index: number
  segment: number
  date_from: string
  date_to: string
  days: number
  status: WindowStatus
  records: number
  pages: number
  captcha_attempts: number
  captcha_seconds: number | null
  scrape_seconds: number | null
  note: string
}

export interface Segment {
  date_from: string
  date_to: string
  window_days: number
  csv: string
  json: string
  command: string
  exit_code: number | null
  status: string
}

export interface OutputSummary {
  records: number
  unique_nif: number
  with_details: number
  with_content: number
  date_min: string
  date_max: string
  top_types: [string, number][]
  files: { kind: string; path: string; records: number; size: string }[]
  issues: string[]
  ok: boolean
}

export interface Job {
  id: string
  parent_id: string | null
  kind: 'job' | 'retry'
  created_at: string
  started_at: string | null
  ended_at: string | null
  status: JobStatus
  stage: string
  phase: string
  stages: { key: string; label: string }[]
  request: JobRequest
  period_label: string
  category_label: string
  area_label: string
  date_from: string
  date_to: string
  segments: Segment[]
  windows: JobWindow[]
  window_counts: { total: number; complete: number; finished: number; incomplete: number; capped?: number }
  records: number
  warnings: string[]
  error: string
  note: string
  waiting_captcha: boolean
  captcha_pending: number
  current_window: number | null
  paused: boolean
  pause_requested: boolean
  stop_requested: boolean
  summary: OutputSummary | null
  translated_files: string[]
  percent: number
  eta_seconds: number | null
  elapsed_seconds?: number
  active_seconds?: number | null
  duration_seconds: number | null
  page?: number
  page_rows?: number
  row?: number
  window_records?: number
  running: boolean
  force_stop_available: boolean
  out_dir: string
  log_path: string
  /** set once the job's records are stored in the database (PostgreSQL) */
  records_db?: { imported_at: string; count: number; new?: number; already_stored?: number; repeated?: number; langs: string[] } | null
  /** every extracted record was cleared (Export page); the job stays in the history */
  records_cleared_at?: string | null
  /** the scraper's temporary files were removed after storing */
  files_removed_at?: string | null
}

export interface Stats {
  total_jobs: number
  running_jobs: number
  records: number
  completed_jobs: number
  incomplete_jobs: number
  failed_jobs: number
  active_job_id: string | null
}

export type PublicationRecord = Record<string, string | number | null> & {
  _row: number
  /** the job (in the all-records list: the job that first found it) */
  _job: string
  _duplicate_of: number | null
  /** an earlier job had already stored this publication in the database */
  _stored_by?: string | null
}

export interface Facet { value: string; count: number }

export interface RecordsPage {
  total: number
  total_unfiltered: number
  page: number
  page_size: number
  pages: number
  /** records of this job that an earlier job had already stored */
  stored_earlier?: number
  items: PublicationRecord[]
  columns: string[]
  facets: {
    publication_type: Facet[]
    district: Facet[]
    municipality: Facet[]
    legal_nature: Facet[]
    date_min: string | null
    date_max: string | null
    duplicates: number
  }
  lang: 'pt' | 'en'
  translation_available: boolean
  retries: string[]
  running: boolean
}

export interface Settings {
  browser: JobRequest['browser']
  profile: string
  language: JobRequest['language']
  output_format: JobRequest['output_format']
  translate: boolean
  translate_content: boolean
  data_dir: string
  output_dir: string
  storage: { kind: 'postgres' | 'files'; location: string }
}

export interface User {
  id: number
  username: string
  is_admin: boolean
  created_at: string | null
  last_login_at: string | null
}

/** The sign-in's token lifetimes (no secrets: the tokens themselves are HttpOnly cookies). */
export interface SessionInfo {
  access_expires_at: string; refresh_expires_at: string; session_expires_at: string
  /** seconds left, by the server's clock */
  access_expires_in: number; refresh_expires_in: number; session_expires_in: number
  access_minutes: number; refresh_minutes: number
}
export interface Me { user: User | null; no_users: boolean; session?: SessionInfo; refreshable?: boolean }
export interface SessionCheck { authenticated: boolean; user?: User; session?: SessionInfo; refreshable?: boolean }

/** Fired when the server says the session is gone (signed out elsewhere, expired, account removed). */
export const UNAUTHORIZED_EVENT = 'mj:unauthorized'
export const signalUnauthorized = () => window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))

export class ApiError extends Error {
  status: number
  errors: string[]
  constructor(status: number, message: string, errors: string[] = []) {
    super(message)
    this.status = status
    this.errors = errors.length ? errors : [message]
  }
}

/** Outcome of renewing the tokens: ok, denied (signed out: sign in again) or error (server unreachable). */
export type RefreshResult = { result: 'ok'; user: User; session: SessionInfo } | { result: 'denied' | 'error' }

let refreshing: Promise<RefreshResult> | null = null

/** Swap the refresh token (HttpOnly cookie) for new tokens. One renewal at a time: concurrent callers share it,
 * since each refresh token can be used only once. */
export function refreshTokens(): Promise<RefreshResult> {
  if (!refreshing) {
    refreshing = fetch('/api/auth/refresh', { method: 'POST', headers: { 'X-MJ-Dashboard': '1' } })
      .then(async (res): Promise<RefreshResult> => {
        if (res.ok) {
          const d = await res.json()
          return { result: 'ok', user: d.user, session: d.session }
        }
        return { result: res.status === 401 ? 'denied' : 'error' }
      })
      .catch((): RefreshResult => ({ result: 'error' }))
      .finally(() => { refreshing = null })
  }
  return refreshing
}

/** Is this browser signed in? (GET /api/auth/session; 401 is an answer, not an error) */
export async function checkSession(): Promise<SessionCheck> {
  const res = await fetch('/api/auth/session', { headers: { 'X-MJ-Dashboard': '1' } })
  if (res.status !== 200 && res.status !== 401) throw new ApiError(res.status, 'The session could not be checked.')
  return res.json()
}

const send = (method: string, path: string, body?: unknown) => fetch(path, {
  method,
  headers: {
    // required by the backend on every change: blocks other websites from driving this local app
    'X-MJ-Dashboard': '1',
    ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
  },
  body: body !== undefined ? JSON.stringify(body) : undefined,
})

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res = await send(method, path, body)
  if (res.status === 401 && !path.startsWith('/api/auth/')) {
    // the 10-minute access token may have just expired: renew it once and try again
    const first = await res.clone().json().catch(() => ({}))
    if (first.auth_required) {
      const r = await refreshTokens()
      if (r.result === 'ok') res = await send(method, path, body)
    }
  }
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => ({}))
  if (res.status === 401 && data.auth_required) signalUnauthorized()
  if (!res.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : 'The request failed.'
    const errors = Array.isArray(data.errors)
      ? data.errors
      : Array.isArray(data.detail)
        ? data.detail.map((d: { msg?: string; loc?: string[] }) => `${d.loc?.slice(-1)[0] ?? ''}: ${d.msg ?? ''}`)
        : []
    throw new ApiError(res.status, detail, errors)
  }
  return data as T
}

export const api = {
  me: () => request<Me>('GET', '/api/auth/me'),
  login: (username: string, password: string) =>
    request<{ user: User; session?: SessionInfo }>('POST', '/api/auth/login', { username, password }),
  logout: () => request<{ ok: boolean }>('POST', '/api/auth/logout'),
  changePassword: (current_password: string, new_password: string) =>
    request<{ ok: boolean }>('POST', '/api/auth/password', { current_password, new_password }),
  users: () => request<User[]>('GET', '/api/users'),
  createUser: (username: string, password: string, is_admin: boolean) =>
    request<User>('POST', '/api/users', { username, password, is_admin }),
  updateUser: (id: number, body: { password?: string; is_admin?: boolean }) => request<User>('PATCH', `/api/users/${id}`, body),
  deleteUser: (id: number) => request<void>('DELETE', `/api/users/${id}`),
  meta: () => request<Meta>('GET', '/api/meta'),
  recordsSummary: () => request<RecordsSummary>('GET', '/api/records/summary'),
  allRecords: (params: Record<string, string | number | boolean>) => request<RecordsPage>('GET', `/api/records?${qs(params)}`),
  clearRecords: (username: string, password: string) =>
    request<{ publications: number; files: number; cleared_at: string }>('POST', '/api/records/clear', { username, password }),
  stats: () => request<Stats>('GET', '/api/stats'),
  settings: () => request<Settings>('GET', '/api/settings'),
  saveSettings: (s: Partial<Settings>) => request<Settings>('PUT', '/api/settings', s),
  preview: (r: JobRequest) => request<Preview>('POST', '/api/scraping/preview', r),
  jobs: () => request<Job[]>('GET', '/api/scraping/jobs'),
  job: (id: string) => request<Job>('GET', `/api/scraping/jobs/${id}`),
  createJob: (r: JobRequest) => request<Job>('POST', '/api/scraping/jobs', r),
  deleteJob: (id: string, deleteFiles = false) =>
    request<void>('DELETE', `/api/scraping/jobs/${id}?delete_files=${deleteFiles}`),
  action: (id: string, action: 'pause' | 'resume' | 'stop' | 'force-stop' | 'skip-window') =>
    request<Job>('POST', `/api/scraping/jobs/${id}/${action}`),
  retry: (id: string, mode: 'incomplete' | 'capped' | 'all') => request<Job>('POST', `/api/scraping/jobs/${id}/retry`, { mode }),
  logs: (id: string, tail = 2000) => request<{ lines: string[] }>('GET', `/api/scraping/jobs/${id}/logs?tail=${tail}`),
  records: (id: string, params: Record<string, string | number | boolean>) =>
    request<RecordsPage>('GET', `/api/scraping/jobs/${id}/records?${qs(params)}`),
}

export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') p.set(k, String(v))
  return p.toString()
}

export const downloadUrl = (id: string, format: 'csv' | 'json' | 'zip' | 'default', lang: 'pt' | 'en' = 'pt') =>
  `/api/scraping/jobs/${id}/download?${qs({ format, lang })}`

export interface RecordsSummary {
  total: number
  date_min: string | null
  date_max: string | null
  with_english: number | null
  source: 'database' | 'files'
  /** jobs whose records are stored */
  jobs: number
  last_stored_at: string | null
  cleared_at: string | null
}

export const allRecordsUrl = (params: { format: 'csv' | 'json'; lang: 'pt' | 'en'; date_from?: string; date_to?: string } & Record<string, string | number | boolean | undefined>) =>
  `/api/records/export?${qs(params)}`

export const logUrl = (id: string) => `/api/scraping/jobs/${id}/logs/download`

export const exportUrl = (id: string, params: Record<string, string | number | boolean>) =>
  `/api/scraping/jobs/${id}/records/export?${qs(params)}`

export const FINAL_STATUSES: JobStatus[] = ['completed', 'incomplete', 'interrupted', 'failed']
export const isFinal = (s: JobStatus) => FINAL_STATUSES.includes(s)
