import cytoscape from 'cytoscape'
import fcose from 'cytoscape-fcose'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api, fmt, fmtDate, type VioIssue, type Violations } from './api'

cytoscape.use(fcose)

const VERDICT: Record<string, string> = { likely_violation: 'Likely violation', unclear: 'Unclear', intended: 'Intended', none: 'Not judged yet' }
const KIND: Record<string, string> = { misplaced: 'Misplaced files', scattered: 'Scattered domain', entangled: 'Entangled folders' }
const KIND_HELP: Record<string, string> = {
  misplaced: 'files that live in one folder but change almost only with files of another folder',
  scattered: 'one group of files that change together, spread over three or more folders',
  entangled: 'two folders of different domains that still change together in many commits',
}
const EVIDENCE: Record<string, [string, string]> = {
  internal: ['imports into internals', 'the files also import internal (non-API) files across the folders: strongest evidence'],
  api: ['imports via public API', 'the only imports across go to published APIs, DTOs or index files: often layers of one feature'],
  none: ['no imports', 'the files only change together; they do not import each other'],
  unknown: ['imports unknown', 'no import parser for these files (e.g. Rust, .vue); judged from co-change only'],
}
const base = (p: string) => p.split('/').pop() ?? p
const css = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim()
// folders keep a fixed categorical slot in the order the issue lists them (largest first); the 9th and later are grey
const folderColor = (k: number) => (k < 8 ? `var(--s${k + 1})` : 'var(--muted)')

// Domain violations, computed on the change-coupling graph: Louvain domains of files that change together, compared
// with the folder structure. The server picks the window, the activity threshold and the resolution.
export function ViolationsView(props: { repo: string; snapshot: number | undefined; repoUrl: string | null }) {
  const { repo, snapshot, repoUrl } = props
  const [data, setData] = useState<Violations | null>(null)
  const [judging, setJudging] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [pick, setPick] = useState<string | null>(null)
  const [showIntended, setShowIntended] = useState(false)
  const [graph, setGraph] = useState<'hybrid' | 'cochange'>('hybrid')

  useEffect(() => {
    let alive = true
    setData(null)
    setErr(null)
    setPick(null)
    // first the deterministic result with the verdicts already cached, then ask the LLM for the missing ones
    api.violations(snapshot, false, graph).then((d) => {
      if (!alive) return
      setData(d)
      if (d.issues.some((i) => !i.judged)) {
        setJudging(true)
        api.violations(snapshot, true, graph).then((j) => { if (alive) setData(j) }).catch(() => undefined).finally(() => { if (alive) setJudging(false) })
      }
    }).catch((e) => { if (alive) setErr(String(e)) })
    return () => { alive = false }
  }, [repo, snapshot, graph])

  const { open, intended } = useMemo(() => {
    const issues = data?.issues ?? []
    return { open: issues.filter((i) => i.verdict !== 'intended'), intended: issues.filter((i) => i.verdict === 'intended') }
  }, [data])
  const sel = data?.issues.find((i) => i.id === pick) ?? open[0] ?? intended[0]
  const commitUrl = (sha: string) => (repoUrl ? `${repoUrl.replace(/\.git$/, '')}/commit/${sha}` : undefined)

  if (err) return <div className="page"><div className="card span2 muted">Could not compute domain violations: {err}</div></div>
  if (!data) return <div className="page"><div className="card span2 muted">Computing domains from the change history{graph === 'hybrid' ? ' and the imports' : ''}…</div></div>

  const counts = { likely: open.filter((i) => i.verdict === 'likely_violation').length, unclear: open.filter((i) => i.verdict !== 'likely_violation').length }
  return (
    <div className="page vio-page">
      <div className="card span2">
        <div className="row" style={{ marginBottom: 6 }}>
          <h2 style={{ margin: 0 }}>Domain violations</h2>
          <span className="faint small">where the domains the history shows (files that change together) and the folder structure disagree</span>
          <span className="grow" />
          <span className="seg small" title="graph the domains are found on">
            <button className={graph === 'cochange' ? 'on' : ''} onClick={() => setGraph('cochange')}>Co-change</button>
            <button className={graph === 'hybrid' ? 'on' : ''} onClick={() => setGraph('hybrid')}>Co-change + imports</button>
          </span>
        </div>
        <div className="small vio-facts">
          <span><b>{fmt(data.window_commits, 0)}</b> newest of {fmt(data.human_commits, 0)} commits (10 %, at least 200) since {fmtDate(data.start)}</span>
          <span><b>{fmt(data.active_files, 0)}</b> files changed in ≥ {data.activity} of {fmt(data.counted_commits, 0)} counted commits</span>
          <span><b>{data.domains.length}</b> domains (Louvain, resolution {data.resolution}) vs <b>{data.modules}</b> folders</span>
          {data.imports && <span>+ <b>{fmt(data.imports.edges, 0)}</b> imports at {data.imports.sha.slice(0, 8)} (weight 0.3, co-change 0.7)</span>}
          {data.requested_graph === 'hybrid' && !data.imports && <span className="faint">no import parser for this repository: co-change only</span>}
          <span><b className="vio-likely">{counts.likely}</b> likely violations · {counts.unclear} unclear · {intended.length} intended</span>
          {judging && <span className="faint">asking the LLM for verdicts…</span>}
        </div>
        <details className="small faint" style={{ marginTop: 4 }}>
          <summary>How this works</summary>
          <p style={{ margin: '6px 0' }}>
            Co-change graph of the window: +1 between two files for every commit that changes both, normalised to the share of
            their commits they share (Jaccard), pairs with at least 2 shared commits. Left out: bot commits, commits with more than 50 code
            files or a refactoring message, tests, generated code and tool configuration. Louvain groups the files into domains; the activity
            threshold (only files with at least {data.activity} commits) and the resolution are picked per repository so that there is about one
            domain per 20 active files (here aimed at {data.target_domains}; tried {data.tried.map((t) => `${t.resolution}→${t.domains}`).join(', ')}).
            Folders are the first meaningful directory of each path, split deeper when large.
          </p>
          <p style={{ margin: '6px 0' }}>
            <b>Co-change + imports</b> adds the static imports of the commit at the window's end (the parsers of /web: Java, TypeScript,
            Python, PHP) between the active files, weighted 0.3 against 0.7 for co-change, with the most imported files (hubs) damped.
            On held-out commits these domains predict co-change as well as co-change alone and are clearly more stable. The imports are
            also evidence: candidates whose files import each other's internals rank first; co-change without imports, or only through
            published APIs, is usually the layers of one feature and ranks lower.
          </p>
          <p style={{ margin: '6px 0' }}>
            Three kinds of candidates: {Object.entries(KIND).map(([k, v]) => <span key={k}><b>{v}</b>: {KIND_HELP[k]}. </span>)}
            An LLM ({data.llm.model}) judges each from the counted facts and the subjects of the shared commits.
          </p>
        </details>
      </div>

      <div className="card vio-list">
        {open.length === 0 && <div className="muted small" style={{ padding: 8 }}>The LLM judged every candidate as intended: the files that change together across folders look like layers of one feature (e.g. UI, API types and server), not misplaced code.</div>}
        {open.map((i) => <IssueRow key={i.id} i={i} on={sel?.id === i.id} onClick={() => setPick(i.id)} />)}
        {intended.length > 0 && (
          <>
            <button className="vio-more small" onClick={() => setShowIntended((x) => !x)}>
              {showIntended || open.length === 0 ? '▾' : '▸'} {intended.length} judged intended
            </button>
            {(showIntended || open.length === 0) && intended.map((i) => <IssueRow key={i.id} i={i} on={sel?.id === i.id} onClick={() => setPick(i.id)} />)}
          </>
        )}
      </div>

      {sel ? <IssueDetail i={sel} commitUrl={commitUrl} /> : <div className="card muted">No candidates found.</div>}
    </div>
  )
}

function IssueRow(props: { i: VioIssue; on: boolean; onClick: () => void }) {
  const { i, on, onClick } = props
  const v = i.verdict ?? 'none'
  return (
    <button className={`vio-row ${on ? 'sel' : ''}`} onClick={onClick}>
      <span className="vio-rank">{i.rank}</span>
      <span className="vio-row-main">
        <span className="vio-title">{i.title}</span>
        <span className="row" style={{ gap: 4 }}>
          <span className={`vio-badge ${v}`}>{VERDICT[v]}</span>
          <span className="chip">{KIND[i.kind]}</span>
          {i.evidence !== 'unknown' && <span className={`chip ev-${i.evidence}`} title={EVIDENCE[i.evidence][1]}>{EVIDENCE[i.evidence][0]}</span>}
          <span className="faint small vio-mods">{i.modules.join(i.kind === 'scattered' ? ' · ' : i.kind === 'misplaced' ? ' → ' : ' ↔ ')}</span>
        </span>
      </span>
    </button>
  )
}

function IssueDetail(props: { i: VioIssue; commitUrl: (sha: string) => string | undefined }) {
  const { i, commitUrl } = props
  const v = i.verdict ?? 'none'
  const order = useMemo(() => i.by_module.map((m) => m.module), [i])
  return (
    <div className="vio-detail">
      <div className="card">
        <div className="row" style={{ gap: 6, marginBottom: 6 }}>
          <span className={`vio-badge ${v}`}>{VERDICT[v]}</span>
          <span className="chip">{KIND[i.kind]}</span>
          <span className={`chip ev-${i.evidence}`} title={EVIDENCE[i.evidence][1]}>{EVIDENCE[i.evidence][0]}</span>
        </div>
        <h2 style={{ fontSize: 17 }}>{i.title}</h2>
        <p className="vio-summary">{i.summary}</p>
        {i.explanation && <p style={{ margin: '0 0 8px', lineHeight: 1.5 }}>{i.explanation}</p>}
        {i.suggested_fix && <p className="note" style={{ margin: 0 }}><b>{i.verdict === 'intended' ? 'Keep:' : 'Suggested fix:'}</b> {i.suggested_fix}</p>}
      </div>

      <div className="card">
        <div className="row" style={{ marginBottom: 4 }}>
          <h2 style={{ margin: 0 }}>Files that change together</h2>
          <span className="grow" />
          <span className="faint small">boxes = folders · line width = shared commits · dashed = import only · <span style={{ color: 'var(--critical)' }}>red</span> = across folders</span>
        </div>
        <IssueGraph i={i} order={order} />
        <div className="row small" style={{ marginTop: 6, gap: 10 }}>
          {i.by_module.map((m, k) => (
            <span key={m.module} className="row" style={{ gap: 4 }}>
              <span className="swatch" style={{ background: folderColor(k) }} />{m.module}
              <span className="faint">{m.files} file{m.files === 1 ? '' : 's'}</span>
            </span>
          ))}
        </div>
      </div>

      <div className="card">
        <h2>Shared commits <span className="faint small">({fmt(i.shared_commits, 0)}, newest first)</span></h2>
        <div className="vio-commits">
          {i.commits.map((c) => {
            const url = commitUrl(c.sha)
            return (
              <div key={c.sha} className="vio-commit small">
                <span className="mono">{url ? <a href={url} target="_blank" rel="noreferrer">{c.sha.slice(0, 8)}</a> : c.sha.slice(0, 8)}</span>
                <span className="faint">{fmtDate(c.date)}</span>
                <span className="vio-subject" title={`${c.author} · ${c.files} code files`}>{c.subject}</span>
              </div>
            )
          })}
        </div>
      </div>

      {i.imports && i.imports.count > 0 && (
        <div className="card">
          <h2>Imports across the folders <span className="faint small">({fmt(i.imports.count, 0)}, {fmt(i.imports.internal, 0)} into internal files)</span></h2>
          <div className="row small" style={{ gap: 12, marginBottom: 6 }}>
            {i.imports.directions.map((d) => <span key={d.direction}>{d.direction} <b>{d.imports}</b></span>)}
          </div>
          <table className="small">
            <tbody>
              {i.imports.sites.map((s) => (
                <tr key={s.src + s.dst}>
                  <td className="mono" title={s.src}>{base(s.src)}{s.line ? `:${s.line}` : ''}</td>
                  <td className="faint">imports</td>
                  <td className="mono" title={s.dst}>{base(s.dst)}</td>
                  <td className="faint">{s.internal ? 'internal' : 'published API'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {i.pairs.length > 0 && (
        <div className="card">
          <h2>Strongest file pairs</h2>
          <table className="small">
            <thead><tr><th>File</th><th>changes with</th><th className="num">shared commits</th></tr></thead>
            <tbody>
              {i.pairs.map((p) => (
                <tr key={p.a + p.b}>
                  <td className="mono" title={p.a}>{base(p.a)}</td>
                  <td className="mono" title={p.b}>{base(p.b)}</td>
                  <td className="num">{p.shared}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card">
        <h2>Files <span className="faint small">({i.files.length})</span></h2>
        <div className="vio-files">
          <table className="small">
            <thead><tr><th>Path</th><th>Folder</th><th className="num">Commits</th></tr></thead>
            <tbody>
              {i.files.map((f) => (
                <tr key={f.path}>
                  <td className="mono vio-path">{f.path}</td>
                  <td><span className="swatch" style={{ background: folderColor(order.indexOf(f.module)) }} /> {f.module}</td>
                  <td className="num">{f.commits}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

function IssueGraph(props: { i: VioIssue; order: string[] }) {
  const { i, order } = props
  const ref = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<string | null>(null)

  useEffect(() => {
    if (!ref.current) return
    const g = i.graph
    const maxC = Math.max(1, ...g.nodes.map((n) => n.commits))
    const maxS = Math.max(1, ...g.edges.map((e) => e.shared))
    const mods = [...new Set(g.nodes.map((n) => n.module))]
    const color = (m: string) => {
      const k = order.indexOf(m)
      return k >= 0 && k < 8 ? css(`--s${k + 1}`) : css('--muted')
    }
    const cy = cytoscape({
      container: ref.current,
      elements: [
        ...mods.map((m) => ({ data: { id: `mod:${m}`, label: m, color: color(m) } })),
        ...g.nodes.map((n) => ({ data: { id: n.id, parent: `mod:${n.module}`, label: base(n.id), size: 10 + 22 * Math.sqrt(n.commits / maxC), color: color(n.module),
          tip: `${n.id} · ${n.commits} commits` } })),
        ...g.edges.map((e) => ({ data: { id: `${e.a}>${e.b}`, source: e.a, target: e.b, w: 1 + 7 * Math.sqrt(e.shared / maxS), hl: e.highlight ? 1 : 0,
          dash: e.shared ? 0 : 1, tip: `${base(e.a)} ↔ ${base(e.b)}: ${e.shared} shared commits${e.imports ? ', import' : ''}` } })),
      ],
      style: [
        { selector: 'node', style: { width: 'data(size)', height: 'data(size)', 'background-color': 'data(color)', label: 'data(label)', 'font-size': 9,
          color: css('--ink'), 'text-valign': 'bottom', 'text-margin-y': 3, 'min-zoomed-font-size': 7,
          'text-background-color': css('--surface'), 'text-background-opacity': 0.8, 'text-background-padding': '1px' } },
        { selector: ':parent', style: { 'background-color': 'data(color)', 'background-opacity': 0.08, 'border-color': 'data(color)', 'border-width': 1.5,
          shape: 'round-rectangle', 'text-valign': 'top', 'text-margin-y': -4, 'font-size': 12, 'font-weight': 600, padding: '12px' } },
        { selector: 'edge', style: { width: 'data(w)', 'line-color': css('--muted'), opacity: 0.45, 'curve-style': 'haystack' } },
        { selector: 'edge[dash = 1]', style: { 'line-style': 'dashed', width: 1.2 } },
        { selector: 'edge[hl = 1]', style: { 'line-color': css('--critical'), opacity: 0.85, 'z-index': 10 } },
        { selector: '.faded', style: { opacity: 0.12 } },
      ],
      layout: { name: 'preset' },
      wheelSensitivity: 0.3, maxZoom: 4, minZoom: 0.1,
    })
    const layout = cy.layout({ name: 'fcose', randomize: true, animate: false, nodeRepulsion: 5000, idealEdgeLength: 60, nestingFactor: 0.6,
      gravityCompound: 1.2, numIter: 2500, padding: 16 } as unknown as cytoscape.LayoutOptions)
    ref.current.dataset.ready = '0'
    layout.one('layoutstop', () => { if (ref.current) ref.current.dataset.ready = '1' })
    layout.run()
    cy.on('mouseover', 'node[tip], edge', (ev) => {
      setHover(ev.target.data('tip'))
      if (ev.target.isNode()) { cy.elements().addClass('faded'); ev.target.closedNeighborhood().union(cy.nodes(':parent')).removeClass('faded') }
    })
    cy.on('mouseout', 'node, edge', () => { setHover(null); cy.elements().removeClass('faded') })
    return () => cy.destroy()
  }, [i, order])

  return (
    <>
      <div ref={ref} className="graph vio-graph" />
      <div className="faint small" style={{ minHeight: 16 }}>{hover ?? 'Hover a file or a line for details.'}</div>
    </>
  )
}
