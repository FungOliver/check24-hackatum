import { useState } from 'react'
import { KIND_LABEL, POLARITY_BG, POLARITY_COLOR, POLARITY_LABEL } from '../palette'
import type { CodeRef, DriftMeta, DriftStory, Polarity } from '../types'

function PolarityPill({ polarity }: { polarity: Polarity }) {
  return (
    <span className="pill" style={{ color: POLARITY_COLOR[polarity], background: POLARITY_BG[polarity] }}>
      {POLARITY_LABEL[polarity]}
    </span>
  )
}

export function DriftPanel({
  stories,
  summary,
  selectedStory,
  polarityFilter,
  meta,
  onSelectStory,
  onFilterPolarity,
  onCode,
}: {
  stories: DriftStory[]
  summary: {
    healthy_stories: number
    restructuring_stories: number
    risky_stories: number
    neutral_stories: number
  }
  selectedStory: DriftStory | null
  polarityFilter: Polarity | 'all'
  meta: DriftMeta
  onSelectStory: (id: string | null) => void
  onFilterPolarity: (p: Polarity | 'all') => void
  onCode: (ref: CodeRef) => void
}) {
  const [query, setQuery] = useState('')

  if (selectedStory) {
    const st = selectedStory
    const li = st.llm_intent
    const totalProv = st.net_new_refs + st.exposed_refs
    const netPct = totalProv ? (st.net_new_refs / totalProv) * 100 : 0

    return (
      <div className="panel-card" data-testid="drift-detail">
        <div className="panel-head">
          <button className="link-btn small" onClick={() => onSelectStory(null)}>
            ← All drift stories
          </button>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <PolarityPill polarity={st.polarity} />
            <span className="small muted">{KIND_LABEL[st.kind] ?? st.kind}</span>
            {st.split_origin && (
              <span className="pill" style={{ color: POLARITY_COLOR.restructuring, background: POLARITY_BG.restructuring }}>
                from {st.split_origin.split('/').slice(1).join('/')}
              </span>
            )}
          </div>
          <h2 style={{ fontSize: 18 }}>{st.title}</h2>
          <p className="small muted" style={{ margin: 0 }}>
            {st.subtitle}
          </p>
        </div>

        <div className="panel-scroll">
          {totalProv > 0 && (
            <div style={{ padding: '12px 0', borderBottom: '1px solid var(--line)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }} className="small">
                <span>
                  Net-new refs: <b>{st.net_new_refs}</b>
                </span>
                <span>
                  Pre-existing / split-exposed: <b>{st.exposed_refs}</b>
                </span>
              </div>
              <div className="drift-bar-track" style={{ height: 8 }}>
                <div className="drift-bar-seg" style={{ width: `${netPct}%`, background: POLARITY_COLOR.risky }} />
                <div
                  className="drift-bar-seg"
                  style={{ width: `${100 - netPct}%`, background: POLARITY_COLOR.restructuring }}
                />
              </div>
            </div>
          )}

          {st.sub_events.length > 1 && (
            <div style={{ padding: '12px 0', borderBottom: '1px solid var(--line)' }}>
              <div className="eyebrow" style={{ marginBottom: 6 }}>
                Combined Changes ({st.sub_events.length})
              </div>
              <div style={{ display: 'grid', gap: 6 }}>
                {st.sub_events.map((sub) => (
                  <div key={sub.id} className="small" style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                    <span>{sub.title}</span>
                    <span className="muted tabular" style={{ whiteSpace: 'nowrap' }}>
                      {sub.before_refs} → {sub.after_refs}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {li && (
            <div
              style={{
                marginTop: 12,
                padding: 12,
                borderRadius: 12,
                background: 'var(--bg)',
                border: '1px solid var(--line)',
              }}
            >
              <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 6, flexWrap: 'wrap' }}>
                <strong className="small">LLM Assessment</strong>
                <span className="pill" style={{ color: '#8944AB', background: '#F6EFFA' }}>
                  {li.intent.replace(/_/g, ' ')}
                </span>
              </div>
              <p className="small" style={{ margin: 0 }}>
                {li.summary}
              </p>
              {li.claims.filter((c) => c.verified).length > 0 && (
                <ul className="evidence-list">
                  {li.claims
                    .filter((c) => c.verified)
                    .map((c, idx) => (
                      <li key={idx} className="small">
                        <span style={{ color: POLARITY_COLOR.healthy, fontWeight: 700 }}>✓</span> {c.claim}{' '}
                        <button
                          className="link-btn mono small"
                          onClick={() =>
                            onCode({
                              snapshot: c.snapshot,
                              file: c.file,
                              start: c.start,
                              end: c.end,
                              url: `${meta.url}/blob/${c.snapshot === 'before' ? meta.before.sha : meta.after.sha}/${c.file}#L${c.start}-L${c.end}`,
                              note: c.claim,
                            })
                          }
                        >
                          [{c.snapshot}] {c.file.split('/').pop()}:{c.start}
                        </button>
                      </li>
                    ))}
                </ul>
              )}
            </div>
          )}

          <div style={{ paddingTop: 14 }}>
            <div className="eyebrow">Code Evidence ({st.evidence.length})</div>
            {st.evidence.length === 0 ? (
              <p className="small muted">No line-level evidence attached.</p>
            ) : (
              <ul className="evidence-list">
                {st.evidence.map((ev, idx) => (
                  <li key={idx} className="small" style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <span className={`snap-tag ${ev.snapshot}`}>{ev.snapshot}</span>
                    <button className="link-btn mono small" onClick={() => onCode({ ...ev })}>
                      {ev.file.split('/').pop()}:{ev.start}
                      {ev.end !== ev.start ? `–${ev.end}` : ''}
                    </button>
                    <span className="muted">{ev.note}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div style={{ paddingTop: 16 }}>
            <div className="eyebrow">
              Post-Cutoff Commits ({st.total_attributing_commits}
              {st.ai_attributing_commits > 0 ? ` · ${st.ai_attributing_commits} AI` : ''})
            </div>
            {st.commits.length === 0 ? (
              <p className="small muted">No matching post-cutoff commits on these lines.</p>
            ) : (
              <div style={{ display: 'grid', gap: 8, marginTop: 8 }}>
                {st.commits.map((c) => (
                  <div key={c.sha} style={{ borderBottom: '1px solid var(--line)', paddingBottom: 8 }}>
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                      <a href={c.url} target="_blank" rel="noreferrer" className="mono tiny">
                        {c.short_sha}
                      </a>
                      <span className="tiny muted">{c.date}</span>
                      <span className="tiny muted">{c.author}</span>
                      {c.ai && (
                        <span className="pill" style={{ color: '#8944AB', background: '#F6EFFA', padding: '1px 7px', fontSize: 11 }}>
                          {c.ai_tool ?? 'AI'}
                        </span>
                      )}
                    </div>
                    <div className="small" style={{ marginTop: 2 }}>
                      {c.subject}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    )
  }

  const filtered = stories
    .filter((s) => polarityFilter === 'all' || s.polarity === polarityFilter)
    .filter((s) => !query || s.title.toLowerCase().includes(query.toLowerCase()) || s.subtitle.toLowerCase().includes(query.toLowerCase()))

  return (
    <div className="panel-card">
      <div className="panel-head">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
          <h2 style={{ fontSize: 17 }}>Drift Stories ({stories.length})</h2>
          <span className="tiny muted">Grouped by module pair</span>
        </div>

        <div className="segmented" style={{ width: '100%', justifyContent: 'space-between' }}>
          {(
            [
              ['all', `All (${stories.length})`],
              ['risky', `Risky (${summary.risky_stories})`],
              ['restructuring', `Split (${summary.restructuring_stories})`],
              ['healthy', `Healthy (${summary.healthy_stories})`],
            ] as [Polarity | 'all', string][]
          ).map(([val, lbl]) => (
            <button
              key={val}
              className={polarityFilter === val ? 'on' : ''}
              onClick={() => onFilterPolarity(val)}
              style={{ flex: 1, padding: '4px 6px', fontSize: 11.5 }}
            >
              {lbl}
            </button>
          ))}
        </div>

        <input
          className="search-input"
          placeholder="Search modules…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      <div className="panel-scroll">
        {filtered.length === 0 && <p className="small muted">No drift stories match this filter.</p>}
        {filtered.map((st, idx) => (
          <div key={st.id}>
            {idx > 0 && <div className="list-divider" />}
            <button className="story-row" onClick={() => onSelectStory(st.id)}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <PolarityPill polarity={st.polarity} />
                <span className="tiny muted tabular">
                  {st.net_new_refs > 0 || st.exposed_refs > 0
                    ? `${st.net_new_refs} new · ${st.exposed_refs} exposed`
                    : `${st.before_refs} → ${st.after_refs} refs`}
                </span>
              </div>
              <div style={{ fontWeight: 600, fontSize: 14 }}>{st.title}</div>
              <div className="small muted">{st.subtitle}</div>
            </button>
          </div>
        ))}
      </div>
    </div>
  )
}
