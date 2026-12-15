import { Check, Loader2, X } from 'lucide-react'
import { useEffect, useId, useRef, type ButtonHTMLAttributes, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react'

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(' ')

export function Card({ title, description, actions, children, className, padded = true }: {
  title?: ReactNode; description?: ReactNode; actions?: ReactNode; children?: ReactNode; className?: string
  padded?: boolean
}) {
  return (
    <section className={cx('rounded-xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900',
      className)}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4 dark:border-slate-800">
          <div className="min-w-0">
            {title && <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">{title}</h2>}
            {description && <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">{description}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={padded ? 'p-5' : undefined}>{children}</div>
    </section>
  )
}

type Variant = 'primary' | 'secondary' | 'danger' | 'ghost' | 'warning'
const VARIANTS: Record<Variant, string> = {
  primary: 'bg-blue-600 text-white hover:bg-blue-700 shadow-xs disabled:bg-blue-600/50',
  secondary: 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 shadow-xs dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800',
  danger: 'border border-red-300 bg-white text-red-700 hover:bg-red-50 shadow-xs dark:border-red-900 dark:bg-slate-900 dark:text-red-400 dark:hover:bg-red-950/40',
  warning: 'bg-amber-500 text-white hover:bg-amber-600 shadow-xs',
  ghost: 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800',
}

export function Button({ variant = 'secondary', size = 'md', loading, icon, children, className, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: Variant; size?: 'sm' | 'md' | 'lg'; loading?: boolean; icon?: ReactNode
  }) {
  return (
    <button
      type="button"
      {...rest}
      disabled={rest.disabled || loading}
      className={cx('inline-flex items-center justify-center gap-2 rounded-lg font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-60',
        size === 'sm' ? 'px-2.5 py-1.5 text-xs' : size === 'lg' ? 'px-5 py-3 text-base' : 'px-3.5 py-2 text-sm',
        VARIANTS[variant], className)}
    >
      {loading ? <Loader2 className="size-4 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  )
}

export type Tone = 'neutral' | 'blue' | 'green' | 'amber' | 'red' | 'violet'
const TONES: Record<Tone, string> = {
  neutral: 'bg-slate-100 text-slate-700 ring-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-700',
  blue: 'bg-blue-50 text-blue-700 ring-blue-200 dark:bg-blue-950/50 dark:text-blue-300 dark:ring-blue-900',
  green: 'bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:ring-emerald-900',
  amber: 'bg-amber-50 text-amber-800 ring-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:ring-amber-900',
  red: 'bg-red-50 text-red-700 ring-red-200 dark:bg-red-950/50 dark:text-red-300 dark:ring-red-900',
  violet: 'bg-violet-50 text-violet-700 ring-violet-200 dark:bg-violet-950/50 dark:text-violet-300 dark:ring-violet-900',
}

export function Badge({ tone = 'neutral', children, dot, className }: {
  tone?: Tone; children: ReactNode; dot?: boolean; className?: string
}) {
  return (
    <span className={cx('inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset whitespace-nowrap',
      TONES[tone], className)}>
      {dot && <span className="size-1.5 rounded-full bg-current" aria-hidden />}
      {children}
    </span>
  )
}

export function ProgressBar({ value, tone = 'blue', size = 'md', label, indeterminate }: {
  value: number; tone?: Tone; size?: 'sm' | 'md'; label: string; indeterminate?: boolean
}) {
  const color = { blue: 'bg-blue-600', green: 'bg-emerald-600', amber: 'bg-amber-500', red: 'bg-red-600',
    neutral: 'bg-slate-400', violet: 'bg-violet-600' }[tone]
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100}
      aria-valuenow={indeterminate ? undefined : Math.round(value)}
      className={cx('w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800', size === 'sm' ? 'h-1.5' : 'h-2.5')}>
      {indeterminate ? (
        <div className={cx('h-full w-1/3 animate-[slide_1.4s_ease-in-out_infinite] rounded-full', color)} />
      ) : (
        <div className={cx('h-full rounded-full transition-[width] duration-500', color)}
          style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
      )}
      <style>{'@keyframes slide{0%{transform:translateX(-100%)}100%{transform:translateX(300%)}}'}</style>
    </div>
  )
}

export function StatCard({ label, value, hint, icon, tone = 'neutral' }: {
  label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode; tone?: Tone
}) {
  const iconTone = { neutral: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
    blue: 'bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-300',
    green: 'bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-300',
    amber: 'bg-amber-50 text-amber-600 dark:bg-amber-950/60 dark:text-amber-300',
    red: 'bg-red-50 text-red-600 dark:bg-red-950/60 dark:text-red-300',
    violet: 'bg-violet-50 text-violet-600 dark:bg-violet-950/60 dark:text-violet-300' }[tone]
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
      <div className="flex items-start justify-between gap-3">
        <p className="text-xs font-medium tracking-wide text-slate-500 uppercase dark:text-slate-400">{label}</p>
        {icon && <span className={cx('grid size-8 shrink-0 place-items-center rounded-lg', iconTone)} aria-hidden>{icon}</span>}
      </div>
      <p className="mt-1 text-2xl font-semibold tracking-tight text-slate-900 tabular-nums dark:text-white">{value}</p>
      {hint && <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{hint}</p>}
    </div>
  )
}

export function Field({ label, hint, error, children, htmlFor }: {
  label: ReactNode; hint?: ReactNode; error?: string; children: ReactNode; htmlFor?: string
}) {
  return (
    <div>
      <label className="label" htmlFor={htmlFor}>{label}</label>
      {children}
      {error ? <p className="mt-1.5 text-xs text-red-600 dark:text-red-400" role="alert">{error}</p>
        : hint && <p className="hint">{hint}</p>}
    </div>
  )
}

export function Toggle({ checked, onChange, label, description, disabled }: {
  checked: boolean; onChange: (v: boolean) => void; label: ReactNode; description?: ReactNode; disabled?: boolean
}) {
  const id = useId()
  return (
    <div className={cx('flex items-start gap-3', disabled && 'opacity-60')}>
      <button id={id} type="button" role="switch" aria-checked={checked} disabled={disabled}
        aria-describedby={description ? `${id}-d` : undefined}
        onClick={() => onChange(!checked)}
        className={cx('relative mt-0.5 inline-flex h-5 w-9 shrink-0 rounded-full transition-colors disabled:cursor-not-allowed',
          checked ? 'bg-blue-600' : 'bg-slate-300 dark:bg-slate-700')}>
        <span className={cx('absolute top-0.5 size-4 rounded-full bg-white shadow transition-transform',
          checked ? 'translate-x-4.5' : 'translate-x-0.5')} />
      </button>
      <label htmlFor={id} className="cursor-pointer select-none">
        <span className="block text-sm font-medium text-slate-800 dark:text-slate-200">{label}</span>
        {description && <span id={`${id}-d`} className="block text-xs text-slate-500 dark:text-slate-400">{description}</span>}
      </label>
    </div>
  )
}

export function Segmented<T extends string>({ value, onChange, options, label }: {
  value: T; onChange: (v: T) => void; options: { value: T; label: string }[]; label: string
}) {
  return (
    <div role="radiogroup" aria-label={label}
      className="inline-flex flex-wrap rounded-lg border border-slate-300 bg-slate-100 p-0.5 dark:border-slate-700 dark:bg-slate-800">
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={cx('rounded-md px-3 py-1.5 text-sm font-medium transition-colors',
            value === o.value ? 'bg-white text-slate-900 shadow-xs dark:bg-slate-950 dark:text-white'
              : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white')}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Alert({ tone = 'blue', title, children, icon, actions }: {
  tone?: Tone; title?: ReactNode; children?: ReactNode; icon?: ReactNode; actions?: ReactNode
}) {
  const cls = { blue: 'border-blue-200 bg-blue-50 text-blue-900 dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-100',
    green: 'border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-100',
    amber: 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100',
    red: 'border-red-200 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950/40 dark:text-red-100',
    neutral: 'border-slate-200 bg-slate-50 text-slate-800 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200',
    violet: 'border-violet-200 bg-violet-50 text-violet-900 dark:border-violet-900 dark:bg-violet-950/40 dark:text-violet-100' }[tone]
  return (
    <div className={cx('flex gap-3 rounded-xl border p-4', cls)} role={tone === 'red' || tone === 'amber' ? 'alert' : 'status'}>
      {icon && <span className="mt-0.5 shrink-0" aria-hidden>{icon}</span>}
      <div className="min-w-0 flex-1 text-sm">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={cx(!!title && 'mt-1', 'opacity-90')}>{children}</div>}
        {actions && <div className="mt-3 flex flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  )
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cx('size-4 animate-spin', className)} aria-hidden />
}

export function Empty({ icon, title, children, action }: {
  icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode
}) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      {icon && <div className="mb-3 grid size-12 place-items-center rounded-full bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400">{icon}</div>}
      <p className="font-medium text-slate-900 dark:text-slate-100">{title}</p>
      {children && <p className="mt-1 max-w-md text-sm text-slate-500 dark:text-slate-400">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function Stepper({ steps, current, attention, final }: {
  steps: { key: string; label: string }[]; current: string; attention?: boolean; final?: 'ok' | 'warn' | 'bad'
}) {
  const idx = Math.max(0, steps.findIndex((s) => s.key === current))
  return (
    <ol className="flex flex-wrap items-center gap-x-1.5 gap-y-2" aria-label="Job stages">
      {steps.map((s, i) => {
        const done = i < idx || (current === 'done' && final === 'ok')
        const active = i === idx && current !== 'done'
        const isDone = current === 'done' && s.key === 'done'
        const tone = isDone ? (final === 'ok' ? 'green' : final === 'warn' ? 'amber' : 'red')
          : done ? 'green' : active ? (attention ? 'amber' : 'blue') : 'idle'
        const cls = { green: 'bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:ring-emerald-900',
          blue: 'bg-blue-600 text-white ring-blue-600', amber: 'bg-amber-100 text-amber-900 ring-amber-400 dark:bg-amber-900/60 dark:text-amber-100',
          red: 'bg-red-50 text-red-700 ring-red-200 dark:bg-red-950/50 dark:text-red-300 dark:ring-red-900',
          idle: 'bg-slate-100 text-slate-500 ring-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:ring-slate-700' }[tone]
        return (
          <li key={s.key} className="flex items-center gap-1.5" aria-current={active ? 'step' : undefined}>
            <span className={cx('inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset', cls)}>
              {(done || (isDone && final === 'ok')) ? <Check className="size-3.5" aria-hidden />
                : active ? <span className="size-1.5 animate-pulse rounded-full bg-current" aria-hidden /> : null}
              {s.label}
            </span>
            {i < steps.length - 1 && <span className="text-slate-300 dark:text-slate-600" aria-hidden>›</span>}
          </li>
        )
      })}
    </ol>
  )
}

export function Drawer({ open, onClose, title, children, footer }: {
  open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const prev = document.activeElement as HTMLElement | null
    ref.current?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('keydown', onKey); prev?.focus() }
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-[1px]" onClick={onClose} aria-hidden />
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={typeof title === 'string' ? title : 'Details'}
        className="relative flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl outline-none dark:bg-slate-900">
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4 dark:border-slate-800">
          <div className="min-w-0 text-lg font-semibold text-slate-900 dark:text-white">{title}</div>
          <button onClick={onClose} className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="Close">
            <X className="size-5" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
        {footer && <div className="border-t border-slate-200 px-6 py-3 dark:border-slate-800">{footer}</div>}
      </div>
    </div>
  )
}

export function Confirm({ open, title, children, confirmLabel, tone = 'primary', onConfirm, onCancel, busy, disabled }: {
  open: boolean; title: string; children: ReactNode; confirmLabel: string; tone?: 'primary' | 'danger'
  onConfirm: () => void; onCancel: () => void; busy?: boolean; disabled?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    ref.current?.querySelector<HTMLButtonElement>('[data-autofocus]')?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onCancel()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onCancel])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 grid place-items-center p-4">
      <div className="absolute inset-0 bg-slate-900/40" onClick={onCancel} aria-hidden />
      <div ref={ref} role="alertdialog" aria-modal="true" aria-labelledby="confirm-title"
        className="relative w-full max-w-md rounded-xl bg-white p-6 shadow-2xl dark:bg-slate-900">
        <h2 id="confirm-title" className="text-lg font-semibold text-slate-900 dark:text-white">{title}</h2>
        <div className="mt-2 text-sm text-slate-600 dark:text-slate-300">{children}</div>
        <div className="mt-6 flex justify-end gap-2">
          <Button onClick={onCancel} data-autofocus>Cancel</Button>
          <Button variant={tone === 'danger' ? 'danger' : 'primary'} onClick={onConfirm} loading={busy} disabled={disabled}>{confirmLabel}</Button>
        </div>
      </div>
    </div>
  )
}

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900 dark:text-white">{title}</h1>
        {description && <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

export interface TabItem<T extends string> { value: T; label: string; icon?: ReactNode }

/** Accessible tabs (arrow keys, Home/End move between them). Render the panel with <TabPanel>. */
export function Tabs<T extends string>({ tabs, value, onChange, label, idPrefix = 'tab' }: {
  tabs: TabItem<T>[]; value: T; onChange: (v: T) => void; label: string; idPrefix?: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const onKey = (e: ReactKeyboardEvent) => {
    const i = tabs.findIndex((t) => t.value === value)
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key]
    if (next === undefined) return
    e.preventDefault()
    const t = tabs[(next + tabs.length) % tabs.length]
    onChange(t.value)
    ref.current?.querySelector<HTMLButtonElement>(`#${idPrefix}-${t.value}`)?.focus()
  }
  return (
    <div ref={ref} role="tablist" aria-label={label} onKeyDown={onKey}
      className="-mx-1 mb-6 flex gap-1 overflow-x-auto border-b border-slate-200 px-1 dark:border-slate-800">
      {tabs.map((t) => {
        const active = t.value === value
        return (
          <button key={t.value} id={`${idPrefix}-${t.value}`} type="button" role="tab" aria-selected={active}
            aria-controls={`${idPrefix}-panel-${t.value}`} tabIndex={active ? 0 : -1} onClick={() => onChange(t.value)}
            className={cx('-mb-px flex items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-medium whitespace-nowrap transition-colors',
              active ? 'border-blue-600 text-blue-700 dark:border-blue-400 dark:text-blue-300'
                : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-800 dark:text-slate-400 dark:hover:text-white')}>
            {t.icon && <span aria-hidden className="[&>svg]:size-4">{t.icon}</span>}{t.label}
          </button>
        )
      })}
    </div>
  )
}

export function TabPanel({ value, idPrefix = 'tab', children }: { value: string; idPrefix?: string; children: ReactNode }) {
  return (
    <div role="tabpanel" id={`${idPrefix}-panel-${value}`} aria-labelledby={`${idPrefix}-${value}`} tabIndex={-1}
      className="focus:outline-none">
      {children}
    </div>
  )
}
