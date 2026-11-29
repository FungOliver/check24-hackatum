import { useRef, useState } from 'react'
import { month, trendSentence } from './driftUtil'
import type { Issue, IssueDrift, Report, Trend } from './types'

// Drift: how each problem and the repository's layering changed, at monthly snapshots with the folders and domains of
// the analysed commit. One accent colour for the data; trend and delta states always carry an arrow and a word.
const ACCENT = '#0071e3'
const GRID = '#e7e7e7'
const AXIS = '#c2c2c2'

const n = (v: number) => v.toLocaleString()
const plural = (v: number, w: string) => `${n(v)} ${w}${v === 1 ? '' : 's'}`

const TREND: Record<Trend, { label: string; icon: string }> = {
  new: { label: 'New', icon: '+' },
  growing: { label: 'Growing', icon: '↑' },
  shrinking: { label: 'Shrinking', icon: '↓' },
  stable: { label: 'Stable', icon: '→' },
}

function sinceSentence(d: IssueDrift, first: number): string {
  if (!d.since) return ''
  return d.before_window ? `Present since before ${month(first)}, the start of the analysed history.` : `Present since ${month(d.since)}.`
}

export function TrendChip(props: { d?: IssueDrift | null }) {
  const d = props.d
  if (!d?.status) return null
  const t = TREND[d.status]
  return (
    <span className={`trend ${d.status}`} title={trendSentence(d)}>
      <span aria-hidden="true">{t.icon}</span> {t.label}
    </span>
  )
}

/** A trend glyph: one grey line from a zero baseline, the current value as a dot in the accent colour. */
export function Sparkline(props: { values: number[]; label: string; w?: number; h?: number }) {
  const { values, label, w = 96, h = 30 } = props
  if (values.length < 2) return null
  const max = Math.max(1, ...values)
  const x = (i: number) => 3 + (i * (w - 10)) / (values.length - 1)
  const y = (v: number) => h - 5 - (v / max) * (h - 10)
  const d = values.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('')
  const last = values.length - 1
  return (
    <svg className="spark" width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={label}>
      <title>{label}</title>
      <path d={d} fill="none" stroke="#a1a1a6" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(last)} cy={y(values[last])} r={4} fill={ACCENT} stroke="#fff" strokeWidth={2} />
    </svg>
  )
}

function ticks(max: number): number[] {
  const raw = Math.max(1, max) / 3
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag
  const top = Math.max(step, Math.ceil(max / step) * step)
  const out = []
  for (let v = 0; v <= top + 1e-9; v += step) out.push(Math.round(v))
  return out
}

/** Line chart of one series over the snapshots: crosshair and tooltip on hover or arrow keys, value at the end. */
export function HistoryChart(props: { values: number[]; dates: number[]; unit: string }) {
  const { values, dates, unit } = props
  const W = 720
  const H = 210
  const L = 40
  const R = 44
  const T = 14
  const B = 30
  const ref = useRef<SVGSVGElement>(null)
  const [at, setAt] = useState<number | null>(null)
  const tk = ticks(Math.max(...values))
  const top = tk[tk.length - 1]
  const last = values.length - 1
  const x = (i: number) => L + (i * (W - L - R)) / Math.max(1, last)
  const y = (v: number) => T + (1 - v / top) * (H - T - B)
  const line = values.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('')
  const area = `${line}L${x(last).toFixed(1)},${y(0)}L${x(0).toFixed(1)},${y(0)}Z`
  // every month when they fit, else five evenly spaced
  const labels = last <= 7 ? values.map((_, i) => i) : [...new Set([0, Math.round(last / 4), Math.round(last / 2), Math.round((3 * last) / 4), last])]
  const pick = (clientX: number) => {
    const r = ref.current?.getBoundingClientRect()
    if (!r) return
    const vx = ((clientX - r.left) * W) / r.width
    setAt(Math.max(0, Math.min(last, Math.round(((vx - L) / (W - L - R)) * last))))
  }
  const key = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault()
      setAt((a) => Math.max(0, Math.min(last, (a ?? last) + (e.key === 'ArrowLeft' ? -1 : 1))))
    }
  }
  return (
    <div className="hchart">
      <svg
        ref={ref}
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`${unit} per month, from ${n(values[0])} in ${month(dates[0])} to ${n(values[last])} in ${month(dates[last])}. Use the arrow keys to read each month.`}
        tabIndex={0}
        onPointerMove={(e) => pick(e.clientX)}
        onPointerLeave={() => setAt(null)}
        onKeyDown={key}
        onBlur={() => setAt(null)}
      >
        {tk.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke={v === 0 ? AXIS : GRID} strokeWidth={1} />
            <text x={L - 8} y={y(v) + 4} textAnchor="end" className="tick">
              {n(v)}
            </text>
          </g>
        ))}
        {labels.map((i) => (
          <text key={i} x={x(i)} y={H - 8} textAnchor={i === 0 ? 'start' : i === last ? 'end' : 'middle'} className="tick">
            {month(dates[i])}
          </text>
        ))}
        <path d={area} fill={ACCENT} opacity={0.1} />
        <path d={line} fill="none" stroke={ACCENT} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        <circle cx={x(last)} cy={y(values[last])} r={4} fill={ACCENT} stroke="#fff" strokeWidth={2} />
        <text x={x(last) + 10} y={y(values[last]) + 4} className="endlabel">
          {n(values[last])}
        </text>
        {at !== null && (
          <g pointerEvents="none">
            <line x1={x(at)} x2={x(at)} y1={T} y2={y(0)} stroke="#6e6e73" strokeWidth={1} />
            <circle cx={x(at)} cy={y(values[at])} r={4} fill={ACCENT} stroke="#fff" strokeWidth={2} />
          </g>
        )}
      </svg>
      {at !== null && (
        <div className="htip" style={{ left: `${(x(at) / W) * 100}%` }}>
          <strong>{n(values[at])}</strong>
          <span>
            {unit} · {month(dates[at])}
          </span>
        </div>
      )}
    </div>
  )
}

function SeriesTable(props: { dates: number[]; cols: { label: string; values: number[] }[] }) {
  return (
    <div className="scroll htable">
      <table>
        <thead>
          <tr>
            <th>Month</th>
            {props.cols.map((c) => (
              <th key={c.label} className="num">
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {props.dates.map((t, k) => (
            <tr key={t}>
              <td>{month(t)}</td>
              {props.cols.map((c) => (
                <td key={c.label} className="num">
                  {n(c.values[k])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** Issue page: the problem's imports per month, when it started, and the commits that wrote its import lines. */
export function HistoryCard(props: { report: Report; issue: Issue }) {
  const { report, issue } = props
  const [table, setTable] = useState(false)
  const d = issue.drift
  const drift = report.drift
  if (!d || !drift || drift.snapshots.length < 2) return null
  const dates = drift.snapshots.map((s) => s.date)
  const f0 = issue.directions[0]
  const main = issue.directions[1]
  const link = (path: string) => (report.url ? `${report.url}/${path}` : undefined)
  const ms = d.main_series
  return (
    <section className="card history">
      <div className="card-head">
        <h2>History</h2>
        <TrendChip d={d} />
      </div>
      <p>
        {sinceSentence(d, dates[0])} {trendSentence(d)}
      </p>
      {ms && main && (
        <p className="muted">
          The main direction, {main.from} → {main.to}, went from {n(ms[0])} to {n(ms[ms.length - 1])} imports in the same time.
        </p>
      )}
      <HistoryChart values={d.series} dates={dates} unit={`imports ${f0.from} → ${f0.to}`} />
      <p className="hnote">
        Import statements {f0.from} → {f0.to} at the end of each month. Folders and domains are those of the analysed commit,
        so the numbers compare.{' '}
        <button className="linkish" onClick={() => setTable((t) => !t)}>
          {table ? 'Hide the table' : 'Show as a table'}
        </button>
      </p>
      {table && <SeriesTable dates={dates} cols={[{ label: 'Imports', values: d.series }, ...(ms ? [{ label: 'Main direction', values: ms }] : [])]} />}

      {d.origin.length > 0 && (
        <>
          <h3>Where the import lines come from</h3>
          <p className="muted">
            The commits that wrote {d.origin.reduce((t, c) => t + c.imports, 0) < d.blamed ? 'most of ' : ''}
            {d.blamed === f0.imports ? 'the' : `${n(d.blamed)} of the`} {plural(f0.imports, 'import line')} in the code now (git blame). The
            date is when a commit was written; it can reach the main line later.
          </p>
          <table className="origin">
            <thead>
              <tr>
                <th>Commit</th>
                <th>Date</th>
                <th className="num">Import lines</th>
              </tr>
            </thead>
            <tbody>
              {d.origin.map((c) => (
                <tr key={c.sha ?? 'before'}>
                  <td>
                    {c.before_history || !c.sha ? (
                      <span className="muted">Older than the analysed history</span>
                    ) : (
                      <>
                        <a href={link(`commit/${c.sha}`)} target="_blank" rel="noreferrer">
                          {c.subject || c.sha.slice(0, 8)}
                        </a>
                        {c.pr ? (
                          <>
                            {' '}
                            <a className="pr" href={link(`pull/${c.pr}`)} target="_blank" rel="noreferrer">
                              #{c.pr}
                            </a>
                          </>
                        ) : null}
                      </>
                    )}
                  </td>
                  <td className="when">{c.before_history ? `before ${month(drift.history_start)}` : month(c.date)}</td>
                  <td className="num">{n(c.imports)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  )
}

function Delta(props: { v: number; text: string }) {
  const cls = props.v > 0 ? 'bad' : props.v < 0 ? 'good' : 'same'
  return (
    <span className={`tdelta ${cls}`}>
      <span aria-hidden="true">{props.v > 0 ? '↑' : props.v < 0 ? '↓' : '→'}</span> {props.text}
    </span>
  )
}

/** Report page: the layering of the whole repository, first snapshot against HEAD. */
export function RepoDrift(props: { report: Report }) {
  const drift = props.report.drift
  if (!drift || drift.snapshots.length < 2) return null
  const s = drift.snapshots
  const a = s[0]
  const z = s[s.length - 1]
  const since = month(a.date)
  const pp = Math.round((z.share - a.share) * 1000) / 10
  const pct = (v: number) => `${(v * 100).toFixed(1)}%`
  const dm = z.mutual - a.mutual
  return (
    <section className="drift-strip" aria-label="Drift of the whole repository">
      <div className="dtile">
        <span className="tlabel">Imports against the main direction</span>
        <span className="tvalue">{pct(z.share)}</span>
        <Delta v={pp} text={pp ? `${Math.abs(pp).toFixed(1)} points since ${since}` : `no change since ${since}`} />
        <Sparkline values={s.map((x) => x.share * 100)} label={`Share per month: ${pct(a.share)} in ${since}, ${pct(z.share)} now`} w={150} />
        <span className="tsub">of {n(z.cross)} imports between modules of different domains</span>
      </div>
      <div className="dtile">
        <span className="tlabel">Module pairs that import each other</span>
        <span className="tvalue">{n(z.mutual)}</span>
        <Delta v={dm} text={dm ? `${Math.abs(dm)} since ${since}` : `no change since ${since}`} />
        <Sparkline values={s.map((x) => x.mutual)} label={`Pairs per month: ${a.mutual} in ${since}, ${z.mutual} now`} w={150} />
        <span className="tsub">modules of different domains, at least 3 imports each way</span>
      </div>
      <div className="dtile">
        <span className="tlabel">Resolved since {since}</span>
        <span className="tvalue">{n(drift.resolved_total ?? drift.resolved.length)}</span>
        <span className="tsub">
          {drift.resolved.length ? (
            <a href="#resolved">module pairs that no longer import each other{drift.resolved_total > drift.resolved.length ? `, the ${drift.resolved.length} largest below` : ''} ↓</a>
          ) : (
            'no module pair stopped importing each other'
          )}
        </span>
        <span className="tsub">
          The code grew from {n(a.files)} to {n(z.files)} source files.
        </span>
      </div>
      {a.placed < 0.9 && (
        <p className="dnote">
          {pct(1 - a.placed)} of the files of {since} are in folders that do not exist now. They are not counted.
        </p>
      )}
    </section>
  )
}

/** Report page: dependencies that went away in the history. */
export function ResolvedList(props: { report: Report }) {
  const r = props.report.drift?.resolved
  const url = props.report.url
  if (!r?.length) return null
  return (
    <section className="resolved" id="resolved">
      <h2>Resolved in the history</h2>
      <p className="sub2">These module pairs imported each other. The smaller direction has no import now.</p>
      <ul>
        {r.map((x) => (
          <li key={x.from + '>' + x.to}>
            <div>
              <strong>
                {x.from} no longer imports {x.to}
              </strong>
              <span className="muted">
                {plural(x.peak, 'import')} in {month(x.peak_date)}, none since {month(x.gone_date)}. {x.to} → {x.from} has {plural(x.main_now, 'import')} now.
              </span>
              {url && (
                <a href={`${url}/compare/${x.last_sha}...${x.gone_sha}`} target="_blank" rel="noreferrer">
                  The commits of {month(x.gone_date)} ↗
                </a>
              )}
            </div>
            <Sparkline values={x.series} label={`${x.from} → ${x.to} per month: ${x.peak} at the peak, 0 now`} w={120} />
          </li>
        ))}
      </ul>
    </section>
  )
}
