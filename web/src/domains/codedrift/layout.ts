import type { DiffEdge, DiffModule } from './types'

export interface Placed {
  x: number
  y: number
  row: number
  instability: number
}

/**
 * Deterministic union instability layout across Before & After snapshots.
 * Persisting modules keep the exact same coordinates across Diff / Before / After toggles.
 */
export function unionInstabilityLayout(
  mods: DiffModule[],
  edges: DiffEdge[],
  { rows = 4, dx = 210, dy = 210 } = {},
): Map<string, Placed> {
  const ca = new Map<string, number>()
  const ce = new Map<string, number>()
  for (const e of edges) {
    const w = e.after_weight > 0 ? e.after_weight : e.before_weight
    if (w <= 0) continue
    ce.set(e.source, (ce.get(e.source) ?? 0) + w)
    ca.set(e.target, (ca.get(e.target) ?? 0) + w)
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
  if (layers.length === 0) return new Map()

  const xOf = new Map<string, number>()
  const place = (layer: string[]) => layer.forEach((id, i) => xOf.set(id, (i - (layer.length - 1) / 2) * dx))
  const neighbours = new Map<string, { id: string; w: number }[]>()
  for (const e of edges) {
    const w = e.after_weight > 0 ? e.after_weight : e.before_weight
    for (const [a, b] of [
      [e.source, e.target],
      [e.target, e.source],
    ]) {
      if (!neighbours.has(a)) neighbours.set(a, [])
      neighbours.get(a)!.push({ id: b, w })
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
