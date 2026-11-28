import { useEffect, useMemo, useRef, useState } from 'react'
import { fmt, fmtDate, type Series } from './api'

export const SLOTS = 8
export const slotColor = (slot: number) => `var(--s${slot + 1})`

const M = { top: 12, right: 160, bottom: 28, left: 58 }
const H = 330

// Ranking over time: one line per unit. Units not highlighted are thin grey context lines; highlighted units keep a
// fixed categorical slot (colour follows the entity, never its rank), get an end label, and appear in the legend.
export function RankingChart(props: {
  series: Series
  metric: 'absolute' | 'relative'
  as: 'score' | 'rank'
  highlight: Record<string, number> // uid -> slot
  onToggle: (uid: string) => void
  onOpen: (uid: string) => void // clicking a line or its label opens that unit
  selectedSnapshot: number | null
  onPickSnapshot: (sid: number) => void
}) {
  const { series, metric, as, highlight, onToggle, onOpen, selectedSnapshot, onPickSnapshot } = props
  const wrap = useRef<HTMLDivElement>(null)
  const [W, setW] = useState(800)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)
  const [hoverUnit, setHoverUnit] = useState<string | null>(null)

  useEffect(() => {
    if (!wrap.current) return
    const ro = new ResizeObserver((es) => setW(Math.max(320, es[0].contentRect.width)))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])

  const snaps = series.snapshots
  const idxOf = useMemo(() => new Map(snaps.map((s, i) => [s.id, i])), [snaps])
  const vi = metric === 'absolute' ? (as === 'score' ? 1 : 3) : as === 'score' ? 2 : 4
  const lines = useMemo(
    () =>
      series.units
        .map((u) => ({ ...u, pts: u.points.filter((p) => p[vi] !== null && idxOf.has(p[0])).map((p) => ({ i: idxOf.get(p[0])!, v: p[vi] as number })).sort((a, b) => a.i - b.i) }))
        .filter((u) => u.pts.length > 0),
    [series, vi, idxOf],
  )
  if (!snaps.length || !lines.length) return <div className="muted small">No history in this range yet.</div>

  const t0 = snaps[0].date
  const t1 = snaps[snaps.length - 1].date
  const iw = W - M.left - M.right
  const ih = H - M.top - M.bottom
  const x = (i: number) => M.left + (t1 === t0 ? iw / 2 : ((snaps[i].date - t0) / (t1 - t0)) * iw)
  const maxRank = Math.max(1, ...lines.flatMap((l) => l.pts.map((p) => p.v)))
  const maxV = as === 'rank' ? maxRank : Math.max(1e-9, ...lines.flatMap((l) => l.pts.map((p) => p.v))) * 1.05
  // rank: the highest number = most problems = needs the most attention, drawn on top
  const y = (v: number) => (as === 'rank' ? M.top + ((maxRank - v) / Math.max(1, maxRank - 1)) * ih : M.top + ih - (v / maxV) * ih)
  const ticks = as === 'rank' ? niceRankTicks(maxRank) : niceTicks(maxV)
  const years = yearTicks(t0, t1)

  const path = (pts: { i: number; v: number }[]) => {
    let d = ''
    let prev = -2
    for (const p of pts) {
      // break the line across gaps (unit absent in between): consecutive snapshot indices only
      d += `${p.i === prev + 1 ? 'L' : 'M'}${x(p.i).toFixed(1)},${y(p.v).toFixed(1)}`
      prev = p.i
    }
    return d
  }

  const hi = lines.filter((l) => l.uid in highlight).sort((a, b) => highlight[a.uid] - highlight[b.uid])
  const ctx = lines.filter((l) => !(l.uid in highlight))
  // every line gets an end label (highlighted ones in ink, the others muted), nudged apart and kept inside the chart
  const labels = lines
    .map((l) => ({ l, y: y(l.pts[l.pts.length - 1].v), x: x(l.pts[l.pts.length - 1].i), on: l.uid in highlight }))
    .sort((a, b) => a.y - b.y || a.l.name.localeCompare(b.l.name))
  const gap = Math.max(9, Math.min(13, (ih + 16) / Math.max(1, labels.length)))
  for (let k = 1; k < labels.length; k++) if (labels[k].y - labels[k - 1].y < gap) labels[k].y = labels[k - 1].y + gap
  const bottom = M.top + ih + 8
  for (let k = labels.length - 1; k >= 0; k--) {
    const limit = k === labels.length - 1 ? bottom : labels[k + 1].y - gap
    if (labels[k].y > limit) labels[k].y = limit
  }

  const onMove = (ev: React.MouseEvent<SVGRectElement>) => {
    const r = (ev.currentTarget as SVGRectElement).getBoundingClientRect()
    const px = ev.clientX - r.left + M.left
    let best = 0
    for (let i = 1; i < snaps.length; i++) if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i
    setHoverIdx(best)
  }
  const hs = hoverIdx !== null ? snaps[hoverIdx] : null
  const hoverRows = hoverIdx === null ? [] : hi.map((l) => ({ l, p: l.pts.find((p) => p.i === hoverIdx) })).filter((r) => r.p)
  const selIdx = selectedSnapshot !== null ? idxOf.get(selectedSnapshot) : undefined

  return (
    <div ref={wrap} className="chart" style={{ position: 'relative' }}>
      <div className="legend" style={{ marginTop: 0, marginBottom: 4 }}>
        {hi.map((l) => (
          <span key={l.uid} style={{ cursor: 'pointer' }} onClick={() => onToggle(l.uid)} title="click to un-highlight">
            <span className="sw" style={{ borderTopColor: slotColor(highlight[l.uid]), borderTopWidth: 3 }} />
            {l.name}
          </span>
        ))}
        <details className="legend-more">
          <summary><span className="sw" style={{ borderTopColor: 'var(--context-line)' }} />other units ({ctx.length}) ▾</summary>
          <div className="legend-pop">
            {[...ctx].sort((a, b) => a.name.localeCompare(b.name)).map((l) => (
              <button key={l.uid} onClick={() => onToggle(l.uid)} disabled={Object.keys(highlight).length >= SLOTS}>+ {l.name}</button>
            ))}
          </div>
        </details>
        <span className="faint">click a line to open the unit · click a coloured name to remove it, “other units” to add one (max {SLOTS})</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${metric} ${as} per unit over time`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={M.left} x2={M.left + iw} y1={y(t)} y2={y(t)} stroke="var(--grid)" strokeWidth={1} />
            <text x={M.left - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill="var(--muted)">{as === 'rank' ? `#${t}` : fmt(t, maxV < 5 ? 1 : 0)}</text>
          </g>
        ))}
        <line x1={M.left} x2={M.left + iw} y1={M.top + ih} y2={M.top + ih} stroke="var(--axis)" />
        {years.map((t) => {
          const xx = M.left + (t1 === t0 ? 0 : ((t - t0) / (t1 - t0)) * iw)
          return <text key={t} x={xx} y={H - 8} fontSize={11} fill="var(--muted)" textAnchor="middle">{fmtDate(t).slice(0, t1 - t0 > 2 * 365 * 86400 ? 4 : 7)}</text>
        })}
        {selIdx !== undefined && <line x1={x(selIdx)} x2={x(selIdx)} y1={M.top} y2={M.top + ih} stroke="var(--accent)" strokeWidth={1.5} />}
        {ctx.map((l) => (
          <path key={l.uid} d={path(l.pts)} fill="none" stroke={hoverUnit === l.uid ? 'var(--ink-2)' : 'var(--context-line)'} strokeWidth={hoverUnit === l.uid ? 2 : 1} />
        ))}
        {hi.map((l) => (
          <path key={l.uid} d={path(l.pts)} fill="none" stroke={slotColor(highlight[l.uid])} strokeWidth={2} strokeLinejoin="round" />
        ))}
        {labels.map(({ l, y: ly, x: lx, on }) => (
          <text key={l.uid} x={lx + 6} y={ly + 4} fontSize={on ? 11 : 10} fill={on ? 'var(--ink)' : 'var(--muted)'} fontWeight={on ? 600 : 400}
            style={{ cursor: 'pointer' }} onClick={() => onOpen(l.uid)}>{l.name}<title>{l.name}: click to open</title></text>
        ))}
        <text transform={`translate(14, ${M.top + ih / 2}) rotate(-90)`} textAnchor="middle" fontSize={11} fill="var(--ink-2)">
          {as === 'rank' ? 'Rank' : 'Problems'}
        </text>
        {hoverIdx !== null && (
          <g pointerEvents="none">
            <line x1={x(hoverIdx)} x2={x(hoverIdx)} y1={M.top} y2={M.top + ih} stroke="var(--ink-2)" strokeWidth={1} />
            {hoverRows.map(({ l, p }) => (
              <circle key={l.uid} cx={x(hoverIdx)} cy={y(p!.v)} r={4.5} fill={slotColor(highlight[l.uid])} stroke="var(--surface)" strokeWidth={2} />
            ))}
          </g>
        )}
        <rect x={M.left} y={M.top} width={iw} height={ih} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHoverIdx(null)}
          onClick={() => hoverIdx !== null && onPickSnapshot(snaps[hoverIdx].id)} style={{ cursor: 'crosshair' }} />
        {/* wide invisible hit targets for every line, above the crosshair rect: click opens the unit */}
        {[...ctx, ...hi].map((l) => (
          <path key={`hit-${l.uid}`} d={path(l.pts)} fill="none" stroke="transparent" strokeWidth={9}
            onMouseEnter={() => setHoverUnit(l.uid)} onMouseLeave={() => setHoverUnit(null)} onClick={() => onOpen(l.uid)} style={{ cursor: 'pointer' }}>
            <title>{l.name}: click to open</title>
          </path>
        ))}
      </svg>
      {hs && (
        <div className="tip" style={{ left: Math.min(x(hoverIdx!) + 12, W - 260), top: 30 }}>
          <div><b>{fmtDate(hs.date)}</b> · <span className="mono">{hs.sha.slice(0, 10)}</span> · {hs.tier}</div>
          <div className="muted" style={{ maxWidth: 280, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{hs.author}: {hs.message}</div>
          {hoverRows.length > 0 && (
            <table style={{ marginTop: 4 }}>
              <tbody>
                {hoverRows
                  .sort((a, b) => b.p!.v - a.p!.v)
                  .map(({ l, p }) => (
                    <tr key={l.uid}>
                      <td style={{ border: 0, padding: '1px 4px' }}><span className="swatch" style={{ background: slotColor(highlight[l.uid]) }} />{l.name}</td>
                      <td className="num" style={{ border: 0, padding: '1px 4px' }}>{as === 'rank' ? `#${p!.v}` : fmt(p!.v, 2)}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          )}
          <div className="faint small">click to view this commit</div>
        </div>
      )}
    </div>
  )
}

function niceTicks(max: number): number[] {
  const raw = max / 4
  const p = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= raw) ?? raw
  const out = []
  for (let v = 0; v <= max + 1e-9; v += step) out.push(+v.toFixed(6))
  return out
}

function niceRankTicks(n: number): number[] {
  // always label the top (worst, n) and the bottom (1)
  const step = Math.max(1, Math.ceil(n / 6))
  const out = [n]
  for (let v = n - step; v > 1; v -= step) out.push(v)
  if (n > 1) out.push(1)
  return out
}

function yearTicks(t0: number, t1: number): number[] {
  const span = t1 - t0
  const out: number[] = []
  const d = new Date(t0 * 1000)
  if (span > 2 * 365 * 86400) {
    for (let y = d.getUTCFullYear() + 1; Date.UTC(y, 0, 1) / 1000 <= t1; y++) out.push(Date.UTC(y, 0, 1) / 1000)
  } else {
    const stepMonths = span > 365 * 86400 ? 3 : 1
    for (let m = d.getUTCMonth() + 1, y = d.getUTCFullYear(); ; m += stepMonths) {
      const t = Date.UTC(y + Math.floor(m / 12), m % 12, 1) / 1000
      if (t > t1) break
      out.push(t)
    }
  }
  return out
}
