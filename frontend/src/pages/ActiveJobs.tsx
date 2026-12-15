import { Activity, PlusCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAppEvents } from '../components/Layout'
import { Button, Card, Empty, PageHeader } from '../components/ui'
import { JobMonitor } from './JobMonitor'

export function ActiveJobs() {
  const events = useAppEvents()
  const active = events.stats?.active_job_id
  // keep showing a job that finishes while this page is open, so its outcome stays visible
  const [id, setId] = useState(active)
  useEffect(() => { if (active) setId(active) }, [active])
  return (
    <>
      <PageHeader title="Active Jobs"
        description="One job runs at a time, because each search window needs you at the browser for the CAPTCHA." />
      {id ? <JobMonitor id={id} embedded key={id} /> : (
        <Card>
          <Empty icon={<Activity className="size-5" />} title={events.stats ? 'No job is running' : 'Loading…'}
            action={<div className="flex gap-2">
              <Link to="/new"><Button variant="primary" icon={<PlusCircle className="size-4" />}>New Scraping Job</Button></Link>
              <Link to="/history"><Button>Scraping History</Button></Link>
            </div>}>
            Start a new job, or open a finished one from the history to see its results.
          </Empty>
        </Card>
      )}
    </>
  )
}
