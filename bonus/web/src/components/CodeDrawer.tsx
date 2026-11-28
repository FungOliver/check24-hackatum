import { useEffect, useRef, useState } from 'react'
import { createHighlighter, type Highlighter } from 'shiki'
import { loadSource } from '../data'
import type { CodeRef, DriftMeta } from '../types'

let highlighter: Promise<Highlighter> | null = null
const getHighlighter = () =>
  (highlighter ??= createHighlighter({ themes: ['github-light'], langs: ['java', 'typescript'] }))

export function CodeDrawer({
  dir,
  meta,
  code,
  onClose,
}: {
  dir: string
  meta: DriftMeta
  code: CodeRef
  onClose: () => void
}) {
  const [html, setHtml] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  const bodyRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  }, [onClose])

  useEffect(() => {
    let cancelled = false
    setHtml(null)
    setMissing(false)
    ;(async () => {
      const src = await loadSource(dir, code.snapshot, code.file)
      if (cancelled) return
      if (src === null) {
        setMissing(true)
        return
      }
      const hl = await getHighlighter()
      const lang = code.file.endsWith('.java') ? 'java' : 'typescript'
      const out = hl.codeToHtml(src, {
        lang,
        theme: 'github-light',
        transformers: [
          {
            line(node, line) {
              node.properties['data-line'] = line
              if (line >= code.start && line <= code.end) this.addClassToHast(node, 'hl')
            },
          },
        ],
      })
      if (!cancelled) setHtml(out)
    })()
    return () => {
      cancelled = true
    }
  }, [dir, code])

  useEffect(() => {
    const first = bodyRef.current?.querySelector('.line.hl')
    first?.scrollIntoView({ block: 'center' })
  }, [html])

  const snapMeta = code.snapshot === 'before' ? meta.before : meta.after

  return (
    <div className="sheet-backdrop" onClick={onClose} data-testid="code-drawer">
      <div className="code-sheet" onClick={(e) => e.stopPropagation()}>
        <div className="sheet-head">
          <span className={`snap-tag ${code.snapshot}`}>
            {code.snapshot === 'before' ? `Before · ${snapMeta.commit_date}` : `After · ${snapMeta.commit_date}`}
          </span>
          <span className="mono small" style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={code.file}>
            {code.file} <span className="muted">· L{code.start}–{code.end}</span>
          </span>
          {code.note && (
            <span className="small muted" style={{ maxWidth: '30%', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {code.note}
            </span>
          )}
          <a href={code.url} target="_blank" rel="noreferrer" className="small">
            GitHub ↗
          </a>
          <button className="sheet-close" onClick={onClose} aria-label="Close code sheet">
            ×
          </button>
        </div>
        <div className="sheet-body" ref={bodyRef}>
          {missing && (
            <p className="muted" style={{ padding: 24 }}>
              Source file not bundled for this snapshot.{' '}
              <a href={code.url} target="_blank" rel="noreferrer">
                View on GitHub ↗
              </a>
            </p>
          )}
          {!missing && !html && (
            <p className="muted" style={{ padding: 24 }}>
              Loading source…
            </p>
          )}
          {html && <div className="code" dangerouslySetInnerHTML={{ __html: html }} />}
        </div>
      </div>
    </div>
  )
}
