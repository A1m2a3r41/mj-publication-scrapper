import { ArrowDownToLine, Check, Copy, Download, Maximize2, Minimize2, WrapText, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { copyText } from '../lib/clipboard'
import { num } from '../lib/format'
import { Button, cx } from './ui'

/** The job's whole console output. Long lines wrap; the view follows new lines unless you scroll up to read.
 * "Show all" lets the panel grow to the full length of the log instead of scrolling inside it. */
export function LogViewer({ lines, className, downloadHref }: {
  lines: string[]; className?: string
  /** the complete log file: Copy copies it, Download saves it */
  downloadHref?: string
}) {
  const ref = useRef<HTMLPreElement>(null)
  const [follow, setFollow] = useState(true)
  const [wrap, setWrap] = useState(true)
  const [expanded, setExpanded] = useState(false)
  const [copied, setCopied] = useState<'ok' | 'failed' | null>(null)
  useEffect(() => {
    if (follow && !expanded && ref.current) ref.current.scrollTop = ref.current.scrollHeight
  }, [lines, follow, expanded, wrap])
  useEffect(() => {
    if (!copied) return
    const t = window.setTimeout(() => setCopied(null), copied === 'ok' ? 2000 : 6000)
    return () => window.clearTimeout(t)
  }, [copied])
  const onScroll = () => {
    const el = ref.current
    if (el && !expanded) setFollow(el.scrollHeight - el.scrollTop - el.clientHeight < 40)
  }
  const copy = async () => {
    let text = lines.join('\n')
    if (downloadHref) {
      try {
        const res = await fetch(downloadHref, { credentials: 'same-origin' })
        if (res.ok) text = await res.text()
      } catch { /* copy what is shown */ }
    }
    const ok = await copyText(text)
    setCopied(ok ? 'ok' : 'failed')
    if (!ok && ref.current) {  // last resort: select the text so Ctrl+C copies it
      ref.current.focus()
      window.getSelection()?.selectAllChildren(ref.current)
    }
  }
  return (
    <div className={cx('overflow-hidden rounded-lg border border-slate-800 bg-slate-950', className)}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-3 py-2">
        <span className="text-xs text-slate-400" role="status">
          {num(lines.length)} line{lines.length === 1 ? '' : 's'}{!follow && !expanded && ' · paused while you read'}
        </span>
        <div className="flex flex-wrap items-center gap-2">
          {!follow && !expanded && (
            <Button size="sm" icon={<ArrowDownToLine className="size-3.5" />} onClick={() => setFollow(true)}>Follow</Button>
          )}
          <Button size="sm" aria-pressed={wrap} onClick={() => setWrap((w) => !w)}
            icon={<WrapText className="size-3.5" />}>{wrap ? 'Wrap: on' : 'Wrap: off'}</Button>
          <Button size="sm" aria-pressed={expanded} onClick={() => setExpanded((e) => !e)}
            icon={expanded ? <Minimize2 className="size-3.5" /> : <Maximize2 className="size-3.5" />}>
            {expanded ? 'Shorter view' : 'Show all'}
          </Button>
          <Button size="sm" disabled={!lines.length} onClick={copy} aria-label="Copy the whole log"
            icon={copied === 'ok' ? <Check className="size-3.5 text-emerald-600" /> : copied === 'failed'
              ? <X className="size-3.5 text-red-600" /> : <Copy className="size-3.5" />}>
            {copied === 'ok' ? 'Copied' : copied === 'failed' ? 'Press Ctrl+C' : 'Copy'}
          </Button>
          {downloadHref && (
            <a href={downloadHref} download
              className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 shadow-xs hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800">
              <Download className="size-3.5" aria-hidden />Download
            </a>
          )}
        </div>
      </div>
      <pre ref={ref} onScroll={onScroll} tabIndex={0} aria-label="Console output"
        className={cx('p-4 font-mono text-xs leading-relaxed text-slate-300',
          expanded ? 'overflow-x-auto' : 'h-[28rem] overflow-auto',
          wrap ? 'whitespace-pre-wrap [overflow-wrap:anywhere]' : 'whitespace-pre')}>
        {lines.length ? lines.map((l, i) => (
          <div key={i} className={cx(
            l.startsWith('[dashboard]') && 'text-sky-300',
            l.startsWith('[translate]') && 'text-violet-300',
            /WARNING|failed|Traceback|Error|not clickable/.test(l) && 'text-amber-300',
            l.startsWith('>>>') && 'font-semibold text-amber-200',
            /^=== Window/.test(l) && 'mt-2 font-semibold text-white')}>{l || ' '}</div>
        )) : <span className="text-slate-500">No output yet.</span>}
      </pre>
      <p className="sr-only" role="status" aria-live="polite">
        {copied === 'ok' ? 'The whole log was copied.' : copied === 'failed' ? 'Copying failed: the text is selected, press Ctrl+C.' : ''}
      </p>
    </div>
  )
}
