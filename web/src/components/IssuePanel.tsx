import { useMemo, useState } from 'react'
import { CATEGORY_COLOR, CATEGORY_LABEL, KIND_LABEL } from '../palette'
import type { Category, CodeRef, Finding, Issue } from '../types'

export function CategoryChip({ category }: { category: Category }) {
  return (
    <span className="chip">
      <span className="dot" style={{ background: CATEGORY_COLOR[category] }} />
      {CATEGORY_LABEL[category]}
    </span>
  )
}

function IssueRow({ issue, onOpen }: { issue: Issue; onOpen: (id: string) => void }) {
  return (
    <button className="issue-row" onClick={() => onOpen(issue.id)} data-testid={`issue-${issue.rank}`}>
      <span className="rank">{issue.rank}</span>
      <span className="issue-main">
        <span className="issue-title">{issue.title}</span>
        <span className="issue-meta">
          <CategoryChip category={issue.category} />
          <span>pain {issue.pain.toFixed(1)}</span>
          <span>{issue.commits} commits</span>
          {issue.judgment && <span className="ai-badge" title="Has an LLM judgment">AI note</span>}
        </span>
      </span>
    </button>
  )
}

export function IssueList({ issues, onOpen }: { issues: Issue[]; onOpen: (id: string) => void }) {
  const [filter, setFilter] = useState<Category | 'all'>('all')
  const [query, setQuery] = useState('')
  const top = issues.slice(0, 10)
  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const i of issues) c[i.category] = (c[i.category] ?? 0) + 1
    return c
  }, [issues])
  const rest = issues
    .slice(10)
    .filter((i) => filter === 'all' || i.category === filter)
    .filter((i) => !query || i.title.toLowerCase().includes(query.toLowerCase()))

  return (
    <div className="issue-list">
      <h2>Fix first</h2>
      <p className="muted small">Ranked by pain: commits in the last 12 months that touched the code you would change.</p>
      {top.map((i) => (
        <IssueRow key={i.id} issue={i} onOpen={onOpen} />
      ))}
      <h2 className="spaced">All issues ({issues.length})</h2>
      <div className="filters">
        <button className={filter === 'all' ? 'on' : ''} onClick={() => setFilter('all')}>All</button>
        {(['tangle', 'hotspot', 'hidden_coupling'] as Category[]).map((c) => (
          <button key={c} className={filter === c ? 'on' : ''} onClick={() => setFilter(c)}>
            <span className="dot" style={{ background: CATEGORY_COLOR[c] }} /> {CATEGORY_LABEL[c]} {counts[c] ?? 0}
          </button>
        ))}
      </div>
      <input className="search" placeholder="Filter by module or file…" value={query} onChange={(e) => setQuery(e.target.value)} />
      <div className="rest">
        {rest.slice(0, 200).map((i) => (
          <IssueRow key={i.id} issue={i} onOpen={onOpen} />
        ))}
        {rest.length > 200 && <p className="muted small">… {rest.length - 200} more (narrow the filter)</p>}
      </div>
    </div>
  )
}

function FactValue({ value }: { value: unknown }) {
  if (Array.isArray(value)) return <>{value.join(' → ')}</>
  if (value && typeof value === 'object')
    return (
      <>
        {Object.entries(value as Record<string, unknown>)
          .map(([k, v]) => `${k} ${v}`)
          .join(', ')}
      </>
    )
  if (typeof value === 'boolean') return <>{value ? 'yes' : 'no'}</>
  return <>{String(value)}</>
}

const HIDDEN_FACTS = new Set(['suggestion', 'note', 'rule', 'by_package'])

function FindingCard({ f, onCode }: { f: Finding; onCode: (r: CodeRef) => void }) {
  const facts = Object.entries(f.facts).filter(([k]) => !HIDDEN_FACTS.has(k))
  return (
    <div className="finding">
      <div className="finding-kind">{KIND_LABEL[f.kind] ?? f.kind}</div>
      <div className="finding-title">{f.title}</div>
      {['suggestion', 'note', 'rule'].map((k) =>
        typeof f.facts[k] === 'string' ? (
          <p key={k} className="fact-text">
            {String(f.facts[k])}
          </p>
        ) : null,
      )}
      <dl className="facts">
        {facts.map(([k, v]) => (
          <div key={k}>
            <dt>{k.replace(/_/g, ' ')}</dt>
            <dd>
              <FactValue value={v} />
            </dd>
          </div>
        ))}
      </dl>
      {f.evidence.length > 0 && (
        <ul className="evidence">
          {f.evidence.map((e, n) => (
            <li key={n}>
              <button className="link" onClick={() => onCode({ ...e })} data-testid="evidence">
                {e.file.split('/').pop()}:{e.start}
                {e.end !== e.start ? `–${e.end}` : ''}
              </button>{' '}
              <span className="muted">{e.note}</span>{' '}
              <a href={e.url} target="_blank" rel="noreferrer" className="gh" title="Open on GitHub at the analysed commit">
                ↗
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function IssueDetail({
  issue,
  onBack,
  onCode,
  onModule,
}: {
  issue: Issue
  onBack: () => void
  onCode: (r: CodeRef) => void
  onModule: (id: string) => void
}) {
  const [showAll, setShowAll] = useState(false)
  const findings = showAll ? issue.findings : issue.findings.slice(0, 6)
  return (
    <div className="issue-detail" data-testid="issue-detail">
      <button className="link back" onClick={onBack}>
        ← all issues
      </button>
      <h2>
        <span className="rank big">{issue.rank}</span> {issue.title}
      </h2>
      <div className="issue-meta">
        <CategoryChip category={issue.category} />
        <span>
          pain <b>{issue.pain.toFixed(1)}</b>
        </span>
        <span>{issue.commits} commits</span>
        <span>{issue.file_count} files</span>
      </div>
      <div className="modules">
        {issue.modules.map((m) => (
          <button key={m} className="module-pill" onClick={() => onModule(m)}>
            {m}
          </button>
        ))}
      </div>
      {issue.judgment && <JudgmentCard issue={issue} onCode={onCode} />}
      <h3>Findings ({issue.findings.length})</h3>
      {findings.map((f) => (
        <FindingCard key={f.id} f={f} onCode={onCode} />
      ))}
      {issue.findings.length > findings.length && (
        <button className="link" onClick={() => setShowAll(true)}>
          show {issue.findings.length - findings.length} more findings
        </button>
      )}
      <h3>Why it ranks here</h3>
      <p className="muted small">
        {issue.commits} distinct commits in the window touched the files below, weighted by severity, giving pain{' '}
        {issue.pain.toFixed(1)}.
      </p>
      <table className="breakdown">
        <thead>
          <tr>
            <th>file</th>
            <th>commits</th>
            <th>severity</th>
          </tr>
        </thead>
        <tbody>
          {issue.pain_breakdown.map((d) => (
            <tr key={d.file}>
              <td title={d.file}>{d.file.split('/').pop()}</td>
              <td>{d.commits}</td>
              <td>{d.severity}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function JudgmentCard({ issue, onCode }: { issue: Issue; onCode: (r: CodeRef) => void }) {
  const j = issue.judgment!
  return (
    <div className="judgment">
      <div className="judgment-head">
        Assessment <span className="muted small">· {j.model}, built on the facts below</span>
      </div>
      <p>{j.assessment}</p>
      {j.responsibilities.length > 0 && (
        <div className="resp">
          {j.responsibilities.map((r) => (
            <span key={r} className="resp-chip">
              {r}
            </span>
          ))}
        </div>
      )}
      <p>
        <b>Root cause:</b> {j.root_cause}
      </p>
      <p>
        <b>Suggested fix:</b> {j.suggestion}
      </p>
      {j.claims.filter((c) => c.verified).length > 0 && (
        <ul className="evidence">
          {j.claims
            .filter((c) => c.verified)
            .map((c, n) => (
              <li key={n}>
                <span className="verified" title="Quote found verbatim in the cited lines">✓</span> {c.claim}{' '}
                <button
                  className="link"
                  onClick={() => onCode({ file: c.file, start: c.start, end: c.end, url: '', note: c.claim })}
                >
                  {c.file.split('/').pop()}:{c.start}–{c.end}
                </button>
              </li>
            ))}
        </ul>
      )}
    </div>
  )
}
