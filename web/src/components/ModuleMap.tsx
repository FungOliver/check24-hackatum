import cytoscape from 'cytoscape'
import { useEffect, useMemo, useRef, useState } from 'react'
import { instabilityLayout } from '../layout'
import { COUPLING, CRITICAL, EDGE_GRAY, INK, INK_2, painColor } from '../palette'
import type { Graph, Issue, ModuleNode } from '../types'

interface Props {
  graph: Graph
  side: string
  issue: Issue | null
  selectedModule: string | null
  minWeight: number
  showFoundationEdges: boolean
  onSelectModule: (id: string | null) => void
}

interface Hover {
  x: number
  y: number
  m: ModuleNode
}

/** Edges an issue says should be removed ("cut": "a → b" on mutual-dependency findings). */
export function cutEdges(issue: Issue | null): Set<string> {
  const out = new Set<string>()
  for (const f of issue?.findings ?? []) {
    const cut = f.facts.cut
    if (typeof cut === 'string') out.add(cut.replace(' → ', '->'))
  }
  return out
}

export function ModuleMap({ graph, side, issue, selectedModule, minWeight, showFoundationEdges, onSelectModule }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const cyRef = useRef<cytoscape.Core | null>(null)
  const onSelect = useRef(onSelectModule)
  useEffect(() => {
    onSelect.current = onSelectModule
  }, [onSelectModule])
  const [hover, setHover] = useState<Hover | null>(null)

  const { mods, edges, byId } = useMemo(() => {
    const mods = graph.modules.filter((m) => m.side === side)
    const ids = new Set(mods.map((m) => m.id))
    const edges = graph.module_edges.filter((e) => ids.has(e.source) && ids.has(e.target))
    const byId = new Map(graph.modules.map((m) => [m.id, m]))
    return { mods, edges, byId }
  }, [graph, side])

  // Build the graph with the deterministic instability layout once per repo/side.
  useEffect(() => {
    if (!container.current) return
    const maxPain = Math.max(0, ...mods.map((m) => m.pain))
    const maxLoc = Math.max(1, ...mods.map((m) => m.loc))
    const maxW = Math.max(2, ...edges.map((e) => e.weight))
    const pos = instabilityLayout(mods, edges)
    const cy = cytoscape({
      container: container.current,
      layout: { name: 'preset', fit: true, padding: 30 },
      wheelSensitivity: 0.4,
      minZoom: 0.15,
      maxZoom: 3,
      elements: [
        ...mods.map((m) => ({
          data: {
            id: m.id,
            name: m.name.replace(/\//g, '/\n'),
            size: 30 + 80 * Math.sqrt(m.loc / maxLoc),
            color: painColor(m.pain, maxPain),
            instability: pos.get(m.id)?.instability ?? 0,
          },
          position: { x: pos.get(m.id)?.x ?? 0, y: pos.get(m.id)?.y ?? 0 },
          classes: m.foundation ? 'foundation' : '',
        })),
        ...edges.map((e) => ({
          data: {
            id: `${e.source}->${e.target}`,
            source: e.source,
            target: e.target,
            weight: e.weight,
            intoFoundation: !!byId.get(e.target)?.foundation,
          },
        })),
      ],
      style: [
        {
          selector: 'node',
          style: {
            'background-color': 'data(color)',
            width: 'data(size)',
            height: 'data(size)',
            label: 'data(name)',
            'font-size': 20,
            'font-weight': 500,
            'text-wrap': 'wrap',
            'text-max-width': '180px',
            'text-overflow-wrap': 'anywhere',
            color: INK,
            'text-valign': 'bottom',
            'text-margin-y': 5,
            'border-width': 1,
            'border-color': '#8aa4c2',
            'text-background-color': '#ffffff',
            'text-background-opacity': 0.75,
            'text-background-padding': '1px',
          },
        },
        { selector: 'node.foundation', style: { shape: 'round-rectangle', 'border-width': 3, 'border-color': INK_2 } },
        {
          selector: 'edge',
          style: {
            width: `mapData(weight, 1, ${maxW}, 1.2, 12)`,
            'line-color': EDGE_GRAY,
            'target-arrow-color': EDGE_GRAY,
            'target-arrow-shape': 'triangle',
            'arrow-scale': 1.1,
            'curve-style': 'bezier',
            opacity: 0.7,
          },
        },
        { selector: 'edge.hidden', style: { display: 'none' } },
        { selector: '.faded', style: { opacity: 0.1 } },
        { selector: 'edge.neighbor', style: { 'line-color': INK_2, 'target-arrow-color': INK_2, opacity: 0.85 } },
        { selector: 'node.issue-node', style: { 'border-width': 5, 'border-color': INK, opacity: 1 } },
        { selector: 'node.selected', style: { 'border-width': 6, 'border-color': INK, opacity: 1 } },
        {
          selector: 'edge.issue-edge',
          style: { 'line-color': INK, 'target-arrow-color': INK, opacity: 1, 'z-index': 10, width: 5 },
        },
        {
          selector: 'edge.cut-edge',
          style: {
            'line-color': CRITICAL,
            'target-arrow-color': CRITICAL,
            width: 7,
            label: 'cut',
            'font-size': 22,
            'font-weight': 'bold',
            color: CRITICAL,
            'text-background-color': '#ffffff',
            'text-background-opacity': 1,
            'text-background-padding': '2px',
          },
        },
        {
          selector: 'edge.coupling',
          style: {
            'line-style': 'dashed',
            'line-color': COUPLING,
            'target-arrow-shape': 'none',
            width: 5,
            opacity: 1,
            label: 'change together',
            'font-size': 20,
            color: INK,
            'text-background-color': '#ffffff',
            'text-background-opacity': 1,
          },
        },
      ],
    })

    cy.on('tap', 'node', (ev) => onSelect.current(ev.target.id()))
    cy.on('tap', (ev) => {
      if (ev.target === cy) onSelect.current(null)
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
  }, [mods, edges, byId])

  // Apply filters and highlights without re-running the layout.
  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    cy.batch(() => {
      cy.remove('edge.coupling')
      cy.elements().removeClass('faded issue-node issue-edge cut-edge selected hidden neighbor')
      cy.edges().forEach((e) => {
        if (e.data('weight') < minWeight || (!showFoundationEdges && e.data('intoFoundation'))) e.addClass('hidden')
      })
      if (issue) {
        const cuts = cutEdges(issue)
        const issueEdges = new Set(issue.edges.map(([s, t]) => `${s}->${t}`))
        cy.elements().addClass('faded')
        for (const id of issue.modules) cy.getElementById(id).removeClass('faded').addClass('issue-node')
        for (const id of issueEdges) {
          const e = cy.getElementById(id)
          e.removeClass('faded hidden').addClass('issue-edge')
          if (cuts.has(id)) e.addClass('cut-edge')
        }
        const sameSide = issue.modules.filter((m) => cy.getElementById(m).nonempty())
        if (issue.category === 'hidden_coupling' && sameSide.length === 2) {
          cy.add({ group: 'edges', data: { id: 'coupling', source: sameSide[0], target: sameSide[1] }, classes: 'coupling' })
        }
      } else if (selectedModule) {
        const node = cy.getElementById(selectedModule)
        if (node.nonempty()) {
          cy.elements().addClass('faded')
          const hood = node.closedNeighborhood()
          hood.removeClass('faded')
          node.connectedEdges().removeClass('hidden').addClass('neighbor')
        }
      }
      if (selectedModule) cy.getElementById(selectedModule).addClass('selected').removeClass('faded')
    })
  }, [issue, selectedModule, minWeight, showFoundationEdges, mods])

  // Zoom to the issue when one is selected.
  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    const focus = issue ? cy.elements('.issue-node, .issue-edge, .coupling') : cy.elements()
    if (focus.empty()) return
    if (focus.nodes().length <= 1) {
      // A single module (e.g. a hotspot): centre it instead of zooming it to fill the screen.
      cy.animate({ center: { eles: focus }, zoom: Math.min(1, cy.zoom() * 1.6) }, { duration: 350 })
    } else {
      cy.animate({ fit: { eles: focus, padding: issue ? 90 : 30 } }, { duration: 350 })
    }
  }, [issue, mods])

  return (
    <div className="map-wrap">
      <div ref={container} className="map" data-testid="module-map" />
      {hover && (
        <div className="tooltip" style={{ left: hover.x + 14, top: hover.y + 14 }}>
          <strong>{hover.m.name}</strong>
          {hover.m.foundation && <span className="muted"> · foundation</span>}
          <div>{hover.m.files} files · {hover.m.loc.toLocaleString()} LOC</div>
          <div>{hover.m.commits} file-commits · pain {hover.m.pain.toFixed(1)}</div>
          <div>depends on {hover.m.fan_out} · used by {hover.m.fan_in} modules</div>
          {hover.m.purpose && <div className="purpose">{hover.m.purpose}</div>}
        </div>
      )}
      <div className="legend" aria-label="Map legend">
        <div><span className="swatch ramp" /> module pain (darker = more)</div>
        <div><span className="swatch circle" /> size = lines of code</div>
        <div><span className="swatch square" /> foundation module (bottom row)</div>
        <div><span className="swatch updown">↑</span> higher = depends on others; lower = depended on</div>
        <div><span className="swatch line" /> dependency (width = references)</div>
        <div><span className="swatch line cut" /> <b>cut</b>: references to remove</div>
        <div><span className="swatch line dashed" /> change together, no dependency</div>
      </div>
    </div>
  )
}
