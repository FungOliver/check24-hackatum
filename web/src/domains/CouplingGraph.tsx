import cytoscape from 'cytoscape'
import { useEffect, useRef, useState } from 'react'
import type { FileGraph, ModuleGraph } from './types'

// Red marks the problem; grey is context. Edges are directed (importer -> imported); width = import statements.
// Compare mode (module view): the edges against the main direction of their module pair (the smaller direction at
// HEAD) and the problem's own edges show their change since an older snapshot: red = more imports, green = fewer,
// dashed = none left, each with its +n / −n, so the colour is never the only cue. Growth in the main direction is
// normal as the code grows: those edges stay grey, their numbers are in the tooltip.
const RED = '#c62828'
const GREY = '#8a96a3'
const MORE = '#dc3c3d'
const LESS = '#0aac23'
const n = (v: number) => v.toLocaleString()
const base = (p: string) => p.split('/').pop() ?? p

export function CouplingGraph(props: {
  view: 'modules' | 'files'
  modules: ModuleGraph
  files: FileGraph
  fileUrl: (p: string) => string | undefined
  /** Snapshot index to compare the module graph with, and its label (e.g. "Nov 2025"). */
  compare?: { index: number; label: string } | null
}) {
  const { view, modules, files, fileUrl, compare } = props
  const ref = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<string | null>(null)

  useEffect(() => {
    if (!ref.current) return
    const els: cytoscape.ElementDefinition[] = []
    const cmp = view === 'modules' && compare ? compare : null
    if (view === 'modules') {
      const maxLoc = Math.max(1, ...modules.nodes.map((m) => m.loc))
      const then = (series: number[] | undefined, now: number) => (cmp && series ? (series[cmp.index] ?? now) : now)
      const nowOf = new Map(modules.edges.map((e) => [`${e.from}>${e.to}`, e.imports]))
      const against = (from: string, to: string, imports: number) => imports < (nowOf.get(`${to}>${from}`) ?? 0)
      const change = (delta: number) => (delta > 0 ? 'more' : delta < 0 ? 'less' : 'same')
      const maxImp = Math.max(1, ...modules.edges.map((e) => Math.max(e.imports, then(e.series, e.imports))))
      for (const m of modules.nodes)
        els.push({
          data: {
            id: m.id,
            label: m.id,
            size: 28 + 52 * Math.sqrt(m.loc / maxLoc),
            hl: m.highlight ? (cmp ? 3 : 1) : 0,
            tip: `${m.id}: ${n(m.files)} files, ${n(m.loc)} lines of code`,
          },
        })
      for (const e of modules.edges) {
        const was = then(e.series, e.imports)
        const delta = e.imports - was
        const shown = cmp && (e.highlight || against(e.from, e.to, e.imports))
        els.push({
          data: {
            id: `${e.from}>${e.to}`,
            source: e.from,
            target: e.to,
            w: 1 + 9 * Math.sqrt(e.imports / maxImp),
            hl: cmp ? 0 : e.highlight ? 1 : 0,
            ch: !cmp ? '' : shown ? change(delta) : 'main',
            dash: 0,
            label: cmp ? (shown && delta ? `${delta > 0 ? '+' : '−'}${n(Math.abs(delta))}` : '') : e.highlight ? `${n(e.imports)} imports` : '',
            tip: cmp
              ? `${e.from} → ${e.to}: ${n(was)} import statements in ${cmp.label}, ${n(e.imports)} now`
              : `${e.from} → ${e.to}: ${n(e.imports)} import statements in ${n(e.files)} files`,
          },
        })
      }
      for (const e of cmp ? (modules.removed ?? []) : []) {
        if (!cmp) break
        const was = e.series[cmp.index] ?? 0
        if (!was) continue
        const shown = e.highlight || (nowOf.get(`${e.to}>${e.from}`) ?? 0) > 0  // it went against an edge that is still there
        els.push({
          data: {
            id: `${e.from}>${e.to}`,
            source: e.from,
            target: e.to,
            w: 1 + 9 * Math.sqrt(was / maxImp),
            hl: 0,
            ch: shown ? 'less' : 'main',
            dash: 1,
            label: shown ? `−${n(was)}` : '',
            tip: `${e.from} → ${e.to}: ${n(was)} import statements in ${cmp.label}, none now`,
          },
        })
      }
    } else {
      // fixed layout: one block per module, side by side; inside a block a grid, linked (red) files first
      const byMod = new Map<string, typeof files.nodes>()
      for (const f of files.nodes) byMod.set(f.module, [...(byMod.get(f.module) ?? []), f])
      const mods = [...byMod.keys()].sort((a, b) => byMod.get(b)!.length - byMod.get(a)!.length || a.localeCompare(b))
      const pos = new Map<string, { x: number; y: number }>()
      let x0 = 0
      for (const m of mods) {
        const fs = byMod.get(m)!.sort((a, b) => Number(b.highlight) - Number(a.highlight) || b.loc - a.loc || a.id.localeCompare(b.id))
        const cols = Math.max(1, Math.ceil(Math.sqrt(fs.length / 1.5)))
        fs.forEach((f, k) => pos.set(f.id, { x: x0 + (k % cols) * 120, y: Math.floor(k / cols) * 70 }))
        x0 += cols * 120 + 140
      }
      for (const m of mods) els.push({ data: { id: `mod:${m}`, label: m, tip: m } })
      const maxLoc = Math.max(1, ...files.nodes.map((f) => f.loc))
      for (const f of files.nodes)
        els.push({
          position: pos.get(f.id),
          data: {
            id: f.id,
            parent: `mod:${f.module}`,
            label: base(f.id),
            size: 10 + 22 * Math.sqrt(f.loc / maxLoc),
            hl: f.highlight ? 1 : 0,
            tip: `${f.id} · ${n(f.loc)} lines of code`,
          },
        })
      for (const e of files.edges)
        els.push({
          data: {
            id: `${e.from}>${e.to}`,
            source: e.from,
            target: e.to,
            w: e.highlight ? 2.5 : 1,
            hl: e.highlight ? 1 : e.cross ? 2 : 0,
            dash: 0,
            label: '',
            tip: `${base(e.from)} imports ${base(e.to)}${e.line ? ` (line ${e.line})` : ''}`,
          },
        })
    }

    const cy = cytoscape({
      container: ref.current,
      elements: els,
      wheelSensitivity: 0.2,
      style: [
        {
          selector: 'node',
          style: {
            width: 'data(size)',
            height: 'data(size)',
            'background-color': '#c9d3de',
            'border-width': 1,
            'border-color': '#7d8b99',
            label: 'data(label)',
            'font-size': view === 'modules' ? 12 : 9,
            color: '#1f2328',
            'text-valign': 'bottom',
            'text-margin-y': 4,
            'text-background-color': '#fff',
            'text-background-opacity': 0.8,
            'text-background-padding': '1px',
          },
        },
        { selector: 'node[hl = 1]', style: { 'background-color': '#f4b4b4', 'border-color': RED, 'border-width': 2.5 } },
        {
          selector: ':parent',
          style: {
            'background-color': '#f3f5f8',
            'background-opacity': 1,
            'border-color': '#c3ccd6',
            'border-width': 1,
            shape: 'round-rectangle',
            'text-valign': 'top',
            'text-margin-y': -4,
            'font-size': 12,
            'font-weight': 600,
            padding: '14px',
          },
        },
        {
          selector: 'edge',
          style: {
            width: 'data(w)',
            'line-color': GREY,
            opacity: 0.55,
            'curve-style': 'bezier',
            'target-arrow-shape': 'triangle',
            'target-arrow-color': GREY,
            'arrow-scale': 0.9,
            label: 'data(label)',
            'font-size': 11,
            'text-background-color': '#fff',
            'text-background-opacity': 1,
            'text-background-padding': '2px',
          },
        },
        { selector: 'edge[dash = 1]', style: { 'line-style': 'dashed' } },
        { selector: 'edge[hl = 1]', style: { 'line-color': RED, 'target-arrow-color': RED, opacity: 0.95, color: RED, 'z-index': 10 } },
        { selector: 'edge[hl = 2]', style: { 'line-color': '#9aa6b2', 'target-arrow-color': '#9aa6b2', opacity: 0.5 } },
        { selector: 'node[hl = 3]', style: { 'background-color': '#e8e8ed', 'border-color': '#1d1d1f', 'border-width': 3 } },
        { selector: 'edge[ch = "main"]', style: { opacity: 0.22 } },
        { selector: 'edge[ch = "same"]', style: { 'line-color': '#6e6e73', 'target-arrow-color': '#6e6e73', opacity: 0.6 } },
        { selector: 'edge[ch = "more"]', style: { 'line-color': MORE, 'target-arrow-color': MORE, opacity: 0.9, color: '#1d1d1f', 'z-index': 10 } },
        { selector: 'edge[ch = "less"]', style: { 'line-color': LESS, 'target-arrow-color': LESS, opacity: 0.9, color: '#1d1d1f', 'z-index': 10 } },
      ],
      layout:
        view === 'modules'
          ? { name: 'concentric', concentric: (nd: cytoscape.NodeSingular) => (nd.data('hl') ? 2 : 1), levelWidth: () => 1, minNodeSpacing: 60, animate: false }
          : { name: 'preset', padding: 30 },
    })
    cy.on('mouseover', 'node, edge', (ev) => setHover(ev.target.data('tip')))
    cy.on('mouseout', 'node, edge', () => setHover(null))
    cy.on('tap', 'node', (ev) => {
      const id = ev.target.id() as string
      const url = view === 'files' && !id.startsWith('mod:') ? fileUrl(id) : undefined
      if (url) window.open(url, '_blank', 'noreferrer')
    })
    return () => cy.destroy()
  }, [view, modules, files, fileUrl, compare])

  return (
    <div className="graph-wrap">
      <div ref={ref} className="graph" />
      <div className="graph-tip">{hover ?? 'Hover a node or line for details' + (view === 'files' ? '; click a file to open it.' : '.')}</div>
    </div>
  )
}
