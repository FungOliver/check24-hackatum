import type { RepoSummary } from './api'

// TODO(teams-authors): second analysis view on the team/author level.
// Ideas to decide on before building it:
//  - data: git_commit / git_change are already mined per repository (author, date, files); CODEOWNERS can map paths
//    to teams. A "team" partitioner would be a new View config (scope + partitioner + edges + analysers + scoring),
//    as the plan suggests, rather than new scoring code.
//  - candidate signals: ownership concentration and bus factor per unit, authors whose changes spread across many
//    units (coordination cost), change coupling between teams, how structural debt moves with author activity.
//  - the plan rules out per-person ranking ("no per-person data" to avoid blame): aggregate to teams, or show people
//    only as the owners of a unit, never as a leaderboard.
export function PeopleView(props: { repo: RepoSummary | undefined }) {
  const { repo } = props
  return (
    <div className="page">
      <div className="card span2">
        <h2>Teams &amp; authors</h2>
        <div className="question">{repo ? repo.name : ''} · How are ownership and change spread across the code?</div>
        <div className="note" style={{ marginTop: 12 }}>
          <b>TODO:</b> this view is not built yet. It will analyse the repository on the team and author level
          (ownership, bus factor, changes spread across units, coupling between teams) from the git history that is
          already mined for every repository. Per-person rankings are deliberately out of scope.
        </div>
      </div>
    </div>
  )
}
