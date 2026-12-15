import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, checkSession, refreshTokens, UNAUTHORIZED_EVENT, type SessionInfo, type User } from './api'

/** How often the page asks the server whether it is still signed in. */
const CHECK_EVERY_MS = 60_000
/** Renew the access token when it has less than this left (it lasts 10 minutes; checks run every minute). */
const RENEW_BEFORE_S = 150

interface AuthState {
  user: User | null
  /** true while the first "who am I" check runs */
  loading: boolean
  /** no account exists yet: the first one is created on the server's command line */
  noUsers: boolean
  /** the server could not be reached for the first check */
  error: string | null
  signIn: (username: string, password: string) => Promise<void>
  signOut: () => Promise<void>
  /** the session ended on the server (expired, signed out elsewhere, account removed) */
  expired: boolean
  /** token lifetimes of the current sign-in */
  session: SessionInfo | null
}

const AuthContext = createContext<AuthState | null>(null)
export const useAuth = () => useContext(AuthContext)!

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [session, setSession] = useState<SessionInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [noUsers, setNoUsers] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [expired, setExpired] = useState(false)
  const signedIn = useRef(false)
  signedIn.current = !!user

  const endSession = useCallback(() => {
    setUser((u) => { if (u) setExpired(true); return null })
    setSession(null)
  }, [])

  // First load: signed in, or only the refresh token is left (the access token expired while the page was closed)
  useEffect(() => {
    (async () => {
      try {
        const m = await api.me()
        if (m.user) {
          setUser(m.user); setSession(m.session ?? null)
        } else if (m.refreshable) {
          const r = await refreshTokens()
          if (r.result === 'ok') { setUser(r.user); setSession(r.session) }
        }
        setNoUsers(m.no_users); setError(null)
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e))
      } finally {
        setLoading(false)
      }
    })()
  }, [])

  // While signed in: ask the server every minute (and when the tab comes back) whether this sign-in is still valid,
  // renewing the tokens before the access token runs out. A sign-out elsewhere, a removed account or a reset
  // password is noticed within a minute.
  const verify = useCallback(async () => {
    if (!signedIn.current) return
    let check
    try { check = await checkSession() } catch { return } // server unreachable: try again at the next check
    if (check.authenticated && check.session && check.user) {
      setUser(check.user); setSession(check.session)
      if (check.session.access_expires_in > RENEW_BEFORE_S) return
    } else if (!check.refreshable) {
      endSession()
      return
    }
    const r = await refreshTokens()
    if (r.result === 'ok') { setUser(r.user); setSession(r.session) }
    else if (r.result === 'denied') endSession()
  }, [endSession])

  useEffect(() => {
    if (!user) return
    const timer = window.setInterval(verify, CHECK_EVERY_MS)
    const onVisible = () => { if (document.visibilityState === 'visible') verify() }
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('focus', onVisible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('focus', onVisible)
    }
  }, [user?.id, verify]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    window.addEventListener(UNAUTHORIZED_EVENT, endSession)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, endSession)
  }, [endSession])

  const signIn = async (username: string, password: string) => {
    const r = await api.login(username, password)
    setExpired(false)
    setUser(r.user)
    setSession(r.session ?? null)
  }
  const signOut = async () => {
    await api.logout().catch(() => {})
    setExpired(false)
    setUser(null)
    setSession(null)
  }

  return (
    <AuthContext.Provider value={{ user, loading, noUsers, error, signIn, signOut, expired, session }}>
      {children}
    </AuthContext.Provider>
  )
}
