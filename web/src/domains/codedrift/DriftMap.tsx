import cytoscape from 'cytoscape'
import { useEffect, useMemo, useRef, useState } from 'react'
import { month, num } from './data'
import { unionInstabilityLayout } from './layout'
import { EDGE_GREY, INK, POLARITY_COLOR, POLARITY_LABEL, SOFT, sideLabel } from './palette'
import type { DiffEdge, DiffModule, DriftStory, Polarity } from './types'

export type MapMode = 'diff' | 'before' | 'after'
export type EdgeScope = 'top' | 'drift' | 'all'

interface Props {
  modules: DiffModule[]
  edges: DiffEdge[]
  stories: DriftStory[]
  side: string
  sides: string[]
  beforeDate: string
  afterDate: string
  mode: MapMode
  scope: EdgeScope
  polarity: Polarity | 'all'
  story: DriftStory | null
  onSide: (s: string) => void
  onMode: (m: MapMode) => void
  onScope: (s: EdgeScope) => void
  onModule: (id: string) => void
}

/** Module graph of one side, before and after: stable positions (instability layers), edges coloured by kind of change. */
export function DriftMap(props: Props) {
  const { modules, edges, stories, side, sides, mode, scope, polarity, story } = props
  const box = useRef<HTMLDivElement>(null)
  const cyRef = useRef<cytoscape.Core | null>(null)
  const [hover, setHover] = useState<{ x: number; y: number; m: DiffModule } | null>(null)
  const onModule = useRef(props.onModule)
  useEffect(() => {
    onModule.current = props.onModule
  })

  const { sideMods, sideEdges, topEdges, topMods, minWeight } = useMemo(() => {
    const sideMods = modules.filter((m) => m.side === side)
    const ids = new Set(sideMods.map((m) => m.id))
    const sideEdges = edges.filter((e) => ids.has(e.source) && ids.has(e.target))
    const topEdges = new Set<string>()
    const topMods = new Set<string>()
    for (const st of stories.filter((s) => s.side === side && (polarity === 'all' || s.polarity === polarity)).slice(0, 12)) {
      st.modules.forEach((m) => topMods.add(m))
      st.edges.forEach(([s, t]) => topEdges.add(`${s}->${t}`))
    }
    const ws = sideEdges.map((e) => Math.max(e.before_weight, e.after_weight)).sort((a, b) => a - b)
    const minWeight = ws.length ? Math.max(4, ws[Math.floor(ws.length * 0.75)]) : 1
    return { sideMods, sideEdges, topEdges, topMods, minWeight }
  }, [modules, edges, stories, side, polarity])

  useEffect(() => {
    if (!box.current) return
    const maxLoc = Math.max(1, ...sideMods.map((m) => Math.max(m.after?.loc ?? 0, m.before?.loc ?? 0)))
    const maxW = Math.max(2, ...sideEdges.map((e) => Math.max(e.after_weight, e.before_weight)))
    const pos = unionInstabilityLayout(sideMods, sideEdges, { rows: 4, dx: 245, dy: 235 })
    const byId = new Map(sideMods.map((m) => [m.id, m]))
    const cy = cytoscape({
      container: box.current,
      layout: { name: 'preset', fit: true, padding: 42 },
      wheelSensitivity: 0.4,
      minZoom: 0.12,
      maxZoom: 3,
      elements: [
        ...sideMods.map((m) => ({
          data: {
            id: m.id,
            name: m.name.replace(/\//g, '/\n'),
            size: 28 + 66 * Math.sqrt(Math.max(m.after?.loc ?? 0, m.before?.loc ?? 0) / maxLoc),
            status: m.status,
          },
          position: { x: pos.get(m.id)?.x ?? 0, y: pos.get(m.id)?.y ?? 0 },
          classes: [m.foundation ? 'foundation' : '', `mod-${m.status}`].filter(Boolean).join(' '),
        })),
        ...sideEdges.map((e) => ({
          data: {
            id: `${e.source}->${e.target}`,
            source: e.source,
            target: e.target,
            bw: e.before_weight,
            aw: e.after_weight,
            w: Math.max(e.before_weight, e.after_weight),
            intoBase: !!byId.get(e.target)?.foundation,
            polarity: e.polarity,
            status: e.status,
            beforeBad: e.before_cycle || e.before_upward || e.before_boundary > 0 || e.before_layer > 0,
            afterBad: e.after_cycle || e.after_upward || e.after_boundary > 0 || e.after_layer > 0,
          },
          classes: `pol-${e.polarity} edge-${e.status}`,
        })),
      ],
      style: [
        {
          selector: 'node',
          style: {
            'background-color': '#f5f5f7',
            width: 'data(size)',
            height: 'data(size)',
            label: 'data(name)',
            'font-family': '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Inter, system-ui, sans-serif',
            'font-size': 17,
            'font-weight': 500,
            'text-wrap': 'wrap',
            'text-max-width': '160px',
            'text-overflow-wrap': 'anywhere',
            color: INK,
            'text-valign': 'bottom',
            'text-margin-y': 6,
            'border-width': 2,
            'border-color': '#c7c7cc',
            'text-background-color': '#ffffff',
            'text-background-opacity': 0.88,
            'text-background-padding': '2px',
          },
        },
        { selector: 'node.foundation', style: { shape: 'round-rectangle', 'border-width': 2.5, 'border-color': SOFT, 'background-color': '#eceef2' } },
        { selector: 'node.mod-added', style: { 'background-color': '#e3f6e8', 'border-color': POLARITY_COLOR.healthy, 'border-width': 2.5 } },
        { selector: 'node.mod-removed', style: { 'background-color': '#fafafc', 'border-color': '#aeaeb2', 'border-style': 'dashed' } },
        { selector: 'node.quiet', style: { opacity: 0.32 } },
        {
          selector: 'edge',
          style: {
            width: `mapData(w, 1, ${maxW}, 1.4, 7)`,
            'line-color': EDGE_GREY,
            'target-arrow-color': EDGE_GREY,
            'target-arrow-shape': 'triangle',
            'arrow-scale': 0.95,
            'curve-style': 'bezier',
            opacity: 0.5,
          },
        },
        { selector: 'edge.hidden, node.hidden', style: { display: 'none' } },
        ...(['healthy', 'restructuring', 'risky'] as Polarity[]).map((p) => ({
          selector: `edge.pol-${p}`,
          style: { 'line-color': POLARITY_COLOR[p], 'target-arrow-color': POLARITY_COLOR[p], opacity: 0.88, width: p === 'risky' ? 4 : 3.2 },
        })),
        {
          selector: 'edge.edge-added.pol-neutral',
          style: { 'line-color': POLARITY_COLOR.neutral, 'target-arrow-color': POLARITY_COLOR.neutral, 'line-style': 'dashed', opacity: 0.8, width: 2.2 },
        },
        { selector: 'edge.snap-bad', style: { 'line-color': POLARITY_COLOR.risky, 'target-arrow-color': POLARITY_COLOR.risky, opacity: 0.82 } },
        // after the colour rules, so a selected story fades everything else whatever its colour
        { selector: '.faded', style: { opacity: 0.07 } },
        { selector: 'node.ev-node', style: { 'border-width': 4, 'border-color': INK, opacity: 1 } },
        { selector: 'edge.ev-edge', style: { opacity: 1, width: 5, 'z-index': 12 } },
      ],
    })
    cy.on('mouseover', 'node', (ev) => {
      const p = ev.target.renderedPosition()
      const m = byId.get(ev.target.id())
      if (m) setHover({ x: p.x, y: p.y, m })
    })
    cy.on('mouseout', 'node', () => setHover(null))
    cy.on('pan zoom', () => setHover(null))
    cy.on('tap', 'node', (ev) => onModule.current(ev.target.id()))
    cyRef.current = cy
    return () => {
      cy.destroy()
      cyRef.current = null
    }
  }, [sideMods, sideEdges])

  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    cy.batch(() => {
      cy.elements().removeClass('hidden faded quiet ev-node ev-edge snap-bad')
      cy.nodes().forEach((n) => {
        const st = n.data('status')
        if (mode === 'before' && st === 'added') n.addClass('hidden')
        if (mode === 'after' && st === 'removed') n.addClass('hidden')
        if (mode === 'diff' && scope === 'top' && !story && topMods.size > 0 && !topMods.has(n.id())) n.addClass('quiet')
      })
      cy.edges().forEach((e) => {
        const bw = e.data('bw') as number
        const aw = e.data('aw') as number
        const pol = e.data('polarity') as Polarity
        if (mode === 'before' || mode === 'after') {
          if ((mode === 'before' ? bw : aw) < minWeight || e.data('intoBase')) e.addClass('hidden')
          if (e.data(mode === 'before' ? 'beforeBad' : 'afterBad')) e.addClass('snap-bad')
          return
        }
        if (scope === 'top' && !topEdges.has(e.id())) e.addClass('hidden')
        else if (scope === 'drift' && ((pol === 'neutral' && e.data('status') !== 'added') || Math.max(bw, aw) < minWeight)) e.addClass('hidden')
        else if (scope === 'all' && Math.max(bw, aw) < minWeight && pol === 'neutral') e.addClass('hidden')
        if (polarity !== 'all' && pol !== polarity) e.addClass('hidden')
      })
      if (story) {
        cy.elements().addClass('faded')
        story.modules.forEach((m) => cy.getElementById(m).removeClass('faded hidden quiet').addClass('ev-node'))
        story.edges.forEach(([s, t]) => cy.getElementById(`${s}->${t}`).removeClass('faded hidden').addClass('ev-edge'))
      }
    })
  }, [mode, scope, polarity, story, sideMods, topEdges, topMods, minWeight])

  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    const focus = story ? cy.elements('.ev-node, .ev-edge') : cy.elements().not('.hidden')
    if (focus.empty()) return
    if (focus.nodes().length <= 1) cy.animate({ center: { eles: focus }, zoom: Math.min(1.05, cy.zoom() * 1.4) }, { duration: 280 })
    else cy.animate({ fit: { eles: focus, padding: story ? 95 : 42 } }, { duration: 280 })
  }, [story, sideMods])

  return (
    <div className="cd-mapwrap">
      <div className="cd-toolbar">
        <div className="seg" role="group" aria-label="Snapshot">
          {(['diff', 'before', 'after'] as MapMode[]).map((m) => (
            <button key={m} className={mode === m ? 'on' : ''} onClick={() => props.onMode(m)}>
              {m === 'diff' ? 'Changes' : m === 'before' ? month(props.beforeDate) : month(props.afterDate)}
            </button>
          ))}
        </div>
        {sides.length > 1 && (
          <div className="seg" role="group" aria-label="Part of the code">
            {sides.map((s) => (
              <button key={s} className={s === side ? 'on' : ''} onClick={() => props.onSide(s)}>
                {sideLabel(s)}
              </button>
            ))}
          </div>
        )}
        {mode === 'diff' && (
          <div className="seg" role="group" aria-label="Which dependencies">
            {(
              [
                ['top', 'Top 12 stories'],
                ['drift', 'All changes'],
                ['all', 'Everything'],
              ] as [EdgeScope, string][]
            ).map(([k, label]) => (
              <button key={k} className={scope === k ? 'on' : ''} onClick={() => props.onScope(k)}>
                {label}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="cd-map">
        <div ref={box} className="cd-canvas" />
        {hover && (
          <div className="cd-tip" style={{ left: hover.x + 14, top: hover.y + 14 }}>
            <strong>{hover.m.name}</strong>
            <span className="muted">{hover.m.status === 'added' ? 'New module' : hover.m.status === 'removed' ? 'Removed module' : 'In both snapshots'}</span>
            {hover.m.extracted_from && <span style={{ color: POLARITY_COLOR.restructuring }}>Split off from {hover.m.extracted_from.split('/').slice(1).join('/')}</span>}
            <span>
              Lines: {num(hover.m.before?.loc ?? 0)} → {num(hover.m.after?.loc ?? 0)}
            </span>
            <span>
              Used by {hover.m.before?.fan_in ?? 0} → {hover.m.after?.fan_in ?? 0} modules · uses {hover.m.before?.fan_out ?? 0} → {hover.m.after?.fan_out ?? 0}
            </span>
          </div>
        )}
      </div>
      <div className="legend">
        {mode === 'diff' ? (
          <>
            {(['healthy', 'restructuring', 'risky'] as Polarity[]).map((p) => (
              <span key={p} className="cd-key">
                <span className="cd-line" style={{ background: POLARITY_COLOR[p] }} /> {POLARITY_LABEL[p]}
              </span>
            ))}
            <span className="cd-key">
              <span className="cd-line dashed" style={{ borderColor: POLARITY_COLOR.neutral }} /> New clean dependency
            </span>
          </>
        ) : (
          <span className="cd-key">
            <span className="cd-line" style={{ background: POLARITY_COLOR.risky }} /> Breaks a rule at this snapshot (cycle, leak, layering)
          </span>
        )}
        <span className="cd-key">
          <span className="sw" style={{ background: '#e3f6e8', border: `2px solid ${POLARITY_COLOR.healthy}`, borderRadius: '50%' }} /> New module
        </span>
        <span className="cd-key">
          <span className="sw" style={{ background: '#eceef2', border: `2px solid ${SOFT}` }} /> Base module (used by almost all)
        </span>
        <span className="muted">Arrows point from the user to the used module. Size is lines of code; scroll to zoom.</span>
      </div>
    </div>
  )
}
