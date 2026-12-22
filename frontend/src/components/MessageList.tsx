import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import type { Message } from '@/lib/api'
import type { ChatOptions, NextStep } from '@/lib/sse'

export type UiMessage = Pick<Message, 'role' | 'content'> & {
  id: string
  sources?: string[]
  redacted?: boolean
  /** Module 7: offer shown under an answer whose document searches found nothing */
  next?: NextStep
  /** the question this answer is for (resent by the follow-up buttons) */
  question?: string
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
        {searching && (
          <span className="self-start rounded bg-blue-100 px-2 py-0.5 text-xs text-blue-800">
            {TOOL_LABEL[searchTool] ?? '🔎 Searching'}{searchTool === 'search_documents' ? filterText : ''}…
          </span>
        )}
        <div ref={end} />
      </div>
    </div>
  )
}
