/** Where to go after signing in: the page asked for, if it is a path on this site (never another site). */
export function safeNext(search: string): string {
  const next = new URLSearchParams(search).get('next')
  if (next && next.startsWith('/') && !next.startsWith('//') && !next.startsWith('/\\') && !next.startsWith('/login')) return next
  return '/'
}

/** The sign-in address that returns to `path` afterwards. */
export const loginUrl = (path: string) => (path && path !== '/' ? `/login?next=${encodeURIComponent(path)}` : '/login')
