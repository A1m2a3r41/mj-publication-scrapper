import { Check, Database, KeyRound, Monitor, Moon, Palette, ShieldCheck, SlidersHorizontal, Sun, Users } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { AccountCard, UsersCard } from '../components/Accounts'
import { Alert, Button, Card, Field, PageHeader, Segmented, TabPanel, Tabs, Toggle, type TabItem } from '../components/ui'
import { api, ApiError, type Settings as S } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useMeta, useTheme, type Theme } from '../lib/hooks'

type Tab = 'scraping' | 'account' | 'users' | 'appearance' | 'system'

export function Settings() {
  const meta = useMeta()
  const { user } = useAuth()
  const [theme, setTheme] = useTheme()
  const [s, setS] = useState<S | null>(null)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [customProfile, setCustomProfile] = useState(false)
  const [params, setParams] = useSearchParams()
  const tabs: TabItem<Tab>[] = [
    { value: 'scraping', label: 'Scraping', icon: <SlidersHorizontal /> },
    { value: 'account', label: 'Account', icon: <KeyRound /> },
    ...(user?.is_admin ? [{ value: 'users' as const, label: 'Users', icon: <Users /> }] : []),
    { value: 'appearance', label: 'Appearance', icon: <Palette /> },
    { value: 'system', label: 'Data & system', icon: <Database /> },
  ]
  // the open tab is in the address (?tab=users), so it survives a reload and can be linked to
  const asked = params.get('tab') as Tab | null
  const tab: Tab = tabs.some((t) => t.value === asked) ? asked! : 'scraping'
  const openTab = (t: Tab) => setParams(t === 'scraping' ? {} : { tab: t }, { replace: true })
  useEffect(() => { api.settings().then(setS).catch((e) => setError(e.message)) }, [])
  if (!s) return <PageHeader title="Settings" description={error ?? 'Loading…'} />

  const set = <K extends keyof S>(k: K, v: S[K]) => { setS({ ...s, [k]: v }); setSaved(false) }
  const save = async () => {
    setBusy(true); setError(null)
    try { setS(await api.saveSettings(s)); setSaved(true) }
    catch (e) { setError(e instanceof ApiError ? e.errors.join(' ') : String(e)) }
    finally { setBusy(false) }
  }
  const profiles = meta?.profiles[s.browser] ?? []

  return (
    <>
      <PageHeader title="Settings" description="Scraping settings, accounts, appearance, and where data is kept." />
      <Tabs label="Settings sections" tabs={tabs} value={tab} onChange={openTab} idPrefix="settings" />
      <TabPanel value={tab} idPrefix="settings">
        <div className="max-w-4xl space-y-6">
          {tab === 'scraping' && (
          <Card title="Scraping settings" description="Every new job uses these browser, profile, site language and output format settings. The translation switches are defaults that each job can change.">
            <div className="grid gap-5 sm:grid-cols-2">
              <div>
                <p className="label">Site language</p>
                <Segmented label="Site language" value={s.language} onChange={(v) => set('language', v)}
                  options={[{ value: 'en', label: 'English' }, { value: 'pt', label: 'Portuguese' }]} />
                <p className="hint">The portal's interface language. Publications are always in Portuguese.</p>
              </div>
              <div>
                <p className="label">Browser</p>
                <Segmented label="Browser" value={s.browser} onChange={(v) => { setS({ ...s, browser: v, profile: '' }); setCustomProfile(false); setSaved(false) }}
                  options={(meta?.browsers ?? []).map((b) => ({ value: b.value as S['browser'], label: b.label.replace(/^(Google|Microsoft|Mozilla) /, '') }))} />
                <p className="hint">Opens visibly on this computer: you solve the CAPTCHA there.</p>
              </div>
              <Field label="Browser profile" htmlFor="profile"
                hint={s.profile ? 'A temporary copy of this profile is used; the original is never changed.' : 'A clean browser with no saved data.'}>
                {customProfile ? (
                  <div className="flex gap-2">
                    <input id="profile" className="input" value={s.profile} placeholder="Profile folder or name"
                      onChange={(e) => set('profile', e.target.value)} />
                    <Button onClick={() => { setCustomProfile(false); set('profile', '') }}>Cancel</Button>
                  </div>
                ) : (
                  <select id="profile" className="input" value={s.profile}
                    onChange={(e) => e.target.value === '__custom' ? (setCustomProfile(true), set('profile', '')) : set('profile', e.target.value)}>
                    <option value="">Default (clean browser)</option>
                    {profiles.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
                    {s.profile && !profiles.some((p) => p.value === s.profile) && <option value={s.profile}>{s.profile}</option>}
                    <option value="__custom">Custom…</option>
                  </select>
                )}
              </Field>
              <div>
                <p className="label">Output format</p>
                <Segmented label="Output format" value={s.output_format} onChange={(v) => set('output_format', v)}
                  options={[{ value: 'csv', label: 'CSV' }, { value: 'json', label: 'JSON' }, { value: 'both', label: 'Both' }]} />
                <p className="hint">Both files are always saved (the CSV opens in Excel); this sets what Download gives you.</p>
              </div>
              <div className="space-y-4 sm:col-span-2">
                <Toggle checked={s.translate} onChange={(v) => setS({ ...s, translate: v, translate_content: v && s.translate_content })}
                  label="Translate extracted data" description="Save an English copy next to the Portuguese files." />
                <div className="pl-12">
                  <Toggle checked={s.translate_content} disabled={!s.translate} onChange={(v) => set('translate_content', v)}
                    label="Translate publication content" description="Uses Google Translate online; slower." />
                </div>
              </div>
            </div>
            <div className="mt-6 flex items-center gap-3">
              <Button variant="primary" loading={busy} onClick={save}>Save settings</Button>
              {saved && <span className="flex items-center gap-1 text-sm text-emerald-700 dark:text-emerald-400" role="status"><Check className="size-4" />Saved</span>}
            </div>
            {error && <div className="mt-4"><Alert tone="red">{error}</Alert></div>}
          </Card>
          )}
          {tab === 'account' && <AccountCard />}
          {tab === 'users' && <UsersCard />}
          {tab === 'appearance' && (
          <Card title="Appearance">
            <Segmented<Theme> label="Theme" value={theme} onChange={setTheme} options={[
              { value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' }, { value: 'system', label: 'Same as the system' }]} />
            <p className="hint flex items-center gap-1.5"><Sun className="size-3.5" /><Moon className="size-3.5" /><Monitor className="size-3.5" />
              Stored in this browser only.</p>
          </Card>
          )}
          {tab === 'system' && (
            <>
          <Card title="Data and files">
            <dl className="space-y-3 text-sm">
              <div><dt className="text-slate-500 dark:text-slate-400">Jobs, settings, accounts and records</dt>
                <dd className="font-mono text-xs break-all">
                  {s.storage.kind === 'postgres' ? `PostgreSQL · ${s.storage.location}` : `Local files · ${s.storage.location}`}
                </dd></div>
              <div><dt className="text-slate-500 dark:text-slate-400">Job output (one folder per job)</dt>
                <dd className="font-mono text-xs break-all">{s.output_dir}</dd></div>
              <div><dt className="text-slate-500 dark:text-slate-400">Logs and run files</dt>
                <dd className="font-mono text-xs break-all">{s.data_dir}</dd></div>
            </dl>
            <p className="hint">Records are written to the output file as they are scraped (only a JSON file when a database is set up), so a stopped or failed job keeps what it collected.
              {s.storage.kind === 'postgres' && ' When a job ends, its records are copied into the database, and Extracted Records reads them from there.'}</p>
          </Card>
          <Card title={<span className="flex items-center gap-2"><ShieldCheck className="size-4.5 text-amber-600" aria-hidden />Human verification</span>}>
            <div className="space-y-3 text-sm text-slate-600 dark:text-slate-300">
              <p>publicacoes.mj.pt protects its search with a reCAPTCHA. This dashboard never solves, bypasses or
                manipulates it: for every search window, a person ticks the box (and any image challenge) in the browser
                and presses Search. The job then continues by itself.</p>
              <p>If you cannot solve a CAPTCHA, use <strong>Skip Window</strong>: the window is recorded as skipped,
                the job is reported as incomplete, and you can retry it later.</p>
            </div>
          </Card>
          <Card title="Running on another computer">
            <div className="space-y-3 text-sm text-slate-600 dark:text-slate-300">
              <p>The browser opens on the computer where the dashboard server runs, because that is where the scraper
                runs. The CAPTCHA can only be solved by someone at that computer's screen.</p>
              <p>For that reason the server listens only on this computer (127.0.0.1) by default. If you host it
                elsewhere, someone must have access to that machine's desktop (for example through remote desktop) to
                solve the CAPTCHAs. Everyone signs in, but over plain HTTP passwords cross the network unencrypted: reach
                it through HTTPS or a VPN.</p>
            </div>
          </Card>
            </>
          )}
        </div>
      </TabPanel>
    </>
  )
}
