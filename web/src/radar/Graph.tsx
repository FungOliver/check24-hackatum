import cytoscape from 'cytoscape'
import { useEffect, useMemo, useRef, useState } from 'react'
import { EDGE_TYPE, fmt, type Problem, type Unit, type UnitEdge } from './api'

export const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)
const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim()

// Edge type is carried by line style (never colour alone); red is reserved for edges inside a cycle.
const STYLE: Record<string, 'solid' | 'dashed' | 'dotted'> = {
  code_import: 'solid',
  build_dependency: 'solid',
  api_call: 'dashed',
  messaging: 'dotted',
  shared_db: 'dotted',
  manual: 'dashed',
}

function dominant(types: Record<string, number>): string {
  return Object.entries(types).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0]?.[0] ?? 'code_import'
}

export function seqColor(t: number): string {
  // sequential blue ramp, light -> dark; t in [0, 1]
  const i = Math.max(0, Math.min(7, Math.round(t * 7)))
  return css(`--seq-${i}`)
}

export function Graph(props: {
  units: Unit[]
  edges: UnitEdge[]
  problems: Problem[]
  selected: string | null
  onSelect: (uid: string | null) => void
  onOpen?: (uid: string) => void
  // highlight affected units (and the dependencies involved); everything else is faded
  focus?: { units: Set<string>; edges?: Set<string> } | null
  onlyFocusEdges?: boolean
}) {
  const { units, edges, problems, selected, onSelect, onOpen, focus, onlyFocusEdges } = props
  const ref = useRef<HTMLDivElement>(null)
  const cyRef = useRef<cytoscape.Core | null>(null)
  const types = useMemo(() => [...new Set(edges.flatMap((e) => Object.keys(e.types)))].sort(), [edges])
  const maxEdgeW = useMemo(() => Math.min(200, Math.ceil(Math.max(1, ...edges.map((e) => e.weight)) / 4)), [edges])
  // dense graphs start with the thinnest edges hidden (at most ~120 visible); the slider shows them again
  useEffect(() => {
    const ws = edges.map((e) => e.weight).sort((a, b) => b - a)
    setMinW(ws.length > 120 ? Math.min(maxEdgeW, Math.ceil(ws[120])) : 0)
  }, [edges, maxEdgeW])
  const [hidden, setHidden] = useState<Set<string>>(new Set())
  const [minConf, setMinConf] = useState(0)
  const [minW, setMinW] = useState(0)
  const [metric, setMetric] = useState<'relative' | 'absolute'>('relative')
  const [hover, setHover] = useState<{ x: number; y: number; html: string } | null>(null)

  const cycleEdges = useMemo(() => {
    const s = new Set<string>()
    for (const p of problems) {
      if (p.kind !== 'cycle') continue
      for (const e of (p.detail.edges as { from: string; to: string }[]) ?? []) s.add(`${e.from}>${e.to}`)
    }
    return s
  }, [problems])
  const cutEdges = useMemo(() => {
    const s = new Set<string>()
    for (const p of problems) if (p.kind === 'cycle') for (const c of (p.detail.cut as [string, string, number][]) ?? []) s.add(`${c[0]}>${c[1]}`)
    return s
  }, [problems])

  useEffect(() => {
    if (!ref.current) return
    const shown = units.filter((u) => u.kloc > 0 || edges.some((e) => e.from === u.uid || e.to === u.uid))
    const maxV = Math.max(1e-9, ...shown.map((u) => u[metric]))
    const maxK = Math.max(1e-9, ...shown.map((u) => u.kloc))
    const ids = new Set(shown.map((u) => u.uid))
    const inFocus = (e: UnitEdge) => !focus || (focus.edges ? focus.edges.has(`${e.from}>${e.to}`) : focus.units.has(e.from) && focus.units.has(e.to))
    const visEdges = edges.filter(
      (e) => ids.has(e.from) && ids.has(e.to) && e.confidence >= minConf && (e.weight >= minW || (focus && inFocus(e))) &&
        Object.keys(e.types).some((t) => !hidden.has(t)) && (!onlyFocusEdges || inFocus(e)),
    )
    const maxW = Math.max(1, ...visEdges.map((e) => e.weight))
    const ink = css('--ink')
    const ink2 = css('--ink-2')
    const axis = css('--muted')
    const critical = css('--critical')
    const surface = css('--surface')
    const cy = cytoscape({
      container: ref.current,
      elements: [
        ...shown.map((u, i) => ({
          data: {
            id: u.uid,
            label: u.name,
            size: 22 + 36 * Math.sqrt(u.kloc / maxK),
            color: seqColor(Math.sqrt(u[metric] / maxV)),
            kind: u.kind,
          },
          position: { x: 300 + 220 * Math.cos((2 * Math.PI * i) / shown.length), y: 230 + 190 * Math.sin((2 * Math.PI * i) / shown.length) },
        })),
        ...visEdges.map((e) => {
          const key = `${e.from}>${e.to}`
          const t = dominant(e.types)
          return {
            data: {
              id: key,
              source: e.from,
              target: e.to,
              w: 1 + 4 * Math.sqrt(e.weight / maxW),
              style: STYLE[t] ?? 'solid',
              color: cycleEdges.has(key) ? critical : axis,
              label: cutEdges.has(key) && cutEdges.size <= 20 ? 'cut' : '',
              arrow: e.undirected ? 'none' : 'triangle',
              opacity: e.confidence < 0.6 ? 0.55 : 1,
            },
          }
        }),
      ],
      style: [
        {
          selector: 'node',
          style: {
            width: 'data(size)', height: 'data(size)', 'background-color': 'data(color)', label: 'data(label)',
            'font-size': 11, color: ink, 'text-valign': 'bottom', 'text-margin-y': 4,
            'text-background-color': surface, 'text-background-opacity': 0.85, 'text-background-padding': '2px',
            'border-width': 1.5, 'border-color': ink2,
          },
        },
        { selector: 'node[kind = "library"]', style: { shape: 'round-rectangle' } },
        { selector: 'node[kind = "frontend"]', style: { shape: 'round-diamond' } },
        { selector: 'node:selected', style: { 'border-width': 3, 'border-color': css('--accent') } },
        {
          selector: 'edge',
          style: {
            width: 'data(w)', 'line-color': 'data(color)', 'target-arrow-color': 'data(color)', 'target-arrow-shape': 'data(arrow)' as never,
            'curve-style': 'bezier', 'line-style': 'data(style)' as never, opacity: 'data(opacity)' as never, 'arrow-scale': 0.9,
            label: 'data(label)', 'font-size': 10, color: critical, 'font-weight': 700, 'text-background-color': surface, 'text-background-opacity': 1,
          },
        },
        { selector: '.faded', style: { opacity: 0.15 } },
        { selector: '.muted-el', style: { opacity: 0.12 } },
        { selector: 'node.affected', style: { 'border-width': 4, 'border-color': critical } },
      ],
      // small graphs: force layout; large ones: concentric rings by connectivity (no overlaps, labels stay readable)
      layout: (shown.length <= 8
        ? { name: 'cose', randomize: false, animate: false, nodeRepulsion: () => 12000, idealEdgeLength: () => 120, padding: 24 }
        : { name: 'concentric', animate: false, avoidOverlap: true, spacingFactor: 1.05, padding: 20, minNodeSpacing: 18,
            concentric: (n: cytoscape.NodeSingular) => n.degree(false), levelWidth: () => 6 }) as cytoscape.LayoutOptions,
      wheelSensitivity: 0.3,
      maxZoom: 1.4,
      minZoom: 0.2,
    })
    // keep labels and nodes legible when a big graph is fitted into the box
    const z = cy.zoom()
    if (z < 0.95) {
      const f = 1 / z
      cy.nodes().forEach((n) => { n.data('size', n.data('size') * Math.sqrt(f)) })
      cy.style().selector('node').style('font-size', Math.min(30, 11 * f)).style('text-margin-y', 4 * f).update()
      cy.style().selector('edge').style('arrow-scale', Math.min(2.2, 0.9 * Math.sqrt(f))).update()
    }
    if (focus) {
      cy.nodes().forEach((n) => { if (focus.units.has(n.id())) n.addClass('affected'); else n.addClass('muted-el') })
      cy.edges().forEach((ed) => {
        const e = edges.find((x) => `${x.from}>${x.to}` === ed.id())
        if (e && !inFocus(e)) ed.addClass('muted-el')
      })
    }
    cy.on('tap', 'node', (ev) => onSelect(ev.target.id()))
    cy.on('dbltap', 'node', (ev) => onOpen?.(ev.target.id()))
    cy.on('tap', (ev) => {
      if (ev.target === cy) onSelect(null)
    })
    cy.on('mouseover', 'node', (ev) => {
      const u = units.find((x) => x.uid === ev.target.id())
      if (!u) return
      const p = ev.renderedPosition
      setHover({ x: p.x, y: p.y, html: `<b>${esc(u.name)}</b> · ${esc(u.kind)}<br/>${fmt(u.kloc)} KLOC · ${u.files} files<br/>absolute ${fmt(u.absolute)} · relative ${fmt(u.relative, 2)}${u.depth?.deeper ? '<br/><span style="opacity:.7">double-click: open its parts</span>' : ''}` })
      cy.elements().addClass('faded')
      ev.target.closedNeighborhood().removeClass('faded')
    })
    cy.on('mouseover', 'edge', (ev) => {
      const e = edges.find((x) => `${x.from}>${x.to}` === ev.target.id())
      if (!e) return
      const p = ev.renderedPosition
      const types = Object.entries(e.types).map(([t, w]) => `${EDGE_TYPE[t] ?? t} ×${fmt(w, 0)}`).join(', ')
      const sample = e.samples[0] ? `<br/><span class="mono">${esc(e.samples[0][0])} → ${esc(e.samples[0][1])}</span>` : ''
      setHover({ x: p.x, y: p.y, html: `<b>${esc(e.from)} → ${esc(e.to)}</b><br/>${types}<br/>confidence ${fmt(e.confidence, 2)}${cycleEdges.has(ev.target.id()) ? '<br/><b style="color:var(--critical)">part of a cycle</b>' : ''}${sample}` })
    })
    cy.on('mouseout', 'node, edge', () => {
      setHover(null)
      cy.elements().removeClass('faded')
    })
    cyRef.current = cy
    return () => cy.destroy()
  }, [units, edges, hidden, minConf, minW, metric, cycleEdges, cutEdges, onSelect, onOpen, focus, onlyFocusEdges])

  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    cy.nodes().unselect()
    if (selected) cy.getElementById(selected).select()
  }, [selected, units, edges, hidden, minConf, metric])

  return (
    <div>
      <div className="row small" style={{ marginBottom: 6 }}>
        <span className="muted">Edges:</span>
        {types.map((t) => (
          <label key={t} className="row" style={{ gap: 3 }}>
            <input type="checkbox" checked={!hidden.has(t)} onChange={() => setHidden((h) => { const n = new Set(h); if (n.has(t)) n.delete(t); else n.add(t); return n })} />
            {EDGE_TYPE[t] ?? t}
          </label>
        ))}
        <label className="row" style={{ gap: 3 }} title="API, messaging and database edges are heuristic and carry a confidence">
          <input type="checkbox" checked={minConf > 0} onChange={() => setMinConf((c) => (c > 0 ? 0 : 0.6))} /> hide low-confidence
        </label>
        <label className="row" style={{ gap: 3 }} title="hide thin edges (fewer file-level references)">
          min weight <input type="range" min={0} max={maxEdgeW} step={1} value={minW} onChange={(e) => setMinW(Number(e.target.value))} style={{ width: 90 }} /> {minW}
        </label>
        <span className="grow" />
        <span className="muted">Colour:</span>
        <span className="seg">
          <button className={metric === 'relative' ? 'on' : ''} onClick={() => setMetric('relative')}>relative</button>
          <button className={metric === 'absolute' ? 'on' : ''} onClick={() => setMetric('absolute')}>absolute</button>
        </span>
      </div>
      <div style={{ position: 'relative' }}>
        <div ref={ref} className="graph" />
        {hover && <div className="tip" style={{ left: hover.x + 14, top: hover.y + 10 }} dangerouslySetInnerHTML={{ __html: hover.html }} />}
      </div>
      <div className="legend">
        <span>size = KLOC</span>
        <span>
          {metric} score: low
          <span className="ramp">{[0, 1, 2, 3, 4, 5, 6, 7].map((i) => <span key={i} style={{ background: `var(--seq-${i})` }} />)}</span>
          high
        </span>
        <span><span className="sw" />import / build</span>
        <span><span className="sw" style={{ borderTopStyle: 'dashed' }} />API call</span>
        <span><span className="sw" style={{ borderTopStyle: 'dotted' }} />messaging / DB</span>
        <span><span className="sw" style={{ borderTopColor: 'var(--critical)' }} />in a cycle (<span className="cut">cut</span> = cheapest edge to remove)</span>
        <span>● service ◆ frontend ▢ library</span>
        {focus && <span><span className="dot" style={{ border: '3px solid var(--critical)', width: 12, height: 12 }} />affected by the selected problem</span>}
      </div>
    </div>
  )
}
