import { useCallback, useMemo, useState, type MouseEvent } from 'react'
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
  const moveTour = useCallback((k: number) => setTourAt({ file: k }), [])
  const closeTour = useCallback(() => setTourAt(null), [])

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

      {r && r.evidence.length > 0 && (
        <section className="card review">
          <h2>{r.decision === 'revise' ? 'Checked in the code: the first result was not correct' : 'Checked in the code'}</h2>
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

      <HistoryCard report={report} issue={i} />

      {d && d.targets.length > 0 && (
        <section className="card">
          <h2>Imported classes</h2>
          <table className="assess">
            <thead>
              <tr>
                <th>Class</th>
                <th className="num">Imports</th>
                <th>Assessment</th>
                <th>Why</th>
                <th>Change</th>
              </tr>
            </thead>
            <tbody>
              {d.targets.map((t) => {
                const fact = targetByName.get(t.target)
                return (
                  <tr key={t.target}>
                    <td>{fact ? fileLink(fact.file, undefined, t.target) : t.target}</td>
                    <td className="num">{fact ? n(fact.imports) : '–'}</td>
                    <td>
                      <span className={`assess-badge ${t.assessment}`}>{ASSESS[t.assessment]}</span>
                    </td>
                    <td>{t.reason}</td>
                    <td>{t.change}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </section>
      )}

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
            is normal · dark ring = the modules of this problem · hover a line for its numbers
          </p>
        ) : (
          <p className="legend">
            <span className="sw red" /> this problem <span className="sw grey" /> context · arrows point from the importing side ·{' '}
            {view === 'modules'
              ? 'line width = import statements · node size = lines of code'
              : `${i.file_graph.nodes.length} most involved files · click a file to open it`}
          </p>
        )}
        <CouplingGraph view={view} modules={i.module_graph} files={i.file_graph} fileUrl={blob} compare={graphCompare} />
      </section>

      {tourAt && tour[tourAt.file] && (
        <CodeTour report={report} issue={i} at={tourAt.file} line={tourAt.line} blob={blob} onMove={moveTour} onClose={closeTour} />
      )}
    </div>
  )
}
