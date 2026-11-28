import { useEffect, useState } from 'react'
import { api, VIEW, type UnitDetail, type ViewData } from './api'
import { ProblemsOverview } from './Overview'
import { UnitDrawer } from './Panels'

// The page of a unit that is not split further (a leaf of the level tree): only the Problems widget, filled with this
// unit's own problems (its files' findings and its problems with other units at the parent level).
// TODO(unit-overview): a richer single-unit overview is planned on top of this.
export function LeafView(props: { scope: string; snapshot?: number; onGo: (scope: string) => void }) {
  const { scope, snapshot, onGo } = props
  const parts = scope.split('/')
  const uid = parts[parts.length - 1]
  const parentScope = parts.slice(0, -1).join('/')
  const [parent, setParent] = useState<ViewData | null>(null)
  const [d, setD] = useState<UnitDetail | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [file, setFile] = useState<{ path: string; lines?: [number, number] } | null>(null)
  useEffect(() => {
    let alive = true
    setD(null)
    setParent(null)
    api.view(VIEW, parentScope, snapshot, 'reprojected').then((x) => { if (alive) setParent(x) }).catch((e) => { if (alive) setErr(String(e)) })
    api.unit(VIEW, parentScope, uid, snapshot, 'reprojected').then((x) => { if (alive) setD(x) }).catch((e) => { if (alive) setErr(String(e)) })
    return () => { alive = false }
  }, [parentScope, uid, snapshot])
  const u = parent?.units.find((x) => x.uid === uid)
  return (
    <div className="page">
      <div className="span2 row">
        <div>
          <h2 style={{ margin: 0 }}>{d?.name ?? uid} <span className="faint small">{d?.kind}{u ? ` · ${u.kloc.toFixed(1)} KLOC` : ''}</span></h2>
          <div className="question">{d?.purpose || 'Not split further: too small or cohesive to have parts of its own.'}</div>
        </div>
        <span className="grow" />
        <a onClick={() => onGo(parentScope)}>← back to {parent?.label ?? 'its level'}</a>
      </div>
      {err && <div className="card span2 err">{err}</div>}
      <div className="card span2">
        <div className="row" style={{ marginBottom: 10 }}><h2 style={{ margin: 0 }}>Problems</h2></div>
        {!d || !parent ? <div className="muted small">loading…</div> : (
          <ProblemsOverview data={parent} problems={d.findings} onUnit={(x) => onGo(`${parentScope}/${x}`)} onFile={(path, lines) => setFile(path ? { path, lines } : null)}
            subject={`${d.findings.length} problems in ${d.name}`}
            note={`Problems of ${d.name}: findings in its own files and its problems with other units, in penalty points (severity × the weight of the kind, as in the scores). Click a category to see its problems.`} />
        )}
      </div>
      {parent && file && (
        <UnitDrawer data={parent} uid={uid} mode="reprojected" file={file} onFile={(path, lines) => setFile(path ? { path, lines } : null)} onClose={() => setFile(null)} />
      )}
    </div>
  )
}
