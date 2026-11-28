import cytoscape from 'cytoscape'
import { useEffect, useMemo, useRef, useState } from 'react'
import { unionInstabilityLayout } from '../layout'
import { EDGE_GRAY, INK, INK_2, POLARITY_COLOR } from '../palette'
import type { DiffEdge, DiffModule, DriftStory, Polarity } from '../types'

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
  edgeScope: EdgeScope
  polarityFilter: Polarity | 'all'
  selectedStory: DriftStory | null
  onSide: (s: string) => void
  onMode: (m: MapMode) => void
  onEdgeScope: (s: EdgeScope) => void
}

interface Hover {
  x: number
  y: number
  m: DiffModule
}

export function DriftMap({
  modules,
  edges,
  stories,
  side,
  sides,
  beforeDate,
  afterDate,
  mode,
  edgeScope,
  polarityFilter,
  selectedStory,
  onSide,
  onMode,
  onEdgeScope,
}: Props) {
  const container = useRef<HTMLDivElement>(null)
  const cyRef = useRef<cytoscape.Core | null>(null)
  const [hover, setHover] = useState<Hover | null>(null)

  const { sideMods, sideEdges, topEdgeIds, topModIds, adaptiveMinWeight } = useMemo(() => {
    const sideMods = modules.filter((m) => m.side === side)
    const ids = new Set(sideMods.map((m) => m.id))
    const sideEdges = edges.filter((e) => ids.has(e.source) && ids.has(e.target))

    const topEdgeIds = new Set<string>()
    const topModIds = new Set<string>()
    const sideStories = stories
      .filter((s) => s.side === side && (polarityFilter === 'all' || s.polarity === polarityFilter))
      .slice(0, 12)
    for (const st of sideStories) {
      for (const m of st.modules) topModIds.add(m)
      for (const [s, t] of st.edges) topEdgeIds.add(`${s}->${t}`)
    }

    const weights = sideEdges.map((e) => Math.max(e.before_weight, e.after_weight)).sort((a, b) => a - b)
    const adaptiveMinWeight = weights.length ? Math.max(4, weights[Math.floor(weights.length * 0.75)]) : 1

    return { sideMods, sideEdges, topEdgeIds, topModIds, adaptiveMinWeight }
  }, [modules, edges, stories, side, polarityFilter])

  useEffect(() => {
    if (!container.current) return
    const maxLoc = Math.max(1, ...sideMods.map((m) => Math.max(m.after?.loc ?? 0, m.before?.loc ?? 0)))
    const maxW = Math.max(2, ...sideEdges.map((e) => Math.max(e.after_weight, e.before_weight)))
    const pos = unionInstabilityLayout(sideMods, sideEdges, { rows: 4, dx: 245, dy: 235 })
    const byId = new Map(sideMods.map((m) => [m.id, m]))

    const cy = cytoscape({
      container: container.current,
      layout: { name: 'preset', fit: true, padding: 42 },
      wheelSensitivity: 0.4,
      minZoom: 0.15,
      maxZoom: 3,
      elements: [
        ...sideMods.map((m) => {
          const loc = Math.max(m.after?.loc ?? 0, m.before?.loc ?? 0)
          return {
            data: {
              id: m.id,
              name: m.name.replace(/\//g, '/\n'),
              size: 28 + 66 * Math.sqrt(loc / maxLoc),
              status: m.status,
              foundation: m.foundation,
            },
            position: { x: pos.get(m.id)?.x ?? 0, y: pos.get(m.id)?.y ?? 0 },
            classes: [m.foundation ? 'foundation' : '', `mod-${m.status}`].filter(Boolean).join(' '),
          }
        }),
        ...sideEdges.map((e) => ({
          data: {
            id: `${e.source}->${e.target}`,
            source: e.source,
            target: e.target,
            before_weight: e.before_weight,
            after_weight: e.after_weight,
            max_weight: Math.max(e.before_weight, e.after_weight),
            into_foundation: !!(byId.get(e.target)?.foundation),
            polarity: e.polarity,
            status: e.status,
            before_bad: e.before_cycle || e.before_upward || e.before_boundary > 0 || e.before_layer > 0,
            after_bad: e.after_cycle || e.after_upward || e.after_boundary > 0 || e.after_layer > 0,
          },
          classes: `pol-${e.polarity} edge-${e.status}`,
        })),
      ],
      style: [
        {
          selector: 'node',
          style: {
            'background-color': '#F5F5F7',
            width: 'data(size)',
            height: 'data(size)',
            label: 'data(name)',
            'font-family': '-apple-system, BlinkMacSystemFont, system-ui, sans-serif',
            'font-size': 18,
            'font-weight': 500,
            'text-wrap': 'wrap',
            'text-max-width': '160px',
            'text-overflow-wrap': 'anywhere',
            color: INK,
            'text-valign': 'bottom',
            'text-margin-y': 6,
            'border-width': 2,
            'border-color': '#C7C7CC',
            'text-background-color': '#ffffff',
            'text-background-opacity': 0.88,
            'text-background-padding': '2px',
          },
        },
        {
          selector: 'node.foundation',
          style: { shape: 'round-rectangle', 'border-width': 2.5, 'border-color': INK_2, 'background-color': '#ECEEF2' },
        },
        {
          selector: 'node.mod-added',
          style: { 'background-color': '#EAF7EE', 'border-color': POLARITY_COLOR.healthy, 'border-width': 2.5 },
        },
        {
          selector: 'node.mod-removed',
          style: { 'background-color': '#FAFAFC', 'border-color': '#AEAEB2', 'border-style': 'dashed' },
        },
        {
          selector: 'node.quiet',
          style: { opacity: 0.36 },
        },
        {
          selector: 'edge',
          style: {
            width: `mapData(max_weight, 1, ${maxW}, 1.4, 7)`,
            'line-color': EDGE_GRAY,
            'target-arrow-color': EDGE_GRAY,
            'target-arrow-shape': 'triangle',
            'arrow-scale': 0.95,
            'curve-style': 'bezier',
            opacity: 0.5,
          },
        },
        { selector: 'edge.hidden, node.hidden', style: { display: 'none' } },
        { selector: '.faded', style: { opacity: 0.08 } },
        {
          selector: 'edge.pol-healthy',
          style: {
            'line-color': POLARITY_COLOR.healthy,
            'target-arrow-color': POLARITY_COLOR.healthy,
            opacity: 0.88,
            width: 3.5,
          },
        },
        {
          selector: 'edge.pol-restructuring',
          style: {
            'line-color': POLARITY_COLOR.restructuring,
            'target-arrow-color': POLARITY_COLOR.restructuring,
            opacity: 0.78,
            width: 3,
          },
        },
        {
          selector: 'edge.pol-risky',
          style: {
            'line-color': POLARITY_COLOR.risky,
            'target-arrow-color': POLARITY_COLOR.risky,
            opacity: 0.92,
            width: 4,
          },
        },
        {
          selector: 'edge.edge-added.pol-neutral',
          style: {
            'line-color': POLARITY_COLOR.neutral,
            'target-arrow-color': POLARITY_COLOR.neutral,
            'line-style': 'dashed',
            opacity: 0.8,
            width: 2.2,
          },
        },
        {
          selector: 'edge.snap-bad',
          style: {
            'line-color': POLARITY_COLOR.risky,
            'target-arrow-color': POLARITY_COLOR.risky,
            opacity: 0.82,
          },
        },
        {
          selector: 'node.ev-node',
          style: { 'border-width': 4, 'border-color': INK, opacity: 1 },
        },
        {
          selector: 'edge.ev-edge',
          style: { opacity: 1, width: 5, 'z-index': 12 },
        },
      ],
    })

    cy.on('mouseover', 'node', (ev) => {
      const p = ev.target.renderedPosition()
      const m = byId.get(ev.target.id())
      if (m) setHover({ x: p.x, y: p.y, m })
    })
    cy.on('mouseout', 'node', () => setHover(null))
    cy.on('pan zoom', () => setHover(null))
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
        if (mode === 'diff' && edgeScope === 'top' && !selectedStory && topModIds.size > 0 && !topModIds.has(n.id())) {
          n.addClass('quiet')
        }
      })

      cy.edges().forEach((e) => {
        const bw = e.data('before_weight') as number
        const aw = e.data('after_weight') as number
        const pol = e.data('polarity') as Polarity
        const intoFound = e.data('into_foundation') as boolean
        if (mode === 'before') {
          if (bw < adaptiveMinWeight || intoFound) e.addClass('hidden')
          if (e.data('before_bad')) e.addClass('snap-bad')
        } else if (mode === 'after') {
          if (aw < adaptiveMinWeight || intoFound) e.addClass('hidden')
          if (e.data('after_bad')) e.addClass('snap-bad')
        } else {
          if (edgeScope === 'top') {
            if (!topEdgeIds.has(e.id())) e.addClass('hidden')
          } else if (edgeScope === 'drift') {
            if ((pol === 'neutral' && e.data('status') !== 'added') || Math.max(bw, aw) < adaptiveMinWeight) {
              e.addClass('hidden')
            }
          } else if (Math.max(bw, aw) < adaptiveMinWeight && pol === 'neutral') {
            e.addClass('hidden')
          }
          if (polarityFilter !== 'all' && pol !== polarityFilter) e.addClass('hidden')
        }
      })

      if (selectedStory) {
        cy.elements().addClass('faded')
        for (const mid of selectedStory.modules) {
          cy.getElementById(mid).removeClass('faded hidden quiet').addClass('ev-node')
        }
        for (const [s, t] of selectedStory.edges) {
          cy.getElementById(`${s}->${t}`).removeClass('faded hidden').addClass('ev-edge')
        }
      }
    })
  }, [mode, edgeScope, polarityFilter, selectedStory, sideMods, topEdgeIds, topModIds, adaptiveMinWeight])

  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    const focus = selectedStory ? cy.elements('.ev-node, .ev-edge') : cy.elements().not('.hidden')
    if (focus.empty()) return
    if (focus.nodes().length <= 1) {
      cy.animate({ center: { eles: focus }, zoom: Math.min(1.05, cy.zoom() * 1.4) }, { duration: 280 })
    } else {
      cy.animate({ fit: { eles: focus, padding: selectedStory ? 95 : 42 } }, { duration: 280 })
    }
  }, [selectedStory, sideMods])

  return (
    <div className="map-card">
      <div ref={container} className="map-canvas" data-testid="drift-map" />

      <div className="floating-bar">
        <div className="floating-group">
          <div className="segmented">
            {(['diff', 'before', 'after'] as MapMode[]).map((m) => (
              <button key={m} className={mode === m ? 'on' : ''} onClick={() => onMode(m)}>
                {m === 'diff' ? 'Diff' : m === 'before' ? `Before (${beforeDate.slice(0, 7)})` : `After (${afterDate.slice(0, 7)})`}
              </button>
            ))}
          </div>
          {sides.length > 1 && (
            <div className="segmented">
              {sides.map((s) => (
                <button key={s} className={s === side ? 'on' : ''} onClick={() => onSide(s)}>
                  {s.charAt(0).toUpperCase() + s.slice(1)}
                </button>
              ))}
            </div>
          )}
        </div>

        {mode === 'diff' && (
          <div className="floating-group">
            <div className="segmented">
              <button className={edgeScope === 'top' ? 'on' : ''} onClick={() => onEdgeScope('top')}>
                Top impact
              </button>
              <button className={edgeScope === 'drift' ? 'on' : ''} onClick={() => onEdgeScope('drift')}>
                Major drift
              </button>
              <button className={edgeScope === 'all' ? 'on' : ''} onClick={() => onEdgeScope('all')}>
                All
              </button>
            </div>
          </div>
        )}
      </div>

      {hover && (
        <div className="map-tooltip" style={{ left: hover.x + 14, top: hover.y + 14 }}>
          <div style={{ fontWeight: 600 }}>
            {hover.m.name} <span className="muted">({hover.m.status})</span>
          </div>
          {hover.m.extracted_from && (
            <div className="tiny" style={{ color: POLARITY_COLOR.restructuring }}>
              Split from {hover.m.extracted_from.split('/').slice(1).join('/')}
            </div>
          )}
          <div className="small muted tabular" style={{ marginTop: 4 }}>
            LOC: {hover.m.before?.loc.toLocaleString() ?? 0} → {hover.m.after?.loc.toLocaleString() ?? 0}
          </div>
          <div className="small muted tabular">
            Fan-in: {hover.m.before?.fan_in ?? 0} → {hover.m.after?.fan_in ?? 0} · Out: {hover.m.before?.fan_out ?? 0} →{' '}
            {hover.m.after?.fan_out ?? 0}
          </div>
        </div>
      )}

      <div className="floating-legend">
        <span>
          <span className="legend-dot" style={{ background: POLARITY_COLOR.healthy }} />
          Healthy
        </span>
        <span>
          <span className="legend-dot" style={{ background: POLARITY_COLOR.restructuring }} />
          Split-exposed
        </span>
        <span>
          <span className="legend-dot" style={{ background: POLARITY_COLOR.risky }} />
          Net-new risk
        </span>
        <span>
          <span className="legend-dot" style={{ background: POLARITY_COLOR.neutral }} />
          Clean growth
        </span>
      </div>
    </div>
  )
}
