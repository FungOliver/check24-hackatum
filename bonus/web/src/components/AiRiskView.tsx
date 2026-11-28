import { AI_COLOR, POLARITY_COLOR } from '../palette'
import type { DriftData, RateMetric } from '../types'

function CapsuleMetric({
  label,
  ai,
  unmarked,
  note,
}: {
  label: string
  ai: RateMetric
  unmarked: RateMetric
  note?: string
}) {
  const maxRate = Math.max(0.25, ai.ci_high, unmarked.ci_high, ai.rate, unmarked.rate) * 1.08
  const pct = (v: number) => `${Math.min(100, (v / maxRate) * 100).toFixed(1)}%`

  return (
    <div className="cap-row">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 10 }}>
        <span style={{ fontWeight: 600 }}>{label}</span>
        {note && <span className="tiny muted">{note}</span>}
      </div>

      <div className="cap-bar-grid">
        <span className="small" style={{ color: AI_COLOR, fontWeight: 600 }}>
          AI (n={ai.eligible})
        </span>
        <div className="cap-track">
          <div className="cap-fill" style={{ left: 0, width: pct(ai.rate), background: AI_COLOR, opacity: 0.85 }} />
          {ai.eligible > 0 && (
            <div
              className="cap-ci"
              style={{ left: pct(ai.ci_low), width: `${Math.max(1, ((ai.ci_high - ai.ci_low) / maxRate) * 100)}%` }}
              title={`95% CI ${(ai.ci_low * 100).toFixed(1)}%–${(ai.ci_high * 100).toFixed(1)}%`}
            />
          )}
        </div>
        <span className="small tabular" style={{ textAlign: 'right' }}>
          <b>{(ai.rate * 100).toFixed(1)}%</b>{' '}
          <span className="tiny muted">
            [{(ai.ci_low * 100).toFixed(0)}–{(ai.ci_high * 100).toFixed(0)}%]
          </span>
        </span>
      </div>

      <div className="cap-bar-grid">
        <span className="small muted">Unmarked (n={unmarked.eligible})</span>
        <div className="cap-track">
          <div className="cap-fill" style={{ left: 0, width: pct(unmarked.rate), background: '#8E8E93', opacity: 0.75 }} />
          {unmarked.eligible > 0 && (
            <div
              className="cap-ci"
              style={{
                left: pct(unmarked.ci_low),
                width: `${Math.max(1, ((unmarked.ci_high - unmarked.ci_low) / maxRate) * 100)}%`,
              }}
              title={`95% CI ${(unmarked.ci_low * 100).toFixed(1)}%–${(unmarked.ci_high * 100).toFixed(1)}%`}
            />
          )}
        </div>
        <span className="small muted tabular" style={{ textAlign: 'right' }}>
          {(unmarked.rate * 100).toFixed(1)}%{' '}
          <span className="tiny">
            [{(unmarked.ci_low * 100).toFixed(0)}–{(unmarked.ci_high * 100).toFixed(0)}%]
          </span>
        </span>
      </div>
    </div>
  )
}

export function AiRiskView({ data }: { data: DriftData }) {
  const { ai_risk } = data
  const { ai, unmarked, same_file_controlled: sf, time_matched_window: tmw } = ai_risk

  const sfColor =
    sf.mean_delta === null
      ? undefined
      : sf.mean_delta > 0.02
        ? POLARITY_COLOR.risky
        : sf.mean_delta < -0.02
          ? POLARITY_COLOR.healthy
          : undefined

  return (
    <div className="page-container">
      {/* Time-Matched Context Header */}
      <section className="card card-compact">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
          <div>
            <span className="eyebrow">
              {tmw.active ? `Time-Matched Window · ${tmw.since} → ${tmw.until}` : 'Post-Cutoff Comparison'}
            </span>
            <h1 style={{ fontSize: 22, marginTop: 4 }}>AI-Marked vs. Time-Matched Unmarked Commits</h1>
          </div>
          <span
            className="pill"
            style={{
              color: ai_risk.low_sample_warning ? '#B25000' : '#8944AB',
              background: ai_risk.low_sample_warning ? '#FFF4E5' : '#F6EFFA',
            }}
          >
            {ai.commits} AI vs {unmarked.commits.toLocaleString()} unmarked commits
          </span>
        </div>
        <p className="small muted" style={{ margin: '8px 0 0', maxWidth: '80ch' }}>
          {ai_risk.methodology_note}
        </p>
      </section>

      {/* Two Hero Callouts */}
      <section className="bento-2">
        <div className="card">
          <span className="eyebrow">Same-File Controlled 30d Bugfix Rework</span>
          <div className="kpi-number" style={{ marginTop: 10, color: sfColor }}>
            {sf.mean_delta !== null ? `${sf.mean_delta >= 0 ? '+' : ''}${(sf.mean_delta * 100).toFixed(1)} pp` : '—'}
          </div>
          <p className="small muted" style={{ margin: '10px 0 0' }}>
            Measured strictly within <b>{sf.shared_files}</b> shared files touched by both cohorts (
            {sf.mean_ai_rate !== null ? `${(sf.mean_ai_rate * 100).toFixed(1)}%` : '—'} AI vs{' '}
            {sf.mean_unmarked_rate !== null ? `${(sf.mean_unmarked_rate * 100).toFixed(1)}%` : '—'} unmarked),
            eliminating file-churn confounding.
          </p>
        </div>

        <div className="card">
          <span className="eyebrow">Time-Matched Test Discipline &amp; Scope</span>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, marginTop: 10 }}>
            <div>
              <div className="kpi-number">{(ai.test_touch_rate.rate * 100).toFixed(1)}%</div>
              <div className="small muted" style={{ marginTop: 4 }}>
                AI test co-change (vs {(unmarked.test_touch_rate.rate * 100).toFixed(1)}% unmarked)
              </div>
            </div>
            <div>
              <div className="kpi-number">{ai.median_churn}</div>
              <div className="small muted" style={{ marginTop: 4 }}>
                AI median churn lines (vs {unmarked.median_churn} unmarked)
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Capsule Comparison Bars */}
      <section className="card">
        <h2 style={{ fontSize: 18 }}>30-Day Rework &amp; Risk Rates (Wilson 95% CI)</h2>
        <div style={{ marginTop: 8 }}>
          <CapsuleMetric label="30-day bugfix rework" ai={ai.bugfix_rework_30d} unmarked={unmarked.bugfix_rework_30d} note="excludes last 30d" />
          <CapsuleMetric
            label="Cross-author 30-day bugfix rework"
            ai={ai.cross_author_bugfix_rework_30d}
            unmarked={unmarked.cross_author_bugfix_rework_30d}
            note="different developer fixes it"
          />
          <CapsuleMetric label="Test co-change rate" ai={ai.test_touch_rate} unmarked={unmarked.test_touch_rate} />
          <CapsuleMetric
            label="Emerging hotspot touch rate"
            ai={ai.emerging_hotspot_touch_rate}
            unmarked={unmarked.emerging_hotspot_touch_rate}
          />
        </div>
      </section>

      {/* Tool Breakdown + Sample Commits */}
      <section className="bento-2">
        <div className="card card-compact">
          <h2 style={{ fontSize: 17 }}>By AI Tool</h2>
          <table className="clean-table" style={{ marginTop: 8 }}>
            <thead>
              <tr>
                <th>Tool</th>
                <th className="num">Commits</th>
                <th className="num">Median Churn</th>
                <th className="num">30d Bugfix RW</th>
                <th className="num">Test Rate</th>
              </tr>
            </thead>
            <tbody>
              {ai_risk.by_tool.length === 0 && (
                <tr>
                  <td colSpan={5} className="muted small">
                    No AI-marked commits detected.
                  </td>
                </tr>
              )}
              {ai_risk.by_tool.map((t) => (
                <tr key={t.tool}>
                  <td style={{ fontWeight: 600 }}>{t.tool}</td>
                  <td className="num">{t.commits}</td>
                  <td className="num">{t.median_churn}</td>
                  <td className="num">
                    {t.bugfix_rework_30d_rate !== null ? `${(t.bugfix_rework_30d_rate * 100).toFixed(1)}%` : '—'}
                  </td>
                  <td className="num">{t.test_touch_rate !== null ? `${(t.test_touch_rate * 100).toFixed(1)}%` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card card-compact">
          <h2 style={{ fontSize: 17 }}>Recent Auditable AI Commits</h2>
          <div className="list-stack">
            {ai_risk.sample_ai_commits.length === 0 && (
              <p className="small muted">No AI-attributed commits found.</p>
            )}
            {ai_risk.sample_ai_commits.slice(0, 5).map((c, idx) => (
              <div key={c.sha}>
                {idx > 0 && <div className="list-divider" />}
                <a
                  href={c.url}
                  target="_blank"
                  rel="noreferrer"
                  className="list-item"
                  style={{ textDecoration: 'none' }}
                >
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: '#1D1D1F' }}>
                      {c.subject}
                    </div>
                    <div className="small muted">
                      {c.date} · {c.author} · {c.churn} lines
                    </div>
                  </div>
                  <span className="pill" style={{ color: AI_COLOR, background: '#F6EFFA' }}>
                    {c.ai_tool}
                  </span>
                </a>
              </div>
            ))}
          </div>
        </div>
      </section>

      {ai_risk.ai_heavy_hotspots.length > 0 && (
        <section className="card card-compact">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <h2 style={{ fontSize: 17 }}>AI-Touched Active Hotspots</h2>
            <span className="small muted">Top-20 hotspots with attributed AI commits</span>
          </div>
          <div style={{ marginTop: 8, overflowX: 'auto' }}>
            <table className="clean-table">
              <thead>
                <tr>
                  <th>File</th>
                  <th>Module</th>
                  <th>Status</th>
                  <th className="num">AI Share</th>
                  <th className="num">Bugfixes</th>
                  <th className="num">Decisions</th>
                </tr>
              </thead>
              <tbody>
                {ai_risk.ai_heavy_hotspots.slice(0, 6).map((h) => (
                  <tr key={h.path}>
                    <td>
                      <a href={h.url} target="_blank" rel="noreferrer" style={{ fontWeight: 600 }}>
                        {h.path.split('/').pop()}
                      </a>
                    </td>
                    <td className="small muted">{h.module.split('/').slice(1).join('/')}</td>
                    <td className="small muted">{h.status}</td>
                    <td className="num">
                      {h.post_ai_commits}/{h.total_commits} ({(h.post_ai_share * 100).toFixed(0)}%)
                    </td>
                    <td className="num">{h.bugfixes}</td>
                    <td className="num">{h.decisions}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  )
}
