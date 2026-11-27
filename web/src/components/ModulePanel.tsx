import { useMemo } from 'react'
import type { CodeRef, Graph, Issue, Meta } from '../types'
import { CategoryChip } from './IssuePanel'

export function ModulePanel({
  id,
  graph,
  issues,
  meta,
  onIssue,
  onCode,
  onClose,
}: {
  id: string
  graph: Graph
  issues: Issue[]
  meta: Meta
  onIssue: (id: string) => void
  onCode: (r: CodeRef) => void
  onClose: () => void
}) {
  const mod = graph.modules.find((m) => m.id === id)
  const files = useMemo(
    () =>
      graph.files
        .filter((f) => f.module === id)
        .sort((a, b) => b.commits - a.commits || b.decisions - a.decisions || a.path.localeCompare(b.path))
        .slice(0, 25),
    [graph, id],
  )
  const related = issues.filter((i) => i.modules.includes(id)).slice(0, 12)
  const deps = graph.module_edges.filter((e) => e.source === id).sort((a, b) => b.weight - a.weight).slice(0, 8)
  const users = graph.module_edges.filter((e) => e.target === id).sort((a, b) => b.weight - a.weight).slice(0, 8)
  if (!mod) return null
  return (
    <div className="module-panel" data-testid="module-panel">
      <button className="link back" onClick={onClose}>
        ← all issues
      </button>
      <h2>{mod.id}</h2>
      {mod.purpose && <p>{mod.purpose}</p>}
      <div className="issue-meta">
        <span>{mod.files} files</span>
        <span>{mod.loc.toLocaleString()} LOC</span>
        <span>pain {mod.pain.toFixed(1)}</span>
        {mod.foundation && <span className="tag">foundation</span>}
        {mod.has_api && <span className="tag">has api package</span>}
        {mod.enforced && <span className="tag">boundary test enforced</span>}
      </div>
      <h3>Depends on</h3>
      <p className="small">{deps.map((e) => `${e.target.slice(e.target.indexOf('/') + 1)} (${e.weight})`).join(', ') || 'nothing'}</p>
      <h3>Used by</h3>
      <p className="small">{users.map((e) => `${e.source.slice(e.source.indexOf('/') + 1)} (${e.weight})`).join(', ') || 'nobody'}</p>
      <h3>Issues involving {mod.name}</h3>
      {related.length === 0 && <p className="muted small">None.</p>}
      {related.map((i) => (
        <button key={i.id} className="issue-row compact" onClick={() => onIssue(i.id)}>
          <span className="rank">{i.rank}</span>
          <span className="issue-main">
            <span className="issue-title">{i.title}</span>
            <span className="issue-meta">
              <CategoryChip category={i.category} /> <span>pain {i.pain.toFixed(1)}</span>
            </span>
          </span>
        </button>
      ))}
      <h3>Most changed files</h3>
      <table className="breakdown">
        <thead>
          <tr>
            <th>file</th>
            <th>commits</th>
            <th>decisions</th>
            <th>LOC</th>
          </tr>
        </thead>
        <tbody>
          {files.map((f) => (
            <tr key={f.path}>
              <td title={f.path}>
                <button
                  className="link"
                  onClick={() =>
                    onCode({ file: f.path, start: 1, end: 1, url: `${meta.url}/blob/${meta.sha}/${f.path}` })
                  }
                >
                  {f.path.split('/').pop()}
                </button>
              </td>
              <td>{f.commits}</td>
              <td>{f.decisions}</td>
              <td>{f.loc}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
