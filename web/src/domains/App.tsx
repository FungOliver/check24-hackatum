import { useEffect, useState } from 'react'
import { CodeDrift } from './codedrift/CodeDrift'
import { Detail } from './Detail'
import { Sparkline, TrendChip } from './Drift'
import { month, worse } from './driftUtil'
import { Landing, type IndexEntry } from './Landing'
import { HowItWorks } from './HowItWorks'
import { Footer } from './Footer'
import { Nav } from './Nav'
import { Repos } from './Repos'
import { RepoTabs } from './RepoTabs'
import type { Issue, Report } from './types'

// Data written by `uv run domains run <repo>` into web/public/domains-data/.
const DATA = './domains-data/'

const VERDICT: Record<string, string> = { likely_violation: 'Likely violation', unclear: 'Unclear', intended: 'Intended', none: 'Not judged' }

export default function App() {
  const [index, setIndex] = useState<IndexEntry[]>([])
  const [indexLoaded, setIndexLoaded] = useState(false)
  const repos = index.map((r) => r.name)
  const params = new URLSearchParams(location.search)
  const [repo, setRepo] = useState<string>(() => params.get('repo') ?? '')
  const [detail, setDetail] = useState<string | null>(() => params.get('issue'))
  const [initialView] = useState(() => (params.get('view') === 'files' ? ('files' as const) : ('modules' as const)))
  const [report, setReport] = useState<Report | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  // ?repo=<name>&page=codedrift: the code drift page, which loads (or starts) its own analysis
  const [codedrift] = useState(() => params.get('page') === 'codedrift')

  useEffect(() => {
    fetch(DATA + 'index.json')
      .then((r) => r.json())
      .then((idx: IndexEntry[]) => setIndex(idx))
      .catch(() => setIndex([]))
      .finally(() => setIndexLoaded(true))
  }, [])

  useEffect(() => {
    if (!repo || codedrift) return
    setReport(null)
    setOpen(null)
    fetch(`${DATA}${repo}.json`)
      .then((r) => r.json())
      .then((d: Report) => {
        setReport(d)
        setOpen(d.issues[0]?.id ?? null)
      })
      .catch(() => setErr(`Could not load ${repo}.json`))
  }, [repo, codedrift])

  useEffect(() => {
    if (repo && !codedrift) history.replaceState(null, '', `?repo=${repo}${detail ? `&issue=${detail}` : ''}`)
  }, [repo, detail, codedrift])
  if (params.get('page') === 'how') return <HowItWorks repos={index} />
  if (params.get('page') === 'repos') return <Repos repos={index} loaded={indexLoaded} />
  if (!repo) return <Landing repos={index} />
  if (codedrift) return <CodeDrift repo={repo} repos={repos} />
  const detailUrl = (id: string) => `?repo=${repo}&issue=${id}`
  const shown = report && detail ? report.issues.find((x) => x.id === detail) : undefined
  const nav = (
    <Nav page="report">
      <select
        value={repo}
        aria-label="Repository"
        onChange={(e) => {
          setDetail(null)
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
      </header>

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
