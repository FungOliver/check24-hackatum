import type { IndexEntry } from './Landing'
import { Footer } from './Footer'
import { Nav } from './Nav'

const day = (s?: number) => (s ? new Date(s * 1000).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : '')

/** Every analysed repository, with a card to start a new analysis. */
export function Repos(props: { repos: IndexEntry[]; loaded: boolean }) {
  const repos = [...props.repos].sort((a, b) => b.issues - a.issues || a.name.localeCompare(b.name))
  return (
    <>
      <Nav page="repos">
        <a className="navcta" href="?">
          New analysis
        </a>
      </Nav>
      <main>
        <header className="phead">
          <p className="eyebrow">Analysed repositories</p>
          <h1>Every analysis in one place.</h1>
          <p className="sub">Open a repository to see its most important domain problems, checked in the code.</p>
        </header>
        {props.loaded && repos.length === 0 && <p className="empty">No repository is analysed yet.</p>}
        <div className="cards repo-grid">
          <a className="rcard newcard" href="?" style={{ animationDelay: '0ms' }}>
            <span className="plus">+</span>
            <strong>Analyse a repository</strong>
            <span>Paste a GitHub link</span>
          </a>
          {repos.map((r, k) => (
            <a key={r.name} className="rcard" href={`?repo=${encodeURIComponent(r.name)}`} style={{ animationDelay: `${(k + 1) * 60}ms` }}>
              <strong>{r.name}</strong>
              <span>{r.url ? r.url.replace('https://github.com/', '') : `commit ${r.sha.slice(0, 8)}`}</span>
              {r.date ? <span>Commit of {day(r.date)}</span> : null}
              <span className="count">
                {r.issues === 0 ? 'No problems found' : `${r.issues} problem${r.issues === 1 ? '' : 's'}`} ›
              </span>
            </a>
          ))}
        </div>
      </main>
      <Footer />
    </>
  )
}
