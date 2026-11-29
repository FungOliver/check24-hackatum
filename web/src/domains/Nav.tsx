import type { ReactNode } from 'react'

/** The frosted top bar on every page: the brand (start page), "How it works", "Analysed repositories", and page-specific items on the right. */
export function Nav(props: { page?: 'home' | 'how' | 'repos' | 'report'; children?: ReactNode }) {
  return (
    <nav className="topnav">
      <a className="brand" href="?">
        Domains
      </a>
      <span className="navitems">
        <a href="?page=how" className={props.page === 'how' ? 'active' : ''} aria-current={props.page === 'how' ? 'page' : undefined}>
          How it works
        </a>
        <a href="?page=repos" className={props.page === 'repos' ? 'active' : ''} aria-current={props.page === 'repos' ? 'page' : undefined}>
          Analysed repositories
        </a>
        {props.children}
      </span>
    </nav>
  )
}
