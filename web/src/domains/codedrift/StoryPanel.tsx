import { base, cutoffLabel, day } from './data'
import { KIND_LABEL, POLARITY_BG, POLARITY_COLOR, POLARITY_HINT, POLARITY_LABEL } from './palette'
import type { CodeRef, DriftMeta, DriftStory, Polarity } from './types'

const INTENT: Record<string, string> = {
  planned_refactoring: 'Planned refactoring',
  modular_extraction: 'Module extracted',
  feature_expansion: 'Feature growth',
  feature_workaround: 'Workaround',
  accidental_coupling: 'Accidental coupling',
  cleanup_and_deprecation: 'Cleanup',
  unclear: 'Unclear intent',
}
const ASSESS: Record<string, { label: string; cls: string }> = {
  beneficial: { label: 'Beneficial', cls: 'good' },
  acceptable_tradeoff: { label: 'Acceptable trade-off', cls: '' },
  concerning: { label: 'Concerning', cls: 'bad' },
}

function Pill({ p }: { p: Polarity }) {
  return (
    <span className="badge" style={{ color: POLARITY_COLOR[p], background: POLARITY_BG[p] }}>
      {POLARITY_LABEL[p]}
    </span>
  )
}

/** Right of the map: the drift stories (one per module pair), or one story with its evidence and commits. */
export function StoryPanel(props: {
  stories: DriftStory[]
  meta: DriftMeta
  story: DriftStory | null
  polarity: Polarity | 'all'
  query: string
  onQuery: (q: string) => void
  onStory: (id: string | null) => void
  onPolarity: (p: Polarity | 'all') => void
  code: (c: CodeRef) => void
}) {
  const { stories, meta, story, polarity, query, code } = props

  if (story) {
    const st = story
    const li = st.llm_intent
    const prov = st.net_new_refs + st.exposed_refs
    const blob = (snap: 'before' | 'after', file: string, a: number, b: number) =>
      `${meta.url}/blob/${snap === 'before' ? meta.before.sha : meta.after.sha}/${file}#L${a}-L${b}`
    return (
      <aside className="cd-panel">
        <div className="cd-panel-head">
          <button className="back" onClick={() => props.onStory(null)}>
            ← All stories
          </button>
          <div className="tags">
            <Pill p={st.polarity} />
            <span className="kind">{KIND_LABEL[st.kind] ?? st.kind}</span>
            {st.split_origin && <span className="kind">split off from {st.split_origin.split('/').slice(1).join('/')}</span>}
          </div>
          <h3>{st.title}</h3>
          <p className="muted">{st.subtitle}</p>
        </div>
        <div className="cd-panel-body">
          {prov > 0 && (
            <div className="cd-block">
              <div className="cd-split">
                <span>
                  <b>{st.net_new_refs}</b> new references
                </span>
                <span>
                  <b>{st.exposed_refs}</b> older, surfaced by a split
                </span>
              </div>
              <div className="cd-bar thin">
                <span style={{ width: `${(st.net_new_refs / prov) * 100}%`, background: POLARITY_COLOR.risky }} />
                <span style={{ width: `${(st.exposed_refs / prov) * 100}%`, background: POLARITY_COLOR.restructuring }} />
              </div>
            </div>
          )}

          {li && (
            <div className="cd-block cd-intent">
              <div className="tags">
                <span className="badge checked">{INTENT[li.intent] ?? li.intent}</span>
                <span className={`badge cd-dir ${ASSESS[li.drift_assessment]?.cls ?? ''}`}>{ASSESS[li.drift_assessment]?.label ?? li.drift_assessment}</span>
              </div>
              <p>{li.summary}</p>
              {li.claims.filter((c) => c.verified).length > 0 && (
                <ul className="cd-evidence">
                  {li.claims
                    .filter((c) => c.verified)
                    .map((c) => (
                      <li key={`${c.file}:${c.start}`}>
                        <span className="cd-ok">✓</span> {c.claim}{' '}
                        <button className="cd-filelink" onClick={() => code({ snapshot: c.snapshot, file: c.file, start: c.start, end: c.end, url: blob(c.snapshot, c.file, c.start, c.end), note: c.claim })}>
                          {base(c.file)}:{c.start}
                        </button>
                      </li>
                    ))}
                </ul>
              )}
              <p className="cd-small muted">Checked: every ✓ quotes lines that exist at that snapshot.</p>
            </div>
          )}

          {st.sub_events.length > 1 && (
            <div className="cd-block">
              <h4>What changed between these modules</h4>
              {st.sub_events.map((s) => (
                <div key={s.id} className="cd-sub">
                  <span>{s.title}</span>
                  <span className="muted">
                    {s.before_refs} → {s.after_refs}
                  </span>
                </div>
              ))}
            </div>
          )}

          <div className="cd-block">
            <h4>In the code ({st.evidence.length})</h4>
            {st.evidence.length === 0 && <p className="muted">No line-level evidence attached.</p>}
            <ul className="cd-evidence">
              {st.evidence.map((ev, k) => (
                <li key={k}>
                  <span className={`cd-snap ${ev.snapshot}`}>{ev.snapshot === 'before' ? 'before' : 'now'}</span>
                  <button className="cd-filelink" onClick={() => code({ ...ev })}>
                    {base(ev.file)}:{ev.start}
                    {ev.end !== ev.start ? `–${ev.end}` : ''}
                  </button>
                  <span className="muted">{ev.note}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="cd-block">
            <h4>
              Commits since {cutoffLabel(meta.cutoff)} ({st.total_attributing_commits}
              {st.ai_attributing_commits > 0 ? `, ${st.ai_attributing_commits} AI-marked` : ''})
            </h4>
            {st.commits.length === 0 && <p className="muted">No commit after the cutoff changed these lines.</p>}
            {st.commits.map((c) => (
              <div key={c.sha} className="cd-commit">
                <span className="cd-small">
                  <a href={c.url} target="_blank" rel="noreferrer" className="mono">
                    {c.short_sha}
                  </a>{' '}
                  <span className="muted">
                    {day(c.date)} · {c.author}
                  </span>
                  {c.ai && <span className="badge cd-ai-tag">{c.ai_tool ?? 'AI'}</span>}
                </span>
                <span>{c.subject}</span>
              </div>
            ))}
          </div>
        </div>
      </aside>
    )
  }

  const q = query.trim().toLowerCase()
  const shown = stories
    .filter((s) => polarity === 'all' || s.polarity === polarity)
    .filter((s) => !q || s.title.toLowerCase().includes(q) || s.subtitle.toLowerCase().includes(q) || s.modules.some((m) => m.toLowerCase().includes(q)))
  const n = (p: Polarity) => stories.filter((s) => s.polarity === p).length

  return (
    <aside className="cd-panel">
      <div className="cd-panel-head">
        <h3>Drift stories</h3>
        <p className="muted cd-small">One story per pair of modules: everything that changed between them.</p>
        <div className="seg cd-filter" role="group" aria-label="Kind of change">
          {(
            [
              ['all', `All ${stories.length}`],
              ['risky', `New risk ${n('risky')}`],
              ['restructuring', `Split ${n('restructuring')}`],
              ['healthy', `Healthier ${n('healthy')}`],
            ] as [Polarity | 'all', string][]
          ).map(([k, label]) => (
            <button key={k} className={polarity === k ? 'on' : ''} onClick={() => props.onPolarity(k)} title={k === 'all' ? undefined : POLARITY_HINT[k]}>
              {label}
            </button>
          ))}
        </div>
        <input className="cd-search" placeholder="Filter by module…" value={query} onChange={(e) => props.onQuery(e.target.value)} aria-label="Filter stories by module" />
      </div>
      <div className="cd-panel-body">
        {shown.length === 0 && <p className="muted">No story matches.</p>}
        {shown.map((s) => (
          <button key={s.id} className="cd-story" onClick={() => props.onStory(s.id)}>
            <span className="cd-story-top">
              <Pill p={s.polarity} />
              <span className="muted cd-small">
                {s.net_new_refs > 0 || s.exposed_refs > 0 ? `${s.net_new_refs} new · ${s.exposed_refs} surfaced` : `${s.before_refs} → ${s.after_refs} references`}
              </span>
            </span>
            <strong>{s.title}</strong>
            <span className="muted cd-small">{s.subtitle}</span>
          </button>
        ))}
      </div>
    </aside>
  )
}
