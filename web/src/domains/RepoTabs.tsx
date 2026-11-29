/** Switch between the two analyses of one repository: its domain violations and its code drift (before vs. after AI). */
export function RepoTabs(props: { repo: string; active: 'domains' | 'codedrift' }) {
  const q = encodeURIComponent(props.repo)
  return (
    <nav className="seg repotabs" aria-label="Analyses of this repository">
      <a href={`?repo=${q}`} className={props.active === 'domains' ? 'on' : ''} aria-current={props.active === 'domains' ? 'page' : undefined}>
        Domain violations
      </a>
      <a href={`?repo=${q}&page=codedrift`} className={props.active === 'codedrift' ? 'on' : ''} aria-current={props.active === 'codedrift' ? 'page' : undefined}>
        Code drift
      </a>
    </nav>
  )
}
