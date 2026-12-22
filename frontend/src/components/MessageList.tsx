import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import type { Message } from '@/lib/api'
import type { ChatOptions, NextStep } from '@/lib/sse'
import { stepLabel, subStepLabel, type Step } from '@/lib/steps'

export type UiMessage = Pick<Message, 'role' | 'content'> & {
  id: string
  sources?: string[]
  redacted?: boolean
  /** Module 7: offer shown under an answer whose document searches found nothing */
  next?: NextStep
  /** the question this answer is for (resent by the follow-up buttons) */
  question?: string
  /** Plan 15: the agent's tool steps (with reasons) and the sub-agent's nested steps; this session only */
  steps?: Step[]
  streaming?: boolean
}

function Spin({ done }: { done: boolean }) {
  return done
    ? <span aria-label="done" className="text-green-600">✓</span>
    : <span aria-label="running" className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-neutral-300 border-t-neutral-600" />
}

/** Collapsible "Steps" panel: open while the answer streams, collapsed once it is done. */
function StepsPanel({ steps, streaming }: { steps: Step[]; streaming: boolean }) {
  const [open, setOpen] = useState(streaming)
  useEffect(() => { setOpen(streaming) }, [streaming])
  return (
    <details open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}
             className="mb-2 rounded border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs text-neutral-700">
      <summary className="cursor-pointer select-none font-medium">Steps ({steps.length})</summary>
      <ol className="mt-2 flex flex-col gap-2">
        {steps.map((s) => (
          <li key={s.id}>
            <div className="flex items-start gap-2">
              <Spin done={s.status === 'done'} />
              <div className="min-w-0">
                <span>{stepLabel(s)}</span>
                {s.reason && <span className="text-neutral-500"> — {s.reason}</span>}
                {s.subQueries.length > 1 && (
                  <div className="text-neutral-500">{s.subQueries.length} parallel searches: {s.subQueries.map((q) => `“${q}”`).join(', ')}</div>
                )}
                {s.name === 'analyze_document' && s.task && <div className="text-neutral-500">Task: {s.task}</div>}
              </div>
            </div>
            {s.name === 'analyze_document' && (s.mode || s.children.length > 0) && (
              <div className="ml-5 mt-1 flex flex-col gap-1 border-l-2 border-neutral-200 pl-3">
                {s.mode === 'inline' && <div className="text-neutral-500">Short document: read whole in one pass{s.chars ? ` (${s.chars.toLocaleString()} chars)` : ''}</div>}
                {s.mode === 'parts' && <div className="text-neutral-500">Long document: {s.parts} parts{s.chars ? `, ${s.chars.toLocaleString()} chars` : ''}; the sub-agent picks what to read</div>}
                {s.children.map((c) => (
                  <div key={c.id} className="flex items-start gap-2">
                    <Spin done={c.status === 'done'} />
                    <div className="min-w-0">
                      <span>{subStepLabel(c)}</span>
                      {c.reason && <span className="text-neutral-500"> — {c.reason}</span>}
                      {c.summary && <span className="text-neutral-400"> · {c.summary}</span>}
                    </div>
                  </div>
                ))}
                {s.thinking.length > 0 && (
                  <details>
                    <summary className="cursor-pointer text-neutral-500">Sub-agent notes</summary>
                    <div className="mt-1 whitespace-pre-wrap text-neutral-600">{s.thinking.join('\n\n')}</div>
                  </details>
                )}
                {s.report !== undefined && (
                  <div className="text-neutral-500">
                    Report ready{s.partsRead && s.partsRead.length ? ` · ${s.partsRead.length} part${s.partsRead.length === 1 ? '' : 's'} read` : ''}{s.rounds ? ` · ${s.rounds} round${s.rounds === 1 ? '' : 's'}` : ''}
                  </div>
                )}
              </div>
            )}
          </li>
        ))}
      </ol>
    </details>
  )
}

const TOOL_LABEL: Record<string, string> = {
  search_documents: '🔎 Searching your documents',
  query_data: '🗂️ Checking your document library',
  web_search: '🌐 Searching the web',
}

function Source({ s }: { s: string }) {
  if (/^https?:\/\//.test(s)) {
    let host = s
    try { host = new URL(s).hostname.replace(/^www\./, '') } catch { /* keep the raw url */ }
    return <a href={s} target="_blank" rel="noopener noreferrer" className="underline hover:text-neutral-800">{host}</a>
  }
  return <span>{s}</span>
}

function FollowUp({ m, filenames, busy, onFollowUp, onSetNext }: {
  m: UiMessage
  filenames: string[]
  busy: boolean
  onFollowUp: (question: string, opts: ChatOptions) => void
  onSetNext: (id: string, next: NextStep | undefined) => void
}) {
  const [file, setFile] = useState('')
  if (!m.next || !m.question) return null
  const question = m.question
  const btn = 'rounded border px-2 py-1 text-xs hover:bg-neutral-100 disabled:opacity-50'

  if (m.next.step === 'pick_document') {
    return (
      <div className="mt-2 flex flex-wrap items-center gap-2 rounded border border-amber-200 bg-amber-50 p-2 text-xs">
        <span>Check a specific document?</span>
        <select aria-label="Document to search" value={file} onChange={(e) => setFile(e.target.value)}
                className="max-w-[16rem] rounded border px-1 py-1" disabled={busy}>
          <option value="">Choose a document…</option>
          {filenames.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
        <button type="button" className={btn} disabled={!file || busy}
                onClick={() => onFollowUp(question, { onlyFilename: file })}>Search this document</button>
        <button type="button" className="text-neutral-500 underline" disabled={busy}
                onClick={() => onSetNext(m.id, { step: 'offer_web' })}>Skip to web search</button>
      </div>
    )
  }
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 rounded border border-amber-200 bg-amber-50 p-2 text-xs">
      <span>{m.next.filename ? `Not found in ${m.next.filename} either. ` : ''}Search the web?</span>
      <button type="button" className={btn} disabled={busy}
              onClick={() => onFollowUp(question, { allowWeb: true })}>🌐 Search the web</button>
      <button type="button" className={btn} disabled={busy}
              onClick={() => onSetNext(m.id, undefined)}>No thanks</button>
    </div>
  )
}

export default function MessageList({
  messages, searching, searchTool = 'search_documents', searchFilters, filenames = [], busy = false,
  onFollowUp = () => {}, onSetNext = () => {},
}: {
  messages: UiMessage[]
  searching: boolean
  searchTool?: string
  searchFilters?: Record<string, unknown>
  filenames?: string[]
  busy?: boolean
  onFollowUp?: (question: string, opts: ChatOptions) => void
  onSetNext?: (id: string, next: NextStep | undefined) => void
}) {
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, searching])

  const filterText = searchFilters && Object.keys(searchFilters).length > 0
    ? ` (${Object.entries(searchFilters).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(',') : v}`).join(' · ')})`
    : ''

  return (
    <div className="flex-1 overflow-y-auto p-4">
      <div className="mx-auto flex max-w-3xl flex-col gap-4">
        {messages.length === 0 && <p className="mt-20 text-center text-neutral-500">Ask something to get started.</p>}
        {messages.map((m) => (
          <div key={m.id} className={m.role === 'user' ? 'self-end rounded-2xl bg-neutral-900 px-4 py-2 text-white' : 'self-start'}>
            {m.role === 'assistant' && m.steps && m.steps.length > 0 && (
              <StepsPanel steps={m.steps} streaming={!!m.streaming} />
            )}
            {m.role === 'assistant' ? (
              <div className="prose prose-sm max-w-none whitespace-pre-wrap"><ReactMarkdown>{m.content.replace(/\n{3,}/g, '\n\n')}</ReactMarkdown></div>
            ) : (
              <p className="whitespace-pre-wrap">{m.content}</p>
            )}
            {m.redacted && m.role === 'assistant' && (
              <span className="mt-1 inline-block rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-800">🔒 Redacted</span>
            )}
            {m.sources && m.sources.length > 0 && (
              <p className="mt-1 text-xs text-neutral-500">
                Sources: {m.sources.map((s, i) => <span key={s}>{i > 0 && ', '}<Source s={s} /></span>)}
              </p>
            )}
            {m.role === 'assistant' && (
              <FollowUp m={m} filenames={filenames} busy={busy} onFollowUp={onFollowUp} onSetNext={onSetNext} />
            )}
          </div>
        ))}
        {/* the per-tool pill only until the first step shows up in the Steps panel */}
        {searching && !(messages[messages.length - 1]?.steps?.length) && (
          <span className="self-start rounded bg-blue-100 px-2 py-0.5 text-xs text-blue-800">
            {TOOL_LABEL[searchTool] ?? '🔎 Searching'}{searchTool === 'search_documents' ? filterText : ''}…
          </span>
        )}
        <div ref={end} />
      </div>
    </div>
  )
}
