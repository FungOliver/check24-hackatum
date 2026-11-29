import type { DriftData } from './types'

// Written on request by the analysis server (`domains serve`) or `uv run domains codedrift <repo>`.
export const DATA = './domains-data/codedrift/'
export const API = './api/domains/codedrift/'

export interface Job {
  name: string
  state: 'queued' | 'running' | 'done' | 'error'
  stage: string
  stages: string[]
  error?: string
  started?: number
}

/** The comparison of `repo`, or null when it has not run yet (a static server answers a missing file with a page). */
export async function loadDrift(repo: string): Promise<DriftData | null> {
  const r = await fetch(`${DATA}${encodeURIComponent(repo)}/drift.json`)
  if (!r.ok) return null
  try {
    const d = (await r.json()) as DriftData
    return d && d.meta ? d : null
  } catch {
    return null
  }
}

/** A source file as of one snapshot, if the comparison bundled it. */
export async function loadSource(repo: string, snapshot: 'before' | 'after', file: string): Promise<string | null> {
  const path = file.split('/').map(encodeURIComponent).join('/')
  const r = await fetch(`${DATA}${encodeURIComponent(repo)}/src/${snapshot}/${path}`)
  if (!r.ok) return null
  const text = await r.text()
  return /^\s*<!doctype html>/i.test(text) ? null : text
}

export const pct = (v: number | null | undefined, digits = 1) => (v === null || v === undefined ? '–' : `${(v * 100).toFixed(digits)}%`)
export const num = (v: number) => v.toLocaleString()
export const base = (p: string) => p.split('/').pop() ?? p
/** Module id without its side prefix ("server/exam" -> "exam"). */
export const modName = (id: string) => id.split('/').slice(1).join('/') || id
export const month = (iso: string) => new Date(iso + 'T00:00:00Z').toLocaleDateString(undefined, { year: 'numeric', month: 'long', timeZone: 'UTC' })
export const day = (iso: string) => new Date(iso + 'T00:00:00Z').toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' })
