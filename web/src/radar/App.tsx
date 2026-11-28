import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, fmtDate, setRepo, VIEW, type Meta, type ReposData, type RepoSummary, type Series, type ViewData } from './api'
import { RankingChart, SLOTS } from './Chart'
import { SplitPanel, UnitDrawer, WeightsPanel } from './Panels'
import { GraphOverview, ProblemsOverview } from './Overview'
import { PeopleView } from './PeopleView'
import { CommitPicker } from './CommitPicker'
import { LeafView } from './LeafView'
import { CochangeView } from './CochangeView'
import { ViolationsView } from './ViolationsView'

interface Route {
  repo: string
  scope: string // level path: repo, repo/<unit>, repo/<unit>/<part>, ...
  snapshot?: number
  range: string // month | year | full | custom:<from>:<to>
  tab: 'structure' | 'people' | 'cochange' | 'violations' // code structure levels, teams & authors, change coupling, domain violations
}

function parseHash(): Route {
  const [path, query] = location.hash.replace(/^#\/?/, '').split('?')
  const [repo, ...rest] = path.split('/')
  const p = new URLSearchParams(query ?? '')
  const scope = rest.map(decodeURIComponent).join('/')
  return {
    repo: decodeURIComponent(repo || ''),
    scope: scope.startsWith('repo') ? scope : 'repo',
    snapshot: p.get('snapshot') ? Number(p.get('snapshot')) : undefined,
    range: p.get('range') ?? 'full',
    tab: p.get('tab') === 'people' ? 'people' : p.get('tab') === 'cochange' ? 'cochange' : p.get('tab') === 'violations' ? 'violations' : 'structure',
  }
}

function toHash(r: Route): string {
  const p = new URLSearchParams()
  if (r.snapshot) p.set('snapshot', String(r.snapshot))
  if (r.range !== 'full') p.set('range', r.range)
  if (r.tab !== 'structure') p.set('tab', r.tab)
  const qs = p.toString()
  return `#/${encodeURIComponent(r.repo)}/${r.scope.split('/').map(encodeURIComponent).join('/')}${qs ? `?${qs}` : ''}`
}

// history is always shown with today's split applied to every past commit (re-projected)
const MODE = 'reprojected'

const STATUS_LABEL: Record<string, string> = { cloning: 'cloning', queued: 'queued', analysing: 'analysing', paused: 'structure analysis paused', ready: 'ready', stopped: 'stopped', error: 'error' }

const DEFAULT_MODELS = [
  { id: 'claude-haiku-5-5', label: 'Haiku' },
  { id: 'claude-sonnet-5-5', label: 'Sonnet' },
  { id: 'claude-opus-5-5', label: 'Opus' },
]

export default function App() {
  const [route, setRoute] = useState<Route>(parseHash())
  const [repos, setRepos] = useState<ReposData | null>(null)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [data, setData] = useState<ViewData | null>(null)
  const [series, setSeries] = useState<Series | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [metric, setMetric] = useState<'absolute' | 'relative'>('relative')
  const [as, setAs] = useState<'score' | 'rank'>('rank')
  const [highlight, setHighlight] = useState<Record<string, number>>({})
  const [highlightKey, setHighlightKey] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const [file, setFile] = useState<{ path: string; lines?: [number, number] } | null>(null)
  const [tab, setTab] = useState<'split' | 'weights'>('split')
  const [settings, setSettings] = useState(false)
  const [main, setMain] = useState<'problems' | 'graph'>('problems')
  const [leaf, setLeaf] = useState(false)
  useEffect(() => {
    if (!settings) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setSettings(false) }
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  }, [settings])
  const [reload, setReload] = useState(0)
  const [adding, setAdding] = useState(false)
  const [addUrl, setAddUrl] = useState('')
  const [addErr, setAddErr] = useState<string | null>(null)
  const lastDone = useRef<Record<string, number>>({})

  useEffect(() => {
    const on = () => setRoute(parseHash())
    addEventListener('hashchange', on)
    return () => removeEventListener('hashchange', on)
  }, [])
  const go = useCallback((r: Partial<Route>) => {
    location.hash = toHash({ ...parseHash(), ...r })
  }, [])

  // repository list + progress polling; when new work lands for the open repo (snapshot, rescore), reload the view
  useEffect(() => {
    let alive = true
    const tick = async () => {
      try {
        const r = await api.repos()
        if (!alive) return
        setRepos(r)
        const cur = parseHash().repo
        if (!cur && r.repos.length) {
          const pick = r.repos.find((x) => x.name === 'artemis') ?? r.repos[0]
          go({ repo: pick.name, scope: 'repo' })
        }
        const me = r.repos.find((x) => x.name === cur)
        if (me) {
          const marker = me.snapshots_done * 1000 + me.jobs_queued
          if (lastDone.current[cur] !== undefined && lastDone.current[cur] !== marker && me.snapshots_done > 0) setReload((x) => x + 1)
          lastDone.current[cur] = marker
        }
      } catch (e) {
        setErr(String(e))
      }
    }
    tick()
    const id = setInterval(tick, 5000)
    return () => { alive = false; clearInterval(id) }
  }, [go])

  const current: RepoSummary | undefined = repos?.repos.find((r) => r.name === route.repo)
  setRepo(route.repo)

  // switching repositories: drop everything shown for the previous one at once
  useEffect(() => {
    setMeta(null)
    setSettings(false)
    setData(null)
    setSeries(null)
    setErr(null)
  }, [route.repo])

  // every fetch below ignores its answer if the repo/level/commit changed meanwhile (a slow answer for the previous
  // repository must never overwrite the current one)
  useEffect(() => {
    if (!route.repo) return
    let alive = true
    setRepo(route.repo)
    api.meta().then((m) => { if (alive) setMeta(m) }).catch(() => { if (alive) setMeta(null) })
    return () => { alive = false }
  }, [route.repo, reload])

  const done = useMemo(() => (meta?.snapshots ?? []).filter((s) => s.status === 'done'), [meta])
  const latest = done[0]
  const rangeBounds = useMemo((): [number | undefined, number | undefined] => {
    if (!latest) return [undefined, undefined]
    const end = latest.date
    if (route.range === 'month') return [end - 31 * 86400, undefined]
    if (route.range === 'year') return [end - 366 * 86400, undefined]
    if (route.range.startsWith('custom:')) {
      const [, a, b] = route.range.split(':')
      return [a ? Date.parse(a) / 1000 : undefined, b ? Date.parse(b) / 1000 + 86399 : undefined]
    }
    return [undefined, undefined]
  }, [route.range, latest])

  const ready = (current?.snapshots_done ?? 0) > 0
  useEffect(() => {
    if (!route.repo || !ready) { setData(null); return }
    let alive = true
    setErr(null)
    setRepo(route.repo)
    api.view(VIEW, route.scope, route.snapshot, MODE)
      .then((d) => { if (alive) setData(d) })
      .catch((e) => {
        if (!alive) return
        setData(null)
        // a unit that is not split further has no level of its own: show its unit overview instead
        if (String(e).includes('404') && route.scope.includes('/')) setLeaf(true)
        else setErr(String(e))
      })
    return () => { alive = false }
  }, [route.repo, route.scope, route.snapshot, reload, ready])
  useEffect(() => {
    if (!route.repo || !ready) { setSeries(null); return }
    let alive = true
    setRepo(route.repo)
    api.series(VIEW, route.scope, MODE, rangeBounds[0], rangeBounds[1])
      .then((d) => { if (alive) setSeries(d) })
      .catch((e) => { if (alive) setErr(String(e)) })
    return () => { alive = false }
  }, [route.repo, route.scope, rangeBounds, reload, ready])

  useEffect(() => {
    setSelected(null)
    setFile(null)
    setLeaf(false)
  }, [route.repo, route.scope])
  useEffect(() => {
    const key = data ? `${route.repo}/${data.view.name}/${data.scope}` : ''
    if (!data || key === highlightKey) return
    const top = [...data.units].filter((u) => u.rank_rel !== null).sort((a, b) => (b.rank_rel ?? 0) - (a.rank_rel ?? 0)).slice(0, 5) // the five that need the most attention (relative, the default)
    setHighlight(Object.fromEntries(top.map((u, i) => [u.uid, i])))
    setHighlightKey(key)
  }, [data, highlightKey, route.repo])
  const toggle = useCallback((uid: string) => {
    setHighlight((h) => {
      if (uid in h) {
        const n = { ...h }
        delete n[uid]
        return n
      }
      const used = new Set(Object.values(h))
      const slot = [...Array(SLOTS).keys()].find((s) => !used.has(s))
      return slot === undefined ? h : { ...h, [uid]: slot }
    })
  }, [])

  // a unit opens the next level only if it is split further (LLM, size rule or human decision)
  const openChild = useCallback((uid: string) => {
    const child = data?.units.find((u) => u.uid === uid)?.depth?.child
    if (child) go({ scope: child, snapshot: route.snapshot })
  }, [data, go, route.snapshot])
  // clicking a unit (graph or chart) opens its page: its own level if it is split further, otherwise its unit page
  const openUnit = useCallback((uid: string) => {
    if (data) go({ scope: `${data.scope}/${uid}`, snapshot: route.snapshot })
  }, [data, go, route.snapshot])
  const onGraphSelect = useCallback((uid: string | null) => { if (uid) openUnit(uid) }, [openUnit])
  const onFile = useCallback((path: string, lines?: [number, number]) => {
    setFile(path ? { path, lines } : null)
    if (path && !selected) setSelected('__file__')
  }, [selected])

  const submitAdd = async () => {
    setAddErr(null)
    try {
      const r = await api.addRepo(addUrl)
      setAdding(false)
      setAddUrl('')
      setRepos(await api.repos())
      go({ repo: r.name, scope: 'repo', snapshot: undefined })
    } catch (e) {
      setAddErr(String(e).replace(/^Error: \d+ /, ''))
    }
  }

  const [busyAction, setBusyAction] = useState(false)
  const stopCurrentAnalysis = async () => {
    if (!current || busyAction) return
    setBusyAction(true)
    try {
      await api.stopAnalysis(current.name)
      setRepos(await api.repos())
    } catch (e) {
      setErr(String(e))
    } finally {
      setBusyAction(false)
    }
  }
  const resumeCurrentAnalysis = async () => {
    if (!current || busyAction) return
    setBusyAction(true)
    try {
      await api.resumeAnalysis(current.name)
      setRepos(await api.repos())
    } catch (e) {
      setErr(String(e))
    } finally {
      setBusyAction(false)
    }
  }
  const switchModel = async (modelId: string) => {
    try {
      const updated = await api.setLlmModel(modelId)
      setRepos((prev) => (prev ? { ...prev, llm: updated } : prev))
    } catch (e) {
      setErr(String(e))
    }
  }
  const modelOptions = repos?.llm.models ?? DEFAULT_MODELS
  const activeModel = repos?.llm.model ?? 'claude-opus-5-5'
  const isAnalysing = current && (current.status === 'analysing' || current.status === 'queued' || current.status === 'cloning')

  const customFrom = route.range.startsWith('custom:') ? route.range.split(':')[1] : ''
  const customTo = route.range.startsWith('custom:') ? route.range.split(':')[2] : ''

  return (
    <>
      <div className="top">
        <div className="top-left">
        <span className="brand">Code Quality Radar</span>
        {/* the repository picker is the first element of the path: repo › unit › part */}
        <span className="crumbs">
          <select className="repo-select" value={route.repo} title="repository"
            onChange={(e) => (e.target.value === '__add__' ? setAdding(true) : go({ repo: e.target.value, scope: 'repo', snapshot: undefined }))}>
            {(repos?.repos ?? []).map((r) => (
              <option key={r.name} value={r.name}>{r.name}{r.status !== 'ready' ? ` (${STATUS_LABEL[r.status]})` : ''}</option>
            ))}
            <option value="__add__">+ Add GitHub repo…</option>
          </select>
          {route.tab === 'structure' && data && data.breadcrumb.length > 1 && (
            <>
              <a onClick={() => go({ scope: 'repo' })} title={`top level: ${data.breadcrumb[0].label}`}>⌂</a>
              {data.breadcrumb.slice(1).map((c, i, all) => (
                <span key={c.scope} className="row" style={{ gap: 6 }}>
                  <span className="faint">›</span>
                  {i < all.length - 1 ? <a onClick={() => go({ scope: c.scope })} title={c.label}>{c.name}</a> : <span title={c.label}>{c.name}</span>}
                </span>
              ))}
            </>
          )}
        </span>
        {isAnalysing && (
          <button onClick={stopCurrentAnalysis} disabled={busyAction} style={{ color: 'var(--critical)', borderColor: 'var(--critical)' }} title="Stop background analysis for this repository">
            ■ Stop analysis
          </button>
        )}
        {current?.status === 'stopped' && (
          <button onClick={resumeCurrentAnalysis} disabled={busyAction} title="Resume background analysis for this repository">
            ▶ Resume
          </button>
        )}
        <span className="seg small" title={`Active LLM model: ${activeModel}`}>
          {modelOptions.map((m) => (
            <button key={m.id} className={activeModel === m.id ? 'on' : ''} onClick={() => switchModel(m.id)}>
              {m.label}
            </button>
          ))}
        </span>
        </div>
        <span className="seg top-center" title="what to analyse">
          <button className={route.tab === 'structure' ? 'on' : ''} onClick={() => go({ tab: 'structure' })}>Code structure</button>
          <button className={route.tab === 'people' ? 'on' : ''} onClick={() => go({ tab: 'people' })}>Teams &amp; ownership</button>
          <button className={route.tab === 'cochange' ? 'on' : ''} onClick={() => go({ tab: 'cochange' })}>Change coupling</button>
          <button className={route.tab === 'violations' ? 'on' : ''} onClick={() => go({ tab: 'violations' })}>Domain violations</button>
        </span>
        <div className="top-right">
        <CommitPicker snapshots={done} value={route.snapshot} onChange={(sid) => go({ snapshot: sid })} />
        {route.tab !== 'cochange' && route.tab !== 'violations' && <span className="seg small">
          {(['month', 'year', 'full'] as const).map((r) => (
            <button key={r} className={route.range === r ? 'on' : ''} onClick={() => go({ range: r })}>{r === 'month' ? 'Last month' : r === 'year' ? 'Last year' : 'Full history'}</button>
          ))}
          <button className={route.range.startsWith('custom') ? 'on' : ''} onClick={() => go({ range: `custom:${customFrom}:${customTo}` })}>Custom</button>
        </span>}
        {route.range.startsWith('custom') && (
          <span className="row small">
            <input type="date" value={customFrom} onChange={(e) => go({ range: `custom:${e.target.value}:${customTo}` })} />–
            <input type="date" value={customTo} onChange={(e) => go({ range: `custom:${customFrom}:${e.target.value}` })} />
          </span>
        )}
        <button onClick={() => setSettings(true)} disabled={!data || route.tab !== 'structure'} title="Settings: discovered units and scoring weights of this level" aria-label="Settings" className="icon-btn">⚙</button>
        </div>
      </div>

      {adding && (
        <div className="card" style={{ margin: '12px 16px 0' }}>
          <div className="row">
            <b>Analyse a GitHub repository</b>
            <input style={{ flex: 1, minWidth: 260 }} value={addUrl} onChange={(e) => setAddUrl(e.target.value)} placeholder="https://github.com/owner/repo"
              onKeyDown={(e) => { if (e.key === 'Enter') submitAdd() }} autoFocus />
            <button className="primary" onClick={submitAdd}>Add</button>
            <button onClick={() => setAdding(false)}>Cancel</button>
          </div>
          <div className="faint small" style={{ marginTop: 6 }}>
            Clones the full history, analyses the current commit first, then about one commit per month, then the rest
            (daily for 3 months, weekly before). Large repositories take several minutes before the first view appears.
          </div>
          {addErr && <div className="err">{addErr}</div>}
        </div>
      )}

      {current && current.status !== 'ready' && (
        <div className="card note" style={{ margin: '12px 16px 0' }}>
          <div className="row">
            <div>
              <b>{current.name}: {STATUS_LABEL[current.status]}</b>
              {current.snapshots_total > 0 && <> · {current.snapshots_done} of {current.snapshots_total} snapshots analysed</>}
              {current.running && <> · now: {current.running.kind}{current.running.kind === 'refine' ? ' (LLM split of a service)' : ''}</>}
            </div>
            <span className="grow" />
            {isAnalysing && (
              <button onClick={stopCurrentAnalysis} disabled={busyAction} style={{ color: 'var(--critical)', borderColor: 'var(--critical)' }}>
                ■ Stop analysis
              </button>
            )}
            {current.status === 'stopped' && (
              <button className="primary" onClick={resumeCurrentAnalysis} disabled={busyAction}>
                ▶ Resume analysis
              </button>
            )}
          </div>
          {current.message && <div className="small">{current.message}</div>}
          {current.status !== 'error' && current.status !== 'stopped' && !ready && route.tab === 'structure' && current.status !== 'paused' && <div className="small faint">The dashboard appears as soon as the current commit is analysed.</div>}
          {repos && (current.status === 'analysing' || current.status === 'paused' || repos.structure_paused) && (
            <div className="small" style={{ marginTop: 4 }}>
              {repos.structure_paused
                ? <>Code structure analysis is paused for all repositories (git history is still mined, so change coupling works). <a onClick={async () => { await api.setStructurePaused(false); setRepos(await api.repos()) }}>Resume</a></>
                : <a onClick={async () => { await api.setStructurePaused(true); setRepos(await api.repos()) }}>Pause the code structure analysis</a>}
            </div>
          )}
        </div>
      )}

      {err && ready && <div className="card err" style={{ margin: 16 }}>{err}</div>}
      {!route.repo && repos && repos.repos.length === 0 && (
        <div className="card" style={{ margin: 16 }}>No repositories yet. Use “+ GitHub repo” to add one.</div>
      )}
      {route.tab === 'people' && (
        <PeopleView
          repo={current}
          scope={route.scope}
          snapshot={route.snapshot}
          mode={MODE}
          ready={ready}
          units={data?.units ?? []}
          onOpenModule={(uid) => {
            setSelected(uid)
            go({ tab: 'structure' })
          }}
        />
      )}
      {/* change coupling needs only the mined git history, not the code structure analysis */}
      {route.tab === 'cochange' && route.repo && current && current.status !== 'cloning' && current.status !== 'error' && <CochangeView repo={route.repo} snapshot={route.snapshot} />}
      {route.tab === 'violations' && route.repo && current && current.status !== 'cloning' && current.status !== 'error' && <ViolationsView repo={route.repo} snapshot={route.snapshot} repoUrl={current.url} />}
      {route.tab === 'structure' && leaf && !data && <LeafView scope={route.scope} snapshot={route.snapshot} onGo={(scope) => go({ scope })} />}
      {route.tab === 'structure' && data && (
        <div className="page">
          <div className="span2 row">
            <div>
              <h2 style={{ margin: 0 }}>{data.label}{data.parent ? <span className="muted"> of {data.parent.name}</span> : ''} <span className="faint small">level {data.depth + 1}</span></h2>
              <div className="question">
                {data.view.question} · {data.units.filter((u) => u.uid !== 'unassigned').length} units · at{' '}
                <span className="mono">{data.snapshot.sha.slice(0, 10)}</span> ({fmtDate(data.snapshot.date)}, {data.snapshot.author}: {data.snapshot.message})
              </div>
            </div>
          </div>

          <div className="card span2">
            <div className="row" style={{ marginBottom: 10 }}>
              <span className="seg">
                <button className={main === 'problems' ? 'on' : ''} onClick={() => setMain('problems')}>Problems</button>
                <button className={main === 'graph' ? 'on' : ''} onClick={() => setMain('graph')}>Graph</button>
              </span>
              <span className="faint small">{main === 'problems' ? 'which kinds of problems dominate this level' : 'dependencies between the units; dependency problems highlighted'}</span>
            </div>
            {main === 'problems'
              ? <ProblemsOverview data={data} onUnit={setSelected} onFile={onFile} />
              : <GraphOverview data={data} selected={selected} onSelect={onGraphSelect} onOpen={openUnit} onUnit={setSelected} onFile={onFile} />}
          </div>
<div className="card span2">
            <div className="row" style={{ marginBottom: 6 }}>
              <h2 style={{ margin: 0 }}>Problems over time</h2>
              <span className="faint small">{series ? `${series.snapshots.length} analysed commits in range` : ''}</span>
              <span className="grow" />
              <span className="seg small">
                <button className={metric === 'absolute' ? 'on' : ''} onClick={() => setMetric('absolute')}>Absolute</button>
                <button className={metric === 'relative' ? 'on' : ''} onClick={() => setMetric('relative')}>Relative (per KLOC)</button>
              </span>
              <span className="seg small">
                <button className={as === 'score' ? 'on' : ''} onClick={() => setAs('score')}>Problems</button>
                <button className={as === 'rank' ? 'on' : ''} onClick={() => setAs('rank')}>Rank position</button>
              </span>
            </div>
            {series && <RankingChart series={series} metric={metric} as={as} highlight={highlight} onToggle={toggle} onOpen={openUnit}
              selectedSnapshot={data.snapshot.id} onPickSnapshot={(sid) => go({ snapshot: sid })} />}
          </div>


        </div>
      )}

      {data && settings && (
        <div className="modal-backdrop" onClick={() => setSettings(false)}>
          <div className="modal" role="dialog" aria-label="Settings" onClick={(e) => e.stopPropagation()}>
            <div className="bar">
              <b>Settings</b>
              <span className="faint small">{data.breadcrumb.map((c) => c.name).join(' › ')} · {data.label}</span>
              <span className="grow" />
              <span className="seg">
                <button className={tab === 'split' ? 'on' : ''} onClick={() => setTab('split')}>Discovered units</button>
                <button className={tab === 'weights' ? 'on' : ''} onClick={() => setTab('weights')}>Scoring weights</button>
              </span>
              <button onClick={() => setSettings(false)}>✕</button>
            </div>
            <div className="body">
              {repos && <div className="faint small" style={{ marginBottom: 8 }}>LLM: {repos.llm.model} · {repos.llm.calls} calls, {repos.llm.cached} cached · ${repos.llm.cost_usd.toFixed(2)} this server run</div>}
              {tab === 'split' ? <SplitPanel data={data} onChanged={() => setReload((x) => x + 1)} /> : <WeightsPanel view={data.view.name} scope={data.scope} units={data.units} onChanged={() => setReload((x) => x + 1)} />}
            </div>
          </div>
        </div>
      )}

      {route.tab === 'structure' && data && selected && (
        <UnitDrawer data={data} uid={selected === '__file__' ? '' : selected} mode={MODE} file={file} onFile={onFile}
          onClose={() => { setSelected(null); setFile(null) }} onOpenChild={openChild} onChanged={() => setReload((x) => x + 1)} />
      )}
    </>
  )
}
