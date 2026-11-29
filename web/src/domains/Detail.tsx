import { useCallback, useEffect, useMemo, useState, type MouseEvent } from 'react'
import { createPortal } from 'react-dom'
import { ChatPanel, issuePaths, useChat } from './Chat'
import { CodeTour } from './CodeTour'
import { CouplingGraph } from './CouplingGraph'
import { HistoryCard, TrendChip } from './Drift'
import { compareOptions } from './driftUtil'
import { ASSESS, type Direction, type Issue, type Report, type Target, type TargetAssessment } from './types'

const VERDICT: Record<string, string> = { likely_violation: 'Likely violation', unclear: 'Unclear', intended: 'Intended', none: 'Not judged' }
const ASSESS_ORDER: TargetAssessment['assessment'][] = ['easy_to_move', 'needs_refactoring', 'inherent_to_design']
const n = (v: number) => v.toLocaleString()
const base = (p: string) => p.split('/').pop() ?? p

/** Full page for one issue: the detailed analysis and plan, the facts by direction and the graph. */
export function Detail(props: { report: Report; issue: Issue; initialView?: 'modules' | 'files'; onBack: () => void }) {
  const { report, issue: i, onBack } = props
  const [view, setView] = useState<'modules' | 'files'>(props.initialView ?? 'modules')
  const options = useMemo(() => compareOptions(report), [report])
  const [cmpIndex, setCmpIndex] = useState<number | null>(null)
  const compare = useMemo(() => options.find((o) => o.index === cmpIndex) ?? null, [options, cmpIndex])
  const cmpMonth = compare?.month ?? ''
  const graphCompare = useMemo(() => (compare ? { index: compare.index, label: compare.month } : null), [compare])
  const blob = useCallback((p: string, line?: number) => (report.url ? `${report.url}/blob/${report.sha}/${p}${line ? `#L${line}` : ''}` : undefined), [report])
  const d = i.detail
  const r = i.review
  const v = i.verdict ?? 'none'
  const focus: Direction = i.directions.find((x) => x.role === 'back') ?? i.directions[0]
  const targetByName = useMemo(() => {
    const m = new Map<string, { target: Target; from: string; to: string }>()
    for (const x of i.directions) {
      for (const t of x.targets) {
        if (!m.has(t.name)) m.set(t.name, { target: t, from: x.from, to: x.to })
      }
    }
    return m
  }, [i])
  const sortedTargets = useMemo(() => {
    if (!d?.targets.length) return []
    return [...d.targets].sort((a, b) => ASSESS_ORDER.indexOf(a.assessment) - ASSESS_ORDER.indexOf(b.assessment))
  }, [d])
  const targetCounts = useMemo(() => {
    const counts: Record<TargetAssessment['assessment'], number> = { easy_to_move: 0, needs_refactoring: 0, inherent_to_design: 0 }
    for (const t of sortedTargets) counts[t.assessment]++
    return counts
  }, [sortedTargets])
  // the code tour: the files with problem lines, one at a time in a popup
  const tour = i.tour ?? []
  const tourIndex = useMemo(() => new Map((i.tour ?? []).map((f, k) => [f.path, k] as [string, number])), [i])
  const [tourAt, setTourAt] = useState<{ file: number; line?: number } | null>(null)
  const moveTour = useCallback((k: number, line?: number) => setTourAt({ file: k, line }), [])
  const closeTour = useCallback(() => setTourAt(null), [])
  const hasTour = useCallback((p: string) => tourIndex.has(p), [tourIndex])
  const openTour = useCallback(
    (p: string, line?: number) => {
      const k = tourIndex.get(p)
      if (k !== undefined) setTourAt({ file: k, line })
    },
    [tourIndex],
  )
  // the "Ask" chat: one conversation per issue, in a drawer here and in a column of the code tour
  const chat = useChat(report.name, i.id, report.stats.llm?.review?.model ?? report.stats.llm?.model)
  const [askOpen, setAskOpen] = useState(false)
  const paths = useMemo(() => issuePaths(i), [i])
  useEffect(() => {
    if (!askOpen || tourAt) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setAskOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [askOpen, tourAt])

  const fileLink = (p: string, line?: number, label?: string) => {
    const k = tourIndex.get(p)
    // a plain click shows a file of the tour in the popup; Ctrl/⌘-click (or the middle button) opens it on GitHub
    const show = (e: MouseEvent) => {
      if (k === undefined || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
      e.preventDefault()
      setTourAt({ file: k, line })
    }
    return (
      <a href={blob(p, line)} target="_blank" rel="noreferrer" title={k === undefined ? p : `${p}\nClick: show it in the code tour · Ctrl/⌘-click: open it on GitHub`} onClick={show}>
        {label ?? base(p)}
      </a>
    )
  }

  return (
    <div className="detail">
      <button className="back" onClick={onBack}>
        ← All issues in {report.name}
      </button>
      <h1>
        <span className="rank">{i.rank}</span> {i.title}
      </h1>
      <div className="tags">
        <span className={`badge ${v}`}>{VERDICT[v]}</span>
        <span className="kind">{i.kind === 'scattered' ? i.modules.join(' · ') : i.modules.join(' → ')}</span>
        {r && r.decision !== 'unverified' && <span className="badge checked">✓ Checked in code</span>}
        <TrendChip d={i.drift} />
      </div>
      <p className="facts-line">{i.summary}</p>
      {tour.length > 0 && (
        <button className="tour-btn" onClick={() => setTourAt({ file: 0 })}>
          Step through the code · {tour.length} {tour.length === 1 ? 'file' : 'files'}
        </button>
      )}
      <button className="ask-btn" onClick={() => setAskOpen(true)} aria-expanded={askOpen}>
        Ask about this issue{chat.messages.length > 0 ? ` · ${chat.messages.filter((m) => m.role === 'user').length}` : ''}
      </button>

      {d ? (
        <>
          <section className="card analysis">
            <h2>The problem</h2>
            <p>{d.summary}</p>
            <p>
              <b>Expected direction.</b> {d.expected_direction}
            </p>
            <p>
              <b>Benefit.</b> {d.worth_it}
            </p>
          </section>

          <section className="card plan">
            <h2>Plan</h2>
            {d.start_with && (
              <p>
                <b>Start with</b> {fileLink(d.start_with, undefined, d.start_with)}
              </p>
            )}
            <ol>
              {d.steps.map((s, k) => (
                <li key={k}>{s}</li>
              ))}
            </ol>
            <p>
              <b>The work is complete when</b> {d.done_when}
            </p>
            {d.caveats && <p className="caveat">{d.caveats}</p>}
          </section>
        </>
      ) : (
        <section className="card analysis">
          {i.explanation && <p>{i.explanation}</p>}
          {i.suggested_fix && (
            <p className="fix">
              <b>Suggested fix:</b> {i.suggested_fix}
            </p>
          )}
        </section>
      )}

      {r && r.evidence.length > 0 && (
        <section className="card review">
          <h2>Checked in the code</h2>
          <p>{r.reason}</p>
          <ul className="evidence">
            {r.evidence.map((e) => (
              <li key={e.file + e.line}>
                {fileLink(e.file, e.line, `${base(e.file)}:${e.line}`)}
                <code>{e.quote}</code>
                <span className="muted">{e.shows}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {sortedTargets.length > 0 && (
        <section className="card targets">
          <div className="card-head">
            <h2>What to change vs. keep</h2>
            <div className="triage-counts">
              {ASSESS_ORDER.filter((k) => targetCounts[k] > 0).map((k) => (
                <span key={k} className={`assess-badge ${k}`}>
                  {targetCounts[k]} {ASSESS[k]}
                </span>
              ))}
            </div>
          </div>
          <p className="muted">
            Each dependency pulled across this module boundary — why it is imported and whether to move, refactor, or leave it alone.
          </p>
          <ul className="triage-list">
            {sortedTargets.map((t) => {
              const info = targetByName.get(t.target)
              const fact = info?.target
              return (
                <li key={t.target} className={`triage-item ${t.assessment}`}>
                  <div className="triage-head">
                    <span className="triage-name">{fact ? fileLink(fact.file, undefined, t.target) : t.target}</span>
                    <span className={`assess-badge ${t.assessment}`}>{ASSESS[t.assessment]}</span>
                    {info && fact && (
                      <span className="triage-meta">
                        {info.from} → {info.to} · {n(fact.imports)} {fact.imports === 1 ? 'import' : 'imports'}
                      </span>
                    )}
                  </div>
                  <p className="triage-why">{t.reason}</p>
                  <p className="triage-action">
                    <b>What to do:</b> {t.change}
                  </p>
                </li>
              )
            })}
          </ul>
        </section>
      )}

      <section className="card">
        <div className="card-head">
          <h2>Coupling graph</h2>
          {view === 'modules' && options.length > 0 && (
            <select
              className="cmp"
              aria-label="Compare the graph with an older month"
              value={cmpIndex ?? ''}
              onChange={(e) => setCmpIndex(e.target.value === '' ? null : Number(e.target.value))}
            >
              <option value="">Now</option>
              {options.map((o) => (
                <option key={o.index} value={o.index}>
                  Change since {o.label}
                </option>
              ))}
            </select>
          )}
          <div className="seg">
            <button className={view === 'modules' ? 'on' : ''} onClick={() => setView('modules')}>
              Modules
            </button>
            <button className={view === 'files' ? 'on' : ''} onClick={() => setView('files')}>
              Files
            </button>
          </div>
        </div>
        {view === 'modules' && compare ? (
          <p className="legend plain">
            Lines against the main direction of their module pair, and this problem: <span className="sw more" /> more imports than in{' '}
            {cmpMonth} <span className="sw less" /> fewer (dashed: none left) · <span className="sw grey" /> main direction, growth there
            is normal · dark ring = the modules of this problem · click a node for its dependencies
          </p>
        ) : (
          <p className="legend">
            <span className="sw red" /> this problem <span className="sw grey" /> context · arrows point from the importing side ·{' '}
            {view === 'modules'
              ? 'line width = import statements · node size = lines of code · click a node for its dependencies'
              : `${i.file_graph.nodes.length} most involved files · click a file for its dependencies`}
          </p>
        )}
        <CouplingGraph
          view={view}
          modules={i.module_graph}
          files={i.file_graph}
          directions={i.directions}
          issueFiles={i.files}
          fileUrl={blob}
          hasTour={hasTour}
          onOpenTour={openTour}
          compare={graphCompare}
        />
      </section>

      <HistoryCard report={report} issue={i} />

      <section className="card">
        <h2>Imports by direction</h2>
        <table>
          <thead>
            <tr>
              <th>Direction</th>
              <th></th>
              <th className="num">Import statements</th>
              <th className="num">Importing files</th>
              <th className="num">Imported files</th>
              <th className="num">Into non-API files</th>
            </tr>
          </thead>
          <tbody>
            {i.directions.map((x) => (
              <tr key={x.from + x.to} className={x === focus ? 'focus' : ''}>
                <td>
                  {x.from} → {x.to}
                </td>
                <td className="role">{x.role === 'back' ? 'against the main direction' : x.role === 'main' ? 'main direction (expected)' : ''}</td>
                <td className="num">{n(x.imports)}</td>
                <td className="num">{n(x.source_files)}</td>
                <td className="num">{n(x.target_files)}</td>
                <td className="num">{n(x.into_internal_files)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {tourAt && tour[tourAt.file] && (
        <CodeTour
          report={report}
          issue={i}
          at={tourAt.file}
          line={tourAt.line}
          blob={blob}
          onMove={moveTour}
          onClose={closeTour}
          chat={chat}
          askOpen={askOpen}
          onAsk={setAskOpen}
        />
      )}

      {askOpen && !tourAt &&
        createPortal(
          <aside className="chat-drawer">
            <ChatPanel chat={chat} fileLink={fileLink} paths={paths} onClose={() => setAskOpen(false)} />
          </aside>,
          document.body,
        )}
    </div>
  )
}
