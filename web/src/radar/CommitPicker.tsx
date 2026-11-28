import { useEffect, useMemo, useRef, useState } from 'react'
import { fmtDate, type Snapshot } from './api'

// Compact commit selection: a button that opens a popover with "latest", a date field (jumps to the last analysed
// commit on or before that day) and a search over sha, message and author.
export function CommitPicker(props: { snapshots: Snapshot[]; value: number | undefined; onChange: (sid: number | undefined) => void }) {
  const { snapshots, value, onChange } = props // snapshots: analysed commits, newest first
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  const current = snapshots.find((s) => s.id === value)
  const latest = snapshots[0]

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    addEventListener('mousedown', onDown)
    addEventListener('keydown', onKey)
    return () => { removeEventListener('mousedown', onDown); removeEventListener('keydown', onKey) }
  }, [open])

  const matches = useMemo(() => {
    const t = q.trim().toLowerCase()
    const list = t ? snapshots.filter((s) => s.sha.startsWith(t) || (s.message ?? '').toLowerCase().includes(t) || (s.author ?? '').toLowerCase().includes(t)) : snapshots
    return list.slice(0, 40)
  }, [q, snapshots])

  const pick = (sid: number | undefined) => { onChange(sid); setOpen(false); setQ('') }
  const pickDate = (d: string) => {
    if (!d) return
    const end = Date.parse(d) / 1000 + 86399
    const hit = snapshots.find((s) => s.date <= end) // newest first: the last analysed commit on or before that day
    if (hit) pick(hit.id === latest?.id ? undefined : hit.id)
  }

  const label = current ? `${fmtDate(current.date)} · ${current.sha.slice(0, 7)}` : latest ? `latest · ${fmtDate(latest.date)}` : 'latest'
  return (
    <div className="picker" ref={ref}>
      <button onClick={() => setOpen((x) => !x)} title={current ? `${current.author}: ${current.message}` : 'the newest analysed commit'}>
        {label} ▾
      </button>
      {open && (
        <div className="picker-pop">
          <div className="row">
            <button className={value === undefined ? 'on' : ''} onClick={() => pick(undefined)}>Latest</button>
            <label className="small row" style={{ gap: 4 }}>on date
              <input type="date" max={latest ? fmtDate(latest.date) : undefined} onChange={(e) => pickDate(e.target.value)} />
            </label>
          </div>
          <input className="picker-search" autoFocus placeholder="search sha, message or author" value={q} onChange={(e) => setQ(e.target.value)} />
          <div className="picker-list">
            {matches.map((s) => (
              <div key={s.id} className={`picker-item ${s.id === value ? 'sel' : ''}`} onClick={() => pick(s.id === latest?.id ? undefined : s.id)}>
                <span className="mono">{s.sha.slice(0, 7)}</span> <span className="faint">{fmtDate(s.date)}</span>{' '}
                <span className="picker-msg">{s.message}</span>
              </div>
            ))}
            {!matches.length && <div className="faint small">No analysed commit matches.</div>}
          </div>
          <div className="faint small">{snapshots.length} analysed commits (daily for 3 months, weekly, then monthly)</div>
        </div>
      )}
    </div>
  )
}
