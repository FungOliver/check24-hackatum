import { useEffect, useMemo, useState } from 'react'
import { api, CATEGORY, fmt, VIEW, type UnitDetail } from './api'

// TODO(unit-overview): a dedicated overview for a single unit that is not split further (a leaf of the level tree):
// what it contains, its own problems over time, its files and findings, and who changes it. For now this page shows
// what the API already offers for the unit (from its parent level) so that every unit can be opened.
export function LeafView(props: { scope: string; onGo: (scope: string) => void }) {
  const { scope, onGo } = props
  const parts = scope.split('/')
  const uid = parts[parts.length - 1]
  const parent = parts.slice(0, -1).join('/')
  const [d, setD] = useState<UnitDetail | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    setD(null)
    api.unit(VIEW, parent, uid, undefined, 'reprojected').then((x) => { if (alive) setD(x) }).catch((e) => { if (alive) setErr(String(e)) })
    return () => { alive = false }
  }, [parent, uid])
  const byCat = useMemo(() => {
    const m: Record<string, number> = {}
    for (const f of d?.findings ?? []) m[f.category] = (m[f.category] ?? 0) + 1
    return Object.entries(m).sort((a, b) => a[0].localeCompare(b[0]))
  }, [d])
  return (
    <div className="page">
      <div className="card span2">
        <div className="row">
          <h2 style={{ margin: 0 }}>{d?.name ?? uid}</h2>
          <span className="faint small">{d?.kind}</span>
          <span className="grow" />
          <a onClick={() => onGo(parent)}>← back to its level</a>
        </div>
        {d?.purpose && <div className="question">{d.purpose}</div>}
        <div className="note" style={{ marginTop: 10 }}>
          <b>TODO:</b> unit overview. This unit is not split further (too small or cohesive), so it has no level of its own.
          A dedicated overview for single units is planned; below is what is already known about it.
        </div>
        {err && <div className="err">{err}</div>}
        {d && (
          <div className="small" style={{ marginTop: 10 }}>
            <div><span className="mono">{d.globs.join('  ')}</span> · {d.file_count} files · {fmt(d.files.filter((f) => f.kind === 'source').reduce((a, f) => a + f.ncloc, 0) / 1000)} KLOC of production code</div>
            <h3>Findings</h3>
            {byCat.length === 0 ? <div className="muted">None.</div> : byCat.map(([c, n]) => <span key={c} className="chip">{c} {CATEGORY[c]} · {n}</span>)}
            <h3>Largest files</h3>
            {d.files.slice(0, 12).map((f) => <div key={f.path}><span className="mono">{f.path}</span> <span className="faint">{f.ncloc} lines{f.churn ? ` · ${f.churn} commits in 12 months` : ''}</span></div>)}
          </div>
        )}
      </div>
    </div>
  )
}
