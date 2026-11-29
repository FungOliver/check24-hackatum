import { useState } from 'react'
import { base, cutoffLabel, day, modName, num, pct } from './data'
import type { CodeRef, DriftData, HotspotItem } from './types'

type Life = 'emerging' | 'persisting' | 'resolved'
const LIFE_LABEL: Record<Life, string> = {
  emerging: 'New',
  persisting: 'Still there',
  resolved: 'Gone',
}

const badge = (h: HotspotItem, life: Life) =>
  life === 'emerging'
    ? h.reason === 'new_file'
      ? 'New file'
      : 'Surged'
    : life === 'resolved'
      ? h.resolution === 'deleted_or_decomposed'
        ? 'Removed or split up'
        : h.resolution === 'refactored'
          ? 'Refactored'
          : 'Cooled down'
      : `Rank ${h.before_rank} → ${h.after_rank}`

/** Hotspots: files that are complex and often changed. First the back-test (do they predict bugs?), then how they changed. */
export function Hotspots(props: { data: DriftData; code: (c: CodeRef) => void }) {
  const { data, code } = props
  const [life, setLife] = useState<Life>('emerging')
  const { backtest: bt, hotspots, meta } = data
  const b10 = bt.at_10
  const b20 = bt.at_20
  const items = hotspots[life]
  const p = b10.p_value_top_decile

  return (
    <>
      <section className="card">
        <h2>Do hotspots predict bugs?</h2>
        <p>
          A hotspot is a file that is both complex and changed often. We took the 10 worst hotspots of {day(meta.before.commit_date)} and counted their bug fixes in the
          12 months after, without looking at that year when we picked them.
        </p>
        <div className="cd-tiles four">
          <div className="cd-tile white">
            <span className="cd-tile-label">More bug fixes</span>
            <span className="cd-big">{b10.bugfix_lift !== null ? `${b10.bugfix_lift.toFixed(1)}×` : '–'}</span>
            <span className="cd-hint">
              {b10.avg_bugfixes_predicted} per hotspot against {b10.avg_bugfixes_baseline} per average file
            </span>
          </div>
          <div className="cd-tile white">
            <span className="cd-tile-label">Among the most bug-fixed files</span>
            <span className="cd-big">{pct(b10.precision_top_decile, 0)}</span>
            <span className="cd-hint">
              {b10.hits_top_decile} of {b10.k}; a random pick: {pct(b10.baseline_top_decile)}
            </span>
          </div>
          <div className="cd-tile white">
            <span className="cd-tile-label">Share of all bug fixes</span>
            <span className="cd-big">{pct(b10.bugfix_capture_share)}</span>
            <span className="cd-hint">landed in these 10 of {num(bt.universe_files)} files</span>
          </div>
          <div className="cd-tile white">
            <span className="cd-tile-label">With the top 20</span>
            <span className="cd-big">{pct(b20.precision_top_decile, 0)}</span>
            <span className="cd-hint">{b20.bugfix_lift !== null ? `${b20.bugfix_lift.toFixed(1)}× more bug fixes` : ''}</span>
          </div>
        </div>
        <p className="caveat">
          Chance of a result this good from a random pick: {p < 0.0001 ? p.toExponential(1) : p.toFixed(4)} (hypergeometric test). “Most bug-fixed” means the top 10% of
          files, at least {bt.decile_bugfix_threshold} bug fix{bt.decile_bugfix_threshold === 1 ? '' : 'es'}. Renamed files are followed.
        </p>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th className="num">#</th>
                <th>Hotspot of {day(meta.before.commit_date)}</th>
                <th>Module</th>
                <th className="num">Commits after</th>
                <th className="num">Bug fixes after</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {bt.audit_table.map((r) => (
                <tr
                  key={r.rank}
                  className="cd-click"
                  onClick={() =>
                    code({
                      snapshot: r.after_path ? 'after' : 'before',
                      file: r.after_path ?? r.before_path,
                      start: 1,
                      end: 1,
                      url: r.url,
                      note: `${r.post_bugfixes_12m} bug fixes in the 12 months after`,
                    })
                  }
                >
                  <td className="num muted">{r.rank}</td>
                  <td>
                    <span className="mono">{base(r.before_path)}</span>
                    {r.after_path && r.after_path !== r.before_path && <span className="muted cd-small"> → {base(r.after_path)}</span>}
                    {r.status === 'deleted' && <span className="muted cd-small"> (deleted)</span>}
                  </td>
                  <td className="muted">{modName(r.module)}</td>
                  <td className="num">{r.post_commits_12m}</td>
                  <td className="num">
                    <b>{r.post_bugfixes_12m}</b>
                  </td>
                  <td>
                    <span className={`badge cd-dir ${r.hit_top_decile ? 'good' : ''}`}>{r.hit_top_decile ? 'Hit' : 'Miss'}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Hotspots now</h2>
          <div className="seg" role="group" aria-label="Hotspot lifecycle">
            {(Object.keys(LIFE_LABEL) as Life[]).map((k) => (
              <button key={k} className={life === k ? 'on' : ''} onClick={() => setLife(k)}>
                {LIFE_LABEL[k]} {hotspots.counts[k] ?? hotspots[k].length}
              </button>
            ))}
          </div>
        </div>
        <p className="muted">
          {life === 'emerging'
            ? `Files that became hotspots after ${cutoffLabel(meta.cutoff)}: new files, or files whose complexity and churn surged.`
            : life === 'resolved'
              ? `Hotspots of ${day(meta.before.commit_date)} that were removed, split up, refactored or are no longer changed often.`
              : 'Files that were among the worst before and still are.'}
        </p>
        {items.length === 0 && <p className="empty">No hotspot of this kind.</p>}
        <div className="cd-hot">
          {items.map((h) => {
            const fn = h.top_functions[0]
            return (
              <button
                key={`${life}-${h.path}-${h.before_path}`}
                className="cd-row white"
                onClick={() =>
                  code({
                    snapshot: h.after ? 'after' : 'before',
                    file: h.after ? h.path : (h.before_path ?? h.path),
                    start: fn?.start ?? 1,
                    end: fn?.end ?? 1,
                    url: h.url,
                    note: fn ? `Most complex: ${fn.name} (${fn.ccn} decision points)` : badge(h, life),
                  })
                }
              >
                <span>
                  <span className="cd-row-title">
                    <strong className="mono">{base(h.path)}</strong>
                    <span className={`badge cd-dir ${life === 'resolved' ? 'good' : 'hot'}`}>{badge(h, life)}</span>
                  </span>
                  <span className="muted">
                    {modName(h.module)}
                    {h.renamed && h.before_path ? ` · was ${base(h.before_path)}` : ''}
                    {fn ? ` · most complex: ${fn.name} (${fn.ccn})` : ''}
                    {h.post_ai_share ? ` · ${pct(h.post_ai_share, 0)} of its commits AI-marked` : ''}
                  </span>
                </span>
                <span className="cd-nums">
                  <span>
                    {h.before?.decisions ?? '–'} → {h.after?.decisions ?? '–'} decision points
                  </span>
                  <span className="muted">
                    {h.before?.commits ?? '–'} → {h.after?.commits ?? '–'} commits
                  </span>
                </span>
              </button>
            )
          })}
        </div>
      </section>
    </>
  )
}
