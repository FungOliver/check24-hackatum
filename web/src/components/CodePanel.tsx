import { useEffect, useRef, useState } from 'react'
import { createHighlighter, type Highlighter } from 'shiki'
import { loadSource } from '../data'
import type { CodeRef, Meta } from '../types'

let highlighter: Promise<Highlighter> | null = null
const getHighlighter = () =>
  (highlighter ??= createHighlighter({ themes: ['github-light'], langs: ['java', 'typescript'] }))

export function githubUrl(meta: Meta, ref: CodeRef): string {
  return ref.url || `${meta.url}/blob/${meta.sha}/${ref.file}#L${ref.start}-L${ref.end}`
}

export function CodePanel({ dir, meta, code, onClose }: { dir: string; meta: Meta; code: CodeRef; onClose: () => void }) {
  const [html, setHtml] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  const body = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let cancelled = false
    setHtml(null)
    setMissing(false)
    ;(async () => {
      const src = await loadSource(dir, code.file)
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
    const first = body.current?.querySelector('.line.hl')
    first?.scrollIntoView({ block: 'center' })
  }, [html])

  return (
    <div className="code-drawer" data-testid="code-panel">
      <div className="code-head">
        <span className="code-path" title={code.file}>
          {code.file} <span className="muted">· lines {code.start}–{code.end}</span>
        </span>
        {code.note && <span className="code-note">{code.note}</span>}
        <a href={githubUrl(meta, code)} target="_blank" rel="noreferrer">
          GitHub ↗
        </a>
        <button className="close" onClick={onClose} aria-label="Close code panel">
          ×
        </button>
      </div>
      <div className="code-body" ref={body}>
        {missing && (
          <p className="muted pad">
            This file is not bundled with the report. <a href={githubUrl(meta, code)}>Open it on GitHub</a> at the
            analysed commit.
          </p>
        )}
        {!missing && !html && <p className="muted pad">Loading…</p>}
        {html && <div className="code" dangerouslySetInnerHTML={{ __html: html }} />}
      </div>
    </div>
  )
}
