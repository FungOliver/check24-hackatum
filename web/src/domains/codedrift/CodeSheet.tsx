import { useEffect, useRef, useState } from 'react'
import { day, loadSource } from './data'
import type { CodeRef, DriftMeta } from './types'

/** Slide-over with the cited lines of a file as of one snapshot (the files the comparison bundled), else a GitHub link. */
export function CodeSheet(props: { repo: string; meta: DriftMeta; code: CodeRef; onClose: () => void }) {
  const { repo, meta, code, onClose } = props
  const [lines, setLines] = useState<string[] | null>(null)
  const [missing, setMissing] = useState(false)
  const body = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  }, [onClose])

  // a new file opens a new sheet (key in CodeDrift), so the state starts empty
  useEffect(() => {
    let live = true
    loadSource(repo, code.snapshot, code.file, meta.cutoff, meta.llm?.model).then((src) => {
      if (!live) return
      if (src === null) setMissing(true)
      else setLines(src.replace(/\n$/, '').split('\n'))
    })
    return () => {
      live = false
    }
  }, [repo, code, meta.cutoff, meta.llm?.model])

  useEffect(() => {
    body.current?.querySelector('.hl')?.scrollIntoView({ block: 'center' })
  }, [lines])

  const snap = code.snapshot === 'before' ? meta.before : meta.after
  const marked = code.end > code.start || code.start > 1

  return (
    <div className="cd-backdrop" onClick={onClose}>
      <aside className="cd-sheet" onClick={(e) => e.stopPropagation()} aria-label={`Code of ${code.file}`}>
        <header className="cd-sheet-head">
          <div className="cd-sheet-title">
            <span className={`cd-snap ${code.snapshot}`}>{code.snapshot === 'before' ? `Before · ${day(snap.commit_date)}` : `Now · ${day(snap.commit_date)}`}</span>
            <strong title={code.file}>{code.file}</strong>
            {code.note && <span className="muted">{code.note}</span>}
          </div>
          <a className="cd-gh" href={code.url} target="_blank" rel="noreferrer">
            GitHub ↗
          </a>
          <button className="cd-close" onClick={onClose} aria-label="Close">
            ×
          </button>
        </header>
        <div className="cd-sheet-body" ref={body}>
          {missing && (
            <p className="empty">
              This file is not stored with the comparison.{' '}
              <a href={code.url} target="_blank" rel="noreferrer">
                Open it on GitHub ↗
              </a>
            </p>
          )}
          {!missing && !lines && <p className="muted cd-pad">Loading the file…</p>}
          {lines && (
            <pre className="cd-code">
              {lines.map((l, k) => {
                const n = k + 1
                return (
                  <span key={n} className={marked && n >= code.start && n <= code.end ? 'hl' : undefined}>
                    <i>{n}</i>
                    {l || ' '}
                    {'\n'}
                  </span>
                )
              })}
            </pre>
          )}
        </div>
      </aside>
    </div>
  )
}
