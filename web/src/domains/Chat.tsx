import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Issue } from './types'
import './chat.css'

/** The "Ask" chat about one issue. `domains serve` answers (POST /api/domains/chat/<repo>, NDJSON events, see
 *  analyzer/src/domains/chat.py); the model may read the code at the analysed commit. One conversation per issue,
 *  kept for the browser tab, shared by the issue page and the code tour. */

const API = './api/domains/'
const NO_SERVER = 'The assistant needs the local server (`uv run domains serve`).'
const STARTERS = ['Is this really a violation?', 'Where do I start?', 'What breaks if I change this?']

export interface ChatMsg {
  role: 'user' | 'assistant'
  content: string
  /** what the model read while answering */
  tools?: string[]
  error?: string
}
/** What the user is looking at when asking: a file (and line) of the code tour. */
export interface ChatContext {
  file?: string
  line?: number
}
export interface ChatState {
  messages: ChatMsg[]
  busy: boolean
  /** what the model is reading now */
  status: string
  send: (text: string, ctx?: ChatContext) => void
  stop: () => void
  clear: () => void
}
export type FileLink = (path: string, line?: number, label?: string) => ReactNode

const storeKey = (repo: string, issue: string) => `domains-chat:${repo}:${issue}`

function stored(key: string): ChatMsg[] {
  try {
    const v = JSON.parse(sessionStorage.getItem(key) ?? '[]')
    return Array.isArray(v) ? v : []
  } catch {
    return []
  }
}

export function useChat(repo: string, issue: string, model?: string): ChatState {
  const key = storeKey(repo, model ? `${issue}:${model}` : issue)
  const [conv, setConv] = useState<{ key: string; messages: ChatMsg[] }>(() => ({ key, messages: stored(key) }))
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const abort = useRef<AbortController | null>(null)
  const messages = conv.key === key ? conv.messages : stored(key)

  // another issue: stop the running answer (its conversation is read from storage above)
  useEffect(() => () => abort.current?.abort(), [key])
  useEffect(() => {
    if (conv.key !== key) return
    try {
      sessionStorage.setItem(key, JSON.stringify(conv.messages))
    } catch {
      /* storage full or blocked: the conversation lives until the page is left */
    }
  }, [conv, key])

  /** Change the last (assistant) message. */
  const patch = useCallback(
    (f: (m: ChatMsg) => ChatMsg) =>
      setConv((c) => (c.key !== key ? c : { key, messages: [...c.messages.slice(0, -1), f(c.messages[c.messages.length - 1])] })),
    [key],
  )

  const send = useCallback(
    (text: string, ctx?: ChatContext) => {
      text = text.trim()
      if (!text || busy) return
      const history = [...messages.filter((m) => m.content && !m.error), { role: 'user' as const, content: text }]
      setConv({ key, messages: [...messages, { role: 'user', content: text }, { role: 'assistant', content: '', tools: [] }] })
      setBusy(true)
      setStatus('Thinking…')
      const ac = new AbortController()
      abort.current = ac
      ;(async () => {
        let afterTool = false
        try {
          const res = await fetch(API + 'chat/' + encodeURIComponent(repo), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              issue,
              messages: history.map(({ role, content }) => ({ role, content })),
              file: ctx?.file,
              line: ctx?.line,
              model: model || undefined,
            }),
            signal: ac.signal,
          })
          const type = res.headers.get('content-type') ?? ''
          if (!res.ok || !res.body || !type.includes('ndjson')) {
            const detail = type.includes('json') ? ((await res.json().catch(() => null)) as { detail?: string } | null)?.detail : null
            throw new Error(typeof detail === 'string' ? detail : NO_SERVER)
          }
          const reader = res.body.getReader()
          const dec = new TextDecoder()
          let buf = ''
          for (;;) {
            const { done, value } = await reader.read()
            if (done) break
            buf += dec.decode(value, { stream: true })
            const rows = buf.split('\n')
            buf = rows.pop() ?? ''
            for (const row of rows) {
              if (!row.trim()) continue
              const ev = JSON.parse(row) as { type: string; text?: string; label?: string; message?: string }
              if (ev.type === 'text' && ev.text) {
                const t = ev.text
                const gap = afterTool
                afterTool = false
                setStatus('')
                patch((m) => ({ ...m, content: m.content + (gap && m.content && !m.content.endsWith('\n\n') ? '\n\n' : '') + t }))
              } else if (ev.type === 'tool' && ev.label) {
                const label = ev.label
                afterTool = true
                setStatus(label[0].toUpperCase() + label.slice(1) + '…')
                patch((m) => ({ ...m, tools: [...(m.tools ?? []), label] }))
              } else if (ev.type === 'error') {
                const msg = ev.message ?? 'The answer failed.'
                patch((m) => ({ ...m, error: msg }))
              }
            }
          }
        } catch (e) {
          if (!ac.signal.aborted) {
            const msg = e instanceof TypeError ? NO_SERVER : e instanceof Error ? e.message : String(e)
            patch((m) => ({ ...m, error: msg }))
          }
        } finally {
          if (abort.current === ac) {
            abort.current = null
            setBusy(false)
            setStatus('')
          }
        }
      })()
    },
    [busy, messages, key, repo, issue, model, patch],
  )

  const stop = useCallback(() => {
    abort.current?.abort()
    abort.current = null
    setBusy(false)
    setStatus('')
    patch((m) => (m.role === 'assistant' && !m.content && !m.error ? { ...m, error: 'Stopped.' } : m))
  }, [patch])

  const clear = useCallback(() => {
    abort.current?.abort()
    abort.current = null
    setBusy(false)
    setStatus('')
    setConv({ key, messages: [] })
  }, [key])

  return { messages, busy, status, send, stop, clear }
}

// ------------------------------------------------------------------------------------------- answer rendering

/** The repository paths the page knows for an issue, to link a file the model names without its folders. */
export function issuePaths(issue: Issue): string[] {
  const out = new Set<string>()
  for (const f of issue.files) out.add(f.path)
  for (const f of issue.tour ?? []) out.add(f.path)
  for (const d of issue.directions) for (const t of d.targets) [t.file, ...t.from_files].forEach((p) => out.add(p))
  for (const e of issue.review?.evidence ?? []) out.add(e.file)
  return [...out]
}

/** A file name or path from an answer -> the full repository path, or null if it cannot be told which file it is. */
type Resolve = (p: string) => string | null

function resolver(paths: string[]): Resolve {
  const known = new Set(paths)
  return (p) => {
    if (known.has(p)) return p
    const hits = paths.filter((x) => x.endsWith('/' + p))
    if (hits.length === 1) return hits[0]
    return p.includes('/') && !hits.length ? p : null
  }
}

// a file name or repository path, optionally with :line or :start-end
const PATH = /((?:[\w@.-]+\/)*[\w@-][\w@.-]*\.[A-Za-z][A-Za-z0-9]*)(?::(\d+)(?:-\d+)?)?/g

function withPaths(text: string, link: FileLink, k: string): ReactNode[] {
  const out: ReactNode[] = []
  let last = 0
  for (const m of text.matchAll(PATH)) {
    const node = link(m[1], m[2] ? Number(m[2]) : undefined, m[0])
    if (node === null) continue
    if (m.index > last) out.push(text.slice(last, m.index))
    out.push(<Fragment key={`${k}-${m.index}`}>{node}</Fragment>)
    last = m.index + m[0].length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

function inline(text: string, link: FileLink, k: string): ReactNode[] {
  // `code` spans; a path inside one becomes a link too; **bold** is shown as plain text
  return text
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .split(/(`[^`]+`)/)
    .flatMap<ReactNode>((part, n) => {
      if (part.length > 2 && part.startsWith('`') && part.endsWith('`')) {
        const code = part.slice(1, -1)
        const whole = new RegExp(`^${PATH.source}$`).exec(code)
        const node = whole ? link(whole[1], whole[2] ? Number(whole[2]) : undefined, code) : null
        return [<code key={`${k}-${n}`}>{node ?? code}</code>]
      }
      return withPaths(part, link, `${k}-${n}`)
    })
}

/** Short paragraphs, "- " / "1. " lists, `code` and path:line links: the light formatting the model is asked for. */
function Answer({ text, link: fileLink, resolve }: { text: string; link: FileLink; resolve: Resolve }) {
  // null: not a file of the repository, left as text
  const link: FileLink = (p, line, label) => {
    const full = resolve(p)
    return full === null ? null : fileLink(full, line, label)
  }
  // blocks: paragraphs (lines joined) and lists (consecutive "- " or "1. " lines), split at blank lines and list starts
  const item = /^\s*(?:[-*•]|\d+[.)])\s+/
  const blocks: { list: boolean; lines: string[] }[] = []
  for (const chunk of text.split(/\n\s*\n/)) {
    let cur: { list: boolean; lines: string[] } | null = null
    for (const l of chunk.split('\n')) {
      if (!l.trim()) continue
      const isItem = item.test(l)
      if (!cur || cur.list !== isItem) blocks.push((cur = { list: isItem, lines: [] }))
      cur.lines.push(l)
    }
  }
  return (
    <>
      {blocks.map((b, k) => {
        if (b.list) {
          const Tag = /^\s*\d/.test(b.lines[0]) ? 'ol' : 'ul'
          return (
            <Tag key={k}>
              {b.lines.map((l, n) => (
                <li key={n}>{inline(l.replace(item, ''), link, `${k}-${n}`)}</li>
              ))}
            </Tag>
          )
        }
        return <p key={k}>{inline(b.lines.join(' ').replace(/^#+\s*/, ''), link, String(k))}</p>
      })}
    </>
  )
}

/** The conversation, the starter questions and the input box. `context` is sent with every question. */
export function ChatPanel(props: {
  chat: ChatState
  fileLink: FileLink
  /** the issue's known paths (issuePaths), to link file names given without their folders */
  paths: string[]
  context?: ChatContext
  onClose?: () => void
  hint?: string
}) {
  const { chat, fileLink, context, onClose } = props
  const resolve = useMemo(() => resolver(props.paths), [props.paths])
  const [draft, setDraft] = useState('')
  const list = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const last = chat.messages[chat.messages.length - 1]

  useEffect(() => {
    input.current?.focus({ preventScroll: true })
  }, [])
  // keep the newest text in view while it streams in
  useEffect(() => {
    const box = list.current
    if (box) box.scrollTop = box.scrollHeight
  }, [chat.messages.length, last?.content, last?.error, chat.status])

  const ask = (text: string) => {
    if (chat.busy || !text.trim()) return
    chat.send(text, context)
    setDraft('')
  }

  return (
    <section className="chat" aria-label="Ask about this issue">
      <header className="chat-head">
        <h2>Ask about this issue</h2>
        {chat.messages.length > 0 && (
          <button className="chat-clear" onClick={chat.clear} title="Start a new conversation">
            Clear
          </button>
        )}
        {onClose && (
          <button className="tour-x" aria-label="Close the chat" onClick={onClose}>
            ×
          </button>
        )}
      </header>
      <div className="chat-list" ref={list} aria-live="polite">
        {chat.messages.length === 0 ? (
          <div className="chat-empty">
            <p className="muted">{props.hint ?? 'The assistant knows this issue and can read the code at the analysed commit.'}</p>
            {STARTERS.map((s) => (
              <button key={s} className="chat-starter" onClick={() => ask(s)}>
                {s}
              </button>
            ))}
          </div>
        ) : (
          chat.messages.map((m, k) =>
            m.role === 'user' ? (
              <div key={k} className="cmsg user">
                {m.content}
              </div>
            ) : (
              <div key={k} className="cmsg bot">
                {m.tools && m.tools.length > 0 && (
                  <p className="chat-read" title={m.tools.join('\n')}>
                    Read the code: {m.tools.length} {m.tools.length === 1 ? 'step' : 'steps'}
                  </p>
                )}
                {m.content && <Answer text={m.content} link={fileLink} resolve={resolve} />}
                {m.error && <p className="chat-error">{m.error}</p>}
                {k === chat.messages.length - 1 && chat.status && <p className="chat-status">{chat.status}</p>}
              </div>
            ),
          )
        )}
      </div>
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault()
          ask(draft)
        }}
      >
        {context?.file && <p className="chat-ctx">Looking at {context.file.split('/').pop()}</p>}
        <textarea
          ref={input}
          value={draft}
          rows={2}
          placeholder="Ask a question… (Enter sends, Shift+Enter: new line)"
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              ask(draft)
            }
          }}
        />
        {chat.busy ? (
          <button type="button" className="chat-send stop" onClick={chat.stop}>
            Stop
          </button>
        ) : (
          <button type="submit" className="chat-send" disabled={!draft.trim()}>
            Send
          </button>
        )}
      </form>
    </section>
  )
}
