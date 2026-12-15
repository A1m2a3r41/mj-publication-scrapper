import type { ReactNode } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { Layout } from './components/Layout'
import { Spinner } from './components/ui'
import { AuthProvider, useAuth } from './lib/auth'
import { loginUrl, safeNext } from './lib/next'
import { ActiveJobs } from './pages/ActiveJobs'
import { Dashboard } from './pages/Dashboard'
import { Export } from './pages/Export'
import { History } from './pages/History'
import { JobMonitor } from './pages/JobMonitor'
import { Login } from './pages/Login'
import { NewJob } from './pages/NewJob'
import { Records } from './pages/Records'
import { Settings } from './pages/Settings'

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Gate />
      </BrowserRouter>
    </AuthProvider>
  )
}

function Gate() {
  const { loading } = useAuth()
  if (loading) {
    return <div className="grid min-h-screen place-items-center text-slate-400"><Spinner className="size-6" /></div>
  }
  return (
    <Routes>
      <Route path="/login" element={<LoginRoute />} />
      <Route path="/*" element={<RequireAuth><ProtectedApp /></RequireAuth>} />
    </Routes>
  )
}

/** Signed in already: leave the sign-in page for the page that was asked for. */
function LoginRoute() {
  const { user } = useAuth()
  const loc = useLocation()
  return user ? <Navigate to={safeNext(loc.search)} replace /> : <Login />
}

/** Every dashboard page: nothing renders (or asks the server for data) until someone is signed in. A signed-out
 *  visitor, or a session that ends meanwhile, goes to /login and comes back here after signing in. */
function RequireAuth({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  const loc = useLocation()
  if (!user) return <Navigate to={loginUrl(loc.pathname + loc.search)} replace />
  return children
}

/** The dashboard pages, inside the sidebar layout (only reached through RequireAuth). */
function ProtectedApp() {
  const { user } = useAuth()
  return (
    <Layout key={user!.id}>
      <Routes>
        <Route path="/" element={<Dashboard />} />
        <Route path="/new" element={<NewJob />} />
        <Route path="/active" element={<ActiveJobs />} />
        <Route path="/jobs/:id" element={<JobMonitor />} />
        <Route path="/history" element={<History />} />
        <Route path="/records" element={<Records />} />
        <Route path="/export" element={<Export />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<p className="text-slate-500">Page not found.</p>} />
      </Routes>
    </Layout>
  )
}
