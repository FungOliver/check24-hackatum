import { useEffect, useMemo, useState } from 'react'
import { CodePanel } from './components/CodePanel'
import { IssueDetail, IssueList } from './components/IssuePanel'
import { ModuleMap } from './components/ModuleMap'
import { ModulePanel } from './components/ModulePanel'
import { loadIndex, loadRepo, type RepoData } from './data'
import type { CodeRef, RepoEntry } from './types'

interface Route {
  dir?: string
  issue?: string
  module?: string
}

// The URL hash holds repo / issue / module, so every finding has a shareable link.
function parseHash(): Route {
  const parts = location.hash.replace(/^#\/?/, '').split('/')
  const dir = parts[0] || undefined
  if (parts[1] === 'issue') return { dir, issue: parts[2] }
  if (parts[1] === 'module') return { dir, module: decodeURIComponent(parts[2] ?? '') }
  return { dir }
}

function go(r: Route) {
  let h = `#/${r.dir ?? ''}`
  if (r.issue) h += `/issue/${r.issue}`
  else if (r.module) h += `/module/${encodeURIComponent(r.module)}`
  if (location.hash !== h) location.hash = h
}

export default function App() {
  const [route, setRoute] = useState<Route>(parseHash())
  const [index, setIndex] = useState<RepoEntry[]>([])
  const [data, setData] = useState<RepoData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [side, setSide] = useState('server')
  const [code, setCode] = useState<CodeRef | null>(null)
  const [minWeight, setMinWeight] = useState(10)
  const [showFoundation, setShowFoundation] = useState(false)

  useEffect(() => {
    const onHash = () => setRoute(parseHash())
    addEventListener('hashchange', onHash)
    return () => removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    loadIndex()
      .then((idx) => {
        setIndex(idx)
        if (!parseHash().dir && idx.length) go({ dir: idx[0].dir })
      })
      .catch((e) => setError(String(e)))
  }, [])

  useEffect(() => {
    if (!route.dir) return
    setData(null)
    setCode(null)
    loadRepo(route.dir)
      .then((d) => {
        setData(d)
        const sides = [...new Set(d.graph.modules.map((m) => m.side))].filter((s) => s !== 'other').sort()
        setSide((s) => (sides.includes(s) ? s : sides[sides.length - 1] ?? 'server'))
      })
      .catch((e) => setError(String(e)))
  }, [route.dir])

  const issue = useMemo(() => data?.issues.find((i) => i.id === route.issue) ?? null, [data, route.issue])

  // Navigating to another issue or module closes the code panel.
  useEffect(() => setCode(null), [route.issue, route.module])
  const sides = useMemo(
    () => (data ? [...new Set(data.graph.modules.map((m) => m.side))].filter((s) => s !== 'other').sort().reverse() : []),
    [data],
  )

  // Show the side of the selected issue or module.
  useEffect(() => {
    if (!data) return
    const focus = issue?.modules[0] ?? route.module
    const m = data.graph.modules.find((x) => x.id === focus)
    if (m && m.side !== 'other') setSide(m.side)
  }, [issue, route.module, data])

  // Default edge filter: show roughly the heaviest quarter of dependencies on this side.
  useEffect(() => {
    if (!data) return
    const ids = new Set(data.graph.modules.filter((m) => m.side === side).map((m) => m.id))
    const w = data.graph.module_edges
      .filter((e) => ids.has(e.source) && ids.has(e.target))
      .map((e) => e.weight)
      .sort((a, b) => a - b)
    setMinWeight(w.length ? w[Math.floor(w.length * 0.75)] : 1)
  }, [data, side])

  if (error) return <div className="pad">Could not load data: {error}. Run the analyzer first (see README).</div>
  if (!data || !route.dir) return <div className="pad muted">Loading…</div>
  const { meta, graph, issues } = data
  const dir = route.dir
  const arch = meta.architecture[side]

  return (
    <div className="app">
      <header>
        <span className="brand">codejudge</span>
        <select value={dir} onChange={(e) => go({ dir: e.target.value })} aria-label="Repository">
          {index.map((r) => (
            <option key={r.dir} value={r.dir}>
              {r.repo}
            </option>
          ))}
        </select>
        <a href={`${meta.url}/tree/${meta.sha}`} target="_blank" rel="noreferrer" className="sha">
          {meta.sha.slice(0, 10)}
        </a>
        <span className="muted small">
          {meta.commit_date} · {meta.counts.files.toLocaleString()} files · {meta.counts.loc.toLocaleString()} LOC ·{' '}
          {meta.counts.commits} commits ({meta.window.since} → {meta.window.until})
        </span>
        <span className="grow" />
        <span className="muted small">
          LLM: {meta.llm.calls} calls · ${meta.llm.cost_usd.toFixed(2)}
        </span>
        <a href={`${import.meta.env.BASE_URL}${dir}/report.md`} target="_blank" rel="noreferrer">
          report.md
        </a>
      </header>
      <main>
        <section className="map-area">
          <div className="map-toolbar">
            <div className="tabs" role="tablist">
              {sides.map((s) => (
                <button key={s} role="tab" className={s === side ? 'on' : ''} onClick={() => setSide(s)}>
                  {s}
                </button>
              ))}
            </div>
            <label className="small">
              min. references per edge{' '}
              <input
                type="range"
                min={1}
                max={60}
                value={Math.min(60, minWeight)}
                onChange={(e) => setMinWeight(Number(e.target.value))}
              />{' '}
              {minWeight}
            </label>
            <label className="small">
              <input type="checkbox" checked={showFoundation} onChange={(e) => setShowFoundation(e.target.checked)} />{' '}
              edges into foundation
            </label>
            {arch && (
              <span className="muted small arch">
                {arch.largest_cycle}/{arch.modules} modules in one cycle · {arch.mutual_pairs} mutual pairs
              </span>
            )}
          </div>
          <ModuleMap
            graph={graph}
            side={side}
            issue={issue}
            selectedModule={route.module ?? null}
            minWeight={minWeight}
            showFoundationEdges={showFoundation}
            onSelectModule={(m) => go({ dir, module: m ?? undefined })}
          />
          {code && <CodePanel dir={dir} meta={meta} code={code} onClose={() => setCode(null)} />}
        </section>
        <aside className="side-panel">
          {issue ? (
            <IssueDetail
              issue={issue}
              onBack={() => go({ dir })}
              onCode={setCode}
              onModule={(m) => go({ dir, module: m })}
            />
          ) : route.module ? (
            <ModulePanel
              id={route.module}
              graph={graph}
              issues={issues}
              meta={meta}
              onIssue={(id) => go({ dir, issue: id })}
              onCode={setCode}
              onClose={() => go({ dir })}
            />
          ) : (
            <IssueList issues={issues} onOpen={(id) => go({ dir, issue: id })} />
          )}
        </aside>
      </main>
    </div>
  )
}
