import type { ModuleEdge, ModuleNode } from './types'

export interface Placed {
  x: number
  y: number
  row: number
  instability: number
}

/**
 * Deterministic "stable at the bottom" layout (Stable Dependencies Principle).
 *
 * Vertical position = instability I = Ce / (Ca + Ce), with Ca/Ce the weighted incoming/outgoing references.
 * Volatile modules (mostly depending on others) go on top, stable ones (mostly depended on) at the bottom,
 * foundation modules on the bottom row. Rows are filled evenly; within a row, modules are ordered by the
 * barycenter of their neighbours in the rows below to reduce edge crossings.
 */
export function instabilityLayout(
  mods: ModuleNode[],
  edges: ModuleEdge[],
  { rows = 4, dx = 200, dy = 210 } = {},
): Map<string, Placed> {
  const ca = new Map<string, number>()
  const ce = new Map<string, number>()
  for (const e of edges) {
    ce.set(e.source, (ce.get(e.source) ?? 0) + e.weight)
    ca.set(e.target, (ca.get(e.target) ?? 0) + e.weight)
  }
  const inst = (id: string) => {
    const a = ca.get(id) ?? 0
    const o = ce.get(id) ?? 0
    return a + o === 0 ? 1 : o / (a + o)
  }

  const normal = mods.filter((m) => !m.foundation).sort((a, b) => inst(b.id) - inst(a.id) || a.id.localeCompare(b.id))
  const foundation = mods.filter((m) => m.foundation).sort((a, b) => a.id.localeCompare(b.id))
  const perRow = Math.min(9, Math.max(1, Math.ceil(normal.length / rows)))
  const layers: string[][] = []
  for (let i = 0; i < normal.length; i += perRow) layers.push(normal.slice(i, i + perRow).map((m) => m.id))
  if (foundation.length) layers.push(foundation.map((m) => m.id))

  // Barycenter ordering, bottom-up.
  const xOf = new Map<string, number>()
  const place = (layer: string[]) => layer.forEach((id, i) => xOf.set(id, (i - (layer.length - 1) / 2) * dx))
  const neighbours = new Map<string, { id: string; w: number }[]>()
  for (const e of edges) {
    for (const [a, b] of [
      [e.source, e.target],
      [e.target, e.source],
    ]) {
      if (!neighbours.has(a)) neighbours.set(a, [])
      neighbours.get(a)!.push({ id: b, w: e.weight })
    }
  }
  place(layers[layers.length - 1])
  for (let r = layers.length - 2; r >= 0; r--) {
    const below = new Set(layers.slice(r + 1).flat())
    const bary = (id: string) => {
      const ns = (neighbours.get(id) ?? []).filter((n) => below.has(n.id))
      const w = ns.reduce((s, n) => s + n.w, 0)
      return w ? ns.reduce((s, n) => s + n.w * (xOf.get(n.id) ?? 0), 0) / w : 0
    }
    layers[r].sort((a, b) => bary(a) - bary(b) || a.localeCompare(b))
    place(layers[r])
  }

  const out = new Map<string, Placed>()
  layers.forEach((layer, r) =>
    layer.forEach((id) => out.set(id, { x: xOf.get(id) ?? 0, y: r * dy, row: r, instability: inst(id) })),
  )
  return out
}
