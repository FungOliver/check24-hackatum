import type { DiffEdge, DiffModule } from './types'

export interface Placed {
  x: number
  y: number
  row: number
  instability: number
}

type RingSeg =
  | { kind: 'line'; len: number; x0: number; y0: number; x1: number; y1: number }
  | { kind: 'arc'; len: number; cx: number; cy: number; r: number; a0: number; a1: number }

/** Sample `count` evenly spaced points along a rounded-rectangle perimeter centred at (cx, cy). */
function sampleRoundedRectRing(
  cx: number,
  cy: number,
  halfW: number,
  halfH: number,
  cornerR: number,
  count: number,
): { pts: { x: number; y: number; angle: number }[]; perimeter: number } {
  const r = Math.min(cornerR, halfW, halfH)
  const sx = Math.max(0, halfW - r)
  const sy = Math.max(0, halfH - r)
  const arc = 0.5 * Math.PI * r
  const segs: RingSeg[] = [
    { kind: 'line', len: 2 * sx, x0: cx - sx, y0: cy - halfH, x1: cx + sx, y1: cy - halfH },
    { kind: 'arc', len: arc, cx: cx + sx, cy: cy - sy, r, a0: -Math.PI / 2, a1: 0 },
    { kind: 'line', len: 2 * sy, x0: cx + halfW, y0: cy - sy, x1: cx + halfW, y1: cy + sy },
    { kind: 'arc', len: arc, cx: cx + sx, cy: cy + sy, r, a0: 0, a1: Math.PI / 2 },
    { kind: 'line', len: 2 * sx, x0: cx + sx, y0: cy + halfH, x1: cx - sx, y1: cy + halfH },
    { kind: 'arc', len: arc, cx: cx - sx, cy: cy + sy, r, a0: Math.PI / 2, a1: Math.PI },
    { kind: 'line', len: 2 * sy, x0: cx - halfW, y0: cy + sy, x1: cx - halfW, y1: cy - sy },
    { kind: 'arc', len: arc, cx: cx - sx, cy: cy - sy, r, a0: Math.PI, a1: 1.5 * Math.PI },
  ]
  const perimeter = segs.reduce((s, g) => s + g.len, 0)
  const pts: { x: number; y: number; angle: number }[] = []
  if (count <= 0 || perimeter <= 0) return { pts, perimeter }

  const step = perimeter / count
  for (let k = 0; k < count; k++) {
    let rem = (k + 0.5) * step
    for (const seg of segs) {
      if (rem <= seg.len + 1e-6) {
        const t = seg.len === 0 ? 0 : Math.min(1, Math.max(0, rem / seg.len))
        let x: number
        let y: number
        if (seg.kind === 'line') {
          x = seg.x0 + t * (seg.x1 - seg.x0)
          y = seg.y0 + t * (seg.y1 - seg.y0)
        } else {
          const ang = seg.a0 + t * (seg.a1 - seg.a0)
          x = seg.cx + seg.r * Math.cos(ang)
          y = seg.cy + seg.r * Math.sin(ang)
        }
        pts.push({ x, y, angle: Math.atan2(y - cy, x - cx) })
        break
      }
      rem -= seg.len
    }
  }
  return { pts, perimeter }
}

/**
 * Deterministic union instability layout across Before & After snapshots.
 * Persisting modules keep the exact same coordinates across Diff / Before / After toggles.
 * When `primaryIds` is given, unused modules are arranged in concentric rounded rings around the primary
 * core so they remain visible as out-of-focus surrounding context while the camera zooms into the core.
 */
export function unionInstabilityLayout(
  mods: DiffModule[],
  edges: DiffEdge[],
  { rows = 4, dx = 210, dy = 210, primaryIds }: { rows?: number; dx?: number; dy?: number; primaryIds?: Set<string> } = {},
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

  const hasPrimary = primaryIds && primaryIds.size > 0 && mods.some((m) => primaryIds.has(m.id))
  const coreMods = hasPrimary ? mods.filter((m) => primaryIds.has(m.id)) : mods
  const peripheralMods = hasPrimary ? mods.filter((m) => !primaryIds.has(m.id)) : []

  const normal = coreMods.filter((m) => !m.foundation).sort((a, b) => inst(b.id) - inst(a.id) || a.id.localeCompare(b.id))
  const foundation = coreMods.filter((m) => m.foundation).sort((a, b) => a.id.localeCompare(b.id))
  const perRow = Math.min(7, Math.max(1, Math.ceil(Math.sqrt(normal.length * 1.35))))
  void rows
  const layers: string[][] = []
  for (let i = 0; i < normal.length; i += perRow) layers.push(normal.slice(i, i + perRow).map((m) => m.id))
  if (foundation.length) layers.push(foundation.map((m) => m.id))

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
  if (layers.length > 0) {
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
  }

  const out = new Map<string, Placed>()
  layers.forEach((layer, r) =>
    layer.forEach((id) => out.set(id, { x: xOf.get(id) ?? 0, y: r * dy, row: r, instability: inst(id) })),
  )

  if (peripheralMods.length > 0) {
    let minX = Infinity
    let maxX = -Infinity
    let minY = Infinity
    let maxY = -Infinity
    for (const p of out.values()) {
      if (p.x < minX) minX = p.x
      if (p.x > maxX) maxX = p.x
      if (p.y < minY) minY = p.y
      if (p.y > maxY) maxY = p.y
    }
    const cx = Number.isFinite(minX) ? (minX + maxX) / 2 : 0
    const cy = Number.isFinite(minY) ? (minY + maxY) / 2 : 0
    const coreHalfW = Number.isFinite(minX) ? (maxX - minX) / 2 : 0
    const coreHalfH = Number.isFinite(minY) ? (maxY - minY) / 2 : 0

    // Place unused modules with stronger ties to the core on the inner rings, completely isolated ones further out.
    const coreWeight = (id: string) =>
      (neighbours.get(id) ?? []).reduce((s, n) => (out.has(n.id) ? s + n.w : s), 0)
    const totalDeg = (id: string) => (ca.get(id) ?? 0) + (ce.get(id) ?? 0)
    const targetAngle = (id: string): number | null => {
      const ns = (neighbours.get(id) ?? []).filter((n) => out.has(n.id))
      const tw = ns.reduce((s, n) => s + n.w, 0)
      if (tw <= 0) return null
      const ax = ns.reduce((s, n) => s + n.w * out.get(n.id)!.x, 0) / tw
      const ay = ns.reduce((s, n) => s + n.w * out.get(n.id)!.y, 0) / tw
      return Math.atan2(ay - cy, ax - cx)
    }

    const sorted = [...peripheralMods].sort(
      (a, b) => coreWeight(b.id) - coreWeight(a.id) || totalDeg(b.id) - totalDeg(a.id) || a.id.localeCompare(b.id),
    )

    const minSpacing = 175
    let offset = 0
    let ring = 0
    while (offset < sorted.length) {
      const gapX = 195 + ring * 175
      const gapY = 165 + ring * 150
      const hw = coreHalfW + gapX
      const hh = coreHalfH + gapY
      const cr = Math.min(180 + ring * 40, hw, hh)
      const { perimeter } = sampleRoundedRectRing(cx, cy, hw, hh, cr, 1)
      const cap = Math.max(6, Math.floor(perimeter / minSpacing))
      const slice = sorted.slice(offset, offset + cap)
      offset += slice.length

      // Order this ring clockwise from 12 o'clock: nodes linked to core align near their core neighbours;
      // unlinked siblings stay grouped alphabetically around the remaining arc.
      const { pts } = sampleRoundedRectRing(cx, cy, hw, hh, cr, slice.length)
      const normAngle = (a: number) => ((a + Math.PI / 2) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI)
      pts.sort((a, b) => normAngle(a.angle) - normAngle(b.angle))
      const ordered = [...slice].sort((a, b) => {
        const aa = targetAngle(a.id)
        const ba = targetAngle(b.id)
        if (aa !== null && ba !== null) return normAngle(aa) - normAngle(ba) || a.id.localeCompare(b.id)
        if (aa !== null) return -1
        if (ba !== null) return 1
        return a.id.localeCompare(b.id)
      })

      ordered.forEach((m, i) => {
        const pt = pts[i]
        out.set(m.id, { x: pt.x, y: pt.y, row: layers.length + ring, instability: inst(m.id) })
      })
      ring++
    }
  }
  return out
}
