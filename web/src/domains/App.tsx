import { useEffect, useState } from 'react'
import { Detail } from './Detail'
import { Landing, type IndexEntry } from './Landing'
import { HowItWorks } from './HowItWorks'
import { Nav } from './Nav'
import type { Issue, Report } from './types'

// Data written by `uv run domains run <repo>` into web/public/domains-data/.
const DATA = './domains-data/'

const VERDICT: Record<string, string> = { likely_violation: 'Likely violation', unclear: 'Unclear', intended: 'Intended', none: 'Not judged' }

export default function App() {
  const [index, setIndex] = useState<IndexEntry[]>([])
  const repos = index.map((r) => r.name)
  const params = new URLSearchParams(location.search)
  const [repo, setRepo] = useState<string>(() => params.get('repo') ?? '')
  const [detail, setDetail] = useState<string | null>(() => params.get('issue'))
  const [initialView] = useState(() => (params.get('view') === 'files' ? ('files' as const) : ('modules' as const)))
  const [report, setReport] = useState<Report | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    fetch(DATA + 'index.json')
      .then((r) => r.json())
      .then((idx: IndexEntry[]) => setIndex(idx))
      .catch(() => setIndex([]))
  }, [])

  useEffect(() => {
    if (!repo) return
    setReport(null)
    setOpen(null)
    fetch(`${DATA}${repo}.json`)
      .then((r) => r.json())
      .then((d: Report) => {
        setReport(d)
        setOpen(d.issues[0]?.id ?? null)
      })
      .catch(() => setErr(`Could not load ${repo}.json`))
  }, [repo])

  useEffect(() => {
    if (repo) history.replaceState(null, '', `?repo=${repo}${detail ? `&issue=${detail}` : ''}`)
  }, [repo, detail])
  if (params.get('page') === 'how') return <HowItWorks repos={index} />
  if (!repo) return <Landing repos={index} />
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
      </>
    )

  const commit = (sha: string) => (report?.url ? `${report.url}/commit/${sha}` : undefined)

  return (
    <>
    {nav}
    <main>
      <header className="phead">
        <p className="eyebrow">{repo}</p>
        <h1>Domain violations</h1>
        <p className="sub">The places where the domains of the code and its folder structure do not agree, most important first.</p>
      </header>

      {err && <p className="err">{err}</p>}
      {report && (
        <p className="meta">
          {report.stats.files.toLocaleString()} source files analysed at commit{' '}
          <a href={commit(report.sha)} target="_blank" rel="noreferrer">
            {report.sha.slice(0, 8)}
          </a>
          {report.stats.discarded ? (
            <span title={report.discarded?.map((d) => `${d.title}: ${d.reason}`).join('\n')}>
              {' '}
              · {report.stats.discarded} more candidate{report.stats.discarded > 1 ? 's' : ''} discarded after reading the code
            </span>
          ) : null}
        </p>
      )}
      {report && report.issues.length === 0 && <p className="empty">No likely domain violations found.</p>}

      <ol className="issues">
        {report?.issues.map((i) => {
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
                  </span>
                </span>
                <a className="details-btn" href={detailUrl(i.id)} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
                  Details ↗
                </a>
                <span className="chev">{isOpen ? '−' : '+'}</span>
              </button>

              {isOpen && (
                <div className="body">
                  <p className="summary">{i.summary}</p>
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
    </main>
    </>
  )
}

const checked = (i: Issue) => i.review?.decision === 'confirm' || i.review?.decision === 'revise'
