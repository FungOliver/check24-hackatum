import { POLARITY_BG, POLARITY_COLOR, POLARITY_LABEL, VERDICT_META } from '../palette'
import type { CodeRef, DriftData, ScorecardMetric } from '../types'

function fmtVal(m: ScorecardMetric, v: number): string {
  if (m.format === 'pct') return `${(v * 100).toFixed(1)}%`
  if (m.format === 'count') return Math.round(v).toLocaleString()
  return v.toFixed(1)
}

function fmtDelta(m: ScorecardMetric): string {
  if (m.format === 'pct') return `${m.delta >= 0 ? '+' : ''}${(m.delta * 100).toFixed(1)} pp`
  if (m.format === 'count') return `${m.delta >= 0 ? '+' : ''}${Math.round(m.delta).toLocaleString()}`
  return `${m.delta >= 0 ? '+' : ''}${m.delta.toFixed(1)}`
}

export function OverviewView({
  data,
  onNavigate,
  onCode,
}: {
  data: DriftData
  onNavigate: (tab: 'drift' | 'hotspots' | 'timeline', storyId?: string) => void
  onCode: (ref: CodeRef) => void
}) {
  const { meta, verdict, drift_summary: ds, drift_stories, scorecard, backtest, hotspots, timeline } = data
  const vm = VERDICT_META[verdict.verdict]
  const growthPct = Math.round(((meta.after.loc - meta.before.loc) / Math.max(1, meta.before.loc)) * 100)

  const totalStories = Math.max(1, ds.healthy_stories + ds.restructuring_stories + ds.risky_stories)
  const wHealthy = (ds.healthy_stories / totalStories) * 100
  const wRestruct = (ds.restructuring_stories / totalStories) * 100
  const wRisky = (ds.risky_stories / totalStories) * 100

  const featured = scorecard.metrics.filter((m) => m.featured).slice(0, 4)
  const bt10 = backtest.at_10
  const tlBefore = timeline.summary.before
  const tlAfter = timeline.summary.after

  const improvedStories = drift_stories.filter((s) => s.polarity === 'healthy').slice(0, 3)
  const riskyStories = drift_stories.filter((s) => s.polarity === 'risky').slice(0, 3)

  return (
    <div className="page-container">
      {/* Hero Verdict Card */}
      <section className="card">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10 }}>
          <span className="eyebrow">
            {meta.repo} · {meta.before.commit_date} → {meta.after.commit_date} · {growthPct >= 0 ? '+' : ''}
            {growthPct}% LOC ({meta.before.loc.toLocaleString()} → {meta.after.loc.toLocaleString()})
          </span>
          <span className="pill" style={{ color: vm.color, background: vm.bg }}>
            {vm.label}
          </span>
        </div>

        <h1 className="hero-title">{verdict.headline}</h1>
        <p className="hero-body">{verdict.narrative}</p>

        {/* Drift Isn't Automatically Bad — Proportional Bar */}
        <div style={{ marginTop: 22 }}>
          <div className="drift-bar-track" aria-label="Drift breakdown">
            {wHealthy > 0 && (
              <div className="drift-bar-seg" style={{ width: `${wHealthy}%`, background: POLARITY_COLOR.healthy }} />
            )}
            {wRestruct > 0 && (
              <div
                className="drift-bar-seg"
                style={{ width: `${wRestruct}%`, background: POLARITY_COLOR.restructuring }}
              />
            )}
            {wRisky > 0 && (
              <div className="drift-bar-seg" style={{ width: `${wRisky}%`, background: POLARITY_COLOR.risky }} />
            )}
          </div>
          <div className="drift-legend-row">
            <span>
              <span className="legend-dot" style={{ background: POLARITY_COLOR.healthy }} />
              <b>{ds.healthy_stories}</b> {POLARITY_LABEL.healthy}
            </span>
            <span>
              <span className="legend-dot" style={{ background: POLARITY_COLOR.restructuring }} />
              <b>{ds.restructuring_stories}</b> {POLARITY_LABEL.restructuring}
            </span>
            <span>
              <span className="legend-dot" style={{ background: POLARITY_COLOR.risky }} />
              <b>{ds.risky_stories}</b> {POLARITY_LABEL.risky}
            </span>
            <span className="subtle" style={{ marginLeft: 'auto' }}>
              <button className="link-btn small" onClick={() => onNavigate('drift')}>
                Explore architecture map →
              </button>
            </span>
          </div>
        </div>
      </section>

      {/* 6-Tile (3x2) Apple Health-style Bento KPI Grid */}
      <section className="bento-3">
        {featured.map((m) => {
          const pillColor =
            m.direction === 'improved'
              ? POLARITY_COLOR.healthy
              : m.direction === 'regressed'
                ? POLARITY_COLOR.risky
                : '#6E6E73'
          const pillBg =
            m.direction === 'improved'
              ? POLARITY_BG.healthy
              : m.direction === 'regressed'
                ? POLARITY_BG.risky
                : 'rgba(118,118,128,0.1)'
          return (
            <div key={m.key} className="kpi-tile">
              <span className="eyebrow">{m.label}</span>
              <div className="kpi-number">{fmtVal(m, m.after)}</div>
              <div className="kpi-foot">
                <span className="small muted">from {fmtVal(m, m.before)}</span>
                <span className="pill" style={{ color: pillColor, background: pillBg }}>
                  {fmtDelta(m)}
                </span>
              </div>
            </div>
          )
        })}

        <div className="kpi-tile" style={{ cursor: 'pointer' }} onClick={() => onNavigate('hotspots')}>
          <span className="eyebrow">Back-test proof@10</span>
          <div className="kpi-number">{bt10.bugfix_lift !== null ? `${bt10.bugfix_lift.toFixed(1)}×` : '—'}</div>
          <div className="kpi-foot">
            <span className="small muted">bugfix lift</span>
            <span className="pill" style={{ color: POLARITY_COLOR.healthy, background: POLARITY_BG.healthy }}>
              {(bt10.precision_top_decile * 100).toFixed(0)}% vs {(bt10.baseline_top_decile * 100).toFixed(0)}% rand
            </span>
          </div>
        </div>

        <div className="kpi-tile" style={{ cursor: 'pointer' }} onClick={() => onNavigate('timeline')}>
          <span className="eyebrow">30d Bugfix Rework</span>
          <div className="kpi-number">
            {tlAfter.bugfix_rework_30d_rate !== null && tlAfter.bugfix_rework_30d_rate !== undefined
              ? `${(tlAfter.bugfix_rework_30d_rate * 100).toFixed(1)}%`
              : '—'}
          </div>
          <div className="kpi-foot">
            <span className="small muted">
              from{' '}
              {tlBefore.bugfix_rework_30d_rate !== null && tlBefore.bugfix_rework_30d_rate !== undefined
                ? `${(tlBefore.bugfix_rework_30d_rate * 100).toFixed(1)}%`
                : '—'}{' '}
              pre-cutoff
            </span>
            <span className="pill pill-muted">
              {tlAfter.commits_per_month ?? '—'}/mo
            </span>
          </div>
        </div>
      </section>

      {/* Two-Column Highlights Bento */}
      <section className="bento-2">
        <div className="card card-compact">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h2 style={{ fontSize: 17 }}>What Improved</h2>
            <span className="pill" style={{ color: POLARITY_COLOR.healthy, background: POLARITY_BG.healthy }}>
              {hotspots.counts.resolved} hotspots resolved
            </span>
          </div>
          <div className="list-stack">
            {improvedStories.map((s, idx) => (
              <div key={s.id}>
                {idx > 0 && <div className="list-divider" />}
                <button className="list-item" onClick={() => onNavigate('drift', s.id)}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600 }}>{s.title}</div>
                    <div className="small muted">{s.subtitle}</div>
                  </div>
                  <span className="subtle small">→</span>
                </button>
              </div>
            ))}
            {hotspots.resolved.slice(0, 1).map((h) => (
              <div key={h.path}>
                {improvedStories.length > 0 && <div className="list-divider" />}
                <button
                  className="list-item"
                  onClick={() =>
                    onCode({
                      snapshot: h.after ? 'after' : 'before',
                      file: h.path,
                      start: 1,
                      end: 1,
                      url: h.url,
                      note: `Resolved hotspot (${h.resolution?.replace(/_/g, ' ')})`,
                    })
                  }
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600 }}>{h.path.split('/').pop()}</div>
                    <div className="small muted">
                      Hotspot {h.resolution?.replace(/_/g, ' ')} ({h.before?.decisions ?? '—'} →{' '}
                      {h.after?.decisions ?? 0} decisions)
                    </div>
                  </div>
                  <span className="subtle small">Code →</span>
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="card card-compact">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h2 style={{ fontSize: 17 }}>What Needs Attention</h2>
            <span className="pill" style={{ color: POLARITY_COLOR.risky, background: POLARITY_BG.risky }}>
              {hotspots.counts.emerging} emerging hotspots
            </span>
          </div>
          <div className="list-stack">
            {riskyStories.map((s, idx) => (
              <div key={s.id}>
                {idx > 0 && <div className="list-divider" />}
                <button className="list-item" onClick={() => onNavigate('drift', s.id)}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600 }}>{s.title}</div>
                    <div className="small muted">
                      {s.subtitle} · {s.net_new_refs} net-new refs
                    </div>
                  </div>
                  <span className="subtle small">→</span>
                </button>
              </div>
            ))}
            {hotspots.emerging.slice(0, 1).map((h) => (
              <div key={h.path}>
                {riskyStories.length > 0 && <div className="list-divider" />}
                <button
                  className="list-item"
                  onClick={() =>
                    onCode({
                      snapshot: 'after',
                      file: h.path,
                      start: h.top_functions[0]?.start ?? 1,
                      end: h.top_functions[0]?.end ?? 1,
                      url: h.url,
                      note: `Emerging hotspot (${h.reason === 'new_file' ? 'new file' : 'surged'})`,
                    })
                  }
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600 }}>{h.path.split('/').pop()}</div>
                    <div className="small muted">
                      Emerging hotspot · {h.after?.decisions ?? 0} decision points · {h.after?.commits ?? 0} commits
                    </div>
                  </div>
                  <span className="subtle small">Code →</span>
                </button>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Quiet Expandable Technical Scorecard & Snapshot Metadata */}
      <section className="card card-compact">
        <details className="appendix">
          <summary>
            <span>Full Apples-to-Apples Scorecard &amp; Snapshot Metadata</span>
            <span className="small muted">
              {meta.before.sha.slice(0, 8)} → {meta.after.sha.slice(0, 8)} · LLM ${meta.llm.cost_usd.toFixed(2)}
            </span>
          </summary>
          <div style={{ marginTop: 16, overflowX: 'auto' }}>
            {meta.warnings.length > 0 && (
              <p className="small muted" style={{ marginTop: 0 }}>
                Notes: {meta.warnings.join(' ')}
              </p>
            )}
            <table className="clean-table">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th className="num">Before ({meta.before.commit_date})</th>
                  <th className="num">After ({meta.after.commit_date})</th>
                  <th className="num">Delta</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {scorecard.metrics.map((m) => (
                  <tr key={m.key}>
                    <td>{m.label}</td>
                    <td className="num">{fmtVal(m, m.before)}</td>
                    <td className="num">{fmtVal(m, m.after)}</td>
                    <td className="num">{fmtDelta(m)}</td>
                    <td>
                      <span
                        className="pill"
                        style={{
                          color:
                            m.direction === 'improved'
                              ? POLARITY_COLOR.healthy
                              : m.direction === 'regressed'
                                ? POLARITY_COLOR.risky
                                : '#6E6E73',
                          background:
                            m.direction === 'improved'
                              ? POLARITY_BG.healthy
                              : m.direction === 'regressed'
                                ? POLARITY_BG.risky
                                : 'rgba(118,118,128,0.1)',
                        }}
                      >
                        {m.direction}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </section>
    </div>
  )
}
