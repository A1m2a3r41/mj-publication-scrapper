import {
  Activity, Database, Download, History, LayoutDashboard, LogOut, Menu, Monitor, Moon, PlusCircle, Settings as SettingsIcon, Sun,
  UserRound, X,
} from 'lucide-react'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { useEvents, useTheme, type Theme } from '../lib/hooks'
import { cx, ProgressBar } from './ui'

type Events = ReturnType<typeof useEvents>
const EventsContext = createContext<Events | null>(null)
export const useAppEvents = () => useContext(EventsContext)!

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/new', label: 'New Scraping Job', icon: PlusCircle },
  { to: '/active', label: 'Active Jobs', icon: Activity },
  { to: '/history', label: 'Scraping History', icon: History },
  { to: '/records', label: 'Extracted Records', icon: Database },
  { to: '/export', label: 'Export', icon: Download },
  { to: '/settings', label: 'Settings', icon: SettingsIcon },
]

export function Layout({ children }: { children: ReactNode }) {
  const events = useEvents()
  const { user, signOut } = useAuth()
  const [theme, setTheme] = useTheme()
  const [open, setOpen] = useState(false)
  const loc = useLocation()
  useEffect(() => setOpen(false), [loc.pathname])
  const a = events.active
  return (
    <EventsContext.Provider value={events}>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2">
        Skip to content
      </a>
      <div className="min-h-screen lg:flex">
        {/* mobile / tablet top bar */}
        <div className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:hidden dark:border-slate-800 dark:bg-slate-900">
          <Brand />
          <button onClick={() => setOpen(true)} aria-label="Open the menu" className="rounded-lg p-2 hover:bg-slate-100 dark:hover:bg-slate-800">
            <Menu className="size-5" />
          </button>
        </div>
        {open && <div className="fixed inset-0 z-40 bg-slate-900/40 lg:hidden" onClick={() => setOpen(false)} aria-hidden />}
        <aside className={cx('fixed inset-y-0 left-0 z-50 flex w-64 flex-col border-r border-slate-200 bg-white transition-transform lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 dark:border-slate-800 dark:bg-slate-900',
          open ? 'translate-x-0' : '-translate-x-full')} aria-label="Main navigation">
          <div className="flex items-center justify-between px-5 py-5">
            <Brand />
            <button onClick={() => setOpen(false)} className="rounded-lg p-1.5 lg:hidden" aria-label="Close the menu"><X className="size-5" /></button>
          </div>
          <nav className="flex-1 space-y-1 px-3">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <NavLink key={to} to={to} end={end}
                className={({ isActive }) => cx('flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                  isActive ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white')}>
                <Icon className="size-4.5" aria-hidden />
                <span className="flex-1">{label}</span>
                {to === '/active' && a && (
                  <span className={cx('size-2 rounded-full', a.waiting_captcha ? 'animate-pulse bg-amber-500' : 'bg-blue-500')}
                    aria-label={a.waiting_captcha ? 'waiting for the CAPTCHA' : 'a job is running'} />
                )}
              </NavLink>
            ))}
          </nav>
          {a && (
            <NavLink to={`/jobs/${a.id}`} className="mx-3 mb-3 block rounded-lg border border-slate-200 p-3 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/60">
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
                {a.waiting_captcha ? 'Waiting for your CAPTCHA' : a.paused ? 'Paused' : 'Running'}
              </p>
              <p className="mt-0.5 truncate text-sm font-semibold text-slate-900 dark:text-white">
                ≈{a.percent ?? 0}% · {(a.records ?? 0).toLocaleString('en-GB')} records
              </p>
              <div className="mt-2"><ProgressBar value={a.percent ?? 0} size="sm" label="Running job progress"
                tone={a.waiting_captcha ? 'amber' : a.paused ? 'violet' : 'blue'} /></div>
            </NavLink>
          )}
          <div className="border-t border-slate-200 px-3 py-3 dark:border-slate-800">
            {user && (
              <div className="mb-3 flex items-center gap-2 px-1">
                <UserRound className="size-4 shrink-0 text-slate-400" aria-hidden />
                <p className="min-w-0 flex-1 truncate text-sm text-slate-700 dark:text-slate-300" title={user.username}>
                  {user.username}
                  {user.is_admin && <span className="ml-1.5 text-xs text-slate-400">admin</span>}
                </p>
                <button onClick={() => void signOut()} title="Sign out" aria-label="Sign out"
                  className="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-slate-800 dark:hover:text-white">
                  <LogOut className="size-3.5" aria-hidden />Sign out
                </button>
              </div>
            )}
            <ThemeSwitch theme={theme} setTheme={setTheme} />
            <p className={cx('mt-2 px-1 text-xs', events.connected ? 'text-slate-400' : 'text-amber-600')} role="status">
              {events.connected ? 'Live updates connected' : 'Reconnecting to the server…'}
            </p>
          </div>
        </aside>
        <main id="main" className="min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-10 lg:py-8">
          <div className="mx-auto max-w-7xl">{children}</div>
        </main>
      </div>
    </EventsContext.Provider>
  )
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5">
      <img src="/favicon.svg" alt="" className="size-8" />
      <div className="leading-tight">
        <p className="text-sm font-semibold text-slate-900 dark:text-white">MJ Publications</p>
        <p className="text-xs text-slate-500 dark:text-slate-400">Scraping dashboard</p>
      </div>
    </div>
  )
}

function ThemeSwitch({ theme, setTheme }: { theme: Theme; setTheme: (t: Theme) => void }) {
  const opts: { v: Theme; icon: typeof Sun; label: string }[] = [
    { v: 'light', icon: Sun, label: 'Light' }, { v: 'dark', icon: Moon, label: 'Dark' },
    { v: 'system', icon: Monitor, label: 'System' }]
  return (
    <div role="radiogroup" aria-label="Theme" className="grid grid-cols-3 gap-1 rounded-lg bg-slate-100 p-1 dark:bg-slate-800">
      {opts.map(({ v, icon: Icon, label }) => (
        <button key={v} role="radio" aria-checked={theme === v} onClick={() => setTheme(v)} title={label}
          className={cx('flex items-center justify-center gap-1 rounded-md py-1.5 text-xs font-medium',
            theme === v ? 'bg-white text-slate-900 shadow-xs dark:bg-slate-950 dark:text-white' : 'text-slate-500 hover:text-slate-800 dark:hover:text-white')}>
          <Icon className="size-3.5" aria-hidden />{label}
        </button>
      ))}
    </div>
  )
}
