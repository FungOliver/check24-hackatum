import { useMemo, useState } from 'react'
import { ACCENT, AI_COLOR, POLARITY_COLOR } from '../palette'
import type { DriftData, MonthBucket } from '../types'

type MetricKey = 'commits' | 'ai_share' | 'bugfix_share' | 'bugfix_rework_30d_rate' | 'test_touch_rate' | 'median_churn'

const METRICS: { key: MetricKey; label: string; short: string; isPct: boolean; color: string }[] = [
  { key: 'commits', label: 'Commit Velocity (per month)', short: 'Velocity', isPct: false, color: ACCENT },
  { key: 'ai_share', label: 'AI-Marked Commit Share', short: 'AI Share', isPct: true, color: AI_COLOR },
  { key: 'bugfix_share', label: 'Bugfix Commit Share', short: 'Bugfix Rate', isPct: true, color: '#C93400' },
  { key: 'bugfix_rework_30d_rate', label: '30-Day Bugfix Rework', short: '30d Rework', isPct: true, color: POLARITY_COLOR.risky },
  { key: 'test_touch_rate', label: 'Test Co-Change Rate', short: 'Test Rate', isPct: true, color: POLARITY_COLOR.healthy },
  { key: 'median_churn', label: 'Median Commit Churn', short: 'Churn', isPct: false, color: '#1D1D1F' },
]

export function TimelineChart({ data }: { data: DriftData }) {
  const [metricKey, setMetricKey] = useState<MetricKey>('commits')
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)
  const { months, cutoff_month, summary } = data.timeline
  const spec = METRICS.find((m) => m.key === metricKey)!

  const { pts, maxY, cutoffX, preAvg, postAvg, lineD, areaD } = useMemo(() => {
    const vals = months.map((m) => m[metricKey])
    const numeric = vals.filter((v): v is number => v !== null)
    const maxY = Math.max(spec.isPct ? 0.1 : 1, ...(numeric.length ? numeric : [1])) * 1.15
    const W = 960
    const H = 290
    const padL = 52
    const padR = 24
    const padT = 26
    const padB = 34
    const plotW = W - padL - padR
    const plotH = H - padT - padB
    const n = Math.max(1, months.length - 1)

    const pts = months.map((m, i) => {
      const x = padL + (months.length === 1 ? plotW / 2 : (i / n) * plotW)
      const val = m[metricKey]
      const y = val === null ? null : padT + plotH - (val / maxY) * plotH
      return { x, y, val, m }
    })

    const cutIdx = months.findIndex((m) => m.month >= cutoff_month)
    const cutoffX =
      cutIdx <= 0
        ? padL
        : cutIdx >= months.length
          ? padL + plotW
          : (pts[cutIdx - 1].x + pts[cutIdx].x) / 2

    const avg = (arr: MonthBucket[]) => {
      const xs = arr.map((r) => r[metricKey]).filter((v): v is number => v !== null)
      return xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null
    }

    const validPts = pts.filter((p): p is typeof p & { y: number } => p.y !== null)
    let lineD = ''
    let areaD = ''
    if (validPts.length > 0) {
      lineD = validPts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')
      const baseY = (padT + plotH).toFixed(1)
      areaD = `${lineD} L ${validPts[validPts.length - 1].x.toFixed(1)} ${baseY} L ${validPts[0].x.toFixed(1)} ${baseY} Z`
    }

    return {
      pts,
      maxY,
      cutoffX,
      preAvg: avg(months.filter((m) => m.period === 'before')),
      postAvg: avg(months.filter((m) => m.period === 'after')),
      lineD,
      areaD,
    }
  }, [months, metricKey, cutoff_month, spec.isPct])

  const fmt = (v: number | null) =>
    v === null ? '—' : spec.isPct ? `${(v * 100).toFixed(1)}%` : v.toFixed(metricKey === 'commits' ? 0 : 1)

  const hovered = hoverIdx !== null ? pts[hoverIdx] : null

  return (
    <div className="page-container">
      <section className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <span className="eyebrow">Continuous Monthly Trajectory · {months[0]?.month} → {months[months.length - 1]?.month}</span>
            <h1 style={{ fontSize: 22, marginTop: 4 }}>{spec.label}</h1>
          </div>
          <div className="segmented">
            {METRICS.map((m) => (
              <button key={m.key} className={m.key === metricKey ? 'on' : ''} onClick={() => setMetricKey(m.key)}>
                {m.short}
              </button>
            ))}
          </div>
        </div>

        <div style={{ position: 'relative', marginTop: 18 }}>
          {/* Fixed-height floating readout strip — never shifts layout */}
          <div style={{ height: 28, display: 'flex', alignItems: 'center', gap: 16 }} className="small muted tabular">
            {hovered ? (
              <>
                <strong style={{ color: '#1D1D1F' }}>{hovered.m.month}</strong>
                <span>
                  {spec.short}: <b style={{ color: spec.color }}>{fmt(hovered.val)}</b>
                </span>
                <span>{hovered.m.commits} commits</span>
                <span>{hovered.m.ai_commits} AI-marked</span>
                <span>{(hovered.m.test_touch_rate * 100).toFixed(0)}% tests</span>
              </>
            ) : (
              <span>Hover any month to inspect exact velocity, AI adoption, test discipline, and rework.</span>
            )}
          </div>

          <svg viewBox="0 0 960 290" style={{ width: '100%', height: 'auto', display: 'block' }}>
            <defs>
              <linearGradient id="areaGrad" x1="0" x2="0" y1="0" y2="1">
                <stop offset="0%" stopColor={spec.color} stopOpacity="0.18" />
                <stop offset="100%" stopColor={spec.color} stopOpacity="0.0" />
              </linearGradient>
            </defs>

            {[0, 0.25, 0.5, 0.75, 1].map((t) => {
              const y = 26 + 230 * (1 - t)
              const val = maxY * t
              return (
                <g key={t}>
                  <line x1={52} x2={936} y1={y} y2={y} stroke="rgba(0,0,0,0.06)" strokeWidth={1} />
                  <text x={44} y={y + 4} textAnchor="end" fontSize={11} fill="#86868B">
                    {spec.isPct ? `${(val * 100).toFixed(0)}%` : Math.round(val)}
                  </text>
                </g>
              )
            })}

            {preAvg !== null && (
              <line
                x1={52}
                x2={cutoffX}
                y1={26 + 230 * (1 - preAvg / maxY)}
                y2={26 + 230 * (1 - preAvg / maxY)}
                stroke="#AEAEB2"
                strokeDasharray="4 4"
                strokeWidth={1.5}
              />
            )}
            {postAvg !== null && (
              <line
                x1={cutoffX}
                x2={936}
                y1={26 + 230 * (1 - postAvg / maxY)}
                y2={26 + 230 * (1 - postAvg / maxY)}
                stroke={spec.color}
                strokeDasharray="4 4"
                strokeOpacity={0.55}
                strokeWidth={1.5}
              />
            )}

            <line x1={cutoffX} x2={cutoffX} y1={14} y2={256} stroke="#D70015" strokeWidth={1.5} strokeDasharray="4 3" />
            <rect x={cutoffX > 820 ? cutoffX - 88 : cutoffX + 6} y={10} width={82} height={18} rx={9} fill="#FDECEC" />
            <text
              x={cutoffX > 820 ? cutoffX - 47 : cutoffX + 47}
              y={22}
              textAnchor="middle"
              fontSize={10.5}
              fontWeight={600}
              fill="#D70015"
            >
              Mar 2025
            </text>

            {areaD && <path d={areaD} fill="url(#areaGrad)" />}
            {lineD && <path d={lineD} fill="none" stroke={spec.color} strokeWidth={2.5} strokeLinejoin="round" strokeLinecap="round" />}

            {pts.map((p, i) => (
              <g key={p.m.month} onMouseEnter={() => setHoverIdx(i)} onMouseLeave={() => setHoverIdx(null)}>
                <rect x={p.x - 12} y={26} width={24} height={230} fill="transparent" />
                {p.y !== null && (
                  <circle
                    cx={p.x}
                    cy={p.y}
                    r={hoverIdx === i ? 6 : 3.2}
                    fill={hoverIdx === i ? spec.color : '#FFFFFF'}
                    stroke={p.m.period === 'before' ? '#8E8E93' : spec.color}
                    strokeWidth={2}
                  />
                )}
                {(i === 0 || i === pts.length - 1 || i % Math.max(1, Math.floor(pts.length / 8)) === 0) && (
                  <text x={p.x} y={276} textAnchor="middle" fontSize={11} fill="#86868B">
                    {p.m.month}
                  </text>
                )}
              </g>
            ))}
          </svg>
        </div>

        <div className="bento-3" style={{ marginTop: 20 }}>
          <div style={{ padding: '14px 16px', borderRadius: 14, background: 'var(--bg)' }}>
            <span className="eyebrow">Before Cutoff Monthly Mean</span>
            <div className="kpi-number" style={{ fontSize: 24, marginTop: 4 }}>
              {fmt(preAvg)}
            </div>
            <div className="small muted">{summary.before.commits_per_month ?? 0} commits/mo avg</div>
          </div>
          <div style={{ padding: '14px 16px', borderRadius: 14, background: 'var(--bg)' }}>
            <span className="eyebrow">After Cutoff Monthly Mean</span>
            <div className="kpi-number" style={{ fontSize: 24, marginTop: 4 }}>
              {fmt(postAvg)}
            </div>
            <div className="small muted">{summary.after.commits_per_month ?? 0} commits/mo avg</div>
          </div>
          <div style={{ padding: '14px 16px', borderRadius: 14, background: 'var(--bg)' }}>
            <span className="eyebrow">Period Shift</span>
            <div className="kpi-number" style={{ fontSize: 24, marginTop: 4 }}>
              {preAvg !== null && postAvg !== null
                ? spec.isPct
                  ? `${postAvg - preAvg >= 0 ? '+' : ''}${((postAvg - preAvg) * 100).toFixed(1)} pp`
                  : `${postAvg - preAvg >= 0 ? '+' : ''}${(postAvg - preAvg).toFixed(1)}`
                : '—'}
            </div>
            <div className="small muted">dashed lines show period averages</div>
          </div>
        </div>
      </section>
    </div>
  )
}
