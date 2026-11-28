import { useEffect, useMemo, useState } from 'react'
import { api, CATEGORY, DEPTH_SOURCE, EDGE_TYPE, fmt, fmtDate, KIND, type Calibration, type ConfigData, type Override, type PartitionVersion, type Problem, type Series, type Unit, type UnitDetail, type ViewData } from './api'
import { slotColor } from './Chart'

const unitName = (units: Unit[], uid: string) => units.find((u) => u.uid === uid)?.name ?? uid

// ---------------------------------------------------------------------------------------------- problems

export function problemSummary(p: Problem, units: Unit[]): string {
  const d = p.detail as Record<string, unknown>
  const n = (uid: string) => unitName(units, uid)
  switch (p.kind) {
    case 'cycle':
      return `${((d.units as string[]) ?? []).map(n).join(' ⇄ ')}`
    case 'hub':
      return `${n(p.units![0])}: fan-in ${d.fan_in}, fan-out ${d.fan_out}`
    case 'high_coupling':
      return `${n(p.units![0])} depends on ${d.fan_out} units (norm ≤ ${fmt(d.threshold as number, 0)})`
    case 'unstable_foundation':
      return `${n(p.units![0])} (instability ${d.instability}) depends on more volatile ${((d.volatile_deps as { uid: string }[]) ?? []).map((v) => n(v.uid)).join(', ')}`
    case 'layer_violation':
    case 'forbidden_dependency':
      return `${n(d.from as string)} → ${n(d.to as string)}: ${(d.why as string) ?? ((d.rule as { reason?: string })?.reason ?? 'rule')}`
    case 'change_coupling':
      return `${p.files.join(' ⇄ ')} changed together ${d.co_changes}× (${Math.round((d.confidence as number) * 100)}%) with no static dependency`
    case 'duplication_across_units':
    case 'duplication_block':
      return `${d.lines} lines shared by ${p.files[0]} and ${p.files[1]}`
    case 'god_module':
      return `${p.files[0]}: ${d.ncloc} lines (norm for this language in the repo: ${d.threshold})`
    case 'complexity': {
      const top = d.top_fn as [string, number, number, number] | undefined
      return `${p.files[0]}: ${d.complex_nloc} lines in ${d.complex_fns} very complex functions (max complexity ${d.ccn_max})${top ? `, e.g. ${top[0]}` : ''}`
    }
    case 'dead_module':
      return `${p.files[0]}: nothing imports this file (${d.ncloc} lines)`
    case 'hotspot':
      return `${p.files[0]}: ${d.commits_12m} commits in 12 months and complexity ${d.ccn_sum}`
    default:
      return p.files.join(', ')
  }
}

export function Problems(props: { data: ViewData; items?: Problem[]; onUnit: (uid: string) => void; onFile: (path: string, lines?: [number, number]) => void }) {
  const { data, onUnit, onFile } = props
  const list = props.items ?? data.problems
  const [open, setOpen] = useState<number | null>(null)
  if (!list.length) return <div className="muted small">No system-level problems in this view at this commit.</div>
  return (
    <div className="problems">
      {list.map((p) => {
        const d = p.detail as Record<string, unknown>
        return (
          <div key={`${p.kind}-${p.id}`} className="problem">
            <div className="head">
              <span className="chip">{p.category}</span>
              <span className="k">{KIND[p.kind] ?? p.kind}</span>
              <span className="grow" />
              <span className="faint small">severity {fmt(p.severity, 1)}</span>
              <a className="small" onClick={() => setOpen(open === p.id ? null : p.id)}>{open === p.id ? 'hide' : 'details'}</a>
            </div>
            <div className="small">{problemSummary(p, data.units)}</div>
            <div className="small" style={{ marginTop: 2 }}>
              {(p.units ?? []).map((u) => <a key={u} className="chip" onClick={() => onUnit(u)}>{unitName(data.units, u)}</a>)}
            </div>
            {open === p.id && (
              <div className="small" style={{ marginTop: 6 }}>
                {p.kind === 'cycle' && (
                  <table>
                    <thead><tr><th>edge</th><th className="num">weight</th><th>types</th><th>example</th></tr></thead>
                    <tbody>
                      {((d.edges as { from: string; to: string; weight: number; types: Record<string, number>; samples: string[][] }[]) ?? []).map((e) => {
                        const isCut = ((d.cut as [string, string][]) ?? []).some((c) => c[0] === e.from && c[1] === e.to)
                        return (
                          <tr key={`${e.from}-${e.to}`}>
                            <td>{unitName(data.units, e.from)} → {unitName(data.units, e.to)} {isCut && <span className="cut">cut</span>}</td>
                            <td className="num">{fmt(e.weight, 1)}</td>
                            <td>{Object.keys(e.types).join(', ')}</td>
                            <td>{e.samples?.[0] && <a className="mono" onClick={() => onFile(e.samples[0][0])}>{e.samples[0][0]}</a>}</td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                )}
                {p.kind === 'duplication_across_units' && (
                  <div>
                    <a className="mono" onClick={() => onFile(p.files[0], d.a as [number, number])}>{p.files[0]}:{(d.a as number[])[0]}</a>{' ↔ '}
                    <a className="mono" onClick={() => onFile(p.files[1], d.b as [number, number])}>{p.files[1]}:{(d.b as number[])[0]}</a>
                  </div>
                )}
                {(p.kind === 'layer_violation' || p.kind === 'forbidden_dependency') &&
                  ((d.samples as string[][]) ?? []).map((s) => <div key={s.join()}><a className="mono" onClick={() => onFile(s[0])}>{s[0]}</a> → <span className="mono">{s[1]}</span></div>)}
                {p.kind === 'change_coupling' && p.files.map((f) => <div key={f}><a className="mono" onClick={() => onFile(f)}>{f}</a></div>)}
                {p.kind === 'duplication_block' && (
                  <div>
                    <a className="mono" onClick={() => onFile(p.files[0], d.a as [number, number])}>{p.files[0]}:{(d.a as number[])[0]}</a>{' ↔ '}
                    <a className="mono" onClick={() => onFile(p.files[1], d.b as [number, number])}>{p.files[1]}:{(d.b as number[])[0]}</a>
                  </div>
                )}
                {['god_module', 'complexity', 'dead_module', 'hotspot'].includes(p.kind) && (() => {
                  const top = d.top_fn as [string, number, number, number] | undefined
                  return <div><a className="mono" onClick={() => onFile(p.files[0], p.kind === 'complexity' && top ? [top[1], top[2]] : undefined)}>{p.files[0]}</a></div>
                })()}
                <div className="faint">analyser: {p.analyser}</div>
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

// ---------------------------------------------------------------------------------------------- ranking table

type SortKey = 'rank' | 'name' | 'absolute' | 'relative' | 'delta' | 'kloc'

export function RankingTable(props: {
  data: ViewData
  series: Series | null
  metric: 'absolute' | 'relative'
  highlight: Record<string, number>
  selected: string | null
  onSelect: (uid: string) => void
  onToggle: (uid: string) => void
  onOpen?: (uid: string) => void
}) {
  const { data, series, metric, highlight, selected, onSelect, onToggle, onOpen } = props
  const [sort, setSort] = useState<SortKey>('rank')
  const delta = useMemo(() => {
    const out: Record<string, number | null> = {}
    if (!series) return out
    const vi = metric === 'absolute' ? 1 : 2
    for (const u of series.units) {
      const pts = u.points
      out[u.uid] = pts.length >= 2 ? (pts[pts.length - 1][vi] as number) - (pts[0][vi] as number) : null
    }
    return out
  }, [series, metric])
  const rows = [...data.units].sort((a, b) => {
    const r = (u: Unit) => -((metric === 'absolute' ? u.rank_abs : u.rank_rel) ?? -9999) // highest rank (most debt) first
    switch (sort) {
      case 'name': return a.name.localeCompare(b.name)
      case 'absolute': return b.absolute - a.absolute
      case 'relative': return b.relative - a.relative
      case 'delta': return (delta[b.uid] ?? -1e9) - (delta[a.uid] ?? -1e9)
      case 'kloc': return b.kloc - a.kloc
      default: return r(a) - r(b)
    }
  })
  const th = (k: SortKey, label: string, num = false) => (
    <th className={num ? 'num' : ''} onClick={() => setSort(k)}>{label}{sort === k ? ' ▾' : ''}</th>
  )
  return (
    <div style={{ overflowX: 'auto' }}>
      <table>
        <thead>
          <tr>
            <th />
            {th('name', 'Unit')}
            {th('absolute', 'Absolute', true)}
            {th('relative', 'Relative', true)}
            {th('delta', 'Δ range', true)}
            <th>Top problem categories</th>
            {th('kloc', 'KLOC', true)}
            <th className="num" title="separate sub-scores, never mixed into the main score">Tests (rel.)</th>
            <th className="num">Generated</th>
            <th title="split further into its own level? decided by a human, the size floor/ceiling, the LLM, or a size default">Next level</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((u) => {
            const top = Object.entries(u.categories).sort((a, b) => b[1] - a[1]).slice(0, 3)
            const dl = delta[u.uid]
            return (
              <tr key={u.uid} className={`click ${selected === u.uid ? 'sel' : ''}`} onClick={() => onSelect(u.uid)}>
                <td onClick={(e) => { e.stopPropagation(); onToggle(u.uid) }} title="highlight in the chart">
                  <span className="swatch" style={{ background: u.uid in highlight ? slotColor(highlight[u.uid]) : 'transparent', border: '1px solid var(--axis)' }} />
                </td>
                <td>
                  <b>{u.name}</b> <span className="faint small">{u.kind}</span>
                  {u.purpose && <div className="faint small" style={{ maxWidth: 260 }}>{u.purpose}</div>}
                </td>
                <td className="num">{fmt(u.absolute)}</td>
                <td className="num">{fmt(u.relative, 2)}</td>
                <td className={`num ${dl && dl > 0.005 ? 'up' : dl && dl < -0.005 ? 'down' : ''}`}>{dl === null || dl === undefined ? '–' : `${dl > 0 ? '▲ +' : dl < 0 ? '▼ ' : ''}${fmt(dl, metric === 'absolute' ? 1 : 2)}`}</td>
                <td>{top.map(([c, v]) => <span key={c} className="chip" title={CATEGORY[c]}>{c} {CATEGORY[c]} · {fmt(v, 1)}</span>)}</td>
                <td className="num">{fmt(u.kloc)}</td>
                <td className="num">{u.test?.kloc ? `${fmt(u.test.relative, 2)} (${fmt(u.test.kloc)}k)` : '–'}</td>
                <td className="num">{u.generated?.kloc ? `${fmt(u.generated.kloc)}k` : '–'}</td>
                <td className="small" title={u.depth?.reason}>
                  {u.depth?.deeper ? <a onClick={(e) => { e.stopPropagation(); onOpen?.(u.uid) }}>open ▸</a> : <span className="faint">leaf</span>}
                  {u.depth && <span className="faint"> · {DEPTH_SOURCE[u.depth.source] ?? u.depth.source}</span>}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <div className="faint small" style={{ marginTop: 6 }}>
        Sorted with the units that need the most attention first. Absolute = penalty points; relative = points per 1,000 (language-normalised) lines + k. Δ = change over the selected time range (▲ = more debt).
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------------------------- unit drawer

export function SourceView(props: { path: string; lines?: [number, number]; snapshot?: number }) {
  const { path, lines, snapshot } = props
  const [text, setText] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    setText(null)
    setErr(null)
    api.source(path, snapshot).then(setText).catch((e) => setErr(String(e)))
  }, [path, snapshot])
  useEffect(() => {
    if (text && lines) document.getElementById(`ln-${lines[0]}`)?.scrollIntoView({ block: 'center' })
  }, [text, lines])
  if (err) return <div className="err">{err}</div>
  if (text === null) return <div className="muted small">loading…</div>
  return (
    <pre className="code">
      {text.split('\n').map((l, i) => {
        const n = i + 1
        const hl = lines && n >= lines[0] && n <= lines[1]
        return <span key={n} id={`ln-${n}`} className={hl ? 'hl' : ''}><span className="ln">{n}</span>{l}{'\n'}</span>
      })}
    </pre>
  )
}

export function UnitDrawer(props: {
  data: ViewData
  uid: string
  mode: string
  file: { path: string; lines?: [number, number] } | null
  onFile: (path: string, lines?: [number, number]) => void
  onClose: () => void
  onOpenChild?: (uid: string) => void
  onChanged?: () => void
}) {
  const { data, uid, mode, file, onFile, onClose, onOpenChild, onChanged } = props
  const [depthMsg, setDepthMsg] = useState<string | null>(null)
  const setDepth = async (kind: 'stop' | 'deeper') => {
    let author = localStorageGet('radar.author')
    if (!author) author = prompt('Your name (every edit is versioned with author and reason)') ?? ''
    if (!author.trim()) return
    localStorageSet('radar.author', author)
    const reason = prompt(kind === 'stop' ? 'Why stop splitting here?' : 'Why split this unit further?')
    if (!reason?.trim()) return
    try {
      const r = await api.addOverride({ view: data.view.name, scope: data.scope, kind, payload: { uid }, author, reason })
      setDepthMsg(`Saved edit #${r.id}; rescoring (job ${r.job}). Revert it under Discovered units → Edit history.`)
      onChanged?.()
    } catch (e) { setDepthMsg(String(e)) }
  }
  const [d, setD] = useState<UnitDetail | null>(null)
  useEffect(() => {
    setD(null)
    if (uid) api.unit(data.view.name, data.scope, uid, data.snapshot.id, mode).then(setD).catch(() => setD(null))
  }, [uid, data.view.name, data.scope, data.snapshot.id, mode])
  const u = data.units.find((x) => x.uid === uid)
  const own = useMemo(() => new Set((d?.files ?? []).map((f) => f.path)), [d])
  const byCat = useMemo(() => {
    const m: Record<string, Problem[]> = {}
    for (const f of d?.findings ?? []) (m[f.category] ??= []).push(f)
    return Object.entries(m).sort((a, b) => a[0].localeCompare(b[0]))
  }, [d])
  return (
    <div className="drawer">
      <div className="bar">
        <b>{file ? file.path : (u?.name ?? uid)}</b>
        <span className="grow" />
        {file && <button onClick={() => onFile('')}>← unit</button>}
        {!file && onOpenChild && data.units.find((x) => x.uid === uid)?.depth?.deeper && <button className="primary" onClick={() => onOpenChild(uid)}>Open its parts →</button>}
        <button onClick={onClose}>✕</button>
      </div>
      <div className="body">
        {file ? (
          <SourceView path={file.path} lines={file.lines} snapshot={data.snapshot.id} />
        ) : (
          <>
            {u && (
              <div className="small">
                <div className="row"><span className="chip">{u.kind}</span>{u.layer !== null && <span className="chip">layer {u.layer}</span>}<span className="mono">{u.globs.join('  ')}</span></div>
                {u.purpose && <p className="muted">{u.purpose}</p>}
                {u.depth && (
                  <div className="note row" style={{ marginBottom: 6 }}>
                    <span><b>{u.depth.deeper ? 'Split further' : 'Not split further'}</b> · {DEPTH_SOURCE[u.depth.source] ?? u.depth.source}: {u.depth.reason}
                      {u.depth.parts ? ` · ${u.depth.parts} meaningful parts` : ''}</span>
                    <span className="grow" />
                    {u.depth.deeper ? <button onClick={() => setDepth('stop')}>Stop here</button> : <button onClick={() => setDepth('deeper')}>Go deeper</button>}
                  </div>
                )}
                {depthMsg && <div className="small muted">{depthMsg}</div>}
                <div className="row" style={{ marginTop: 6 }}>
                  <span>absolute <b>{fmt(u.absolute)}</b></span><span>relative <b>{fmt(u.relative, 2)}</b></span>
                  <span>{fmt(u.kloc)} KLOC{u.kloc_eff !== null && u.kloc_eff !== u.kloc ? ` (${fmt(u.kloc_eff)} normalised)` : ''}</span>
                  <span>{Object.entries(u.langs).map(([l, k]) => `${l} ${fmt(k)}k`).join(' · ')}</span>
                </div>
                <h3>Points by category</h3>
                {Object.entries(u.categories).length === 0 && <div className="muted">No structural problems found.</div>}
                {Object.entries(u.categories).sort((a, b) => b[1] - a[1]).map(([c, v]) => (
                  <div key={c} className="row"><span style={{ width: 230 }}>{c} {CATEGORY[c]}</span>
                    <span style={{ background: 'var(--seq-4)', height: 8, borderRadius: 2, width: `${Math.max(2, (v / Math.max(...Object.values(u.categories))) * 220)}px` }} />
                    <span className="mono">{fmt(v, 1)}</span></div>
                ))}
                {u.test?.kloc ? <div className="faint" style={{ marginTop: 6 }}>Test sub-score: {fmt(u.test.absolute)} points over {fmt(u.test.kloc)} KLOC (relative {fmt(u.test.relative, 2)}), not in the main score.</div> : null}
                {u.generated?.kloc ? <div className="faint">Generated code: {fmt(u.generated.kloc)} KLOC in {u.generated.files} files ({Math.round((u.generated.share ?? 0) * 100)}% of the unit), excluded from scoring.</div> : null}
              </div>
            )}
            <h3>Findings</h3>
            {!d && <div className="muted small">loading…</div>}
            {d && d.findings.length === 0 && <div className="muted small">None.</div>}
            {byCat.map(([cat, fs]) => (
              <div key={cat} style={{ marginBottom: 8 }}>
                <div className="small"><b>{cat} {CATEGORY[cat]}</b> <span className="faint">({fs.length})</span></div>
                {fs.slice(0, 40).map((f) => <FindingLine key={`${f.level}-${f.id}`} f={f} onFile={onFile} own={own} />)}
              </div>
            ))}
            {d && (
              <>
                <h3>Files ({d.file_count})</h3>
                <table>
                  <thead><tr><th>path</th><th>kind</th><th className="num">lines</th><th className="num">commits 12m</th></tr></thead>
                  <tbody>
                    {d.files.slice(0, 120).map((f) => (
                      <tr key={f.path}><td><a className="mono" onClick={() => onFile(f.path)}>{f.path}</a></td><td className="small">{f.lang} {f.kind !== 'source' ? `· ${f.kind}` : ''}</td><td className="num">{f.ncloc}</td><td className="num">{f.churn || ''}</td></tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function FindingLine({ f: raw, onFile, own }: { f: Problem; onFile: (p: string, l?: [number, number]) => void; own: Set<string> }) {
  // a duplicated block: list this unit's copy first
  const swap = raw.kind === 'duplication_block' && !own.has(raw.files[0]) && own.has(raw.files[1])
  const f: Problem = swap ? { ...raw, files: [raw.files[1], raw.files[0]], detail: { ...raw.detail, a: raw.detail.b, b: raw.detail.a } } : raw
  const d = f.detail as Record<string, unknown>
  let text = ''
  let lines: [number, number] | undefined
  switch (f.kind) {
    case 'god_module': text = `${d.ncloc} lines (repo norm for this language: ${d.threshold})`; break
    case 'complexity': {
      const top = d.top_fn as [string, number, number, number] | undefined
      text = `${d.complex_nloc} lines in ${d.complex_fns} functions with complexity > 15 (max ${d.ccn_max})${top ? `, e.g. ${top[0]}` : ''}`
      if (top) lines = [top[1], top[2]]
      break
    }
    case 'duplication_block': text = `${d.lines} lines duplicated with ${f.files[1]}`; lines = d.a as [number, number]; break
    case 'dead_module': text = 'nothing imports this file'; break
    case 'hotspot': text = `${d.commits_12m} commits in 12 months, complexity ${d.ccn_sum} (top ${Math.round((1 - (d.churn_pct as number)) * 100)}% churn)`; break
    case 'change_coupling': text = `changed together ${d.co_changes}× with no static dependency`; break
    default: text = d.why ? String(d.why) : (d.rolled_up_from ? `inside: ${String(d.rolled_up_from)}` : '')
  }
  return (
    <div className="small" style={{ paddingLeft: 10 }}>
      <span className="faint">{KIND[f.kind] ?? f.kind}{f.level !== 'file' ? ` · ${f.level}` : ''} · {fmt(f.severity, 1)}</span>{' '}
      {f.files[0] && <a className="mono" onClick={() => onFile(f.files[0], lines)}>{f.files[0]}</a>} {text}
      {d.test ? <span className="chip">test</span> : null}
    </div>
  )
}

// ---------------------------------------------------------------------------------------------- discovered units (split)

const who = () => localStorageGet('radar.author')
function localStorageGet(k: string): string {
  try { return localStorage.getItem(k) ?? '' } catch { return '' }
}
function localStorageSet(k: string, v: string) {
  try { localStorage.setItem(k, v) } catch { /* ignore */ }
}

export function SplitPanel(props: { data: ViewData; onChanged: () => void }) {
  const { data, onChanged } = props
  const view = data.view.name
  const scope = data.scope
  const [info, setInfo] = useState<{ versions: PartitionVersion[]; overrides: Override[] } | null>(null)
  const [author, setAuthor] = useState(who())
  const [reason, setReason] = useState('')
  const [kind, setKind] = useState('rename')
  const [uid, setUid] = useState('')
  const [value, setValue] = useState('')
  const [glob, setGlob] = useState('')
  const [toUid, setToUid] = useState('')
  const [edgeType, setEdgeType] = useState('api_call')
  const [err, setErr] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const reload = () => api.partition(view, scope).then(setInfo).catch((e) => setErr(String(e)))
  useEffect(() => { reload() }, [view, scope, data.partition.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const submit = async () => {
    setErr(null)
    if (!author.trim() || !reason.trim()) return setErr('Author and reason are required: every edit is versioned and can be reverted.')
    localStorageSet('radar.author', author)
    let payload: Record<string, unknown> = {}
    if (kind === 'rename') payload = { uid, name: value }
    else if (kind === 'set_kind') payload = { uid, kind: value }
    else if (kind === 'set_purpose') payload = { uid, purpose: value }
    else if (kind === 'set_layer') payload = { uid, layer: value === '' ? null : Number(value) }
    else if (kind === 'move') payload = { glob, to: uid || value, name: value || undefined }
    else if (kind === 'add_unit') payload = { name: value, globs: glob.split(/\s+/).filter(Boolean) }
    else if (kind === 'merge') payload = { into: uid, uids: value.split(/[\s,]+/).filter(Boolean) }
    else if (kind === 'edge') payload = { from: uid, to: toUid, type: edgeType }
    else if (kind === 'stop' || kind === 'deeper') payload = { uid }
    try {
      const r = await api.addOverride({ view, scope, kind, payload, author, reason })
      setMsg(`Saved edit #${r.id}; rescoring all snapshots (job ${r.job})…`)
      setReason('')
      reload()
      onChanged()
    } catch (e) {
      setErr(String(e))
    }
  }
  const revert = async (o: Override) => {
    const r = prompt(`Reason for reverting edit #${o.id}?`)
    if (!r) return
    if (!author.trim()) return setErr('Enter your name as author first.')
    await api.revertOverride(o.id, author, r)
    reload()
    onChanged()
  }
  const active = info?.versions.find((v) => v.id === data.partition.id) ?? info?.versions[0]
  const v = data.partition.validation as Record<string, unknown>
  return (
    <div>
      <div className="row small">
        <span className="badge">version {data.partition.version}</span>
        <span className="badge">level: {data.label}</span>
        <span className={`badge ${data.partition.source === 'human' ? 'human' : ''}`}>{sourceLabel(data.partition.source, info?.overrides)}</span>
        {data.partition.source === 'llm' && <span className="badge">LLM agreement {Math.round(data.partition.confidence * 100)}%</span>}
        <span className="muted">{data.partition.style}</span>
      </div>
      <div className="small faint" style={{ marginTop: 4 }}>
        Validation: {String(v.units)} units (bounds {(v.bounds as number[])?.join('–')}), {String(v.unassigned_files)} unassigned files
        ({Math.round((v.unassigned_share as number) * 100)}% of lines), {String(v.ambiguous_files)} ambiguous.
      </div>
      <table style={{ marginTop: 8 }}>
        <thead><tr><th>Unit</th><th>Paths</th><th>Purpose</th></tr></thead>
        <tbody>
          {data.units.map((u) => (
            <tr key={u.uid}>
              <td><b>{u.name}</b><div className="faint small">{u.uid} · {u.kind}{u.layer !== null ? ` · layer ${u.layer}` : ''}</div></td>
              <td className="mono">{u.globs.join(' ')}</td>
              <td className="small muted">{u.purpose}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="row small" style={{ marginTop: 8 }}>
        <button onClick={async () => {
          if (!author.trim() || !reason.trim()) return setErr('Enter author and reason below first: a re-split is a new, revertible split version.')
          try { const r = await api.resplit(view, scope, author, reason); setMsg(`LLM re-split queued (job ${r.job}); your edits stay applied.`) } catch (e) { setErr(String(e)) }
        }}>Re-run LLM split</button>
        <span className="faint">Normally the LLM only re-runs when the structure changes; this asks for a fresh proposal now.</span>
      </div>

      <h3>Edit the split</h3>
      <div className="note">Edits are stored as overrides that every future (LLM or deterministic) re-split must respect. They are versioned with author and reason and can be reverted. There is no access control between the platform team and service owners.</div>
      <div className="form" style={{ marginTop: 8 }}>
        <span>Edit</span>
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="rename">rename unit</option>
          <option value="move">move folder (glob) into unit</option>
          <option value="add_unit">add unit</option>
          <option value="merge">merge units</option>
          <option value="set_kind">set kind</option>
          <option value="set_layer">set layer</option>
          <option value="set_purpose">set purpose</option>
          <option value="edge">add explicit dependency (architect review)</option>
          <option value="stop">stop here (do not split this unit further)</option>
          <option value="deeper">go deeper (split this unit further)</option>
        </select>
        {kind !== 'add_unit' && (<><span>{kind === 'merge' ? 'Merge into' : kind === 'move' ? 'Target unit' : kind === 'edge' ? 'From unit' : 'Unit'}</span>
          <select value={uid} onChange={(e) => setUid(e.target.value)}>
            <option value="">{kind === 'move' ? '(new unit, name below)' : 'choose…'}</option>
            {data.units.map((u) => <option key={u.uid} value={u.uid}>{u.name}</option>)}
          </select></>)}
        {kind === 'edge' && (<>
          <span>To unit</span>
          <select value={toUid} onChange={(e) => setToUid(e.target.value)}>
            <option value="">choose…</option>
            {data.units.map((u) => <option key={u.uid} value={u.uid}>{u.name}</option>)}
          </select>
          <span>Edge type</span>
          <select value={edgeType} onChange={(e) => setEdgeType(e.target.value)}>
            {Object.entries(EDGE_TYPE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </>)}
        {(kind === 'move' || kind === 'add_unit') && (<><span>{kind === 'move' ? 'Folder glob' : 'Globs'}</span><input value={glob} onChange={(e) => setGlob(e.target.value)} placeholder="src/payments/**" /></>)}
        {kind !== 'edge' && kind !== 'stop' && kind !== 'deeper' && (<>
          <span>{{ rename: 'New name', set_kind: 'Kind', set_layer: 'Layer (0–3)', set_purpose: 'Purpose', move: 'New unit name', add_unit: 'Name', merge: 'Unit ids to merge' }[kind]}</span>
          <input value={value} onChange={(e) => setValue(e.target.value)} />
        </>)}
        <span>Author</span><input value={author} onChange={(e) => setAuthor(e.target.value)} placeholder="your name" />
        <span>Reason</span><input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="why this change" />
        <span /><div className="row"><button className="primary" onClick={submit}>Save edit</button>{msg && <span className="small muted">{msg}</span>}</div>
      </div>
      {err && <div className="err">{err}</div>}

      <h3>Edit history</h3>
      {info?.overrides.length === 0 && <div className="muted small">No human edits yet.</div>}
      {info?.overrides.map((o) => (
        <div key={o.id} className="small row" style={{ opacity: o.reverted ? 0.55 : 1 }}>
          <span className="mono">#{o.id}</span><span>{fmtDate(o.created)}</span><b>{o.author}</b><span>{o.kind}</span>
          <span className="mono">{JSON.stringify(o.payload)}</span><span className="muted">“{o.reason}”</span>
          {o.reverted ? <span className="badge">reverted</span> : <a onClick={() => revert(o)}>revert</a>}
        </div>
      ))}

      <h3>Split versions and lineage</h3>
      {info?.versions.slice(0, 12).map((pv) => (
        <div key={pv.id} className="small" style={{ marginBottom: 4 }}>
          <span className="badge">v{pv.version}</span> {fmtDate(pv.created)} · {pv.source} · {pv.units.length} units {pv.active ? <b>(current)</b> : <span className="faint">(historic structure)</span>}
          {pv.reason && <span className="faint"> · {pv.reason}</span>}
          {pv.lineage.filter((l) => l.relation !== 'same').length > 0 && (
            <div className="faint" style={{ paddingLeft: 12 }}>
              {pv.lineage.filter((l) => l.relation !== 'same').map((l, i) => <span key={i} className="chip">{l.relation}: {l.old_uid ?? '∅'} → {l.new_uid ?? '∅'} ({Math.round(l.overlap * 100)}%)</span>)}
            </div>
          )}
        </div>
      ))}
      {active && <div className="faint small">Current split input hash {active.input_hash}: a re-split runs only on a structural trigger (build or deployment file added/removed, new top-level folder, &gt;10% of lines unassigned, or a human edit).</div>}
    </div>
  )
}

function sourceLabel(source: string, overrides?: Override[]): string {
  const human = (overrides ?? []).some((o) => !o.reverted)
  const base = source === 'llm' ? 'proposed by LLM' : source === 'human' ? 'edited by human' : 'derived from build/deploy files'
  return human ? `${base} + edited by human` : base
}

// ---------------------------------------------------------------------------------------------- weights

export function WeightsPanel(props: { view: string; scope: string; units: Unit[]; onChanged: () => void }) {
  const { view, scope, units, onChanged } = props
  const [cfg, setCfg] = useState<ConfigData | null>(null)
  const [w, setW] = useState<Record<string, number>>({})
  const [k, setK] = useState(2)
  const [norm, setNorm] = useState('line_factor')
  const [author, setAuthor] = useState(who())
  const [reason, setReason] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [rules, setRules] = useState('[]')
  const [expert, setExpert] = useState<Record<string, string>>({})
  const [cal, setCal] = useState<Calibration | null>(null)
  const [calMetric, setCalMetric] = useState('relative')
  const load = () => api.config(view).then((c) => {
    setRules(JSON.stringify((c.config.rules as unknown[]) ?? [], null, 1))
    setCfg(c)
    setW({ ...c.config.scoring.weights })
    setK(c.config.scoring.k ?? 2)
    setNorm(c.config.scoring.normalisation?.mode ?? 'line_factor')
  })
  useEffect(() => { load() }, [view]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!cfg) return null
  const saveRules = async () => {
    setErr(null)
    if (!author.trim() || !reason.trim()) return setErr('Author and reason are required.')
    let parsed: unknown
    try { parsed = JSON.parse(rules) } catch { return setErr('Rules must be a JSON list.') }
    if (!Array.isArray(parsed)) return setErr('Rules must be a JSON list.')
    try { await api.putConfig(view, { rules: parsed }, author, reason); setReason(''); load(); onChanged() } catch (e) { setErr(String(e)) }
  }
  const runCal = async () => {
    setErr(null)
    const ranking = Object.entries(expert).filter(([, v]) => v.trim() !== '' && !isNaN(Number(v))).sort((a, b) => Number(b[1]) - Number(a[1])).map(([k]) => k) // most debt first
    if (ranking.length < 3) return setErr('Give at least three units an expert rank (the highest number = most structural debt).')
    try { setCal(await api.calibrate(view, scope, ranking, calMetric)) } catch (e) { setErr(String(e)) }
  }
  const applyCal = async () => {
    if (!cal) return
    if (!author.trim() || !reason.trim()) return setErr('Author and reason are required to apply weights.')
    await api.putConfig(view, { scoring: { ...cfg.config.scoring, weights: { ...cfg.config.scoring.weights, ...cal.suggested_weights } } }, author, reason)
    setCal(null); setReason(''); load(); onChanged()
  }
  const save = async () => {
    setErr(null)
    if (!author.trim() || !reason.trim()) return setErr('Author and reason are required.')
    localStorageSet('radar.author', author)
    try {
      await api.putConfig(view, { scoring: { ...cfg.config.scoring, weights: w, k, normalisation: { ...cfg.config.scoring.normalisation, mode: norm } } }, author, reason)
      setReason('')
      load()
      onChanged()
    } catch (e) { setErr(String(e)) }
  }
  return (
    <div>
      <div className="form">
        {Object.keys(w).sort().map((key) => (
          <div key={key} style={{ display: 'contents' }}>
            <span className="small">{KIND[key] ?? key}</span>
            <input type="number" min={0} step={0.5} value={w[key]} onChange={(e) => setW({ ...w, [key]: Number(e.target.value) })} style={{ width: 90 }} />
          </div>
        ))}
        <span className="small">k (smoothing)</span><input type="number" min={0} step={0.5} value={k} onChange={(e) => setK(Number(e.target.value))} style={{ width: 90 }} />
        <span className="small">Language fairness</span>
        <select value={norm} onChange={(e) => setNorm(e.target.value)}>
          <option value="line_factor">per-language line factor on KLOC</option>
          <option value="none">none (thresholds already per-language percentiles)</option>
        </select>
        <span>Author</span><input value={author} onChange={(e) => setAuthor(e.target.value)} />
        <span>Reason</span><input value={reason} onChange={(e) => setReason(e.target.value)} />
        <span /><button className="primary" onClick={save}>Save weights (v{cfg.version + 1})</button>
      </div>
      {err && <div className="err">{err}</div>}
      <h3>Forbidden directions</h3>
      <div className="note">JSON list of rules checked on every commit. Selectors: <code>*</code>, <code>kind:frontend</code>, <code>name:pay*</code>, <code>uid:x</code>, <code>layer:3</code>.
        Example: <code>{'[{"from": "kind:frontend", "to": "*", "types": ["shared_db"], "reason": "frontends must not touch databases"}]'}</code></div>
      <textarea value={rules} onChange={(e) => setRules(e.target.value)} rows={4} style={{ width: '100%', marginTop: 6 }} className="mono" />
      <div className="row"><button onClick={saveRules}>Save rules (uses author and reason above)</button></div>

      <h3>Calibrate against an expert ranking</h3>
      <div className="note">Rank units the way experienced engineers would (the highest number = most structural debt, 1 = least; leave the rest empty). The tool reports how well
        the current scores agree (Spearman ρ) and fits category weights that reproduce your order. Applying saves a new config version.</div>
      <div style={{ maxHeight: 240, overflow: 'auto', marginTop: 6 }}>
        <table>
          <thead><tr><th>Unit</th><th className="num">current rank (rel.)</th><th className="num">your rank</th></tr></thead>
          <tbody>
            {[...units].filter((u) => u.rank_rel !== null).sort((a, b) => (b.rank_rel ?? 0) - (a.rank_rel ?? 0)).map((u) => (
              <tr key={u.uid}><td>{u.name}</td><td className="num">{u.rank_rel}</td>
                <td className="num"><input type="number" min={1} style={{ width: 70 }} value={expert[u.uid] ?? ''} onChange={(e) => setExpert({ ...expert, [u.uid]: e.target.value })} /></td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row" style={{ marginTop: 6 }}>
        <select value={calMetric} onChange={(e) => setCalMetric(e.target.value)}><option value="relative">relative score</option><option value="absolute">absolute score</option></select>
        <button onClick={runCal}>Compare</button>
      </div>
      {cal && !cal.error && (
        <div className="small" style={{ marginTop: 6 }}>
          <div>Agreement (Spearman ρ, 1 = same order): current weights <b>{cal.spearman_current ?? '–'}</b> ({cal.metric}) ·
            with suggested weights <b>{cal.spearman_suggested ?? '–'}</b> over {cal.units.length} units</div>
          <table style={{ marginTop: 4 }}>
            <thead><tr><th>Finding kind</th><th className="num">current</th><th className="num">suggested</th></tr></thead>
            <tbody>{Object.keys(cal.suggested_weights).map((k) => (
              <tr key={k}><td>{KIND[k] ?? k}{cal.fitted_kinds.includes(k) ? '' : ' (not fitted)'}</td><td className="num">{cal.current_weights[k]}</td><td className="num">{cal.suggested_weights[k]}</td></tr>
            ))}</tbody>
          </table>
          <div className="row" style={{ marginTop: 4 }}><button className="primary" onClick={applyCal}>Apply suggested weights</button><span className="faint">{cal.note}</span></div>
        </div>
      )}
      {cal?.error && <div className="err">{cal.error}</div>}

      <h3>Config versions</h3>
      {cfg.history.slice(0, 8).map((h) => (
        <div key={h.version} className="small row">
          <span className="badge">v{h.version}</span>{fmtDate(h.created)}<b>{h.author}</b><span className="muted">“{h.reason}”</span>
          {h.version !== cfg.version && <a onClick={async () => { const r = prompt('Reason for reverting?'); if (r && author) { await api.revertConfig(view, h.version, author, r); load(); onChanged() } }}>revert to this</a>}
        </div>
      ))}
    </div>
  )
}
