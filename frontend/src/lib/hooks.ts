import { useCallback, useEffect, useRef, useState } from 'react'
import { api, refreshTokens, signalUnauthorized, type Job, type Meta, type Stats } from './api'

const wsUrl = (path: string) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`

/** A WebSocket that reconnects (with backoff) until the component unmounts. */
function useSocket(path: string | null, onMessage: (msg: any) => void): boolean {
  const [connected, setConnected] = useState(false)
  const handler = useRef(onMessage)
  handler.current = onMessage
  useEffect(() => {
    if (!path) return
    let ws: WebSocket | null = null
    let closed = false
    let delay = 500
    let timer: number | undefined
    const open = () => {
      ws = new WebSocket(wsUrl(path))
      ws.onopen = () => { setConnected(true); delay = 500 }
      ws.onmessage = (e) => handler.current(JSON.parse(e.data))
      ws.onclose = (e) => {
        setConnected(false)
        if (closed) return
        if (e.code === 4401) {
          // the access token had expired when connecting, or the sign-in ended: renew and reconnect, else sign in
          refreshTokens().then((r) => {
            if (r.result === 'denied') signalUnauthorized()
            else if (!closed) timer = window.setTimeout(open, r.result === 'ok' ? 0 : (delay = Math.min(delay * 2, 8000)))
          })
          return
        }
        timer = window.setTimeout(open, (delay = Math.min(delay * 2, 8000)))
      }
    }
    open()
    return () => { closed = true; window.clearTimeout(timer); ws?.close() }
  }, [path])
  return connected
}

const MAX_LOG_LINES = 20000 // the server sends at most this many: the whole log of any normal job

/** Live state and console output of one job, pushed by the server (no polling, no page refresh). */
export function useJobStream(jobId: string | undefined) {
  const [job, setJob] = useState<Job | null>(null)
  const [lines, setLines] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const nextLine = useRef<number | null>(null) // number of the next log line expected from the server
  useEffect(() => { setJob(null); setLines([]); setError(null); nextLine.current = null }, [jobId])
  useEffect(() => {
    if (!jobId) return
    api.job(jobId).then(setJob).catch((e) => setError(e.message))
  }, [jobId])
  const connected = useSocket(jobId ? `/ws/scraping/jobs/${jobId}` : null, (msg) => {
    if (msg.type === 'job') setJob(msg.job)
    if (msg.type === 'log') {
      const trim = (l: string[]) => (l.length > MAX_LOG_LINES ? l.slice(-MAX_LOG_LINES) : l)
      const from: number | null = typeof msg.from === 'number' ? msg.from : null
      if (msg.replace) {
        nextLine.current = from != null ? from + msg.lines.length : null
        setLines(trim(msg.lines))
        return
      }
      let incoming: string[] = msg.lines
      if (from != null) {
        // a batch can overlap what the first message already held (a job that just started): skip those lines
        const skip = nextLine.current != null ? nextLine.current - from : 0
        if (skip >= incoming.length) return
        if (skip > 0) incoming = incoming.slice(skip)
        nextLine.current = from + msg.lines.length
      }
      if (incoming.length) setLines((prev) => trim(prev.concat(incoming)))
    }
  })
  return { job, lines, connected, error, setJob }
}

/** App-wide: counts plus a light snapshot of whichever job changes (sidebar, dashboard). */
export function useEvents() {
  const [stats, setStats] = useState<Stats | null>(null)
  const [active, setActive] = useState<Partial<Job> | null>(null)
  const [version, setVersion] = useState(0) // bumps when any job changes status: lists re-fetch
  const lastStatus = useRef<string | undefined>(undefined)
  const refresh = useCallback(() => { api.stats().then(setStats).catch(() => {}) }, [])
  const connected = useSocket('/ws/scraping/events', (msg) => {
    if (msg.type === 'stats') setStats(msg.stats)
    if (msg.type === 'job') {
      const j = msg.job as Partial<Job>
      setActive(j.running ? j : null)
      if (j.status !== lastStatus.current) {
        lastStatus.current = j.status
        refresh()
        setVersion((v) => v + 1)
      }
    }
  })
  useEffect(refresh, [refresh])
  useEffect(() => {
    // the stats message only arrives on connect: keep the active job in step after a reconnect
    if (stats?.active_job_id && !active) api.job(stats.active_job_id).then((j) => setActive(j)).catch(() => {})
    if (stats && !stats.active_job_id) setActive(null)
  }, [stats]) // eslint-disable-line react-hooks/exhaustive-deps
  return { stats, active, connected, version, refresh }
}

let metaCache: Promise<Meta> | null = null
export function useMeta(): Meta | null {
  const [meta, setMeta] = useState<Meta | null>(null)
  useEffect(() => {
    metaCache ??= api.meta()
    metaCache.then(setMeta).catch(() => { metaCache = null })
  }, [])
  return meta
}

export type Theme = 'system' | 'light' | 'dark'
export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem('mj-theme') as Theme) || 'system')
  useEffect(() => {
    const mq = matchMedia('(prefers-color-scheme: dark)')
    const apply = () =>
      document.documentElement.classList.toggle('dark', theme === 'dark' || (theme === 'system' && mq.matches))
    apply()
    localStorage.setItem('mj-theme', theme)
    mq.addEventListener('change', apply)
    return () => mq.removeEventListener('change', apply)
  }, [theme])
  return [theme, setTheme]
}

/** Seconds since `start`, ticking every second while `running`. */
export function useTicker(base: number | undefined, running: boolean): number | undefined {
  const [extra, setExtra] = useState(0)
  useEffect(() => {
    setExtra(0)
    if (!running) return
    const t0 = Date.now()
    const id = window.setInterval(() => setExtra((Date.now() - t0) / 1000), 1000)
    return () => window.clearInterval(id)
  }, [base, running])
  return base == null ? undefined : base + extra
}

export function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const id = window.setTimeout(() => setV(value), ms)
    return () => window.clearTimeout(id)
  }, [value, ms])
  return v
}
