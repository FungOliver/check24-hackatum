import { useMemo, useState } from 'react'
import { cutoffLabel } from './data'
import { BLUE, HOTSPOT, INK, POLARITY_COLOR } from './palette'
import type { DriftData, MonthBucket } from './types'

type Key = 'commits' | 'ai_share' | 'bugfix_share' | 'bugfix_rework_30d_rate' | 'test_touch_rate' | 'median_churn'

const METRICS: { key: Key; label: string; short: string; pct: boolean; color: string; text: string }[] = [
  { key: 'commits', label: 'Commits per month', short: 'Commits', pct: false, color: BLUE, text: 'How busy the repository was.' },
  { key: 'ai_share', label: 'AI-marked commits', short: 'AI-marked', pct: true, color: '#8944ab', text: 'Share of the commits that name an AI tool.' },
  { key: 'bugfix_share', label: 'Bug-fix commits', short: 'Bug fixes', pct: true, color: HOTSPOT, text: 'Share of the commits that fix a bug.' },
  { key: 'bugfix_rework_30d_rate', label: 'Fixed again within 30 days', short: 'Rework', pct: true, color: POLARITY_COLOR.risky, text: 'Share of the code changes whose files got a bug fix within the next 30 days.' },
  { key: 'test_touch_rate', label: 'Commits that change tests', short: 'Tests', pct: true, color: POLARITY_COLOR.healthy, text: 'Share of the code changes that also change a test.' },
  { key: 'median_churn', label: 'Size of a typical commit', short: 'Size', pct: false, color: INK, text: 'Median lines added plus deleted per code-touching commit.' },
]

const W = 960
const H = 290
const L = 52
const R = 24
const T = 26
const B = 34
const PW = W - L - R
const PH = H - T - B

/** Month by month around the cutoff (12 months before, everything after): one measure at a time, with both averages. */
export function Timeline(props: { data: DriftData }) {
  const [key, setKey] = useState<Key>('commits')
  const [hover, setHover] = useState<number | null>(null)
  const { months, cutoff_month: cutoff } = props.data.timeline
  const label = cutoffLabel(props.data.meta.cutoff || cutoff)
  const spec = METRICS.find((m) => m.key === key)!

  const { pts, maxY, cutX, before, after, line, area } = useMemo(() => {
    const vals = months.map((m) => m[key]).filter((v): v is number => v !== null)
    const maxY = Math.max(spec.pct ? 0.1 : 1, ...(vals.length ? vals : [1])) * 1.15
    const n = Math.max(1, months.length - 1)
    const pts = months.map((m, i) => {
      const v = m[key]
      return { x: L + (months.length === 1 ? PW / 2 : (i / n) * PW), y: v === null ? null : T + PH - (v / maxY) * PH, v, m }
    })
    const ci = months.findIndex((m) => m.month >= cutoff)
    const cutX = ci <= 0 ? L : ci >= months.length ? L + PW : (pts[ci - 1].x + pts[ci].x) / 2
    const avg = (rows: MonthBucket[]) => {
      const xs = rows.map((r) => r[key]).filter((v): v is number => v !== null)
      return xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null
    }
    const ok = pts.filter((p): p is typeof p & { y: number } => p.y !== null)
    const line = ok.map((p, i) => `${i ? 'L' : 'M'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')
    const area = ok.length ? `${line} L ${ok[ok.length - 1].x.toFixed(1)} ${T + PH} L ${ok[0].x.toFixed(1)} ${T + PH} Z` : ''
    return { pts, maxY, cutX, before: avg(months.filter((m) => m.period === 'before')), after: avg(months.filter((m) => m.period === 'after')), line, area }
  }, [months, key, cutoff, spec.pct])

  const fmt = (v: number | null) => (v === null ? '–' : spec.pct ? `${(v * 100).toFixed(1)}%` : v.toFixed(key === 'commits' ? 0 : 1))
  const y = (v: number) => T + PH * (1 - v / maxY)
  const h = hover !== null ? pts[hover] : null
  const shift = before !== null && after !== null ? after - before : null

  return (
    <section className="card">
      <div className="card-head">
        <h2>{spec.label}</h2>
        <div className="seg" role="group" aria-label="Measure">
          {METRICS.map((m) => (
            <button key={m.key} className={m.key === key ? 'on' : ''} onClick={() => setKey(m.key)}>
              {m.short}
            </button>
          ))}
        </div>
      </div>
      <p className="muted">{spec.text} The red line marks {label}; the dashed lines are the averages before and after.</p>

      <div className="cd-readout">
        {h ? (
          <>
            <strong>{h.m.month}</strong>
            <span>
              {spec.short}: <b style={{ color: spec.color }}>{fmt(h.v)}</b>
            </span>
            <span>{h.m.commits} commits</span>
            <span>{h.m.ai_commits} AI-marked</span>
            <span>{(h.m.test_touch_rate * 100).toFixed(0)}% with tests</span>
          </>
        ) : (
          <span className="muted">Point at a month for its numbers.</span>
        )}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="cd-chart" role="img" aria-label={`${spec.label} per month`}>
        <defs>
          <linearGradient id="cdArea" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor={spec.color} stopOpacity="0.16" />
            <stop offset="100%" stopColor={spec.color} stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={T + PH * (1 - t)} y2={T + PH * (1 - t)} stroke="rgba(0,0,0,0.06)" />
            <text x={L - 8} y={T + PH * (1 - t) + 4} textAnchor="end" fontSize={12} fill="#86868b">
              {spec.pct ? `${(maxY * t * 100).toFixed(0)}%` : Math.round(maxY * t)}
            </text>
          </g>
        ))}
        {before !== null && <line x1={L} x2={cutX} y1={y(before)} y2={y(before)} stroke="#aeaeb2" strokeDasharray="4 4" strokeWidth={1.5} />}
        {after !== null && <line x1={cutX} x2={W - R} y1={y(after)} y2={y(after)} stroke={spec.color} strokeOpacity={0.55} strokeDasharray="4 4" strokeWidth={1.5} />}
        <line x1={cutX} x2={cutX} y1={14} y2={T + PH} stroke={POLARITY_COLOR.risky} strokeWidth={1.5} strokeDasharray="4 3" />
        <text x={cutX + (cutX > 820 ? -8 : 8)} y={22} textAnchor={cutX > 820 ? 'end' : 'start'} fontSize={12} fontWeight={600} fill={POLARITY_COLOR.risky}>
          {label}
        </text>
        {area && <path d={area} fill="url(#cdArea)" />}
        {line && <path d={line} fill="none" stroke={spec.color} strokeWidth={2.5} strokeLinejoin="round" strokeLinecap="round" />}
        {pts.map((p, i) => (
          <g key={p.m.month} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <rect x={p.x - 12} y={T} width={24} height={PH} fill="transparent" />
            {p.y !== null && (
              <circle cx={p.x} cy={p.y} r={hover === i ? 6 : 3.2} fill={hover === i ? spec.color : '#fff'} stroke={p.m.period === 'before' ? '#8e8e93' : spec.color} strokeWidth={2} />
            )}
            {(i === 0 || i === pts.length - 1 || i % Math.max(1, Math.floor(pts.length / 8)) === 0) && (
              <text x={p.x} y={H - 12} textAnchor="middle" fontSize={12} fill="#86868b">
                {p.m.month}
              </text>
            )}
          </g>
        ))}
      </svg>

      <div className="cd-tiles">
        <div className="cd-tile white">
          <span className="cd-tile-label">Before {label}</span>
          <span className="cd-big">{fmt(before)}</span>
          <span className="cd-hint">monthly average</span>
        </div>
        <div className="cd-tile white">
          <span className="cd-tile-label">Since {label}</span>
          <span className="cd-big">{fmt(after)}</span>
          <span className="cd-hint">monthly average</span>
        </div>
        <div className="cd-tile white">
          <span className="cd-tile-label">Change</span>
          <span className="cd-big">
            {shift === null ? '–' : spec.pct ? `${shift >= 0 ? '+' : '−'}${Math.abs(shift * 100).toFixed(1)} points` : `${shift >= 0 ? '+' : '−'}${Math.abs(shift).toFixed(1)}`}
          </span>
          <span className="cd-hint">after minus before</span>
        </div>
      </div>
    </section>
  )
}
