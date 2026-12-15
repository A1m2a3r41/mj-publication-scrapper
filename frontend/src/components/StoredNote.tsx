import { Database, HardDrive } from 'lucide-react'
import type { ReactNode } from 'react'
import type { RecordsSummary } from '../lib/api'
import { dateShort, num, when } from '../lib/format'

/** What has already been extracted and stored, in one sentence or two. */
export function StoredNote({ summary, action }: { summary: RecordsSummary | null; action?: ReactNode }) {
  if (!summary) return null
  const db = summary.source === 'database'
  const Icon = db ? Database : HardDrive
  return (
    <section aria-label="Stored records"
      className="mb-4 flex flex-wrap items-start gap-4 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-950 dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-100">
      <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-blue-600 text-white"><Icon className="size-4.5" aria-hidden /></span>
      <div className="min-w-0 flex-1">
        {summary.total > 0 ? (
          <>
            <p className="font-semibold">
              {num(summary.total)} unique publication{summary.total === 1 ? '' : 's'} already extracted
              {db ? ' and stored in the database' : ' (in the job files)'}
            </p>
            <p className="mt-0.5 text-blue-900/80 dark:text-blue-200/80">
              {summary.date_min && <>Published {dateShort(summary.date_min)} – {dateShort(summary.date_max)} · </>}
              from {num(summary.jobs)} job{summary.jobs === 1 ? '' : 's'}
              {summary.last_stored_at && <> · last added {when(summary.last_stored_at)}</>}
              {db && !!summary.with_english && <> · {num(summary.with_english)} with an English copy</>}.
              {db && ' A publication found again by a later job is not stored twice; in that job’s list it is marked “Stored earlier”.'}
            </p>
          </>
        ) : (
          <>
            <p className="font-semibold">{db ? 'The database holds no records yet' : 'No records yet'}</p>
            <p className="mt-0.5 text-blue-900/80 dark:text-blue-200/80">
              {summary.cleared_at ? <>Every extracted record was cleared on {when(summary.cleared_at)}. </> : null}
              Records appear here once a job has collected them.
            </p>
          </>
        )}
      </div>
      {action}
    </section>
  )
}
