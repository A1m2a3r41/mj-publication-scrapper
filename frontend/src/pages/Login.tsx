import { AlertTriangle, Info, LogIn } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Alert, Button, Field } from '../components/ui'
import { ApiError } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useTheme } from '../lib/hooks'

export function Login() {
  useTheme() // applies the saved light/dark theme on this page too
  const { signIn, noUsers, expired, error: serverError } = useAuth()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await signIn(username.trim(), password)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err))
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="grid min-h-screen place-items-center px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center justify-center gap-3">
          <img src="/favicon.svg" alt="" className="size-10" />
          <div className="leading-tight">
            <p className="text-base font-semibold text-slate-900 dark:text-white">MJ Publications</p>
            <p className="text-sm text-slate-500 dark:text-slate-400">Scraping dashboard</p>
          </div>
        </div>
        <form onSubmit={submit}
          className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <h1 className="text-lg font-semibold text-slate-900 dark:text-white">Sign in</h1>
          {expired && !error && (
            <Alert tone="amber" icon={<Info className="size-4" />}>Your session has ended. Please sign in again.</Alert>
          )}
          {serverError && !error && (
            <Alert tone="red" icon={<AlertTriangle className="size-4" />} title="The server cannot be reached">{serverError}</Alert>
          )}
          {noUsers && (
            <Alert tone="blue" icon={<Info className="size-4" />} title="No accounts yet">
              Create the first admin account on the computer running the dashboard:
              <code className="mt-1.5 block rounded bg-white/70 px-2 py-1 font-mono text-xs dark:bg-slate-950/60">
                python -m mj_web users add NAME --admin
              </code>
            </Alert>
          )}
          <Field label="User name" htmlFor="username">
            <input id="username" className="input" autoComplete="username" autoFocus required value={username}
              onChange={(e) => setUsername(e.target.value)} />
          </Field>
          <Field label="Password" htmlFor="password" error={error ?? undefined}>
            <input id="password" type="password" className="input" autoComplete="current-password" required
              value={password} onChange={(e) => setPassword(e.target.value)} aria-invalid={!!error} />
          </Field>
          <Button type="submit" variant="primary" className="w-full" loading={busy} icon={<LogIn className="size-4" />}
            disabled={!username.trim() || !password}>
            Sign in
          </Button>
        </form>
        <p className="mt-4 text-center text-xs text-slate-500 dark:text-slate-400">
          Forgotten your password? An admin can reset it on the Settings page.
        </p>
      </div>
    </main>
  )
}
