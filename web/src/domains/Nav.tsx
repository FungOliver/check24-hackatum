import type { ReactNode } from 'react'

/** The frosted top bar on every page: the brand (start page), "How it works", and page-specific items on the right. */
export function Nav(props: { page?: 'home' | 'how' | 'report'; children?: ReactNode }) {
  return (
    <nav className="topnav">
      <a className="brand" href="?">
        Domains
      </a>
      <span className="navitems">
        <a href="?page=how" className={props.page === 'how' ? 'active' : ''} aria-current={props.page === 'how' ? 'page' : undefined}>
          How it works
        </a>
        {props.children}
      </span>
    </nav>
  )
}
