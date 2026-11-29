import { useCallback, useMemo, useState, type MouseEvent } from 'react'
import { CodeTour } from './CodeTour'
import { CouplingGraph } from './CouplingGraph'
import { ASSESS, type Direction, type Issue, type IssueFile, type Report, type Target } from './types'

const VERDICT: Record<string, string> = { likely_violation: 'Likely violation', unclear: 'Unclear', intended: 'Intended', none: 'Not judged' }
const n = (v: number) => v.toLocaleString()
const base = (p: string) => p.split('/').pop() ?? p

type SortKey = 'path' | 'module' | 'loc' | 'commits' | 'imported_by'

/** Full page for one issue: the detailed analysis and plan, the facts by direction, the graph and every file. */
export function Detail(props: { report: Report; issue: Issue; initialView?: 'modules' | 'files'; onBack: () => void }) {
  const { report, issue: i, onBack } = props
  const [view, setView] = useState<'modules' | 'files'>(props.initialView ?? 'modules')
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'loc', desc: true })
  const blob = useCallback((p: string, line?: number) => (report.url ? `${report.url}/blob/${report.sha}/${p}${line ? `#L${line}` : ''}` : undefined), [report])
  const d = i.detail
  const r = i.review
  const v = i.verdict ?? 'none'
  const focus: Direction = i.directions.find((x) => x.role === 'back') ?? i.directions[0]
  const targetByName = useMemo(() => new Map(i.directions.flatMap((x) => x.targets).map((t) => [t.name, t] as [string, Target])), [i])
  // the code tour: the files with problem lines, one at a time in a popup
  const tour = i.tour ?? []
  const tourIndex = useMemo(() => new Map((i.tour ?? []).map((f, k) => [f.path, k] as [string, number])), [i])
  const [tourAt, setTourAt] = useState<{ file: number; line?: number } | null>(null)
  const moveTour = useCallback((k: number) => setTourAt({ file: k }), [])
  const closeTour = useCallback(() => setTourAt(null), [])

  const files = useMemo(() => {
    const out = [...i.files]
    out.sort((a: IssueFile, b: IssueFile) => {
      const x = a[sort.key]
      const y = b[sort.key]
      const c = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y))
      return sort.desc ? -c : c
    })
    return out
  }, [i.files, sort])
  const th = (key: SortKey, label: string, num = false) => (
    <th className={num ? 'num' : ''} onClick={() => setSort((s) => ({ key, desc: s.key === key ? !s.desc : num }))}>
      {label}
      {sort.key === key ? (sort.desc ? ' ▾' : ' ▴') : ''}
    </th>
  )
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

          {d.targets.length > 0 && (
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
          <div className="seg">
            <button className={view === 'modules' ? 'on' : ''} onClick={() => setView('modules')}>
              Modules
            </button>
            <button className={view === 'files' ? 'on' : ''} onClick={() => setView('files')}>
              Files
            </button>
          </div>
        </div>
        <p className="legend">
          <span className="sw red" /> this problem <span className="sw grey" /> context · arrows point from the importing side ·{' '}
          {view === 'modules'
            ? 'line width = import statements · node size = lines of code'
            : `${i.file_graph.nodes.length} most involved files · click a file to open it`}
        </p>
        <CouplingGraph view={view} modules={i.module_graph} files={i.file_graph} fileUrl={blob} />
      </section>

      <div className="two">
        <section className="card">
          <h2>Import lines ({n(focus.imports)})</h2>
          <ul className="sites">
            {focus.sites.map((s) => (
              <li key={s.src + s.dst}>
                {fileLink(s.src, s.line, `${base(s.src)}${s.line ? `:${s.line}` : ''}`)}
                <span className="arrow">→</span>
                {fileLink(s.dst)}
              </li>
            ))}
          </ul>
        </section>
        <section className="card">
          <h2>Size</h2>
          <p className="muted">
            {n(i.totals.files)} files · {n(i.totals.loc)} lines of code
          </p>
          <table>
            <thead>
              <tr>
                <th>Module</th>
                <th className="num">Files</th>
                <th className="num">Lines of code</th>
              </tr>
            </thead>
            <tbody>
              {i.totals.by_module.map((m) => (
                <tr key={m.module}>
                  <td>{m.module}</td>
                  <td className="num">{n(m.files)}</td>
                  <td className="num">{n(m.loc)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>

      <section className="card">
        <h2>
          Files ({n(i.totals.files)}
          {i.totals.files > i.files.length ? `, first ${n(i.files.length)} shown` : ''})
        </h2>
        <div className="scroll">
          <table className="filetable">
            <thead>
              <tr>
                {th('path', 'File')}
                {th('module', 'Module')}
                {th('loc', 'Lines', true)}
                {th('commits', 'Commits (2y)', true)}
                {th('imported_by', 'Imported by', true)}
                <th>Role</th>
              </tr>
            </thead>
            <tbody>
              {files.map((f) => (
                <tr key={f.path}>
                  <td>{fileLink(f.path, undefined, f.path)}</td>
                  <td>{f.module}</td>
                  <td className="num">{n(f.loc)}</td>
                  <td className="num">{n(f.commits)}</td>
                  <td className="num">{n(f.imported_by)}</td>
                  <td className="role">{f.tags.join(', ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {tourAt && tour[tourAt.file] && (
        <CodeTour report={report} issue={i} at={tourAt.file} line={tourAt.line} blob={blob} onMove={moveTour} onClose={closeTour} />
      )}
    </div>
  )
}
