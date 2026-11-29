import { cutoffLabel, day, num, pct } from './data'
import { METRIC, POLARITY_BG, POLARITY_COLOR, POLARITY_HINT, POLARITY_LABEL, VERDICT_META } from './palette'
import type { CodeRef, DriftData, DriftStory, HotspotItem, Polarity, RateMetric, ScorecardMetric } from './types'

export type Tab = 'overview' | 'map' | 'hotspots' | 'timeline'
export type Open = (tab: Tab, opts?: { story?: string; polarity?: Polarity | 'all' }) => void

const fmt = (m: ScorecardMetric, v: number) => (m.format === 'pct' ? pct(v) : m.format === 'count' ? num(Math.round(v)) : v.toFixed(1))
const fmtDelta = (m: ScorecardMetric) => {
  const sign = m.delta >= 0 ? '+' : '−'
  const d = Math.abs(m.delta)
  if (m.format === 'pct') return `${sign}${(d * 100).toFixed(1)} points`
  return `${sign}${m.format === 'count' ? num(Math.round(d)) : d.toFixed(1)}`
}
const dirBadge = (dir: ScorecardMetric['direction']) => (dir === 'improved' ? 'good' : dir === 'regressed' ? 'bad' : '')
const DIR_WORD = { improved: 'better', regressed: 'worse', neutral: 'no rating' }

/** First page of the comparison: the verdict, the numbers that moved, AI-marked commits, what got better and worse. */
export function Overview(props: { data: DriftData; open: Open; code: (c: CodeRef) => void }) {
  const { data, open, code } = props
  const { meta, verdict, drift_summary: ds, drift_stories: stories, scorecard, hotspots, backtest } = data
  const vm = VERDICT_META[verdict.verdict]
  const growth = Math.round(((meta.after.loc - meta.before.loc) / Math.max(1, meta.before.loc)) * 100)
  const counts: [Polarity, number][] = [
    ['healthy', ds.healthy_stories],
    ['restructuring', ds.restructuring_stories],
    ['risky', ds.risky_stories],
  ]
  const total = Math.max(1, counts.reduce((s, [, n]) => s + n, 0))
  const featured = scorecard.metrics.filter((m) => m.featured).slice(0, 4)
  const bt = backtest.at_10
  const tl = data.timeline.summary
  const rw = tl.after.bugfix_rework_30d_rate != null && tl.before.bugfix_rework_30d_rate != null ? tl.after.bugfix_rework_30d_rate - tl.before.bugfix_rework_30d_rate : null
  const reworkDir = rw === null || Math.abs(rw) < 0.005 ? '' : rw > 0 ? 'bad' : 'good'
  const reworkDelta = rw === null ? 'no data' : `${rw >= 0 ? '+' : '−'}${Math.abs(rw * 100).toFixed(1)} points · ${reworkDir === 'good' ? 'better' : reworkDir === 'bad' ? 'worse' : 'same'}`
  const better = stories.filter((s) => s.polarity === 'healthy')
  const worse = stories.filter((s) => s.polarity === 'risky')

  return (
    <>
      <section className="cd-verdict">
        <div className="tags">
          <span className="badge" style={{ color: vm.color, background: vm.bg }}>
            {vm.label}
          </span>
          <span className="kind">
            {day(meta.before.commit_date)} → {day(meta.after.commit_date)}
          </span>
          <span className="kind">
            {growth >= 0 ? '+' : ''}
            {growth}% code ({num(meta.before.loc)} → {num(meta.after.loc)} lines)
          </span>
          <span className="kind">{verdict.source === 'llm' ? `Verdict written by ${verdict.model ?? 'an LLM'} from the numbers` : 'Verdict computed from the numbers'}</span>
        </div>
        <h2>{verdict.headline}</h2>
        <p>{verdict.narrative}</p>

        <div className="cd-bar" aria-label="Kinds of architectural change">
          {counts.map(([p, n]) => (n > 0 ? <span key={p} style={{ width: `${(n / total) * 100}%`, background: POLARITY_COLOR[p] }} /> : null))}
        </div>
        <div className="cd-legend">
          {counts.map(([p, n]) => (
            <button key={p} className="cd-legend-item" title={POLARITY_HINT[p]} onClick={() => open('map', { polarity: p })}>
              <span className="cd-dot" style={{ background: POLARITY_COLOR[p] }} />
              <b>{n}</b> {POLARITY_LABEL[p].toLowerCase()}
            </button>
          ))}
          <button className="cd-link" onClick={() => open('map')}>
            See them on the map →
          </button>
        </div>
      </section>

      <h2 className="cd-h2">What the numbers say</h2>
      <div className="cd-tiles">
        {featured.map((m) => (
          <div key={m.key} className="cd-tile" title={METRIC[m.key]?.hint}>
            <span className="cd-tile-label">{METRIC[m.key]?.label ?? m.label}</span>
            <span className="cd-big">{fmt(m, m.after)}</span>
            <span className="cd-tile-foot">
              <span className="muted">was {fmt(m, m.before)}</span>
              <span className={`badge cd-dir ${dirBadge(m.direction)}`}>
                {fmtDelta(m)} · {DIR_WORD[m.direction]}
              </span>
            </span>
            <span className="cd-hint">{METRIC[m.key]?.hint}</span>
          </div>
        ))}
        <button className="cd-tile cd-tile-btn" onClick={() => open('hotspots')}>
          <span className="cd-tile-label">Hotspots predict bugs</span>
          <span className="cd-big">{bt.bugfix_lift !== null ? `${bt.bugfix_lift.toFixed(1)}×` : '–'}</span>
          <span className="cd-tile-foot">
            <span className="muted">more bug fixes</span>
            <span className="badge cd-dir good">
              {pct(bt.precision_top_decile, 0)} hit vs {pct(bt.baseline_top_decile, 0)} random
            </span>
          </span>
          <span className="cd-hint">The 10 worst hotspots of {day(meta.before.commit_date)} got this many times the bug fixes of an average file in the next 12 months. Open →</span>
        </button>
        <button className="cd-tile cd-tile-btn" onClick={() => open('timeline')}>
          <span className="cd-tile-label">Fixed again within 30 days</span>
          <span className="cd-big">{pct(tl.after.bugfix_rework_30d_rate)}</span>
          <span className="cd-tile-foot">
            <span className="muted">was {pct(tl.before.bugfix_rework_30d_rate)}</span>
            <span className={`badge cd-dir ${reworkDir}`}>{reworkDelta}</span>
          </span>
          <span className="cd-hint">Share of code changes whose files needed a bug fix within 30 days, monthly average. Month by month →</span>
        </button>
      </div>

      <AiCard data={data} />

      <div className="cd-two">
        <StoryList
          title="What got better"
          stories={better}
          polarity="healthy"
          extra={hotspots.resolved[0]}
          extraLabel={(h) =>
            h.resolution === 'deleted_or_decomposed' || h.resolution === 'refactored'
              ? `Hotspot ${h.resolution === 'refactored' ? 'refactored' : 'removed or split up'}: ${h.before?.decisions ?? '–'} → ${h.after?.decisions ?? 0} decision points`
              : `Hotspot cooled down: ${h.before?.commits ?? '–'} → ${h.after?.commits ?? 0} commits in 12 months`
          }
          count={`${hotspots.counts.resolved} hotspots gone`}
          open={open}
          code={code}
        />
        <StoryList
          title="What needs attention"
          stories={worse}
          polarity="risky"
          extra={hotspots.emerging[0]}
          extraLabel={(h) => `New hotspot: ${h.after?.decisions ?? 0} decision points, ${h.after?.commits ?? 0} commits in 12 months`}
          count={`${hotspots.counts.emerging} new hotspots`}
          open={open}
          code={code}
        />
      </div>

      {verdict.recommended_actions.length > 0 && (
        <section className="card plan">
          <h2>What to do next</h2>
          <ol>
            {verdict.recommended_actions.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ol>
        </section>
      )}

      <section className="card">
        <details className="cd-details">
          <summary>
            <h2>All numbers</h2>
            <span className="muted">
              {meta.before.sha.slice(0, 8)} → {meta.after.sha.slice(0, 8)}
              {meta.llm.cost_usd > 0 ? ` · LLM $${meta.llm.cost_usd.toFixed(2)}` : ''}
            </span>
          </summary>
          {meta.warnings.length > 0 && <p className="caveat">{meta.warnings.join(' ')}</p>}
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Measure</th>
                  <th className="num">{day(meta.before.commit_date)}</th>
                  <th className="num">{day(meta.after.commit_date)}</th>
                  <th className="num">Change</th>
                  <th>Rating</th>
                </tr>
              </thead>
              <tbody>
                {scorecard.metrics.map((m) => (
                  <tr key={m.key} title={METRIC[m.key]?.hint}>
                    <td>{METRIC[m.key]?.label ?? m.label}</td>
                    <td className="num">{fmt(m, m.before)}</td>
                    <td className="num">{fmt(m, m.after)}</td>
                    <td className="num">{fmtDelta(m)}</td>
                    <td>
                      <span className={`badge cd-dir ${dirBadge(m.direction)}`}>{DIR_WORD[m.direction]}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </section>
    </>
  )
}

function StoryList(props: {
  title: string
  stories: DriftStory[]
  polarity: Polarity
  extra?: HotspotItem
  extraLabel: (h: HotspotItem) => string
  count: string
  open: Open
  code: (c: CodeRef) => void
}) {
  const { stories, polarity, extra, open, code } = props
  return (
    <section className="cd-list">
      <div className="card-head">
        <h3>{props.title}</h3>
        <span className="badge" style={{ color: POLARITY_COLOR[polarity], background: POLARITY_BG[polarity] }}>
          {stories.length} {POLARITY_LABEL[polarity].toLowerCase()}
        </span>
      </div>
      {stories.length === 0 && <p className="muted">Nothing of this kind.</p>}
      {stories.slice(0, 3).map((s) => (
        <button key={s.id} className="cd-row" onClick={() => open('map', { story: s.id })}>
          <span>
            <strong>{s.title}</strong>
            <span className="muted">{s.subtitle}</span>
          </span>
          <span className="cd-chev">›</span>
        </button>
      ))}
      {extra && (
        <button
          className="cd-row"
          onClick={() =>
            code({
              snapshot: extra.after ? 'after' : 'before',
              file: extra.after ? extra.path : (extra.before_path ?? extra.path),
              start: extra.top_functions[0]?.start ?? 1,
              end: extra.top_functions[0]?.end ?? 1,
              url: extra.url,
              note: props.count,
            })
          }
        >
          <span>
            <strong className="mono">{extra.path.split('/').pop()}</strong>
            <span className="muted">{props.extraLabel(extra)}</span>
          </span>
          <span className="cd-chev">Code ›</span>
        </button>
      )}
      <button className="cd-link" onClick={() => open('map', { polarity })}>
        All {stories.length} on the map →
      </button>
    </section>
  )
}

function Rate(props: { label: string; ai: RateMetric; other: RateMetric }) {
  const { ai, other } = props
  const max = Math.max(0.05, ai.ci_high, other.ci_high)
  const bar = (r: RateMetric, cls: string) => (
    <span className="cd-cap">
      <span className={`cd-cap-fill ${cls}`} style={{ width: `${(r.rate / max) * 100}%` }} />
      <span className="cd-cap-ci" style={{ left: `${(r.ci_low / max) * 100}%`, width: `${((r.ci_high - r.ci_low) / max) * 100}%` }} />
    </span>
  )
  return (
    <div className="cd-rate">
      <span className="cd-rate-label">{props.label}</span>
      <span className="cd-rate-row">
        <span className="cd-rate-who">AI-marked</span>
        {bar(ai, 'ai')}
        <span className="cd-rate-val">{pct(ai.rate)}</span>
      </span>
      <span className="cd-rate-row">
        <span className="cd-rate-who">Other</span>
        {bar(other, 'other')}
        <span className="cd-rate-val">{pct(other.rate)}</span>
      </span>
    </div>
  )
}

/** AI-marked commits after the cutoff against unmarked commits of the same months (codedrift's airisk). */
function AiCard(props: { data: DriftData }) {
  const ai = props.data.ai_risk
  const sinceLabel = cutoffLabel(props.data.meta.cutoff)
  if (!ai || ai.ai.commits === 0)
    return (
      <section className="card">
        <h2>Commits marked as AI-written</h2>
        <p className="muted">No commit since {sinceLabel} names an AI tool (co-author line, agent account or attribution line), so there is nothing to compare.</p>
      </section>
    )
  const sf = ai.same_file_controlled
  const win = ai.time_matched_window
  return (
    <section className="card cd-ai">
      <div className="card-head">
        <h2>Commits marked as AI-written</h2>
        <span className="cd-tools">
          {ai.by_tool.slice(0, 4).map((t) => (
            <span key={t.tool} className="kind">
              {t.tool} {pct(t.share_of_ai, 0)}
            </span>
          ))}
        </span>
      </div>
      <p>
        <b>{pct(ai.ai_share_matched)}</b> of the commits{win.active ? ` from ${day(win.since)}` : ` since ${sinceLabel}`} name an AI tool ({num(ai.ai.commits)} of{' '}
        {num(ai.matched_window_total_commits)}). They are compared with the other commits of the same months.
      </p>
      <div className="cd-rates">
        <Rate label="Needed a bug fix within 30 days" ai={ai.ai.bugfix_rework_30d} other={ai.unmarked.bugfix_rework_30d} />
        <Rate label="Changed tests too" ai={ai.ai.test_touch_rate} other={ai.unmarked.test_touch_rate} />
        <Rate label="Touched more than one module" ai={ai.ai.multi_module_rate} other={ai.unmarked.multi_module_rate} />
      </div>
      {sf.mean_delta !== null && sf.shared_files > 0 && (
        <p className="cd-note">
          On the same {num(sf.shared_files)} files, a fix followed within 30 days after {pct(sf.mean_ai_rate)} of the AI-marked changes and {pct(sf.mean_unmarked_rate)} of the
          others ({sf.mean_delta >= 0 ? '+' : '−'}
          {Math.abs(sf.mean_delta * 100).toFixed(1)} points). This removes the effect of AI being used on harder files.
        </p>
      )}
      <p className="caveat">
        The bars show the share; the dark band is the 95% range. A commit counts as AI-marked when it names an AI tool. Unmarked commits can contain AI work too, so the
        difference is a lower bound.{ai.low_sample_warning ? ' Few AI-marked commits: read these numbers with care.' : ''}
      </p>
    </section>
  )
}
