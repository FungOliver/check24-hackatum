import { useMemo, useState } from 'react'
import { CATEGORY, fmt, KIND, type Problem, type ViewData } from './api'
import { Graph } from './Graph'
import { Problems, problemSummary } from './Panels'

// Every category keeps one fixed slot of the validated categorical palette (colour follows the category, never its
// rank), so a category looks the same in the share bar, the rows and the legend.
const CATS = ['C1', 'C2', 'C3', 'C4', 'C5', 'C6', 'C7', 'C8']
export const catColor = (c: string) => `var(--s${CATS.indexOf(c) + 1})`
const WEIGHT_KEY: Record<string, string> = { duplication_across_units: 'duplication_block' }
const DEPENDENCY = new Set(['C1', 'C2', 'C3']) // cycles, rule/layer violations, coupling: problems of relationships

// penalty points of one problem = severity x the weight of its kind (the same points that go into the unit scores)
export function points(p: Problem, weights: Record<string, number>): number {
  return p.severity * (weights[WEIGHT_KEY[p.kind] ?? p.kind] ?? 1)
}

type Handlers = { onUnit: (uid: string) => void; onFile: (path: string, lines?: [number, number]) => void }

// ---------------------------------------------------------------------------------------------- problems by category

export function ProblemsOverview(props: { data: ViewData; problems?: Problem[]; note?: string; subject?: string } & Handlers) {
  // problems: defaults to the problems between the units of the level; a unit page passes that unit's own problems
  const { onUnit, onFile } = props
  const data = props.problems ? { ...props.data, problems: props.problems } : props.data
  const weights = data.view.scoring?.weights ?? {}
  const [open, setOpen] = useState<string | null>(null)
  const groups = useMemo(() => {
    const m = new Map<string, { cat: string; pts: number; items: Problem[]; kinds: Map<string, { n: number; pts: number }> }>()
    for (const p of data.problems) {
      const g = m.get(p.category) ?? { cat: p.category, pts: 0, items: [] as Problem[], kinds: new Map<string, { n: number; pts: number }>() }
      const pt = points(p, weights)
      g.pts += pt
      g.items.push(p)
      const k = g.kinds.get(p.kind) ?? { n: 0, pts: 0 }
      k.n += 1
      k.pts += pt
      g.kinds.set(p.kind, k)
      m.set(p.category, g)
    }
    for (const g of m.values()) g.items.sort((a, b) => points(b, weights) - points(a, weights))
    return [...m.values()].sort((a, b) => b.pts - a.pts)
  }, [data.problems, weights])
  const total = groups.reduce((a, g) => a + g.pts, 0)
  const maxPts = Math.max(1e-9, ...groups.map((g) => g.pts))
  const affected = useMemo(() => new Set(data.problems.flatMap((p) => p.units ?? [])), [data.problems])

  if (!groups.length) return <div className="muted">No system-level problems at this level and commit.</div>
  const top = groups[0]
  return (
    <div>
      <div className="dominant">
        <span className="swatch" style={{ background: catColor(top.cat) }} />
        Main problem: <b>{CATEGORY[top.cat]}</b>, {Math.round((top.pts / total) * 100)}% of the problem points
        <span className="faint"> · {props.subject ?? `${data.problems.length} problems between units · ${affected.size} of ${data.units.filter((u) => u.uid !== 'unassigned').length} units affected`}</span>
      </div>

      {/* share of problem points per category: one bar, segments separated by a surface gap */}
      <div className="share" role="img" aria-label="share of problem points per category">
        {groups.map((g) => (
          <div key={g.cat} className="share-seg" style={{ flexGrow: g.pts, flexBasis: 0, background: catColor(g.cat) }}
            title={`${g.cat} ${CATEGORY[g.cat]}: ${fmt(g.pts, 0)} points (${Math.round((g.pts / total) * 100)}%)`}
            onClick={() => setOpen(open === g.cat ? null : g.cat)}>
            {g.pts / total >= 0.08 && <span className="share-label" style={{ color: g.cat === 'C4' ? '#0b0b0b' : '#fff' }}>{g.cat} {Math.round((g.pts / total) * 100)}%</span>}
          </div>
        ))}
      </div>

      <div className="cat-rows">
        {groups.map((g) => {
          const share = g.pts / total
          const kinds = [...g.kinds.entries()].sort((a, b) => b[1].pts - a[1].pts)
          const isOpen = open === g.cat
          return (
            <div key={g.cat} className={`cat-row ${isOpen ? 'open' : ''}`}>
              <button className="cat-head" onClick={() => setOpen(isOpen ? null : g.cat)} aria-expanded={isOpen}>
                <span className="cat-name"><span className="swatch" style={{ background: catColor(g.cat) }} />{g.cat} {CATEGORY[g.cat]}</span>
                <span className="cat-bar"><span style={{ width: `${(g.pts / maxPts) * 100}%`, background: catColor(g.cat) }} /></span>
                <span className="cat-num">{Math.round(share * 100)}%</span>
                <span className="cat-num faint">{fmt(g.pts, 0)} pts</span>
                <span className="cat-num faint">{g.items.length} problem{g.items.length === 1 ? '' : 's'}</span>
                <span className="cat-kinds">{kinds.map(([k, v]) => <span key={k} className="chip">{KIND[k] ?? k} · {v.n}</span>)}</span>
                <span className="faint">{isOpen ? '▾' : '▸'}</span>
              </button>
              {isOpen && (
                <div className="cat-body">
                  <Problems data={data} items={g.items} onUnit={onUnit} onFile={onFile} />
                </div>
              )}
            </div>
          )
        })}
      </div>
      <div className="faint small" style={{ marginTop: 6 }}>
        {props.note ?? <>Problems between the units of this level, in penalty points (severity × the weight of the kind, as in the
        scores). Problems inside a unit are on its own level. Click a category to see its problems.</>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------------------------- dependency problems in the graph

function focusOf(p: Problem, data: ViewData): { units: Set<string>; edges: Set<string> } {
  const d = p.detail as Record<string, unknown>
  const units = new Set<string>(p.units ?? [])
  const edges = new Set<string>()
  if (p.kind === 'cycle') {
    for (const u of (d.units as string[]) ?? []) units.add(u)
    for (const e of (d.edges as { from: string; to: string }[]) ?? []) edges.add(`${e.from}>${e.to}`)
  } else if (p.kind === 'layer_violation' || p.kind === 'forbidden_dependency') {
    units.add(d.from as string)
    units.add(d.to as string)
    edges.add(`${d.from}>${d.to}`)
  } else {
    // hubs, coupling, unstable foundations: the unit and every dependency touching it
    const hub = p.units?.[0]
    for (const e of data.edges) {
      if (e.from === hub || e.to === hub) {
        edges.add(`${e.from}>${e.to}`)
        units.add(e.from)
        units.add(e.to)
      }
    }
  }
  return { units, edges }
}

export function GraphOverview(props: {
  data: ViewData
  selected: string | null
  onSelect: (uid: string | null) => void
  onOpen: (uid: string) => void
} & Handlers) {
  const { data, selected, onSelect, onOpen } = props
  const weights = data.view.scoring?.weights ?? {}
  const deps = useMemo(() => data.problems.filter((p) => DEPENDENCY.has(p.category)).sort((a, b) => points(b, weights) - points(a, weights)),
    [data.problems, weights])
  const [pick, setPick] = useState<number | 'all' | 'none'>('all')
  const [onlyProblems, setOnlyProblems] = useState(false)
  const focus = useMemo(() => {
    if (pick === 'none' || !deps.length) return null
    if (pick === 'all') {
      const units = new Set<string>()
      const edges = new Set<string>()
      for (const p of deps) {
        const f = focusOf(p, data)
        if (p.kind === 'cycle' || p.kind === 'layer_violation' || p.kind === 'forbidden_dependency') f.edges.forEach((e) => edges.add(e))
        for (const u of p.kind === 'cycle' || p.kind === 'layer_violation' || p.kind === 'forbidden_dependency' ? f.units : new Set(p.units ?? [])) units.add(u)
      }
      return { units, edges }
    }
    const p = deps.find((x) => x.id === pick)
    return p ? focusOf(p, data) : null
  }, [pick, deps, data])
  const affected = new Set(deps.flatMap((p) => p.units ?? []))

  return (
    <div className="graph-layout">
      <div>
        <Graph units={data.units} edges={data.edges} problems={data.problems} selected={selected} onSelect={onSelect} onOpen={onOpen}
          focus={focus} onlyFocusEdges={onlyProblems && focus !== null} />
      </div>
      <div className="dep-list">
        <div className="row small" style={{ marginBottom: 6 }}>
          <b>Dependency problems</b><span className="faint">({deps.length})</span>
          <span className="grow" />
          <label className="row" style={{ gap: 3 }}><input type="checkbox" checked={onlyProblems} onChange={() => setOnlyProblems((x) => !x)} />only problem edges</label>
        </div>
        <div className={`dep-item ${pick === 'none' ? 'sel' : ''}`} onClick={() => setPick('none')}>
          <b>All dependencies</b> <span className="faint">no highlighting</span>
        </div>
        <div className={`dep-item ${pick === 'all' ? 'sel' : ''}`} onClick={() => setPick('all')}>
          <b>All dependency problems</b> <span className="faint">{affected.size} affected units ringed in red</span>
        </div>
        {deps.length === 0 && <div className="muted small" style={{ padding: 6 }}>No cycles, coupling or rule problems at this level.</div>}
        {deps.map((p) => (
          <div key={p.id} className={`dep-item ${pick === p.id ? 'sel' : ''}`} onClick={() => setPick(p.id)}>
            <div className="row" style={{ gap: 6 }}>
              <span className="swatch" style={{ background: catColor(p.category) }} />
              <b>{KIND[p.kind] ?? p.kind}</b>
              <span className="grow" />
              <span className="faint small">{fmt(points(p, weights), 0)} pts</span>
            </div>
            <div className="small muted dep-sum">{problemSummary(p, data.units)}</div>
          </div>
        ))}
      </div>
    </div>
  )
}
