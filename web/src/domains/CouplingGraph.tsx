import cytoscape from 'cytoscape'
import { useEffect, useRef, useState } from 'react'
import type { FileGraph, ModuleGraph } from './types'

// Red marks the problem; grey is context. Edges are directed (importer -> imported); width = import statements.
const RED = '#c62828'
const GREY = '#8a96a3'
const n = (v: number) => v.toLocaleString()
const base = (p: string) => p.split('/').pop() ?? p

export function CouplingGraph(props: { view: 'modules' | 'files'; modules: ModuleGraph; files: FileGraph; fileUrl: (p: string) => string | undefined }) {
  const { view, modules, files, fileUrl } = props
  const ref = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<string | null>(null)

  useEffect(() => {
    if (!ref.current) return
    const els: cytoscape.ElementDefinition[] = []
    if (view === 'modules') {
      const maxLoc = Math.max(1, ...modules.nodes.map((m) => m.loc))
      const maxImp = Math.max(1, ...modules.edges.map((e) => e.imports))
      for (const m of modules.nodes)
        els.push({
          data: {
            id: m.id,
            label: m.id,
            size: 28 + 52 * Math.sqrt(m.loc / maxLoc),
            hl: m.highlight ? 1 : 0,
            tip: `${m.id}: ${n(m.files)} files, ${n(m.loc)} lines of code`,
          },
        })
      for (const e of modules.edges)
        els.push({
          data: {
            id: `${e.from}>${e.to}`,
            source: e.from,
            target: e.to,
            w: 1 + 9 * Math.sqrt(e.imports / maxImp),
            hl: e.highlight ? 1 : 0,
            dash: 0,
            label: e.highlight ? `${n(e.imports)} imports` : '',
            tip: `${e.from} → ${e.to}: ${n(e.imports)} import statements in ${n(e.files)} files`,
          },
        })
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
  }, [view, modules, files, fileUrl])

  return (
    <div className="graph-wrap">
      <div ref={ref} className="graph" />
      <div className="graph-tip">{hover ?? 'Hover a node or line for details' + (view === 'files' ? '; click a file to open it.' : '.')}</div>
    </div>
  )
}
