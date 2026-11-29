import cytoscape from 'cytoscape'
import fcose from 'cytoscape-fcose'
import { useEffect, useRef, useState } from 'react'
import type { Issue, Overview } from './types'

cytoscape.use(fcose)

// The repo map: the largest folder modules (circle area ~ lines of code) and the import links between them
// (arrow importer -> imported, width ~ import statements). Modules in a top issue get a red ring; clicking one
// lists its issues. Colours as in CouplingGraph: red = problem, grey = context.
const RED = '#c62828'
const GREY = '#8a96a3'
const n = (v: number) => v.toLocaleString()
const pct = (a: number, b: number) => `${Math.round((100 * a) / Math.max(1, b))}%`

export function RepoMap(props: { overview: Overview; issues: Issue[]; onIssue: (id: string) => void }) {
  const { overview, issues, onIssue } = props
  const ref = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<string | null>(null)
  const [picked, setPicked] = useState<{ label: string; ids: string[] } | null>(null)
  const byId = new Map(issues.map((i) => [i.id, i]))
  const onIssueRef = useRef(onIssue)
  onIssueRef.current = onIssue

  useEffect(() => {
    if (!ref.current) return
    const rankOf = new Map(issues.map((i) => [i.id, i.rank]))
    const maxLoc = Math.max(1, ...overview.nodes.map((m) => m.loc))
    const maxImp = Math.max(1, ...overview.edges.map((e) => e.imports))
    const rank = (ids: string[]) => ids.map((id) => rankOf.get(id)).filter(Boolean).map((r) => `#${r}`).join(' ')
    const els: cytoscape.ElementDefinition[] = []
    // start on a circle (largest first) so the force layout gives the same picture on every load
    const k = overview.nodes.length
    overview.nodes.forEach((m, j) =>
      els.push({
        position: { x: 400 * Math.cos((2 * Math.PI * j) / k), y: 400 * Math.sin((2 * Math.PI * j) / k) },
        data: {
          id: m.id,
          label: m.id,
          size: 30 + 70 * Math.sqrt(m.loc / maxLoc),
          hl: m.issues.length ? 1 : 0,
          issues: m.issues,
          tip: `${m.id}: ${n(m.files)} files, ${n(m.loc)} lines of code${m.issues.length ? ` · in issue ${rank(m.issues)}, click to open` : ''}`,
        },
      }),
    )
    for (const e of overview.edges)
      els.push({
        data: {
          id: `${e.from}>${e.to}`,
          source: e.from,
          target: e.to,
          w: 1 + 8 * Math.sqrt(e.imports / maxImp),
          hl: e.issues.length ? 1 : 0,
          issues: e.issues,
          tip: `${e.from} → ${e.to}: ${n(e.imports)} import statements in ${n(e.files)} files${e.issues.length ? ` · in issue ${rank(e.issues)}` : ''}`,
        },
      })
    const container = ref.current
    const cy = cytoscape({
      container,
      elements: els,
      userZoomingEnabled: false, // the wheel scrolls the page, not the map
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
            'font-size': 14,
            color: '#1f2328',
            'text-valign': 'bottom',
            'text-margin-y': 4,
            'text-background-color': '#fff',
            'text-background-opacity': 0.8,
            'text-background-padding': '1px',
          },
        },
        { selector: 'node[hl = 1]', style: { 'background-color': '#f4b4b4', 'border-color': RED, 'border-width': 3 } },
        {
          selector: 'edge',
          style: {
            width: 'data(w)',
            'line-color': GREY,
            opacity: 0.4,
            'curve-style': 'bezier',
            'target-arrow-shape': 'triangle',
            'target-arrow-color': GREY,
            'arrow-scale': 0.8,
          },
        },
        { selector: 'edge[hl = 1]', style: { 'line-color': RED, 'target-arrow-color': RED, opacity: 0.85, 'z-index': 10 } },
        { selector: '.faded', style: { opacity: 0.12 } },
        { selector: 'edge.near', style: { opacity: 0.9 } },
      ],
      layout: {
        name: 'fcose',
        randomize: false, // from the circle above: deterministic
        animate: false,
        nodeRepulsion: 15000,
        idealEdgeLength: 90,
        edgeElasticity: 0.2,
        gravity: 0.25,
        nodeSeparation: 70,
        padding: 20,
      } as cytoscape.LayoutOptions,
    })
    // stretch the layout to the wide box so the labels stay readable after fitting
    const bb = cy.nodes().boundingBox({})
    const box = container.getBoundingClientRect()
    const sx = Math.min(2.2, Math.max(1, box.width / box.height / (bb.w / Math.max(1, bb.h))))
    cy.nodes().positions((nd) => ({ x: nd.position('x') * sx, y: nd.position('y') }))
    cy.fit(undefined, 24)
    // keep the labels at least ~11px on screen however far the fit zoomed out
    if (cy.zoom() < 0.8) cy.style().selector('node').style('font-size', 11 / cy.zoom()).update()
    cy.on('mouseover', 'node', (ev) => {
      const nb = ev.target.closedNeighborhood()
      cy.elements().not(nb).addClass('faded')
      nb.edges().addClass('near')
      setHover(ev.target.data('tip'))
    })
    cy.on('mouseover', 'edge', (ev) => setHover(ev.target.data('tip')))
    cy.on('mouseover', 'node[hl = 1], edge[hl = 1]', () => (container.style.cursor = 'pointer'))
    cy.on('mouseout', 'node, edge', () => {
      container.style.cursor = ''
      cy.elements().removeClass('faded near')
      setHover(null)
    })
    cy.on('tap', 'node, edge', (ev) => {
      const ids = ev.target.data('issues') as string[]
      if (!ids.length) return setPicked(null)
      if (ids.length === 1) onIssueRef.current(ids[0])
      setPicked({ label: ev.target.isNode() ? ev.target.id() : `${ev.target.data('source')} → ${ev.target.data('target')}`, ids })
    })
    cy.on('tap', (ev) => {
      if (ev.target === cy) setPicked(null)
    })
    // cytoscape misses the mouseout when the pointer leaves the box straight from a node
    const leave = () => {
      container.style.cursor = ''
      cy.elements().removeClass('faded near')
      setHover(null)
    }
    container.addEventListener('mouseleave', leave)
    return () => {
      container.removeEventListener('mouseleave', leave)
      cy.destroy()
    }
  }, [overview, issues])

  const { covered, total } = overview
  return (
    <section className="repomap">
      <h2 className="gtitle">
        Map of the codebase <span>{covered.modules} largest of {n(total.modules)} folders · {pct(covered.loc, total.loc)} of the code</span>
      </h2>
      <p className="muted">
        Each circle is a folder, sized by lines of code; an arrow A → B means code in A imports code in B, thicker = more imports.
        {overview.nodes.some((m) => m.issues.length) ? ' Red: folders and imports in a problem below; click one to open it.' : ''}
      </p>
      <div className="graph-wrap">
        <div ref={ref} className="graph mapgraph" />
        <div className="graph-tip">
          {hover ?? (picked ? (
            <>
              {picked.label}:{' '}
              {picked.ids.map((id) => (
                <button key={id} className="maplink" onClick={() => onIssue(id)}>
                  #{byId.get(id)?.rank} {byId.get(id)?.title ?? id}
                </button>
              ))}
            </>
          ) : (
            'Hover a folder or arrow for details; drag a folder to move it.'
          ))}
        </div>
      </div>
    </section>
  )
}
