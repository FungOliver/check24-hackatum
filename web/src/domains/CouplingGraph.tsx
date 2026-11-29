import cytoscape from 'cytoscape'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Direction, FileGraph, IssueFile, ModuleGraph } from './types'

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

interface ModuleDepRow {
  peer: string
  from: string
  to: string
  imports: number
  files: number
  highlight: boolean
  was?: number
  delta?: number
  removed?: boolean
  direction?: Direction
}

interface FileDepRow {
  peer: string
  peerModule?: string
  line: number
  cross: boolean
  highlight: boolean
  inGraph: boolean
}

export function CouplingGraph(props: {
  view: 'modules' | 'files'
  modules: ModuleGraph
  files: FileGraph
  directions?: Direction[]
  issueFiles?: IssueFile[]
  fileUrl: (p: string, line?: number) => string | undefined
  hasTour?: (p: string) => boolean
  onOpenTour?: (p: string, line?: number) => void
  /** Snapshot index to compare the module graph with, and its label (e.g. "Nov 2025"). */
  compare?: { index: number; label: string } | null
}) {
  const { view, modules, files, directions, issueFiles, fileUrl, hasTour, onOpenTour, compare } = props
  const ref = useRef<HTMLDivElement>(null)
  const cyRef = useRef<cytoscape.Core | null>(null)
  const [hover, setHover] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [expandedEdge, setExpandedEdge] = useState<string | null>(null)

  // Clear selection when switching views or issues
  useEffect(() => {
    setSelectedId(null)
    setExpandedEdge(null)
  }, [view, modules, files])

  // Collapse any expanded edge when switching to a different node
  useEffect(() => {
    setExpandedEdge(null)
  }, [selectedId])

  // Close popup on Escape
  useEffect(() => {
    if (!selectedId) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setSelectedId(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [selectedId])

  const resetZoom = useCallback(() => {
    const cy = cyRef.current
    if (!cy) return
    const eles = cy.elements()
    if (eles.empty()) return
    cy.stop(true)
    cy.animate({ fit: { eles, padding: 30 } }, { duration: 260 })
  }, [])

  const zoomBy = useCallback((factor: number) => {
    const cy = cyRef.current
    if (!cy) return
    cy.stop(true)
    const cx = cy.width() / 2
    const cyH = cy.height() / 2
    const curZoom = cy.zoom()
    const nextZoom = Math.max(cy.minZoom(), Math.min(cy.maxZoom(), curZoom * factor))
    const curPan = cy.pan()
    const ratio = nextZoom / curZoom
    const nextPan = {
      x: cx - (cx - curPan.x) * ratio,
      y: cyH - (cyH - curPan.y) * ratio,
    }
    cy.animate({ zoom: nextZoom, pan: nextPan }, { duration: 180 })
  }, [])

  useEffect(() => {
    if (!ref.current) return
    const container = ref.current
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
            tip: `${m.id}: ${n(m.files)} files, ${n(m.loc)} lines of code · click for dependencies`,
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
        const shown = e.highlight || (nowOf.get(`${e.to}>${e.from}`) ?? 0) > 0 // it went against an edge that is still there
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
            tip: `${f.id} · ${n(f.loc)} lines of code · click for dependencies`,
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
      container,
      elements: els,
      wheelSensitivity: 0.2,
      minZoom: 0.08,
      maxZoom: 3.5,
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
        { selector: '.faded', style: { opacity: 0.14 } },
        { selector: 'edge.near', style: { opacity: 0.95 } },
        { selector: 'node.picked', style: { 'border-color': '#0071e3', 'border-width': 3.5 } },
      ],
      layout:
        view === 'modules'
          ? { name: 'concentric', concentric: (nd: cytoscape.NodeSingular) => (nd.data('hl') ? 2 : 1), levelWidth: () => 1, minNodeSpacing: 60, animate: false }
          : { name: 'preset', padding: 30 },
    })
    cyRef.current = cy

    const selectable = view === 'modules' ? 'node' : 'node:childless'
    cy.on('mouseover', 'node, edge', (ev) => setHover(ev.target.data('tip')))
    cy.on('mouseover', selectable, () => (container.style.cursor = 'pointer'))
    cy.on('mouseout', 'node, edge', () => {
      container.style.cursor = ''
      setHover(null)
    })
    cy.on('tap', selectable, (ev) => {
      const id = ev.target.id() as string
      if (id.startsWith('mod:')) return
      setSelectedId((prev) => (prev === id ? null : id))
    })
    cy.on('tap', (ev) => {
      if (ev.target === cy) setSelectedId(null)
    })

    const leave = () => {
      container.style.cursor = ''
      setHover(null)
    }
    container.addEventListener('mouseleave', leave)
    return () => {
      container.removeEventListener('mouseleave', leave)
      cyRef.current = null
      cy.destroy()
    }
  }, [view, modules, files, compare])

  // Highlight selected node and its immediate neighborhood without re-running layout
  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    cy.elements().removeClass('faded near picked')
    if (!selectedId) return
    const node = cy.getElementById(selectedId)
    if (!node.length) return
    const nb = node.closedNeighborhood()
    cy.elements().not(nb).not(':parent').addClass('faded')
    nb.edges().addClass('near')
    node.addClass('picked')
  }, [selectedId, view, modules, files, compare])

  // Build popup data for the currently selected node
  const moduleDetail = useMemo(() => {
    if (view !== 'modules' || !selectedId) return null
    const node = modules.nodes.find((m) => m.id === selectedId)
    if (!node) return null
    const cmp = compare ?? null
    const dirByKey = new Map((directions ?? []).map((d) => [`${d.from}>${d.to}`, d]))
    const outgoing: ModuleDepRow[] = []
    const incoming: ModuleDepRow[] = []
    for (const e of modules.edges) {
      if (e.from !== selectedId && e.to !== selectedId) continue
      const was = cmp && e.series ? (e.series[cmp.index] ?? e.imports) : undefined
      const row: ModuleDepRow = {
        peer: e.from === selectedId ? e.to : e.from,
        from: e.from,
        to: e.to,
        imports: e.imports,
        files: e.files,
        highlight: e.highlight,
        was,
        delta: was !== undefined ? e.imports - was : undefined,
        direction: dirByKey.get(`${e.from}>${e.to}`),
      }
      if (e.from === selectedId) outgoing.push(row)
      else incoming.push(row)
    }
    if (cmp) {
      for (const e of modules.removed ?? []) {
        if (e.from !== selectedId && e.to !== selectedId) continue
        const was = e.series[cmp.index] ?? 0
        if (!was) continue
        const row: ModuleDepRow = {
          peer: e.from === selectedId ? e.to : e.from,
          from: e.from,
          to: e.to,
          imports: 0,
          files: 0,
          highlight: e.highlight,
          was,
          delta: -was,
          removed: true,
        }
        if (e.from === selectedId) outgoing.push(row)
        else incoming.push(row)
      }
    }
    const sortRows = (rows: ModuleDepRow[]) =>
      rows.sort(
        (a, b) =>
          Number(b.highlight) - Number(a.highlight) ||
          Number(Boolean(a.removed)) - Number(Boolean(b.removed)) ||
          b.imports - a.imports ||
          (b.was ?? 0) - (a.was ?? 0) ||
          a.peer.localeCompare(b.peer),
      )
    return { node, outgoing: sortRows(outgoing), incoming: sortRows(incoming) }
  }, [view, selectedId, modules, directions, compare])

  const fileDetail = useMemo(() => {
    if (view !== 'files' || !selectedId) return null
    const node = files.nodes.find((f) => f.id === selectedId)
    if (!node) return null
    const nodeMap = new Map(files.nodes.map((f) => [f.id, f]))
    const issueFile = issueFiles?.find((f) => f.path === selectedId)
    const outMap = new Map<string, FileDepRow>()
    const inMap = new Map<string, FileDepRow>()
    for (const e of files.edges) {
      if (e.from === selectedId) {
        outMap.set(e.to, {
          peer: e.to,
          peerModule: nodeMap.get(e.to)?.module,
          line: e.line,
          cross: e.cross,
          highlight: e.highlight,
          inGraph: nodeMap.has(e.to),
        })
      } else if (e.to === selectedId) {
        inMap.set(e.from, {
          peer: e.from,
          peerModule: nodeMap.get(e.from)?.module,
          line: e.line,
          cross: e.cross,
          highlight: e.highlight,
          inGraph: nodeMap.has(e.from),
        })
      }
    }
    // Supplement with any additional cross-module sites saved in issue.directions
    for (const d of directions ?? []) {
      const isFocus = (d.role ?? 'back') !== 'main'
      for (const s of d.sites) {
        if (s.src === selectedId && !outMap.has(s.dst)) {
          outMap.set(s.dst, {
            peer: s.dst,
            peerModule: nodeMap.get(s.dst)?.module ?? d.to,
            line: s.line,
            cross: d.from !== d.to,
            highlight: isFocus,
            inGraph: nodeMap.has(s.dst),
          })
        } else if (s.dst === selectedId && !inMap.has(s.src)) {
          inMap.set(s.src, {
            peer: s.src,
            peerModule: nodeMap.get(s.src)?.module ?? d.from,
            line: s.line,
            cross: d.from !== d.to,
            highlight: isFocus,
            inGraph: nodeMap.has(s.src),
          })
        }
      }
    }
    const sortRows = (rows: FileDepRow[]) =>
      rows.sort(
        (a, b) =>
          Number(b.highlight) - Number(a.highlight) ||
          Number(b.cross) - Number(a.cross) ||
          base(a.peer).localeCompare(base(b.peer)) ||
          a.peer.localeCompare(b.peer),
      )
    return {
      node,
      issueFile,
      outgoing: sortRows([...outMap.values()]),
      incoming: sortRows([...inMap.values()]),
    }
  }, [view, selectedId, files, directions, issueFiles])

  const renderModuleRow = (r: ModuleDepRow) => {
    const key = `${r.from}>${r.to}`
    const targets = r.direction?.targets ?? []
    const isExpanded = expandedEdge === key
    return (
      <li key={key} className={`gpop-row${r.highlight ? ' hl' : ''}${r.removed ? ' gone' : ''}`}>
        <div className="gpop-row-main">
          <button className="gpop-peer" onClick={() => setSelectedId(r.peer)} title={`Inspect ${r.peer}`}>
            {r.highlight && <span className="gpop-dot" aria-hidden="true" />}
            <span>{r.peer}</span>
          </button>
          <span className="gpop-count">
            {r.removed ? (
              <>0 now · was {n(r.was ?? 0)}</>
            ) : (
              <>
                {n(r.imports)} {r.imports === 1 ? 'import' : 'imports'}
                {r.files > 0 ? ` · ${n(r.files)} ${r.files === 1 ? 'file' : 'files'}` : ''}
              </>
            )}
            {compare && r.delta !== undefined && r.delta !== 0 && (
              <span className={`gpop-delta ${r.delta > 0 ? 'more' : 'less'}`}>
                {r.delta > 0 ? `+${n(r.delta)}` : `−${n(Math.abs(r.delta))}`}
              </span>
            )}
          </span>
        </div>
        {targets.length > 0 && (
          <>
            <button className="gpop-expand" onClick={() => setExpandedEdge(isExpanded ? null : key)} aria-expanded={isExpanded}>
              {isExpanded ? 'Hide' : 'Show'} {targets.length} imported {targets.length === 1 ? 'class' : 'classes'} {isExpanded ? '▴' : '▾'}
            </button>
            {isExpanded && (
              <ul className="gpop-targets">
                {targets.map((t) => {
                  const tourAvail = hasTour?.(t.file)
                  const url = fileUrl(t.file)
                  return (
                    <li key={t.file}>
                      <span className="gpop-target-name">
                        {tourAvail && onOpenTour ? (
                          <button className="linkish" onClick={() => onOpenTour(t.file)} title={`${t.file}\nOpen in code tour`}>
                            {t.name}
                          </button>
                        ) : url ? (
                          <a href={url} target="_blank" rel="noreferrer" title={t.file}>
                            {t.name}
                          </a>
                        ) : (
                          <span title={t.file}>{t.name}</span>
                        )}
                        {t.public_api && <span className="gpop-pill api">API</span>}
                      </span>
                      <span className="gpop-target-num">{n(t.imports)}</span>
                    </li>
                  )
                })}
              </ul>
            )}
          </>
        )}
      </li>
    )
  }

  const renderFileRow = (r: FileDepRow, dir: 'out' | 'in') => {
    const lineFile = dir === 'out' ? selectedId! : r.peer
    const lineUrl = r.line ? fileUrl(lineFile, r.line) : undefined
    const peerUrl = fileUrl(r.peer)
    return (
      <li key={`${dir}:${r.peer}`} className={`gpop-row${r.highlight ? ' hl' : ''}`}>
        <div className="gpop-row-main">
          {r.inGraph ? (
            <button className="gpop-peer mono" onClick={() => setSelectedId(r.peer)} title={`${r.peer}\nClick to inspect its dependencies`}>
              {r.highlight && <span className="gpop-dot" aria-hidden="true" />}
              <span>{base(r.peer)}</span>
            </button>
          ) : peerUrl ? (
            <a className="gpop-peer mono" href={peerUrl} target="_blank" rel="noreferrer" title={r.peer}>
              {r.highlight && <span className="gpop-dot" aria-hidden="true" />}
              <span>{base(r.peer)}</span>
            </a>
          ) : (
            <span className="gpop-peer mono" title={r.peer}>
              {r.highlight && <span className="gpop-dot" aria-hidden="true" />}
              <span>{base(r.peer)}</span>
            </span>
          )}
          <span className="gpop-count">
            {r.cross && r.peerModule && <span className="gpop-pill">{r.peerModule}</span>}
            {r.line > 0 &&
              (lineUrl ? (
                <a className="gpop-line" href={lineUrl} target="_blank" rel="noreferrer" title={`Open ${lineFile} at line ${r.line}`}>
                  L{r.line}
                </a>
              ) : (
                <span className="gpop-line">L{r.line}</span>
              ))}
          </span>
        </div>
      </li>
    )
  }

  const hasPopup = Boolean(moduleDetail || fileDetail)

  return (
    <div className="graph-wrap">
      <div className="graph-stage">
        <div ref={ref} className="graph" />
        <div className={`graph-zoom${hasPopup ? ' shifted' : ''}`} role="group" aria-label="Graph zoom controls">
          <button type="button" onClick={() => zoomBy(1.3)} aria-label="Zoom in" title="Zoom in">
            <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true">
              <path d="M8 3.25v9.5M3.25 8h9.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </button>
          <button type="button" onClick={() => zoomBy(1 / 1.3)} aria-label="Zoom out" title="Zoom out">
            <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true">
              <path d="M3.25 8h9.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </button>
          <span className="graph-zoom-sep" aria-hidden="true" />
          <button type="button" onClick={resetZoom} aria-label="Reset zoom" title="Reset zoom">
            <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true">
              <path
                d="M2.5 6V3.5a1 1 0 0 1 1-1H6M10 2.5h2.5a1 1 0 0 1 1 1V6M13.5 10v2.5a1 1 0 0 1-1 1H10M6 13.5H3.5a1 1 0 0 1-1-1V10"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
        </div>
      </div>
      {moduleDetail && (
        <aside className="gpop" role="dialog" aria-label={`Dependencies of ${moduleDetail.node.id}`}>
          <div className="gpop-head">
            <div className="gpop-title">
              <strong>{moduleDetail.node.id}</strong>
              <span className="gpop-sub">
                {n(moduleDetail.node.files)} files · {n(moduleDetail.node.loc)} LOC
                {moduleDetail.node.highlight ? ' · part of this issue' : ''}
              </span>
            </div>
            <button className="gpop-close" onClick={() => setSelectedId(null)} aria-label="Close dependencies popup">
              ×
            </button>
          </div>
          <div className="gpop-body">
            <div className="gpop-sec">
              <h3>
                Depends on <span>{moduleDetail.outgoing.length}</span>
              </h3>
              {moduleDetail.outgoing.length > 0 ? (
                <ul className="gpop-list">{moduleDetail.outgoing.map(renderModuleRow)}</ul>
              ) : (
                <p className="gpop-empty">No outgoing imports to shown modules.</p>
              )}
            </div>
            <div className="gpop-sec">
              <h3>
                Depended on by <span>{moduleDetail.incoming.length}</span>
              </h3>
              {moduleDetail.incoming.length > 0 ? (
                <ul className="gpop-list">{moduleDetail.incoming.map(renderModuleRow)}</ul>
              ) : (
                <p className="gpop-empty">No incoming imports from shown modules.</p>
              )}
            </div>
          </div>
        </aside>
      )}
      {fileDetail && (
        <aside className="gpop" role="dialog" aria-label={`Dependencies of ${base(fileDetail.node.id)}`}>
          <div className="gpop-head">
            <div className="gpop-title">
              <strong className="mono">{base(fileDetail.node.id)}</strong>
              <span className="gpop-path" title={fileDetail.node.id}>
                {fileDetail.node.id}
              </span>
              <span className="gpop-sub">
                <span className="gpop-pill">{fileDetail.node.module}</span> {n(fileDetail.node.loc)} LOC
              </span>
              <div className="gpop-actions">
                {fileUrl(fileDetail.node.id) && (
                  <a href={fileUrl(fileDetail.node.id)} target="_blank" rel="noreferrer">
                    Open on GitHub ↗
                  </a>
                )}
                {hasTour?.(fileDetail.node.id) && onOpenTour && (
                  <button className="linkish" onClick={() => onOpenTour(fileDetail.node.id)}>
                    Show in code tour
                  </button>
                )}
              </div>
            </div>
            <button className="gpop-close" onClick={() => setSelectedId(null)} aria-label="Close dependencies popup">
              ×
            </button>
          </div>
          <div className="gpop-body">
            <div className="gpop-sec">
              <h3>
                Imports <span>{fileDetail.outgoing.length}</span>
              </h3>
              {fileDetail.outgoing.length > 0 ? (
                <ul className="gpop-list">{fileDetail.outgoing.map((r) => renderFileRow(r, 'out'))}</ul>
              ) : (
                <p className="gpop-empty">No imports to shown files.</p>
              )}
            </div>
            <div className="gpop-sec">
              <h3>
                Imported by <span>{fileDetail.incoming.length}</span>
              </h3>
              {fileDetail.incoming.length > 0 ? (
                <ul className="gpop-list">{fileDetail.incoming.map((r) => renderFileRow(r, 'in'))}</ul>
              ) : (
                <p className="gpop-empty">No shown files import this file.</p>
              )}
              {fileDetail.issueFile && fileDetail.issueFile.imported_by > fileDetail.incoming.length && (
                <p className="gpop-note">
                  Showing {fileDetail.incoming.length} of {n(fileDetail.issueFile.imported_by)} total importing files in the repo.
                </p>
              )}
            </div>
          </div>
        </aside>
      )}
      <div className="graph-tip">{hover ?? 'Hover a node or line for details; click a node to inspect its dependencies.'}</div>
    </div>
  )
}
