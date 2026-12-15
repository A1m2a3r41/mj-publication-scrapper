import { Check, KeyRound, ShieldCheck, Trash2, UserPlus, Users } from 'lucide-react'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, type User } from '../lib/api'
import { useAuth } from '../lib/auth'
import { dateShort, when } from '../lib/format'
import { Alert, Badge, Button, Card, Confirm, Field, Toggle } from './ui'

const MIN_PASSWORD = 8
const errText = (e: unknown) => (e instanceof ApiError ? e.errors.join(' ') : String(e))

/** Change the signed-in user's own password. */
export function AccountCard() {
  const { user, session } = useAuth()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const mismatch = again && next !== again ? 'The two new passwords differ.' : undefined
  const tooShort = next && next.length < MIN_PASSWORD ? `At least ${MIN_PASSWORD} characters.` : undefined

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true); setError(null); setDone(false)
    try {
      await api.changePassword(current, next)
      setCurrent(''); setNext(''); setAgain(''); setDone(true)
    } catch (err) { setError(errText(err)) } finally { setBusy(false) }
  }

  return (
    <Card title={<span className="flex items-center gap-2"><KeyRound className="size-4.5 text-blue-600" aria-hidden />Your account</span>}
      description={<>Signed in as <strong className="font-medium text-slate-700 dark:text-slate-200">{user?.username}</strong>
        {user?.is_admin ? ' (admin)' : ''}.
        {session && <> Your access token renews itself every {session.access_minutes} minutes while the dashboard is open;
          with the dashboard closed, the sign-in ends after {session.refresh_minutes} minutes. It ends at the latest
          on {when(session.session_expires_at)}.</>}</>}>
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-3">
        <Field label="Current password" htmlFor="pw-cur">
          <input id="pw-cur" type="password" className="input" autoComplete="current-password" value={current}
            onChange={(e) => { setCurrent(e.target.value); setDone(false) }} />
        </Field>
        <Field label="New password" htmlFor="pw-new" error={tooShort}>
          <input id="pw-new" type="password" className="input" autoComplete="new-password" value={next}
            onChange={(e) => { setNext(e.target.value); setDone(false) }} />
        </Field>
        <Field label="Repeat the new password" htmlFor="pw-again" error={mismatch}>
          <input id="pw-again" type="password" className="input" autoComplete="new-password" value={again}
            onChange={(e) => { setAgain(e.target.value); setDone(false) }} />
        </Field>
        <div className="flex items-center gap-3 sm:col-span-3">
          <Button type="submit" variant="primary" loading={busy}
            disabled={!current || !next || !!mismatch || !!tooShort || next !== again}>Change password</Button>
          {done && <span className="flex items-center gap-1 text-sm text-emerald-700 dark:text-emerald-400" role="status">
            <Check className="size-4" />Password changed. Other browsers signed in as you were signed out.</span>}
        </div>
      </form>
      {error && <div className="mt-4"><Alert tone="red">{error}</Alert></div>}
    </Card>
  )
}

/** Admins: list, add, reset, promote/demote and remove accounts. */
export function UsersCard() {
  const { user: me } = useAuth()
  const [users, setUsers] = useState<User[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [pw, setPw] = useState('')
  const [admin, setAdmin] = useState(false)
  const [adding, setAdding] = useState(false)
  const [resetFor, setResetFor] = useState<User | null>(null)
  const [resetPw, setResetPw] = useState('')
  const [removing, setRemoving] = useState<User | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => { api.users().then(setUsers).catch((e) => setError(errText(e))) }, [])
  useEffect(load, [load])

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setError(null); setNotice(null)
    try { await fn(); setNotice(ok); load(); return true } catch (e) { setError(errText(e)); return false } finally { setBusy(false) }
  }

  const add = async (e: FormEvent) => {
    e.preventDefault()
    setAdding(true)
    const n = name.trim().toLowerCase()
    if (await run(() => api.createUser(n, pw, admin), `Account “${n}” created.`)) { setName(''); setPw(''); setAdmin(false) }
    setAdding(false)
  }

  return (
    <Card title={<span className="flex items-center gap-2"><Users className="size-4.5 text-blue-600" aria-hidden />User accounts</span>}
      description="Everyone signs in with their own account. Admins can manage accounts; users can run and review jobs.">
      {users === null ? <p className="text-sm text-slate-500">Loading…</p> : (
        <div className="-mx-5 overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-left text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                <th className="px-5 py-2 font-medium">User name</th>
                <th className="px-2 py-2 font-medium">Role</th>
                <th className="px-2 py-2 font-medium">Last sign-in</th>
                <th className="px-5 py-2"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="border-b border-slate-100 last:border-0 dark:border-slate-800">
                  <td className="px-5 py-2.5 font-medium text-slate-900 dark:text-white">
                    {u.username}{u.id === me?.id && <span className="ml-1.5 text-xs font-normal text-slate-400">(you)</span>}
                  </td>
                  <td className="px-2 py-2.5">{u.is_admin ? <Badge tone="violet">Admin</Badge> : <Badge>User</Badge>}</td>
                  <td className="px-2 py-2.5 text-slate-500 dark:text-slate-400">{u.last_login_at ? dateShort(u.last_login_at) : 'Never'}</td>
                  <td className="px-5 py-2.5">
                    <div className="flex justify-end gap-1.5">
                      <Button size="sm" icon={<KeyRound className="size-3.5" />} onClick={() => { setResetFor(u); setResetPw('') }}>
                        Reset password
                      </Button>
                      {u.id !== me?.id && (
                        <Button size="sm" icon={<ShieldCheck className="size-3.5" />} disabled={busy}
                          onClick={() => run(() => api.updateUser(u.id, { is_admin: !u.is_admin }),
                            u.is_admin ? `“${u.username}” is now a user.` : `“${u.username}” is now an admin.`)}>
                          {u.is_admin ? 'Make user' : 'Make admin'}
                        </Button>
                      )}
                      {u.id !== me?.id && (
                        <Button size="sm" variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => setRemoving(u)}
                          aria-label={`Remove ${u.username}`}>Remove</Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <form onSubmit={add} className="mt-5 grid gap-4 rounded-lg border border-slate-200 p-4 sm:grid-cols-2 dark:border-slate-700">
        <p className="flex items-center gap-2 text-sm font-medium sm:col-span-2"><UserPlus className="size-4" aria-hidden />Add an account</p>
        <Field label="User name" htmlFor="nu-name" hint="Letters, digits and . _ @ - (not case-sensitive).">
          <input id="nu-name" className="input" autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Password" htmlFor="nu-pw" hint={`At least ${MIN_PASSWORD} characters. Give it to the person safely; they can change it.`}>
          <input id="nu-pw" type="password" className="input" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} />
        </Field>
        <div className="sm:col-span-2">
          <Toggle checked={admin} onChange={setAdmin} label="Admin" description="Can add, reset and remove accounts." />
        </div>
        <div className="sm:col-span-2">
          <Button type="submit" variant="primary" loading={adding} disabled={!name.trim() || pw.length < MIN_PASSWORD}>Add account</Button>
        </div>
      </form>

      {notice && <div className="mt-4"><Alert tone="green">{notice}</Alert></div>}
      {error && <div className="mt-4"><Alert tone="red">{error}</Alert></div>}

      <Confirm open={!!resetFor} title={`Reset the password of “${resetFor?.username}”`} confirmLabel="Set password" busy={busy}
        onCancel={() => setResetFor(null)}
        onConfirm={async () => {
          if (resetFor && resetPw.length >= MIN_PASSWORD &&
            await run(() => api.updateUser(resetFor.id, { password: resetPw }), `New password set for “${resetFor.username}”.`)) setResetFor(null)
        }}>
        <p>They are signed out everywhere and sign in again with the new password.</p>
        <label className="label mt-3" htmlFor="reset-pw">New password</label>
        <input id="reset-pw" type="password" className="input" autoComplete="new-password" value={resetPw}
          onChange={(e) => setResetPw(e.target.value)} />
        {resetPw && resetPw.length < MIN_PASSWORD && <p className="mt-1.5 text-xs text-red-600">At least {MIN_PASSWORD} characters.</p>}
      </Confirm>

      <Confirm open={!!removing} tone="danger" title={`Remove “${removing?.username}”?`} confirmLabel="Remove account" busy={busy}
        onCancel={() => setRemoving(null)}
        onConfirm={async () => {
          if (removing && await run(() => api.deleteUser(removing.id), `Account “${removing.username}” removed.`)) setRemoving(null)
        }}>
        They are signed out at once and can no longer sign in. Their jobs and records are kept.
      </Confirm>
    </Card>
  )
}
