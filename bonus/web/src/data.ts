import type { DriftData, RepoIndexEntry } from './types'

const base = import.meta.env.BASE_URL

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`${base}${path}`)
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`)
  return res.json() as Promise<T>
}

export const loadIndex = () => getJson<RepoIndexEntry[]>('index.json')

export const loadDrift = (dir: string) => getJson<DriftData>(`${dir}/drift.json`)

export async function loadSource(dir: string, snapshot: 'before' | 'after', file: string): Promise<string | null> {
  const res = await fetch(`${base}${dir}/src/${snapshot}/${file}`)
  if (!res.ok) return null
  const text = await res.text()
  return text.startsWith('<!doctype html>') ? null : text
}
