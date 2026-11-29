const REPO = 'https://github.com/FungOliver/check24-hackatum'

/** The footer on every page: what the tool does and the Impressum (the project's GitHub page). */
export function Footer() {
  return (
    <footer className="sitefoot">
      <span>Static analysis of imports and git history, judged by an LLM and checked against the code.</span>
      <span className="footlinks">
        <a href={REPO} target="_blank" rel="noreferrer">
          Impressum
        </a>
        <a href={REPO} target="_blank" rel="noreferrer">
          GitHub
        </a>
      </span>
    </footer>
  )
}
