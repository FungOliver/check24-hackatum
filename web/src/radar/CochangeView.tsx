import cytoscape from 'cytoscape'
import fcose from 'cytoscape-fcose'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api, fmt, fmtDate, type Cochange } from './api'
import { esc, seqColor } from './Graph'

cytoscape.use(fcose) // fast force layout for thousands of nodes

type Agg = 'max' | 'avg' | 'sum'
type Method = 'avg' | 'louvain'
type Period = 'week' | 'month' | 'year' | 'all'
const MIN_SHARED = 2 // a pair needs this many shared commits to count for grouping (1 of 1 commits would look perfect)

interface Group { id: number; files: number[]; internal: number; activity: number; commits: number; label: string }
interface GEdge { a: number; b: number; max: number; sum: number; n: number }

// Normalised weight of a file pair: Jaccard = shared commits / commits that touch either file. A file that changes
// with everything (a config, a route table) is then close to nothing in particular.
const jaccard = (data: Cochange, i: number, j: number, w: number) => w / (data.files[i].commits + data.files[j].commits - w)

// ---------------------------------------------------------------------------------------------- average linkage

// Agglomerative clustering with average linkage on Jaccard weights: always merge the two groups whose file pairs are,
// on average, the most similar (pairs that never changed together count as 0). Unlike chaining, one strong pair can
// not pull two large groups together. Average linkage merges at non-increasing similarity, so the whole merge order
// is computed once and a threshold just cuts it.
function averageLinkage(data: Cochange, floor = 0.02): [number, number, number][] {
  const sim = new Map<number, Map<number, number>>() // summed pair similarity between groups
  const size = new Map<number, number>()
  const version = new Map<number, number>()
  const link = (a: number, b: number, v: number) => {
    if (!sim.has(a)) sim.set(a, new Map())
    if (!sim.has(b)) sim.set(b, new Map())
    sim.get(a)!.set(b, (sim.get(a)!.get(b) ?? 0) + v)
    sim.get(b)!.set(a, (sim.get(b)!.get(a) ?? 0) + v)
  }
  for (const [i, j, w] of data.pairs) {
    if (w < MIN_SHARED) continue
    link(i, j, jaccard(data, i, j, w))
    size.set(i, 1)
    size.set(j, 1)
    version.set(i, 0)
    version.set(j, 0)
  }
  // binary max-heap of [similarity, a, b, version a, version b]
  const heap: [number, number, number, number, number][] = []
  const push = (x: [number, number, number, number, number]) => {
    heap.push(x)
    let k = heap.length - 1
    while (k > 0) { const p = (k - 1) >> 1; if (heap[p][0] >= heap[k][0]) break; [heap[p], heap[k]] = [heap[k], heap[p]]; k = p }
  }
  const pop = () => {
    const top = heap[0]
    const last = heap.pop()!
    if (heap.length) {
      heap[0] = last
      let k = 0
      for (;;) {
        const l = 2 * k + 1, r = l + 1
        let m = k
        if (l < heap.length && heap[l][0] > heap[m][0]) m = l
        if (r < heap.length && heap[r][0] > heap[m][0]) m = r
        if (m === k) break
        ;[heap[m], heap[k]] = [heap[k], heap[m]]
        k = m
      }
    }
    return top
  }
  const avg = (a: number, b: number) => (sim.get(a)?.get(b) ?? 0) / (size.get(a)! * size.get(b)!)
  for (const [a, nb] of sim) for (const b of nb.keys()) if (a < b) push([avg(a, b), a, b, 0, 0])
  const merges: [number, number, number][] = []
  while (heap.length) {
    const [s, a, b, va, vb] = pop()
    if (s < floor) break
    if (version.get(a) !== va || version.get(b) !== vb) continue // stale entry
    merges.push([a, b, s])
    // b goes into a: a's summed similarities absorb b's
    for (const [c, v] of sim.get(b)!) {
      if (c === a) continue
      sim.get(c)!.delete(b)
      link(a, c, v)
    }
    sim.get(a)!.delete(b)
    sim.delete(b)
    size.set(a, size.get(a)! + size.get(b)!)
    version.set(a, version.get(a)! + 1)
    version.set(b, -1)
    for (const c of sim.get(a)!.keys()) push([avg(a, c), Math.min(a, c), Math.max(a, c), version.get(Math.min(a, c))!, version.get(Math.max(a, c))!])
  }
  return merges
}

function cutLinkage(n: number, merges: [number, number, number][], threshold: number): number[] {
  const parent = Array.from({ length: n }, (_, i) => i)
  const find = (x: number): number => { while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x] } return x }
  for (const [a, b, s] of merges) {
    if (s < threshold) break
    parent[find(b)] = find(a)
  }
  return parent.map((_, i) => find(i))
}

// ---------------------------------------------------------------------------------------------- nodes and edges

// Nodes = groups from the chosen method. Edges between nodes aggregate the Jaccard weights of all file pairs across
// them (max, average or sum).
function build(data: Cochange, root: number[]) {
  const members = new Map<number, number[]>()
  root.forEach((r, i) => { if (!members.has(r)) members.set(r, []); members.get(r)!.push(i) })
  const internal = new Map<number, number>()
  const cross = new Map<string, GEdge>()
  const activity = new Map<number, number>()
  for (const [i, j, w] of data.pairs) {
    const a = root[i], b = root[j]
    if (a === b) { internal.set(a, (internal.get(a) ?? 0) + w); activity.set(a, (activity.get(a) ?? 0) + w); continue }
    const v = jaccard(data, i, j, w)
    const [x, y] = a < b ? [a, b] : [b, a]
    const key = `${x}|${y}`
    const e = cross.get(key) ?? { a: x, b: y, max: 0, sum: 0, n: 0 }
    e.max = Math.max(e.max, v); e.sum += v; e.n += 1
    cross.set(key, e)
    activity.set(a, (activity.get(a) ?? 0) + w)
    activity.set(b, (activity.get(b) ?? 0) + w)
  }
  // distinct commits per node: a commit that touches several files of one group counts once for it
  const commits = new Map<number, number>()
  for (const fl of data.commit_files ?? []) {
    const seen = new Set<number>()
    for (const f of fl) seen.add(root[f])
    for (const r of seen) commits.set(r, (commits.get(r) ?? 0) + 1)
  }
  const groups: Group[] = [...members.entries()].map(([id, files]) => ({
    id, files, internal: internal.get(id) ?? 0, activity: activity.get(id) ?? 0, commits: commits.get(id) ?? 0,
    label: groupLabel(files.map((f) => data.files[f].path)),
  }))
  return { groups, edges: [...cross.values()] }
}

function groupLabel(paths: string[]): string {
  if (paths.length === 1) return paths[0].split('/').pop() ?? paths[0]
  // name the group after its most frequent folder (last two segments), plus how many other folders it spans
  const dirs = new Map<string, number>()
  for (const p of paths) {
    const d = p.split('/').slice(0, -1).slice(-2).join('/') || '.'
    dirs.set(d, (dirs.get(d) ?? 0) + 1)
  }
  const top = [...dirs.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0][0]
  const more = dirs.size - 1
  return `${top}${more ? ` +${more} folder${more === 1 ? '' : 's'}` : ''} · ${paths.length} files`
}

// ---------------------------------------------------------------------------------------------- view

export function CochangeView(props: { repo: string; snapshot?: number }) {
  const { repo, snapshot } = props
  const [period, setPeriod] = useState<Period>('month')
  const [data, setData] = useState<Cochange | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [method, setMethod] = useState<Method>('avg')
  const [simThreshold, setSimThreshold] = useState(0.3)
  const [resolution, setResolution] = useState(1)
  const [community, setCommunity] = useState<number[] | null>(null)
  const [agg, setAgg] = useState<Agg>('max')
  const [picked, setPicked] = useState<number | null>(null)
  const [layoutMs, setLayoutMs] = useState<number | null>(null)
  const [minCommits, setMinCommits] = useState(1)
  const [maxFiles, setMaxFiles] = useState(50)
  const [skipRefactors, setSkipRefactors] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let alive = true
    setData(null)
    setErr(null)
    setPicked(null)
    setMinCommits(1)
    api.cochange(period, snapshot, maxFiles, skipRefactors).then((d) => { if (alive) setData(d) }).catch((e) => { if (alive) setErr(String(e)) })
    return () => { alive = false }
  }, [repo, period, snapshot, maxFiles, skipRefactors])

  // Louvain communities are computed on the server (cached per period, filters and resolution); debounced slider
  useEffect(() => {
    if (method !== 'louvain' || !data) return
    let alive = true
    setCommunity(null)
    const t = setTimeout(() => {
      api.cochangeLouvain(period, snapshot, maxFiles, skipRefactors, resolution)
        .then((r) => { if (alive) setCommunity(r.community) }).catch((e) => { if (alive) setErr(String(e)) })
    }, 250)
    return () => { alive = false; clearTimeout(t) }
  }, [method, data, period, snapshot, maxFiles, skipRefactors, resolution])

  const merges = useMemo(() => (data && method === 'avg' ? averageLinkage(data) : null), [data, method])
  const root = useMemo(() => {
    if (!data) return null
    if (method === 'avg') return merges ? cutLinkage(data.files.length, merges, simThreshold) : null
    if (!community) return null
    // files without a community stay alone: give each its own id outside the community range
    return community.map((c, i) => (c >= 0 ? c : data.files.length + i))
  }, [data, method, merges, simThreshold, community])

  const graph = useMemo(() => (data && root ? build(data, root) : null), [data, root])
  const view = useMemo(() => {
    if (!graph) return null
    // every file or group that changed together with anything, and in at least `minCommits` commits
    const shown = [...graph.groups].filter((g) => g.activity > 0 && g.commits >= minCommits)
    const ids = new Set(shown.map((g) => g.id))
    const value = (e: GEdge) => (agg === 'max' ? e.max : agg === 'sum' ? e.sum : e.sum / e.n)
    const edges = graph.edges.filter((e) => ids.has(e.a) && ids.has(e.b)).map((e) => ({ ...e, v: value(e) }))
    const maxCommits = Math.max(1, ...graph.groups.map((g) => g.commits))
    const multi = graph.groups.filter((g) => g.files.length > 1)
    return { shown, edges, multi: multi.length, largest: Math.max(0, ...multi.map((g) => g.files.length)), maxCommits }
  }, [graph, agg, minCommits])

  useEffect(() => {
    if (!ref.current || !view || !data) return
    const css = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim()
    const maxFilesInNode = Math.max(1, ...view.shown.map((g) => g.files.length))
    const maxInt = Math.max(1, ...view.shown.map((g) => g.internal))
    const maxV = Math.max(1e-9, ...view.edges.map((e) => e.v))
    const cy = cytoscape({
      container: ref.current,
      elements: [
        ...view.shown.map((g) => ({ data: { id: String(g.id), label: g.label, single: g.files.length === 1 ? 1 : 0, size: 10 + 34 * Math.sqrt(g.files.length / maxFilesInNode),
          color: g.files.length > 1 ? seqColor(0.35 + 0.65 * Math.sqrt(g.internal / maxInt)) : css('--surface-2') } })),
        ...view.edges.map((e) => ({ data: { id: `${e.a}-${e.b}`, source: String(e.a), target: String(e.b), w: 1 + 9 * (e.v / maxV), v: e.v } })),
      ],
      style: [
        { selector: 'node', style: { width: 'data(size)', height: 'data(size)', 'background-color': 'data(color)', label: 'data(label)', 'font-size': 10,
          color: css('--ink'), 'text-valign': 'bottom', 'text-margin-y': 3, 'border-width': 1.2, 'border-color': css('--ink-2'),
          'text-background-color': css('--surface'), 'text-background-opacity': 0.8, 'text-background-padding': '1px' } },
        { selector: 'node[single = 1]', style: { 'min-zoomed-font-size': 9, 'border-width': 0.8 } }, // file names appear when zooming in
        { selector: 'node:selected', style: { 'border-width': 3, 'border-color': css('--accent') } },
        { selector: 'edge', style: { width: 'data(w)', 'line-color': css('--muted'), opacity: view.edges.length > 3000 ? 0.25 : 0.55, 'curve-style': 'haystack' } },
        { selector: '.faded', style: { opacity: 0.1 } },
      ],
      layout: { name: 'preset' },
      wheelSensitivity: 0.3, maxZoom: 4, minZoom: 0.05,
    })
    // run the layout only after listening for its end (a synchronous layout would finish before the listener exists)
    const t0 = performance.now()
    ref.current.dataset.ready = '0'
    setLayoutMs(null)
    const layout = cy.layout({ name: 'fcose', quality: view.shown.length > 1500 ? 'draft' : 'default', randomize: true, animate: false,
      nodeRepulsion: 6000, idealEdgeLength: 70, edgeElasticity: 0.3, numIter: 2500, padding: 20, packComponents: true } as unknown as cytoscape.LayoutOptions)
    layout.one('layoutstop', () => { setLayoutMs(performance.now() - t0); if (ref.current) ref.current.dataset.ready = '1' })
    layout.run()
    cy.on('tap', 'node', (ev) => setPicked(Number(ev.target.id())))
    cy.on('tap', (ev) => { if (ev.target === cy) setPicked(null) })
    cy.on('mouseover', 'node', (ev) => { cy.elements().addClass('faded'); ev.target.closedNeighborhood().removeClass('faded') })
    cy.on('mouseout', 'node', () => cy.elements().removeClass('faded'))
    cy.on('mouseover', 'edge', (ev) => { ev.target.style('opacity', 1); ev.target.style('line-color', css('--accent')) })
    cy.on('mouseout', 'edge', (ev) => { ev.target.removeStyle('opacity line-color') })
    return () => cy.destroy()
  }, [view, data])

  const sel = picked !== null ? graph?.groups.find((g) => g.id === picked) : undefined
  const partners = useMemo(() => {
    if (!sel || !view) return []
    return view.edges.filter((e) => e.a === sel.id || e.b === sel.id)
      .map((e) => ({ g: graph!.groups.find((x) => x.id === (e.a === sel.id ? e.b : e.a))!, e }))
      .sort((a, b) => b.e.v - a.e.v).slice(0, 10)
  }, [sel, view, graph])

  return (
    <div className="page">
      <div className="card span2">
        <div className="row" style={{ marginBottom: 8 }}>
          <h2 style={{ margin: 0 }}>Change coupling</h2>
          <span className="faint small">files that change in the same commits, grouped when they belong together</span>
        </div>
        <div className="row small co-controls">
          <span className="seg">
            {(['week', 'month', 'year', 'all'] as const).map((p) => (
              <button key={p} className={period === p ? 'on' : ''} onClick={() => setPeriod(p)}
                title={p === 'all' ? 'every commit in the repository history' : undefined}>
                {{ week: 'Week', month: 'Month', year: 'Year', all: 'All time' }[p]}</button>
            ))}
          </span>
          <span className="row" style={{ gap: 6 }}>
            group <span className="seg">
              <button className={method === 'avg' ? 'on' : ''} onClick={() => setMethod('avg')}
                title="merge the two groups whose file pairs are on average most similar, as long as that average reaches the threshold">average linkage</button>
              <button className={method === 'louvain' ? 'on' : ''} onClick={() => setMethod('louvain')}
                title="community detection: groups that are dense inside and sparsely connected to the rest">Louvain</button>
            </span>
            {method === 'avg' ? (
              <label className="row" style={{ gap: 6 }} title="Jaccard similarity: shared commits / commits that touch either file">
                at avg. similarity ≥ <input type="range" min={0.05} max={0.9} step={0.05} value={simThreshold} onChange={(e) => setSimThreshold(Number(e.target.value))} style={{ width: 120 }} />
                <b>{simThreshold.toFixed(2)}</b>
              </label>
            ) : (
              <label className="row" style={{ gap: 6 }} title="higher = more, smaller groups">
                resolution <input type="range" min={0.5} max={6} step={0.5} value={resolution} onChange={(e) => setResolution(Number(e.target.value))} style={{ width: 120 }} />
                <b>{resolution.toFixed(1)}</b>
              </label>
            )}
          </span>
          <label className="row" style={{ gap: 4 }} title="commits that touch more code files than this (mass refactorings, moves, formatting) are left out">
            skip commits &gt; <select value={maxFiles} onChange={(e) => setMaxFiles(Number(e.target.value))}>
              {[5, 10, 20, 30, 50, 100, 200].map((n) => <option key={n} value={n}>{n}</option>)}
            </select> files
          </label>
          <label className="row" style={{ gap: 4 }} title="also leave out commits whose message starts with refactor, rename, move, migrate, clean up, bump, upgrade, reformat, lint ...">
            <input type="checkbox" checked={skipRefactors} onChange={() => setSkipRefactors((x) => !x)} /> skip refactorings
          </label>
          <label className="row" style={{ gap: 6 }} title="hide nodes (and their edges) that were changed in fewer commits than this">
            activity ≥ <input type="range" min={1} max={Math.max(2, Math.min(view?.maxCommits ?? 2, 200))} value={minCommits}
              onChange={(e) => setMinCommits(Number(e.target.value))} style={{ width: 120 }} />
            <b>{minCommits}</b> commit{minCommits === 1 ? '' : 's'}
          </label>
          <span className="row" style={{ gap: 4 }} title="edge weight between two nodes, from the Jaccard similarities of all file pairs across them">
            edge = <span className="seg">
              {(['max', 'avg', 'sum'] as const).map((a) => <button key={a} className={agg === a ? 'on' : ''} onClick={() => setAgg(a)}>{a === 'max' ? 'Max' : a === 'avg' ? 'Avg' : 'Sum'}</button>)}
            </span>
          </span>
        </div>
        {data && view && (
          <div className="faint small" style={{ margin: '6px 0' }}>
            {fmtDate(data.start)} – {fmtDate(data.end)} · {data.commits} commits · {data.files.length} code files · {data.pairs.length} file pairs ·
            {' '}{view.multi} groups of ≥ 2 files (largest {view.largest}) · {view.shown.length} nodes, {view.edges.length} edges
            {layoutMs !== null ? ` · laid out in ${(layoutMs / 1000).toFixed(1)} s` : ' · laying out…'}
            {data.skipped_large > 0 && (
              <details className="skipped">
                <summary> · {data.skipped_large} commits left out ({[data.skipped.large && `${data.skipped.large} with > ${data.max_files} files`,
                  data.skipped.refactor && `${data.skipped.refactor} refactorings`, data.skipped.bots && `${data.skipped.bots} bots`].filter(Boolean).join(', ')}) ▾</summary>
                <div className="skipped-list">
                  {data.largest_skipped.map((c) => (
                    <div key={c.sha}><span className="mono">{c.sha.slice(0, 7)}</span> <b>{c.files}</b> files <span className="chip">{c.reason}</span> {c.message}</div>
                  ))}
                </div>
              </details>
            )}
          </div>
        )}
        {err && <div className="err">{err}</div>}
        {(!data || !root) && !err && <div className="muted small">{data && method === 'louvain' ? 'finding communities…' : 'loading…'}</div>}
        {data && data.commits === 0 && <div className="muted">No commits in this period.</div>}
        <div className="graph-layout">
          <div ref={ref} className="graph" style={{ height: 620 }} />
          <div className="dep-list">
            {!sel && <div className="muted small">Click a node to see its files and the nodes it changes together with. Zoom in to see the names of single files.
              Similarity of two files = shared commits / commits that touch either file (Jaccard; pairs need ≥ {MIN_SHARED} shared commits to group).
              Node size = files, colour = how often the files inside changed together; edge width = {agg} similarity between the nodes.</div>}
            {sel && (
              <div className="small">
                <b dangerouslySetInnerHTML={{ __html: esc(sel.label) }} />
                <div className="faint">{sel.files.length} file{sel.files.length === 1 ? '' : 's'} · changed in {sel.commits} commits · {sel.internal} shared commits inside</div>
                <h3>Files</h3>
                {sel.files.slice().sort((a, b) => data!.files[b].commits - data!.files[a].commits).slice(0, 40).map((f) => (
                  <div key={f} className="mono" style={{ fontSize: 11 }}>{data!.files[f].path} <span className="faint">· {data!.files[f].commits} commits</span></div>
                ))}
                {sel.files.length > 40 && <div className="faint">… {sel.files.length - 40} more</div>}
                <h3>Changes together with</h3>
                {partners.length === 0 && <div className="muted">nothing among the shown nodes</div>}
                {partners.map(({ g, e }) => (
                  <div key={g.id} className="dep-item" onClick={() => setPicked(g.id)}>
                    <span>{g.label}</span> <span className="faint">· {agg} similarity {fmt(e.v, 2)} (max {fmt(e.max, 2)}, {e.n} pairs)</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
