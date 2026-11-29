import { useEffect, useRef, useState } from 'react'
import { CodeDrift } from './codedrift/CodeDrift'
import { Detail } from './Detail'
import { Sparkline, TrendChip } from './Drift'
import { month, worse } from './driftUtil'
import { Landing, type IndexEntry } from './Landing'
import { HowItWorks } from './HowItWorks'
import { Footer } from './Footer'
import { ANALYSIS_API, ANALYSIS_STAGE, DEFAULT_ANALYSIS_MODEL, MODELS, isKnownModel, modelLabel, type AnalysisJob } from './models'
import { Nav } from './Nav'
import { Repos } from './Repos'
import { RepoTabs } from './RepoTabs'
import type { Issue, Report } from './types'

// Data written by `uv run domains run <repo>` into web/public/domains-data/.
const DATA = './domains-data/'

const VERDICT: Record<string, string> = { likely_violation: 'Likely violation', unclear: 'Unclear', intended: 'Intended', none: 'Not judged' }

const reportModel = (d: Report | null) => d?.stats?.llm?.review?.model ?? d?.stats?.llm?.model ?? ''

async function fetchReportFile(file: string, fresh = false): Promise<Report | null> {
  const qs = fresh ? `?t=${Date.now()}` : ''
  const r = await fetch(`${DATA}${encodeURIComponent(file)}${qs}`, fresh ? { cache: 'no-store' } : undefined)
  if (!r.ok) return null
  try {
    const d = (await r.json()) as Report
    return d && Array.isArray(d.issues) ? d : null
  } catch {
    return null
  }
}

async function loadSavedReport(name: string, model?: string | null, fresh = false): Promise<Report | null> {
  if (model) {
    const perModel = await fetchReportFile(`${name}--${model}.json`, fresh)
    if (perModel) return perModel
    const base = await fetchReportFile(`${name}.json`, fresh)
    if (base && reportModel(base) === model) return base
    return null
  }
  return fetchReportFile(`${name}.json`, fresh)
}

export default function App() {
  const [index, setIndex] = useState<IndexEntry[]>([])
  const [indexLoaded, setIndexLoaded] = useState(false)
  const repos = index.map((r) => r.name)
  const params = new URLSearchParams(location.search)
  const initModel = params.get('model')
  const [repo, setRepo] = useState<string>(() => params.get('repo') ?? '')
  const [selectedModel, setSelectedModel] = useState<string | null>(() => (isKnownModel(initModel) ? initModel : null))
  const [savedModels, setSavedModels] = useState<string[]>([])
  const [detail, setDetail] = useState<string | null>(() => params.get('issue'))
  const [initialView] = useState(() => (params.get('view') === 'files' ? ('files' as const) : ('modules' as const)))
  const [report, setReport] = useState<Report | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [reJob, setReJob] = useState<AnalysisJob | null>(null)
  const [reErr, setReErr] = useState<string | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const timer = useRef<number | undefined>(undefined)
  // ?repo=<name>&page=codedrift: the code drift page, which loads (or starts) its own analysis
  const [codedrift] = useState(() => params.get('page') === 'codedrift')

  const applyReport = (d: Report) => {
    setReport(d)
    setOpen(d.issues[0]?.id ?? null)
    setErr(null)
    const m = reportModel(d)
    if (m) {
      setSavedModels((prev) => (prev.includes(m) ? prev : [...prev, m]))
    }
  }

  useEffect(() => () => window.clearInterval(timer.current), [])

  useEffect(() => {
    fetch(DATA + 'index.json')
      .then((r) => r.json())
      .then((idx: IndexEntry[]) => setIndex(idx))
      .catch(() => setIndex([]))
      .finally(() => setIndexLoaded(true))
  }, [])

  useEffect(() => {
    if (!repo || codedrift) return
    let live = true
    window.clearInterval(timer.current)
    fetch(ANALYSIS_API + 'reports/' + encodeURIComponent(repo))
      .then((r) => (r.ok ? r.json() : null))
      .then((body: { saved_models?: string[] } | null) => {
        if (live && Array.isArray(body?.saved_models)) setSavedModels(body.saved_models)
      })
      .catch(() => {
        /* static mode: savedModels still tracks models loaded in this session */
      })
    loadSavedReport(repo, selectedModel)
      .then(async (d) => {
        if (!live) return
        if (d) {
          applyReport(d)
          return
        }
        // fall back to the default report if ?model= was not generated yet
        const fallback = selectedModel ? await loadSavedReport(repo, null) : null
        if (!live) return
        if (fallback) {
          setSelectedModel(null)
          applyReport(fallback)
        } else {
          setErr(`Could not load ${repo}.json`)
        }
      })
      .catch(() => {
        if (live) setErr(`Could not load ${repo}.json`)
      })
    return () => {
      live = false
    }
  }, [repo, codedrift, selectedModel])

  const selectModel = async (nextModel: string) => {
    setReErr(null)
    window.clearInterval(timer.current)
    setReJob(null)
    // 1. If findings for this model are already saved on disk, switch immediately without regenerating.
    const cached = await loadSavedReport(repo, nextModel)
    if (cached) {
      setSelectedModel(nextModel)
      applyReport(cached)
      return
    }
    if (!report?.url) {
      setReErr('This repository has no GitHub URL stored, so it cannot be re-analysed with another model.')
      return
    }
    // 2. Otherwise ask the analysis server to generate findings for this model and save them.
    try {
      const r = await fetch(ANALYSIS_API + 'analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: report.url, model: nextModel }),
      })
      const body = await r.json().catch(() => null)
      if (!body) {
        setReErr('The analysis server is not available. Start it with "uv run domains serve" in analyzer/.')
        return
      }
      if (!r.ok) {
        setReErr(body.detail ?? 'The server did not start the analysis.')
        return
      }
      if (body.state === 'done') {
        const loaded = (body.file ? await fetchReportFile(body.file, true) : null) ?? (await loadSavedReport(repo, nextModel, true))
        if (loaded) {
          setSelectedModel(nextModel)
          applyReport(loaded)
        } else {
          setReErr('The analysis finished, but its result could not be loaded.')
        }
        return
      }
      setReJob(body)
      setNow(Date.now())
      const qs = `?model=${encodeURIComponent(nextModel)}`
      timer.current = window.setInterval(async () => {
        setNow(Date.now())
        try {
          const jr = await fetch(ANALYSIS_API + 'jobs/' + encodeURIComponent(body.name) + qs)
          if (!jr.ok) return
          const j: AnalysisJob = await jr.json()
          setReJob(j)
          if (j.state === 'done') {
            window.clearInterval(timer.current)
            const loaded = (j.file ? await fetchReportFile(j.file, true) : null) ?? (await loadSavedReport(repo, nextModel, true))
            setReJob(null)
            if (loaded) {
              setSelectedModel(nextModel)
              applyReport(loaded)
            } else {
              setReErr('The analysis finished, but its result could not be loaded.')
            }
          } else if (j.state === 'error') {
            window.clearInterval(timer.current)
          }
        } catch {
          /* next poll tries again */
        }
      }, 1500)
    } catch {
      setReErr('The analysis server is not available. Start it with "uv run domains serve" in analyzer/.')
    }
  }

  useEffect(() => {
    if (repo && !codedrift) {
      const q = new URLSearchParams({ repo })
      if (selectedModel) q.set('model', selectedModel)
      if (detail) q.set('issue', detail)
      history.replaceState(null, '', `?${q}`)
    }
  }, [repo, selectedModel, detail, codedrift])
  if (params.get('page') === 'how') return <HowItWorks repos={index} />
  if (params.get('page') === 'repos') return <Repos repos={index} loaded={indexLoaded} />
  if (!repo) return <Landing repos={index} />
  if (codedrift) return <CodeDrift repo={repo} repos={repos} />
  const activeModel = selectedModel ?? (reportModel(report) || DEFAULT_ANALYSIS_MODEL)
  const detailUrl = (id: string) => {
    const q = new URLSearchParams({ repo, issue: id })
    if (selectedModel) q.set('model', selectedModel)
    return `?${q}`
  }
  const shown = report && detail ? report.issues.find((x) => x.id === detail) : undefined
  const nav = (
    <Nav page="report">
      <select
        value={repo}
        aria-label="Repository"
        onChange={(e) => {
          setDetail(null)
          setReport(null)
          setSelectedModel(null)
          setSavedModels([])
          setOpen(null)
          setReJob(null)
          setReErr(null)
          setRepo(e.target.value)
        }}
      >
        {repos.map((r) => (
          <option key={r}>{r}</option>
        ))}
      </select>
      <a className="navcta" href="?">
        New analysis
      </a>
    </Nav>
  )
  if (report && shown)
    return (
      <>
        {nav}
        <main>
          <Detail report={report} issue={shown} initialView={initialView} onBack={() => setDetail(null)} />
        </main>
        <Footer />
      </>
    )

  return (
    <>
    {nav}
    <main>
      <header className="phead compact">
        <RepoTabs repo={repo} active="domains" />
        <p className="eyebrow">{repo}</p>
        <h1>Domain violations</h1>
        <p className="sub">The places where the domains of the code and its folder structure do not agree, most important first.</p>
        {report && (
          <div className="report-controls">
            <label className="ctrl-label" htmlFor="analysis-model">
              Model
            </label>
            <select
              id="analysis-model"
              aria-label="Analysis model"
              value={reJob?.model ?? activeModel}
              disabled={!!(reJob && (reJob.state === 'queued' || reJob.state === 'running'))}
              onChange={(e) => selectModel(e.target.value)}
            >
              {MODELS.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label} · {savedModels.includes(m.id) ? 'Saved' : m.hint}
                </option>
              ))}
            </select>
          </div>
        )}
      </header>

      {reErr && <p className="lerr center-err">{reErr}</p>}
      {reJob && (
        <div className="progress">
          <div className="progress-head">
            <strong>
              {reJob.name}
              {reJob.model ? <span className="progress-model"> · {modelLabel(reJob.model)}</span> : null}
            </strong>
            <span>
              {reJob.state === 'queued'
                ? 'In the queue'
                : reJob.state === 'error'
                  ? 'Stopped'
                  : `${Math.floor(Math.max(0, Math.round(now / 1000 - (reJob.started ?? now / 1000))) / 60)}:${String(Math.max(0, Math.round(now / 1000 - (reJob.started ?? now / 1000))) % 60).padStart(2, '0')}`}
            </span>
          </div>
          <ol>
            {reJob.stages.map((s, k) => {
              const at = reJob.stages.indexOf(reJob.stage)
              const cls = reJob.state === 'error' && k === at ? 'fail' : k < at || reJob.state === 'done' ? 'done' : k === at ? 'now' : ''
              return (
                <li key={s} className={cls}>
                  <span className="dot" />
                  {ANALYSIS_STAGE[s] ?? s}
                </li>
              )
            })}
          </ol>
          {reJob.state === 'error' && <p className="lerr">{reJob.error}</p>}
        </div>
      )}

      {err && <p className="err">{err}</p>}
      {report && report.issues.length === 0 && <p className="empty">No likely domain violations found.</p>}

      {report && groups(report).map((g) => (
      <section key={g.title ?? 'all'} className="igroup">
      {g.title && (
        <h2 className="gtitle">
          {g.title} <span>{g.note}</span>
        </h2>
      )}
      <ol className="issues">
        {g.items.map((i) => {
          const isOpen = open === i.id
          const v = i.verdict ?? 'none'
          return (
            <li key={i.id} className={isOpen ? 'open' : ''}>
              <button className="head" onClick={() => setOpen(isOpen ? null : i.id)}>
                <span className="rank">{i.rank}</span>
                <span className="title">
                  <strong>{i.title}</strong>
                  <span className="tags">
                    <span className={`badge ${v}`}>{VERDICT[v]}</span>
                    <span className="kind">{i.kind === 'scattered' ? i.modules.join(' · ') : i.modules.join(' → ')}</span>
                    {checked(i) && <span className="badge checked">✓ Checked in code</span>}
                    <TrendChip d={i.drift} />
                  </span>
                </span>
                {i.drift && report.drift && report.drift.snapshots.length > 1 && (
                  <Sparkline
                    values={i.drift.series}
                    label={`Imports per month since ${month(report.drift.snapshots[0].date)}: ${i.drift.series[0]} then, ${i.drift.series[i.drift.series.length - 1]} now`}
                  />
                )}
                <a className="details-btn" href={detailUrl(i.id)} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
                  Details ↗
                </a>
                <span className="chev">{isOpen ? '−' : '+'}</span>
              </button>

              {isOpen && (
                <div className="body">
                  <p className="summary">{i.summary}</p>
                  {i.impact && (
                    <p className="why" title="Impact: the files at either end of the issue's imports, each counted once plus once per commit that changed it; imports of published API count a quarter.">
                      <b>Why #{i.rank}:</b> {i.impact.reason}
                      .
                    </p>
                  )}
                  {i.explanation && <p>{i.explanation}</p>}
                  {i.suggested_fix && (
                    <p className="fix">
                      <b>Suggested fix:</b> {i.suggested_fix}
                    </p>
                  )}
                  <a className="more" href={detailUrl(i.id)} target="_blank" rel="noreferrer">
                    Full analysis, plan and coupling graph →
                  </a>

                </div>
              )}
            </li>
          )
        })}
      </ol>
      </section>
      ))}
    </main>
    <Footer />
    </>
  )
}

const checked = (i: Issue) => i.review?.decision === 'confirm' || i.review?.decision === 'revise'

/** With a drift history: the problems that are new or growing first, then the stable or shrinking ones (ranks kept). */
function groups(report: Report): { title: string | null; note?: string; items: Issue[] }[] {
  const months = report.drift?.recent_months ?? 6
  if (!report.issues.some((i) => i.drift?.status)) return [{ title: null, items: report.issues }]
  const out = [
    { title: 'New or growing', note: `more imports than ${months} months ago`, items: report.issues.filter((i) => worse(i.drift)) },
    { title: 'Stable or shrinking', note: `as many or fewer imports than ${months} months ago`, items: report.issues.filter((i) => !worse(i.drift)) },
  ]
  return out.filter((g) => g.items.length)
}
