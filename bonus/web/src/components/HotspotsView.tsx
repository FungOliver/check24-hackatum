import { useState } from 'react'
import { HOTSPOT_COLOR, POLARITY_BG, POLARITY_COLOR } from '../palette'
import type { CodeRef, DriftData, HotspotItem } from '../types'

type LifecycleTab = 'emerging' | 'persisting' | 'resolved'

export function HotspotsView({ data, onCode }: { data: DriftData; onCode: (ref: CodeRef) => void }) {
  const [tab, setTab] = useState<LifecycleTab>('emerging')
  const { backtest, hotspots, meta } = data
  const bt10 = backtest.at_10
  const bt20 = backtest.at_20
  const items: HotspotItem[] = hotspots[tab]

  return (
    <div className="page-container">
      {/* Hero Back-Test Proof Card */}
      <section className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <span className="eyebrow">Historical Back-Test · Zero Lookahead</span>
            <h1 style={{ fontSize: 22, marginTop: 6 }}>Do pre-March-2025 hotspots predict future bugfixes?</h1>
            <p className="small muted" style={{ margin: '4px 0 0', maxWidth: '68ch' }}>
              Tracks the exact top 10 files flagged on {meta.before.commit_date} across renames for the following 12 months.
            </p>
          </div>
          <span className="pill" style={{ color: POLARITY_COLOR.healthy, background: POLARITY_BG.healthy }}>
            p = {bt10.p_value_top_decile < 0.0001 ? bt10.p_value_top_decile.toExponential(1) : bt10.p_value_top_decile.toFixed(4)}
          </span>
        </div>

        <div className="bento-4" style={{ marginTop: 20 }}>
          <div style={{ padding: '14px 16px', borderRadius: 14, background: 'var(--bg)' }}>
            <span className="eyebrow">Bugfix Lift@10</span>
            <div className="kpi-number" style={{ marginTop: 6 }}>
              {bt10.bugfix_lift !== null ? `${bt10.bugfix_lift.toFixed(1)}×` : '—'}
            </div>
            <div className="small muted" style={{ marginTop: 4 }}>
              {bt10.avg_bugfixes_predicted} vs {bt10.avg_bugfixes_baseline} avg/file
            </div>
          </div>
          <div style={{ padding: '14px 16px', borderRadius: 14, background: 'var(--bg)' }}>
            <span className="eyebrow">Precision@10</span>
            <div className="kpi-number" style={{ marginTop: 6 }}>
              {(bt10.precision_top_decile * 100).toFixed(0)}%
            </div>
            <div className="small muted" style={{ marginTop: 4 }}>
              {bt10.hits_top_decile}/{bt10.k} vs {(bt10.baseline_top_decile * 100).toFixed(1)}% random
            </div>
          </div>
          <div style={{ padding: '14px 16px', borderRadius: 14, background: 'var(--bg)' }}>
            <span className="eyebrow">Bugfix Capture@10</span>
            <div className="kpi-number" style={{ marginTop: 6 }}>
              {(bt10.bugfix_capture_share * 100).toFixed(1)}%
            </div>
            <div className="small muted" style={{ marginTop: 4 }}>
              in 10 of {backtest.universe_files.toLocaleString()} files
            </div>
          </div>
          <div style={{ padding: '14px 16px', borderRadius: 14, background: 'var(--bg)' }}>
            <span className="eyebrow">Top-20 Validation</span>
            <div className="kpi-number" style={{ marginTop: 6 }}>
              {(bt20.precision_top_decile * 100).toFixed(0)}%
            </div>
            <div className="small muted" style={{ marginTop: 4 }}>
              {bt20.bugfix_lift !== null ? `${bt20.bugfix_lift.toFixed(1)}×` : '—'} bugfix lift
            </div>
          </div>
        </div>

        <div style={{ marginTop: 22, overflowX: 'auto' }}>
          <table className="clean-table">
            <thead>
              <tr>
                <th>#</th>
                <th>Pre-March-2025 File</th>
                <th>Module</th>
                <th>Status</th>
                <th className="num">Post 12m Commits</th>
                <th className="num">Post 12m Bugfixes</th>
                <th>Outcome</th>
              </tr>
            </thead>
            <tbody>
              {backtest.audit_table.map((r) => (
                <tr
                  key={r.rank}
                  className="clickable"
                  onClick={() =>
                    onCode({
                      snapshot: r.after_path ? 'after' : 'before',
                      file: r.after_path ?? r.before_path,
                      start: 1,
                      end: 1,
                      url: r.url,
                      note: `Back-test #${r.rank}: ${r.post_bugfixes_12m} post-cutoff bugfixes`,
                    })
                  }
                >
                  <td className="muted tabular">{r.rank}</td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{r.before_path.split('/').pop()}</div>
                    {r.after_path && r.after_path !== r.before_path && (
                      <div className="tiny muted">→ {r.after_path.split('/').pop()}</div>
                    )}
                  </td>
                  <td className="small muted">{r.module.split('/').slice(1).join('/')}</td>
                  <td className="small muted">{r.status}</td>
                  <td className="num">{r.post_commits_12m}</td>
                  <td className="num" style={{ fontWeight: 600 }}>
                    {r.post_bugfixes_12m}
                  </td>
                  <td>
                    <span
                      className="pill"
                      style={{
                        color: r.hit_top_decile ? POLARITY_COLOR.healthy : '#6E6E73',
                        background: r.hit_top_decile ? POLARITY_BG.healthy : 'rgba(118,118,128,0.1)',
                      }}
                    >
                      {r.hit_top_decile ? 'Top decile' : 'Below'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Hotspot Lifecycle Card */}
      <section className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <span className="eyebrow">Top-20 Hotspot Churn &amp; Complexity</span>
            <h2 style={{ fontSize: 20, marginTop: 4 }}>Hotspot Lifecycle</h2>
          </div>
          <div className="segmented">
            <button className={tab === 'emerging' ? 'on' : ''} onClick={() => setTab('emerging')}>
              Emerging ({hotspots.counts.emerging})
            </button>
            <button className={tab === 'persisting' ? 'on' : ''} onClick={() => setTab('persisting')}>
              Chronic ({hotspots.counts.persisting})
            </button>
            <button className={tab === 'resolved' ? 'on' : ''} onClick={() => setTab('resolved')}>
              Resolved ({hotspots.counts.resolved})
            </button>
          </div>
        </div>

        <div className="list-stack" style={{ marginTop: 14 }}>
          {items.length === 0 && <p className="small muted">No hotspots in this category.</p>}
          {items.map((h, idx) => {
            const snap: 'before' | 'after' = h.after ? 'after' : 'before'
            const badge =
              tab === 'emerging'
                ? h.reason === 'new_file'
                  ? 'New post-cutoff file'
                  : 'Surged'
                : tab === 'resolved'
                  ? h.resolution?.replace(/_/g, ' ') ?? 'Resolved'
                  : `Chronic (#${h.before_rank} → #${h.after_rank})`
            const hottestFn = h.top_functions[0]

            return (
              <div key={`${tab}-${h.path}-${h.before_path}`}>
                {idx > 0 && <div className="list-divider" />}
                <button
                  className="list-item"
                  onClick={() =>
                    onCode({
                      snapshot: snap,
                      file: h.path,
                      start: hottestFn?.start ?? 1,
                      end: hottestFn?.end ?? 1,
                      url: h.url,
                      note: badge,
                    })
                  }
                >
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <span style={{ fontWeight: 600 }}>{h.path.split('/').pop()}</span>
                      <span
                        className="pill"
                        style={{
                          color: tab === 'resolved' ? POLARITY_COLOR.healthy : HOTSPOT_COLOR,
                          background: tab === 'resolved' ? POLARITY_BG.healthy : '#FFF2EC',
                        }}
                      >
                        {badge}
                      </span>
                      {(h.post_ai_commits ?? 0) > 0 && (
                        <span className="pill" style={{ color: '#8944AB', background: '#F6EFFA' }}>
                          {h.post_ai_commits} AI commits
                        </span>
                      )}
                    </div>
                    <div className="small muted" style={{ marginTop: 3 }}>
                      {h.module.split('/').slice(1).join('/')}
                      {h.renamed && h.before_path ? ` · renamed from ${h.before_path.split('/').pop()}` : ''}
                      {hottestFn ? ` · hottest: ${hottestFn.name} (CCN ${hottestFn.ccn})` : ''}
                    </div>
                  </div>
                  <div className="small muted tabular" style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                    <div>
                      {h.before?.decisions ?? '—'} → {h.after?.decisions ?? '—'} decisions
                    </div>
                    <div className="tiny">
                      {h.before?.commits ?? '—'} → {h.after?.commits ?? '—'} commits
                    </div>
                  </div>
                </button>
              </div>
            )
          })}
        </div>
      </section>
    </div>
  )
}
