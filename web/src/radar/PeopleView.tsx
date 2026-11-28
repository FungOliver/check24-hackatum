import { useEffect, useMemo, useState } from 'react'
import {
  api,
  fmt,
  fmtDate,
  VIEW,
  type HiddenContract,
  type ImplicitTeam,
  type RepoSummary,
  type TeamsXrayData,
  type Unit,
  type XrayNode,
} from './api'

type FilterKind = 'all' | 'silo' | 'contract' | 'bottleneck' | 'misplaced'

type EvidenceSelection =
  | { kind: 'node'; moduleId: string }
  | { kind: 'contract'; source: string; target: string }
  | null

interface ActionItem {
  id: string
  kind: Exclude<FilterKind, 'all'>
  severity: number
  badge: string
  badgeClass: string
  title: string
  why: string
  nextStep: string
  moduleId?: string
  contract?: HiddenContract
}

function buildCodeownersDraft(data: TeamsXrayData, units: Unit[]): string {
  const teamMap = new Map(data.implicit_teams.map((t) => [t.team_id, t]))
  const unitMap = new Map(units.map((u) => [u.uid, u]))
  const lines = [
    '# Draft CODEOWNERS inferred from recent git ownership (replace @org/<slug> with real GitHub teams)',
    '',
  ]
  for (const n of data.nodes) {
    if (n.dominant_team_id === 'UNOWNED' || n.dominant_team_id === 'CONTESTED') continue
    const team = teamMap.get(n.dominant_team_id)
    if (!team) continue
    const slug = team.label
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '')
    const globs = unitMap.get(n.module_id)?.globs
    const paths = globs && globs.length > 0 ? globs : [`${n.folder_group}/`]
    for (const g of paths) {
      const clean = g.replace(/\*\*$/, '').replace(/\*$/, '')
      lines.push(`/${clean.replace(/^\/+/, '')}  @org/${slug}`)
    }
  }
  return lines.join('\n')
}

export function PeopleView(props: {
  repo: RepoSummary | undefined
  scope: string
  snapshot: number | undefined
  mode: 'reprojected' | 'lineage'
  ready: boolean
  units: Unit[]
  onOpenModule: (uid: string) => void
}) {
  const { repo, scope, snapshot, mode, ready, units, onOpenModule } = props
  const [data, setData] = useState<TeamsXrayData | null>(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [windowDays, setWindowDays] = useState(365)
  const [filter, setFilter] = useState<FilterKind>('all')
  const [selection, setSelection] = useState<EvidenceSelection>(null)
  const [showCodeowners, setShowCodeowners] = useState(false)
  const [copied, setCopied] = useState(false)
  const [sourcePreview, setSourcePreview] = useState<{ path: string; text: string } | null>(null)
  const [sourceErr, setSourceErr] = useState<string | null>(null)

  useEffect(() => {
    if (!repo || !ready) {
      setData(null)
      return
    }
    let alive = true
    setLoading(true)
    setErr(null)
    api
      .teamsXray(VIEW, scope, snapshot, mode, windowDays)
      .then((res) => {
        if (!alive) return
        setData(res)
        setSelection(null)
        setSourcePreview(null)
      })
      .catch((e) => {
        if (alive) setErr(String(e))
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [repo, scope, snapshot, mode, windowDays, ready])

  const teamMap = useMemo(() => {
    const m = new Map<string, ImplicitTeam>()
    for (const tm of data?.implicit_teams ?? []) m.set(tm.team_id, tm)
    return m
  }, [data])

  const nodeMap = useMemo(() => {
    const m = new Map<string, XrayNode>()
    for (const n of data?.nodes ?? []) m.set(n.module_id, n)
    return m
  }, [data])

  const unitMap = useMemo(() => {
    const m = new Map<string, Unit>()
    for (const u of units) m.set(u.uid, u)
    return m
  }, [units])

  // Build plain-English, ranked actionable insights across all 4 detectors
  const actions = useMemo<ActionItem[]>(() => {
    if (!data) return []
    const items: ActionItem[] = []

    for (const ks of data.knowledge_silos) {
      items.push({
        id: `silo:${ks.module_id}`,
        kind: 'silo',
        severity: ks.fan_in * (ks.abandoned_core ? 2.5 : 1.5),
        badge: ks.abandoned_core ? 'Abandoned Core' : 'Bus Factor = 1',
        badgeClass: 'xray-badge-amber',
        title: `${ks.module_name} depends on a single contributor`,
        why: `Imported by ${ks.fan_in} modules · ${ks.privacy_safe_summary}.`,
        nextStep: `Assign a secondary reviewer on the next 3 PRs touching ${ks.module_name} and add backup owners in CODEOWNERS.`,
        moduleId: ks.module_id,
      })
    }

    for (const hc of data.hidden_contracts) {
      const a = nodeMap.get(hc.source_module)?.name ?? hc.source_module
      const b = nodeMap.get(hc.target_module)?.name ?? hc.target_module
      const pct = Math.round(hc.coupling_ratio * 100)
      items.push({
        id: `contract:${hc.source_module}:${hc.target_module}`,
        kind: 'contract',
        severity: hc.coupling_ratio * hc.co_change_commits * 2,
        badge: 'Hidden Dependency',
        badgeClass: 'xray-badge-magenta',
        title: `${a} and ${b} change together without importing each other`,
        why: `${pct}% co-change rate across ${hc.co_change_commits} commits with 0 static imports (likely duplicated logic or an implicit API/schema contract).`,
        nextStep: `Extract the shared contract or helper into a single owned module so changes stop requiring coordinated edits.`,
        contract: hc,
      })
    }

    for (const cz of data.collision_zones) {
      const teamsRounded = Math.round(cz.effective_teams * 10) / 10
      const hotCount = cz.hot_collision_files.length
      items.push({
        id: `bottleneck:${cz.module_id}`,
        kind: 'bottleneck',
        severity: cz.collision_score,
        badge: 'Shared Bottleneck',
        badgeClass: 'badge warn',
        title: `${cz.module_name} has ~${teamsRounded} squads editing the same code`,
        why: `${cz.commits_12mo} commits in the last ${data.alignment_metrics.window_days} days across multiple squads${hotCount ? `, concentrated in ${hotCount} hot files` : ''}.`,
        nextStep: `Split feature-specific code out of ${cz.module_name} into owning squads and keep only a stable core interface shared.`,
        moduleId: cz.module_id,
      })
    }

    for (const mm of data.misplaced_modules) {
      const targetTeam = teamMap.get(mm.target_team_id)?.label ?? 'another squad'
      items.push({
        id: `misplaced:${mm.module_id}`,
        kind: 'misplaced',
        severity: (mm.incoming_import_share + mm.target_team_share) * 10,
        badge: 'Misplaced Module',
        badgeClass: 'badge',
        title: `Move ${mm.module_name} from ${mm.current_folder}/ to ${mm.suggested_folder}/`,
        why: `${Math.round(mm.incoming_import_share * 100)}% of its consumers and ${Math.round(mm.target_team_share * 100)}% of its commits come from ${targetTeam}.`,
        nextStep: `Relocate ${mm.module_name} into ${mm.suggested_folder}/ so directory layout matches real ownership.`,
        moduleId: mm.module_id,
      })
    }

    items.sort((a, b) => b.severity - a.severity || a.id.localeCompare(b.id))
    return items
  }, [data, nodeMap, teamMap])

  const filteredActions = useMemo(
    () => (filter === 'all' ? actions : actions.filter((a) => a.kind === filter)),
    [actions, filter],
  )

  // Bridge Page 1 structural debt with Page 2 inferred squads
  const squadRows = useMemo(() => {
    if (!data) return []
    return data.implicit_teams.map((tm) => {
      const ownedNodes = data.nodes.filter((n) => n.dominant_team_id === tm.team_id)
      const totalDebt = ownedNodes.reduce((s, n) => s + (unitMap.get(n.module_id)?.absolute ?? 0), 0)
      const totalKloc = ownedNodes.reduce((s, n) => s + (unitMap.get(n.module_id)?.kloc ?? n.kloc), 0)
      const silos = ownedNodes.filter((n) => n.is_knowledge_silo).length
      const bottlenecks = ownedNodes.filter((n) => n.effective_teams >= 2.0).length
      return {
        team: tm,
        ownedNodes,
        totalDebt,
        relDebt: totalKloc > 0 ? totalDebt / (totalKloc + 2) : 0,
        totalKloc,
        silos,
        bottlenecks,
      }
    })
  }, [data, unitMap])

  const codeownersText = useMemo(() => (data ? buildCodeownersDraft(data, units) : ''), [data, units])

  const openSource = (path: string) => {
    setSourceErr(null)
    setSourcePreview({ path, text: 'Loading…' })
    api
      .source(path, snapshot)
      .then((text) => setSourcePreview({ path, text }))
      .catch((e) => {
        setSourcePreview(null)
        setSourceErr(`Could not load ${path}: ${String(e)}`)
      })
  }

  const copyCodeowners = async () => {
    try {
      await navigator.clipboard.writeText(codeownersText)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      setShowCodeowners(true)
    }
  }

  const selectedNode: XrayNode | null =
    selection?.kind === 'node' ? nodeMap.get(selection.moduleId) ?? null : null

  const selectedContract: HiddenContract | null =
    selection?.kind === 'contract'
      ? data?.hidden_contracts.find(
          (hc) =>
            (hc.source_module === selection.source && hc.target_module === selection.target) ||
            (hc.source_module === selection.target && hc.target_module === selection.source),
        ) ?? null
      : null

  if (!repo) {
    return (
      <div className="page">
        <div className="card span2">Select a repository to view team ownership and actionable risks.</div>
      </div>
    )
  }

  if (loading && !data) {
    return (
      <div className="page">
        <div className="card span2">
          <h2>Teams &amp; ownership</h2>
          <div className="muted small">Analysing recent git history for bus-factor risks, hidden dependencies, and team bottlenecks…</div>
        </div>
      </div>
    )
  }

  if (err) {
    return (
      <div className="page">
        <div className="card span2 err">{err}</div>
      </div>
    )
  }

  if (!data) {
    return (
      <div className="page">
        <div className="card span2 muted">Waiting for the first analysed snapshot of {repo.name}…</div>
      </div>
    )
  }

  const m = data.alignment_metrics

  return (
    <>
      <div className="page">
        {/* Header */}
        <div className="span2 row">
          <div>
            <h2 style={{ margin: 0 }}>
              Teams &amp; ownership{' '}
              <span
                className="xray-badge-privacy"
                title="Developer identities are hashed internally. No individual names or personal rankings are shown."
              >
                Privacy-safe · squad-aggregated only
              </span>
            </h2>
            <div className="question">
              {repo.name} · {m.analyzed_commits.toLocaleString()} clean commits in the last {windowDays} days
              {m.filtered_mega_commits > 0 && ` (${m.filtered_mega_commits} bulk/reformat commits ignored)`}
              {data.snapshot && (
                <>
                  {' '}
                  · at <span className="mono">{data.snapshot.sha.slice(0, 8)}</span> ({fmtDate(data.snapshot.date)})
                </>
              )}
            </div>
          </div>
          <span className="grow" />
          <button onClick={() => setShowCodeowners((x) => !x)} title="Preview or copy a draft .github/CODEOWNERS file">
            {showCodeowners ? 'Hide CODEOWNERS draft' : 'Draft CODEOWNERS'}
          </button>
          <span className="seg small">
            {[180, 365, 730].map((d) => (
              <button key={d} className={windowDays === d ? 'on' : ''} onClick={() => setWindowDays(d)}>
                {d === 180 ? '6 months' : d === 365 ? '12 months' : '24 months'}
              </button>
            ))}
          </span>
        </div>

        {/* Optional CODEOWNERS draft box */}
        {showCodeowners && (
          <div className="card span2">
            <div className="row" style={{ marginBottom: 6 }}>
              <b>Draft .github/CODEOWNERS</b>
              <span className="faint small">Generated from dominant squad ownership — copy and map @org/squad handles</span>
              <span className="grow" />
              <button className="primary small" onClick={copyCodeowners}>
                {copied ? 'Copied!' : 'Copy to clipboard'}
              </button>
            </div>
            <pre className="code" style={{ maxHeight: 220, padding: '8px 12px' }}>
              {codeownersText}
            </pre>
          </div>
        )}

        {/* 3 Plain-English Summary KPIs */}
        <div className="span2 xray-kpis">
          <div
            className="xray-kpi"
            style={{ cursor: 'pointer', borderColor: filter === 'silo' ? 'var(--accent)' : undefined }}
            onClick={() => setFilter((f) => (f === 'silo' ? 'all' : 'silo'))}
          >
            <div className="label">Knowledge Silos (Bus Factor = 1)</div>
            <div className="val">{data.knowledge_silos.length}</div>
            <div className="sub">High-impact modules relying on 1 contributor</div>
          </div>
          <div
            className="xray-kpi"
            style={{ cursor: 'pointer', borderColor: filter === 'contract' ? 'var(--accent)' : undefined }}
            onClick={() => setFilter((f) => (f === 'contract' ? 'all' : 'contract'))}
          >
            <div className="label">Hidden Dependencies</div>
            <div className="val">{data.hidden_contracts.length}</div>
            <div className="sub">Module pairs changing together with 0 imports</div>
          </div>
          <div
            className="xray-kpi"
            style={{ cursor: 'pointer', borderColor: filter === 'bottleneck' ? 'var(--accent)' : undefined }}
            onClick={() => setFilter((f) => (f === 'bottleneck' ? 'all' : 'bottleneck'))}
          >
            <div className="label">Shared Bottlenecks</div>
            <div className="val">{data.collision_zones.length}</div>
            <div className="sub">Modules where multiple squads edit the same files</div>
          </div>
          <div
            className="xray-kpi"
            style={{ cursor: 'pointer', borderColor: filter === 'misplaced' ? 'var(--accent)' : undefined }}
            onClick={() => setFilter((f) => (f === 'misplaced' ? 'all' : 'misplaced'))}
          >
            <div className="label">Misplaced Modules</div>
            <div className="val">{data.misplaced_modules.length}</div>
            <div className="sub">Modules owned &amp; imported by a different folder</div>
          </div>
        </div>

        {/* Section 1: Priority Actionable Insights */}
        <div className="card span2">
          <div className="row" style={{ marginBottom: 10 }}>
            <h2 style={{ margin: 0 }}>What needs attention ({filteredActions.length})</h2>
            <span className="grow" />
            <span className="seg small">
              <button className={filter === 'all' ? 'on' : ''} onClick={() => setFilter('all')}>
                All ({actions.length})
              </button>
              <button className={filter === 'silo' ? 'on' : ''} onClick={() => setFilter('silo')}>
                Silos ({data.knowledge_silos.length})
              </button>
              <button className={filter === 'contract' ? 'on' : ''} onClick={() => setFilter('contract')}>
                Hidden deps ({data.hidden_contracts.length})
              </button>
              <button className={filter === 'bottleneck' ? 'on' : ''} onClick={() => setFilter('bottleneck')}>
                Bottlenecks ({data.collision_zones.length})
              </button>
              <button className={filter === 'misplaced' ? 'on' : ''} onClick={() => setFilter('misplaced')}>
                Misplaced ({data.misplaced_modules.length})
              </button>
            </span>
          </div>

          {filteredActions.length === 0 ? (
            <div className="muted small">No issues in this category for the selected time window.</div>
          ) : (
            <div style={{ display: 'grid', gap: 8 }}>
              {filteredActions.slice(0, 12).map((item) => (
                <div key={item.id} className="xray-finding" style={{ cursor: 'default' }}>
                  <div className="row" style={{ marginBottom: 4 }}>
                    <span className={item.badgeClass}>{item.badge}</span>
                    <b>{item.title}</b>
                    <span className="grow" />
                    <button
                      className="small"
                      onClick={() => {
                        setSourcePreview(null)
                        setSourceErr(null)
                        if (item.contract) {
                          setSelection({
                            kind: 'contract',
                            source: item.contract.source_module,
                            target: item.contract.target_module,
                          })
                        } else if (item.moduleId) {
                          setSelection({ kind: 'node', moduleId: item.moduleId })
                        }
                      }}
                    >
                      Inspect proof
                    </button>
                    {item.moduleId && (
                      <button className="small" onClick={() => onOpenModule(item.moduleId!)}>
                        Open in Code structure →
                      </button>
                    )}
                  </div>
                  <div className="small muted">{item.why}</div>
                  <div className="small" style={{ marginTop: 4 }}>
                    <b>Next step:</b> {item.nextStep}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Section 2: Squads & Structural Debt Table */}
        <div className="card span2">
          <div className="row" style={{ marginBottom: 8 }}>
            <h2 style={{ margin: 0 }}>Inferred squads &amp; structural debt</h2>
            <span className="faint small">
              Groups of contributors working on the same modules, paired with each module’s structural debt from Code structure
            </span>
          </div>
          {squadRows.length === 0 ? (
            <div className="muted small">Not enough recent commit activity to infer squads.</div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Squad</th>
                  <th className="num">Contributors</th>
                  <th>Owned modules</th>
                  <th className="num">KLOC</th>
                  <th className="num">Structural debt</th>
                  <th className="num">Debt / KLOC</th>
                  <th>Risks</th>
                </tr>
              </thead>
              <tbody>
                {squadRows.map((row) => (
                  <tr key={row.team.team_id}>
                    <td>
                      <span className="swatch" style={{ background: row.team.color, borderRadius: '50%' }} />
                      <b>{row.team.label}</b>
                    </td>
                    <td className="num">{row.team.active_contributors_count}</td>
                    <td>
                      {row.ownedNodes.length === 0 ? (
                        <span className="faint small">Shared across modules</span>
                      ) : (
                        row.ownedNodes.map((n) => (
                          <a
                            key={n.module_id}
                            className="chip"
                            onClick={() => onOpenModule(n.module_id)}
                            title="Open in Code structure"
                          >
                            {n.name}
                          </a>
                        ))
                      )}
                    </td>
                    <td className="num">{fmt(row.totalKloc, 1)}</td>
                    <td className="num">{fmt(row.totalDebt, 1)}</td>
                    <td className="num">{fmt(row.relDebt, 2)}</td>
                    <td>
                      {row.silos > 0 && <span className="xray-badge-amber" style={{ marginRight: 4 }}>{row.silos} silo</span>}
                      {row.bottlenecks > 0 && <span className="badge warn">{row.bottlenecks} bottleneck</span>}
                      {row.silos === 0 && row.bottlenecks === 0 && <span className="faint small">None</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {/* Section 3: Module Ownership Overview */}
        <div className="card span2">
          <div className="row" style={{ marginBottom: 8 }}>
            <h2 style={{ margin: 0 }}>Ownership by module</h2>
            <span className="faint small">Click any row to inspect its squad breakdown and hot files</span>
          </div>
          <table>
            <thead>
              <tr>
                <th>Module</th>
                <th>Primary owner</th>
                <th className="num">Bus factor</th>
                <th className="num">Commits</th>
                <th className="num">Fan-in</th>
                <th className="num">Structural debt</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {[...data.nodes]
                .sort((a, b) => Number(b.is_knowledge_silo) - Number(a.is_knowledge_silo) || b.collision_score - a.collision_score || b.commits_12mo - a.commits_12mo)
                .map((n) => {
                  const tm = teamMap.get(n.dominant_team_id)
                  const u = unitMap.get(n.module_id)
                  return (
                    <tr
                      key={n.module_id}
                      className="click"
                      onClick={() => {
                        setSourcePreview(null)
                        setSourceErr(null)
                        setSelection({ kind: 'node', moduleId: n.module_id })
                      }}
                    >
                      <td>
                        <b>{n.name}</b>
                        {n.codeowners.length > 0 && (
                          <div className="faint small mono">{n.codeowners.join(', ')}</div>
                        )}
                      </td>
                      <td>
                        {n.dominant_team_id === 'CONTESTED' ? (
                          <span className="badge warn">Shared / no clear owner</span>
                        ) : n.dominant_team_id === 'UNOWNED' ? (
                          <span className="faint small">No recent commits</span>
                        ) : (
                          <>
                            <span className="swatch" style={{ background: tm?.color ?? '#94a3b8', borderRadius: '50%' }} />
                            {tm?.label ?? n.dominant_team_id}
                            {n.team_distribution[0] && (
                              <span className="faint small"> ({Math.round(n.team_distribution[0].share * 100)}%)</span>
                            )}
                          </>
                        )}
                      </td>
                      <td className="num">{n.bus_factor || '–'}</td>
                      <td className="num">{n.commits_12mo}</td>
                      <td className="num">{n.fan_in}</td>
                      <td className="num">{u ? fmt(u.absolute, 1) : '–'}</td>
                      <td>
                        {n.is_knowledge_silo && <span className="xray-badge-amber" style={{ marginRight: 4 }}>BF=1</span>}
                        {n.effective_teams >= 2.0 && <span className="badge warn" style={{ marginRight: 4 }}>Contested</span>}
                        {n.is_misplaced && <span className="badge">Misplaced</span>}
                        {!n.is_knowledge_silo && n.effective_teams < 2.0 && !n.is_misplaced && (
                          <span className="faint small">Healthy</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Evidence Drawer */}
      {(selectedNode || selectedContract) && (
        <div className="drawer" role="dialog" aria-label="Evidence Inspector">
          <div className="bar">
            {selectedNode && (
              <>
                <b>{selectedNode.name}</b>
                {selectedNode.is_knowledge_silo && <span className="xray-badge-amber">Bus Factor = 1</span>}
                {selectedNode.dominant_team_id === 'CONTESTED' && <span className="badge warn">Shared / Contested</span>}
              </>
            )}
            {selectedContract && (
              <>
                <span className="xray-badge-magenta">Hidden Dependency</span>
                <b>
                  {nodeMap.get(selectedContract.source_module)?.name ?? selectedContract.source_module} ↔{' '}
                  {nodeMap.get(selectedContract.target_module)?.name ?? selectedContract.target_module}
                </b>
              </>
            )}
            <span className="grow" />
            {selectedNode && (
              <button className="small" onClick={() => onOpenModule(selectedNode.module_id)}>
                Open in Code structure →
              </button>
            )}
            <button onClick={() => { setSelection(null); setSourcePreview(null) }}>✕</button>
          </div>

          <div className="body">
            {selectedNode && (
              <>
                <div className="xray-kpis" style={{ marginBottom: 12 }}>
                  <div className="xray-kpi">
                    <div className="label">Bus Factor</div>
                    <div className="val">{selectedNode.bus_factor || '–'}</div>
                  </div>
                  <div className="xray-kpi">
                    <div className="label">Commits ({windowDays}d)</div>
                    <div className="val">{selectedNode.commits_12mo}</div>
                  </div>
                  <div className="xray-kpi">
                    <div className="label">Imported by</div>
                    <div className="val">{selectedNode.fan_in} modules</div>
                  </div>
                </div>

                {selectedNode.codeowners.length > 0 && (
                  <div className="note" style={{ marginBottom: 12 }}>
                    <b>Declared CODEOWNERS:</b> {selectedNode.codeowners.join(', ')}
                  </div>
                )}

                <h3>Who edits this module</h3>
                {selectedNode.team_distribution.length === 0 ? (
                  <div className="muted small">No recent commits in this window.</div>
                ) : (
                  <>
                    <div className="xray-stack-bar" style={{ height: 14 }}>
                      {selectedNode.team_distribution.map((seg) => (
                        <div
                          key={seg.team_id}
                          style={{
                            width: `${seg.share * 100}%`,
                            background: teamMap.get(seg.team_id)?.color ?? '#94a3b8',
                          }}
                        />
                      ))}
                    </div>
                    <table>
                      <thead>
                        <tr>
                          <th>Squad</th>
                          <th className="num">Share of commits</th>
                        </tr>
                      </thead>
                      <tbody>
                        {selectedNode.team_distribution.map((seg) => {
                          const tm = teamMap.get(seg.team_id)
                          return (
                            <tr key={seg.team_id}>
                              <td>
                                <span className="swatch" style={{ background: tm?.color ?? '#94a3b8', borderRadius: '50%' }} />
                                {tm?.label ?? seg.team_id}
                              </td>
                              <td className="num">{Math.round(seg.share * 100)}%</td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </>
                )}

                <h3>Hot multi-team files</h3>
                {selectedNode.hot_collision_files.length === 0 ? (
                  <div className="muted small">No files with heavy multi-team overlap in this module.</div>
                ) : (
                  <table>
                    <thead>
                      <tr>
                        <th>File</th>
                        <th className="num">Commits</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedNode.hot_collision_files.map((hf) => (
                        <tr key={hf.path} className="click" onClick={() => openSource(hf.path)}>
                          <td>
                            <a className="mono">{hf.path}</a>
                          </td>
                          <td className="num">{hf.commits_12mo}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </>
            )}

            {selectedContract && (
              <>
                <div className="note" style={{ marginBottom: 12 }}>
                  <b>{Math.round(selectedContract.coupling_ratio * 100)}% co-change rate</b> across{' '}
                  <b>{selectedContract.co_change_commits} shared commits</b> with <b>0 static imports</b>.
                </div>

                <h3>Files changing together &amp; sample commits</h3>
                {selectedContract.evidence_pairs.length === 0 ? (
                  <div className="muted small">No file pairs recorded.</div>
                ) : (
                  selectedContract.evidence_pairs.map((pair, idx) => (
                    <div key={idx} className="problem" style={{ marginBottom: 10 }}>
                      <div className="small" style={{ marginBottom: 6 }}>
                        <a className="mono" onClick={() => openSource(pair.file_a)}>
                          {pair.file_a}
                        </a>
                        {' ↔ '}
                        <a className="mono" onClick={() => openSource(pair.file_b)}>
                          {pair.file_b}
                        </a>
                        <span className="chip" style={{ marginLeft: 8 }}>
                          {pair.co_changes}× together
                        </span>
                      </div>
                      <table>
                        <thead>
                          <tr>
                            <th>SHA</th>
                            <th>Date</th>
                            <th>Commit message</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pair.sample_commits.map((cm, ci) => (
                            <tr key={`${cm.sha}-${ci}`}>
                              <td className="mono">{cm.sha}</td>
                              <td className="mono faint">{cm.date}</td>
                              <td className="small">{cm.subject}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ))
                )}
              </>
            )}

            {sourceErr && <div className="err" style={{ marginTop: 10 }}>{sourceErr}</div>}
            {sourcePreview && (
              <div style={{ marginTop: 14 }}>
                <div className="row" style={{ marginBottom: 6 }}>
                  <h3 style={{ margin: 0 }}>
                    Source: <span className="mono">{sourcePreview.path}</span>
                  </h3>
                  <span className="grow" />
                  <button className="small" onClick={() => setSourcePreview(null)}>Hide</button>
                </div>
                <pre className="code">
                  {sourcePreview.text.split('\n').slice(0, 200).map((line, i) => (
                    <div key={i}>
                      <span className="ln">{i + 1}</span>
                      {line}
                    </div>
                  ))}
                </pre>
              </div>
            )}
          </div>
        </div>
      )}
    </>
  )
}
