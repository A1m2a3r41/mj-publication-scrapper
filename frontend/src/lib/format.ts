const nf = new Intl.NumberFormat('en-GB')

export const num = (n: number | null | undefined) => (n == null ? '–' : nf.format(n))

export function duration(seconds: number | null | undefined): string {
  if (seconds == null || !isFinite(seconds)) return '–'
  const s = Math.max(0, Math.round(seconds))
  if (s < 60) return `${s} s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m} min ${s % 60 ? `${s % 60} s` : ''}`.trim()
  const h = Math.floor(m / 60)
  return `${h} h ${m % 60} min`
}

export function roughDuration(seconds: number | null | undefined): string {
  if (seconds == null) return '–'
  if (seconds < 90) return 'about a minute'
  const m = Math.round(seconds / 60)
  if (m < 60) return `about ${m} min`
  const h = seconds / 3600
  return `about ${h < 10 ? h.toFixed(1).replace(/\.0$/, '') : Math.round(h)} h`
}

const longDate = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
const shortDate = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
const dateTime = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
})

function parse(s: string): Date {
  const dmy = /^(\d{2})[/-](\d{2})[/-](\d{4})$/.exec(s) // the scraper's own DD/MM/YYYY
  if (dmy) return new Date(`${dmy[3]}-${dmy[2]}-${dmy[1]}T00:00:00`)
  return new Date(/^\d{4}-\d{2}-\d{2}$/.test(s) ? `${s}T00:00:00` : s)
}

/** Formats a date; a value that is not a date is shown as it is rather than breaking the page. */
const safe = (fmt: Intl.DateTimeFormat) => (s?: string | null) => {
  if (!s) return '–'
  const d = parse(s)
  return isNaN(d.getTime()) ? s : fmt.format(d)
}

export const dateLong = safe(longDate)
export const dateShort = safe(shortDate)
export const when = safe(dateTime)

export function range(from?: string | null, to?: string | null): string {
  if (!from || !to) return '–'
  if (from === to) return dateLong(from)
  const a = parse(from), b = parse(to)
  if (a.getFullYear() === b.getFullYear()) {
    const left = new Intl.DateTimeFormat('en-GB', a.getMonth() === b.getMonth()
      ? { day: 'numeric' } : { day: 'numeric', month: 'long' }).format(a)
    return `${left} – ${longDate.format(b)}`
  }
  return `${longDate.format(a)} – ${longDate.format(b)}`
}

export const FIELD_LABELS: Record<string, string> = {
  publication_date: 'Publication date',
  publication_type: 'Publication type',
  nif_nipc: 'NIF/NIPC',
  entity_name: 'Entity',
  company_name: 'Company name',
  legal_nature: 'Legal nature',
  registered_office: 'Registered office',
  registration_number: 'Registration no.',
  capital: 'Capital',
  publication_content: 'Publication content',
  publication_reference: 'Publication reference',
  district: 'District',
  municipality: 'Municipality',
  parish: 'Parish',
  publication_type_en: 'Publication type (EN)',
  publication_content_en: 'Publication content (EN)',
}
export const label = (field: string) =>
  FIELD_LABELS[field] ?? field.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())
