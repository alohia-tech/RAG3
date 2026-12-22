import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type Message, type Thread } from '@/lib/api'
import { supabase } from '@/lib/supabase'
import { streamChat } from '@/lib/sse'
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
  const [searchFilters, setSearchFilters] = useState<Record<string, unknown>>({})
  const [error, setError] = useState<string | null>(null)
  const justCreated = useRef<string | null>(null)

  const loadThreads = useCallback(async () => setThreads(await api<Thread[]>('/api/threads')), [])

  useEffect(() => {
    loadThreads().catch((e) => setError(String(e)))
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
      .catch((e) => setError(String(e)))
  }, [activeId])

  async function send(text: string, redact = false) {
    setError(null)
    setStreaming(true)
    const assistantId = crypto.randomUUID()
    setMessages((m) => [
      ...m,
      { id: crypto.randomUUID(), role: 'user', content: text },
      { id: assistantId, role: 'assistant', content: '', redacted: redact },
    ])
    const patch = (fn: (m: UiMessage) => UiMessage) =>
      setMessages((all) => all.map((m) => (m.id === assistantId ? fn(m) : m)))
    try {
      for await (const ev of streamChat(text, activeId, redact)) {
        if (ev.event === 'thread') {
          justCreated.current = ev.data.thread_id
          setActiveId(ev.data.thread_id)
        } else if (ev.event === 'delta') {
          patch((m) => ({ ...m, content: m.content + ev.data.text }))
        } else if (ev.event === 'tool_call') {
          setSearching(ev.data.status === 'searching')
          if (ev.data.status === 'searching') setSearchFilters(ev.data.filters ?? {})
        } else if (ev.event === 'done') {
          const sources = ev.data.sources ?? []
          if (sources.length) patch((m) => ({ ...m, sources }))
        } else if (ev.event === 'error') {
          setError(ev.data.message)
        }
      }
    } catch (e) {
      setError(String(e))
    } finally {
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
        <MessageList messages={messages} searching={searching} searchFilters={searchFilters} />
        {error && <p role="alert" className="mx-auto w-full max-w-3xl px-4 text-sm text-red-600">{error}</p>}
        <ChatInput disabled={streaming} onSend={send} />
      </main>
      </div>
    </div>
  )
}
