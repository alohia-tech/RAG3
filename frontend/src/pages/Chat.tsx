import { useCallback, useEffect, useRef, useState } from 'react'
import { api, listDocuments, type Message, type Thread } from '@/lib/api'
import { supabase } from '@/lib/supabase'
import { streamChat, type ChatOptions } from '@/lib/sse'
import { applySubagent, applyToolCall } from '@/lib/steps'
import ThreadList from '@/components/ThreadList'
import MessageList, { type UiMessage } from '@/components/MessageList'
import ChatInput from '@/components/ChatInput'
import TopNav from '@/components/TopNav'

export default function Chat() {
  const [threads, setThreads] = useState<Thread[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const [messages, setMessages] = useState<UiMessage[]>([])
  const [streaming, setStreaming] = useState(false)
  const [searching, setSearching] = useState(false)
  const [searchTool, setSearchTool] = useState<string>('search_documents')
  const [searchFilters, setSearchFilters] = useState<Record<string, unknown>>({})
  const [error, setError] = useState<string | null>(null)
  const [filenames, setFilenames] = useState<string[]>([])
  const justCreated = useRef<string | null>(null)

  const loadThreads = useCallback(async () => setThreads(await api<Thread[]>('/api/threads')), [])

  useEffect(() => {
    loadThreads().catch((e) => setError(String(e)))
    // Module 7: the "check a specific document" picker lists the user's ready documents
    listDocuments()
      .then((docs) => setFilenames(docs.filter((d) => d.status === 'completed').map((d) => d.filename).sort()))
      .catch(() => setFilenames([]))
    const saved = localStorage.getItem('activeThreadId')
    if (saved) setActiveId(saved)
  }, [loadThreads])

  useEffect(() => {
    if (activeId) localStorage.setItem('activeThreadId', activeId)
    else localStorage.removeItem('activeThreadId')
  }, [activeId])

  useEffect(() => {
    if (!activeId) {
      setMessages([])
      return
    }
    if (justCreated.current === activeId) return // already showing the live stream
    api<Message[]>(`/api/threads/${activeId}/messages`)
      .then((rows) =>
        setMessages(rows.map((m) => ({ id: m.id, role: m.role, content: m.content }))),
      )
      .catch((e) => {
        // The remembered thread was deleted (e.g. in another tab): start fresh instead of erroring
        if ((e as { status?: number })?.status === 404) setActiveId(null)
        else setError(String(e))
      })
  }, [activeId])

  async function send(text: string, redact = false, opts: ChatOptions = {}) {
    setError(null)
    setStreaming(true)
    const assistantId = crypto.randomUUID()
    // Follow-up steps resend the original question; the bubble says where it is being searched
    const label = opts.onlyFilename ? `🔎 In ${opts.onlyFilename}: ${text}` : opts.allowWeb ? `🌐 Web: ${text}` : text
    setMessages((m) => [
      ...m.map((x) => (x.next ? { ...x, next: undefined } : x)), // older offers are answered now
      { id: crypto.randomUUID(), role: 'user', content: label },
      { id: assistantId, role: 'assistant', content: '', redacted: redact, question: text, steps: [], streaming: true },
    ])
    const patch = (fn: (m: UiMessage) => UiMessage) =>
      setMessages((all) => all.map((m) => (m.id === assistantId ? fn(m) : m)))
    try {
      for await (const ev of streamChat(text, activeId, redact, opts)) {
        if (ev.event === 'thread') {
          justCreated.current = ev.data.thread_id
          setActiveId(ev.data.thread_id)
        } else if (ev.event === 'delta') {
          patch((m) => ({ ...m, content: m.content + ev.data.text }))
        } else if (ev.event === 'tool_call') {
          const d = ev.data
          patch((m) => ({ ...m, steps: applyToolCall(m.steps ?? [], d) }))
          setSearching(ev.data.status === 'searching')
          if (ev.data.status === 'searching') {
            setSearchTool(ev.data.name || 'search_documents')
            setSearchFilters(ev.data.filters ?? {})
          }
        } else if (ev.event === 'subagent') {
          // Plan 15: the document sub-agent's steps, nested under their analyze_document step
          const d = ev.data
          patch((m) => ({ ...m, steps: applySubagent(m.steps ?? [], d) }))
        } else if (ev.event === 'done') {
          const sources = ev.data.sources ?? []
          const next = ev.data.next
          if (sources.length || next) patch((m) => ({ ...m, sources, next }))
        } else if (ev.event === 'error') {
          setError(ev.data.message)
        }
      }
    } catch (e) {
      setError(String(e))
    } finally {
      patch((m) => ({ ...m, streaming: false }))
      setStreaming(false)
      setSearching(false)
      setSearchFilters({})
      justCreated.current = null
      loadThreads().catch(() => {})
    }
  }

  return (
    <div className="flex h-screen flex-col">
      <TopNav />
      <div className="flex min-h-0 flex-1">
      <ThreadList
        threads={threads}
        activeId={activeId}
        onSelect={setActiveId}
        onNew={() => setActiveId(null)}
        onRename={async (id, title) => {
          await api(`/api/threads/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) })
          loadThreads()
        }}
        onDelete={async (id) => {
          await api(`/api/threads/${id}`, { method: 'DELETE' })
          if (id === activeId) setActiveId(null)
          loadThreads()
        }}
        onLogout={() => supabase.auth.signOut()}
      />
      <main className="flex min-w-0 flex-1 flex-col">
        <MessageList
          messages={messages}
          searching={searching}
          searchTool={searchTool}
          searchFilters={searchFilters}
          filenames={filenames}
          busy={streaming}
          onFollowUp={(question, opts) => send(question, localStorage.getItem('redactChat') === 'true', opts)}
          onSetNext={(id, next) => setMessages((all) => all.map((m) => (m.id === id ? { ...m, next } : m)))}
        />
        {error && <p role="alert" className="mx-auto w-full max-w-3xl px-4 text-sm text-red-600">{error}</p>}
        <ChatInput disabled={streaming} onSend={send} />
      </main>
      </div>
    </div>
  )
}
