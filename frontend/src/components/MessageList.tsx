import { useEffect, useRef } from 'react'
import ReactMarkdown from 'react-markdown'
import type { Message } from '@/lib/api'

export type UiMessage = Pick<Message, 'role' | 'content'> & { id: string; sources?: string[]; redacted?: boolean }

export default function MessageList({ messages, searching, searchFilters }: {
  messages: UiMessage[]
  searching: boolean
  searchFilters?: Record<string, unknown>
}) {
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, searching])

  return (
    <div className="flex-1 overflow-y-auto p-4">
      <div className="mx-auto flex max-w-3xl flex-col gap-4">
        {messages.length === 0 && <p className="mt-20 text-center text-neutral-500">Ask something to get started.</p>}
        {messages.map((m) => (
          <div key={m.id} className={m.role === 'user' ? 'self-end rounded-2xl bg-neutral-900 px-4 py-2 text-white' : 'self-start'}>
            {m.role === 'assistant' ? (
              <div className="prose prose-sm max-w-none whitespace-pre-wrap"><ReactMarkdown>{m.content}</ReactMarkdown></div>
            ) : (
              <p className="whitespace-pre-wrap">{m.content}</p>
            )}
            {m.redacted && m.role === 'assistant' && (
              <span className="mt-1 inline-block rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-800">🔒 Redacted</span>
            )}
            {m.sources && m.sources.length > 0 && (
              <p className="mt-1 text-xs text-neutral-500">Sources: {m.sources.join(', ')}</p>
            )}
          </div>
        ))}
        {searching && (
          <span className="self-start rounded bg-blue-100 px-2 py-0.5 text-xs text-blue-800">
            🔎 Searching{searchFilters && Object.keys(searchFilters).length > 0
              ? ` ${Object.entries(searchFilters).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(',') : v}`).join(' · ')}`
              : ' documents'}…
          </span>
        )}
        <div ref={end} />
      </div>
    </div>
  )
}
