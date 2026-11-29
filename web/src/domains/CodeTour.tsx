import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { ChatPanel, issuePaths, type ChatState } from './Chat'
import { ASSESS, type Issue, type Report, type TourMark, type TourNote } from './types'
import './tour.css'

const BY: Record<TourNote['by'], string> = { model: 'Model comment', review: 'Checked in code', plan: 'Plan' }
const base = (p: string) => p.split('/').pop() ?? p

/** The file at the analysed commit on raw.githubusercontent.com, or null if the repository is not on GitHub. */
function rawUrl(report: Report, path: string): string | null {
  const m = /^https?:\/\/github\.com\/([^/]+)\/([^/]+?)(?:\.git)?\/?$/.exec(report.url ?? '')
  return m && report.sha ? `https://raw.githubusercontent.com/${m[1]}/${m[2]}/${report.sha}/${path.split('/').map(encodeURIComponent).join('/')}` : null
}

// Each file loads once per visit of the page. `result` lets a file that is already loaded show at once.
const requests = new Map<string, Promise<string[]>>()
const result = new Map<string, string[] | 'failed'>()

function load(url: string): Promise<string[]> {
  let p = requests.get(url)
  if (!p) {
    p = fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.text()
      })
      .then((text) => {
        // split on newlines only, as GitHub and the analysis count lines
        const lines = text.split('\n').map((l) => (l.endsWith('\r') ? l.slice(0, -1) : l))
        if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop()
        result.set(url, lines)
        return lines
      })
    p.catch(() => {
      result.set(url, 'failed')
      requests.delete(url) // try again when the file is opened again
    })
    requests.set(url, p)
  }
  return p
}

type FileState = { state: 'ok'; lines: string[] } | { state: 'loading' | 'failed' | 'unavailable' }

function useFile(url: string | null): FileState {
  const [, rerender] = useState(0)
  useEffect(() => {
    if (!url || Array.isArray(result.get(url))) return
    let live = true
    const update = () => {
      if (live) rerender((t) => t + 1)
    }
    load(url).then(update, update)
    return () => {
      live = false
    }
  }, [url])
  if (!url) return { state: 'unavailable' }
  const r = result.get(url)
  if (Array.isArray(r)) return { state: 'ok', lines: r }
  return r === 'failed' && !requests.has(url) ? { state: 'failed' } : { state: 'loading' }
}

function byLine<T extends { line: number }>(xs: T[]): Map<number, T[]> {
  const out = new Map<number, T[]>()
  for (const x of [...xs].sort((a, b) => a.line - b.line)) out.set(x.line, [...(out.get(x.line) ?? []), x])
  return out
}

/** Red for the problem imports and their uses, blue for a line the reviewer quoted, green for where the plan starts. */
const tint = (ms: TourMark[]) =>
  ms.some((m) => m.kind === 'import' || m.kind === 'use') ? 'hot' : ms.some((m) => m.kind === 'evidence') ? 'quoted' : 'start'

function Note({ note }: { note: TourNote }) {
  return (
    <div className={`tnote ${note.by}`}>
      <div className="tnote-head">
        <span className="tby">{BY[note.by]}</span>
        {note.target && <code>{note.target}</code>}
        {note.assessment && <span className={`assess-badge ${note.assessment}`}>{ASSESS[note.assessment]}</span>}
      </div>
      <p>{note.text}</p>
    </div>
  )
}

/** The step-through popup of an issue: one file at a time, loaded whole from GitHub at the analysed commit, with the
 *  problem lines highlighted and the comments under them. ←/→ change the file, Esc closes. */
export function CodeTour(props: {
  report: Report
  issue: Issue
  at: number
  line?: number
  onMove: (k: number, line?: number) => void
  onClose: () => void
  blob: (path: string, line?: number) => string | undefined
  /** the "Ask" chat of the issue, shown as a third column when `askOpen` */
  chat?: ChatState
  askOpen?: boolean
  onAsk?: (open: boolean) => void
}) {
  const { report, issue, at, onMove, onClose, blob, chat, askOpen, onAsk } = props
  const tour = issue.tour ?? []
  const f = tour[at]
  const file = useFile(f ? rawUrl(report, f.path) : null)
  const code = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLElement>(null)
  const marks = useMemo(() => byLine(f?.marks ?? []), [f])
  const paths = useMemo(() => issuePaths(issue), [issue])
  const notes = useMemo(() => byLine(f?.notes ?? []), [f])
  const jump = notes.size ? [...notes.keys()] : [...marks.keys()]
  const target = props.line ?? jump[0]

  const scrollTo = (n: number | undefined, smooth = false) => {
    const box = code.current
    const row = n ? box?.querySelector<HTMLElement>(`[data-line="${n}"]`) : null
    // a third from the top, so that the comments under the line are in view too
    box?.scrollTo({ top: row ? Math.max(0, row.offsetTop - box.clientHeight / 3) : 0, behavior: smooth ? 'smooth' : 'auto' })
  }

  // While the popup is open, the code has the focus (so that ↑/↓ and Page Down scroll it) and the page does not
  // scroll. On close, the focus goes back to the opener.
  // The lock is on <html> and <body>: only both stop a page that is wider than a phone screen (e.g. a wide table)
  // from making the popup wider than the screen.
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const locked = [document.documentElement, document.body]
    const before = locked.map((el) => el.style.overflow)
    for (const el of locked) el.style.overflow = 'hidden'
    code.current?.focus({ preventScroll: true })
    return () => {
      locked.forEach((el, k) => (el.style.overflow = before[k]))
      opener?.focus()
    }
  }, [])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.altKey || e.ctrlKey || e.metaKey) return
      // keys typed into the chat box are not tour keys (Esc there still closes the tour)
      const typing = e.target instanceof HTMLElement && e.target.closest('textarea, input')
      if (typing && e.key !== 'Escape') return
      if (e.key === 'Escape') onClose()
      else if (e.key === 'ArrowRight' && at < tour.length - 1) onMove(at + 1)
      else if (e.key === 'ArrowLeft' && at > 0) onMove(at - 1)
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [at, tour.length, onMove, onClose])

  // Show the target line when the file opens, and again when the whole file has loaded.
  useLayoutEffect(() => {
    scrollTo(target)
    list.current?.querySelector('.on')?.scrollIntoView({ block: 'nearest' })
  }, [at, target, file.state])

  // Load the next file while this one is read.
  const nextPath = tour[at + 1]?.path
  useEffect(() => {
    const url = nextPath && file.state !== 'loading' ? rawUrl(report, nextPath) : null
    if (url) load(url).catch(() => {})
  }, [nextPath, report, file.state])

  if (!f) return null
  const gh = blob(f.path, target)

  // a path:line in a chat answer: a file of the tour opens here, any other file on GitHub
  const chatLink = (path: string, line?: number, label?: string) => {
    const k = tour.findIndex((x) => x.path === path)
    return (
      <a
        href={blob(path, line)}
        target="_blank"
        rel="noreferrer"
        title={k < 0 ? `${path} (GitHub)` : path}
        onClick={(e) => {
          if (k < 0 || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
          e.preventDefault()
          if (k === at) scrollTo(line, true)
          else onMove(k, line)
        }}
      >
        {label ?? base(path)}
      </a>
    )
  }

  const row = (n: number, text: string) => {
    const ms = marks.get(n)
    return (
      <Fragment key={n}>
        <div className={ms ? `tl ${tint(ms)}` : 'tl'} data-line={n}>
          <span className="tno">{n}</span>
          <span className="ttx">{text || ' '}</span>
        </div>
        {notes.get(n)?.map((x, k) => <Note key={k} note={x} />)}
      </Fragment>
    )
  }
  let body: ReactNode[]
  if (file.state === 'ok') {
    body = file.lines.map((t, k) => row(k + 1, t))
  } else {
    // only the highlighted lines (their text is in the report), with a mark for the lines between
    body = []
    let prev = 0
    for (const [n, ms] of marks) {
      if (n > prev + 1) body.push(<div key={`gap-${n}`} className="tgap">⋯</div>)
      body.push(row(n, ms[0].text))
      prev = n
    }
  }
  const status = {
    ok: '',
    loading: 'Loading the whole file from GitHub…',
    failed: 'The whole file could not be loaded from GitHub. Only the highlighted lines are shown.',
    unavailable: 'Only the highlighted lines are shown, because the repository is not on GitHub.',
  }[file.state]

  return createPortal(
    <div
      className="tour-back"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="tour" role="dialog" aria-modal="true" aria-labelledby="tour-path">
        <header className="tour-head">
          <div className="tour-title">
            <p className="tour-issue">
              <span className="rank">{issue.rank}</span> {issue.title}
            </p>
            <h2 id="tour-path">{f.path}</h2>
            <div className="tour-meta">
              {f.module && <span className="kind">{f.module}</span>}
              {f.start && <span className="badge start">Start here</span>}
              {f.checked && <span className="badge checked">✓ Checked in code</span>}
              {jump.length > 0 && (
                <span className="tour-lines">
                  {jump.map((n) => (
                    <button key={n} title={`Show line ${n}`} onClick={() => scrollTo(n, true)}>
                      L{n}
                    </button>
                  ))}
                </span>
              )}
            </div>
          </div>
          <div className="tour-actions">
            {chat && onAsk && (
              <button className={askOpen ? 'tour-ask on' : 'tour-ask'} aria-pressed={!!askOpen} onClick={() => onAsk(!askOpen)}>
                Ask
              </button>
            )}
            {gh && (
              <a className="tour-gh" href={gh} target="_blank" rel="noreferrer">
                GitHub ↗
              </a>
            )}
            <button className="tour-x" aria-label="Close" onClick={onClose}>
              ×
            </button>
          </div>
        </header>
        <div className={chat && askOpen ? 'tour-main ask' : 'tour-main'}>
          <nav className="tour-files" aria-label="Files of this problem" ref={list}>
            {tour.map((x, k) => (
              <button key={x.path} className={k === at ? 'on' : ''} aria-current={k === at ? 'true' : undefined} title={x.path} onClick={() => onMove(k)}>
                <span className="tf-name">{base(x.path)}</span>
                <span className="tf-meta">{[x.module, x.start ? 'start here' : ''].filter(Boolean).join(' · ')}</span>
                {x.notes.length > 0 && <span className="tf-count">{x.notes.length}</span>}
              </button>
            ))}
          </nav>
          <div className="tour-code" ref={code} tabIndex={-1}>
            {status && (
              <p className="tstatus">
                {status}{' '}
                {file.state === 'failed' && gh && (
                  <a href={gh} target="_blank" rel="noreferrer">
                    Open on GitHub ↗
                  </a>
                )}
              </p>
            )}
            {body}
          </div>
          {chat && askOpen && (
            <ChatPanel
              chat={chat}
              fileLink={chatLink}
              paths={paths}
              context={{ file: f.path, line: target }}
              hint="The assistant knows this issue and the file you are looking at, and can read the rest of the code."
            />
          )}
        </div>
        <footer className="tour-foot">
          <button disabled={at === 0} onClick={() => onMove(at - 1)}>
            ← Previous
          </button>
          <span>
            File {at + 1} of {tour.length}
            <span className="tour-keys"> · ← → change the file · Esc closes</span>
          </span>
          <button disabled={at === tour.length - 1} onClick={() => onMove(at + 1)}>
            Next →
          </button>
        </footer>
      </div>
    </div>,
    document.body,
  )
}
