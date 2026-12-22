import { API_URL, authHeaders } from './api'

/** Module 7: what to offer after an answer whose document searches found nothing. */
export type NextStep = { step: 'pick_document' | 'offer_web'; filename?: string }

/** A tool step of the main agent. `id` is the tool call id; `reason` is the model's one-sentence why (plan 15). */
export type ToolCallData = {
  name: string
  status: 'searching' | 'completed'
  id?: string
  reason?: string
  count?: number
  filters?: Record<string, unknown>
  sub_query?: string
  shortcut?: boolean
  // analyze_document (plan 15)
  filename?: string
  task?: string
  parts_read?: number[]
  rounds?: number
  mode?: 'inline' | 'parts'
}

/** An event from the full-document sub-agent, nested under the analyze_document step `parent_id`. */
export type SubagentData = {
  parent_id: string
  kind: 'start' | 'tool_call' | 'thinking' | 'done'
  // start
  filename?: string
  chars?: number
  mode?: 'inline' | 'parts'
  parts?: number
  // tool_call
  id?: string
  name?: string
  args?: { part?: number; parts?: number; query?: string }
  reason?: string
  status?: 'running' | 'done'
  summary?: string
  // thinking
  text?: string
  // done
  report?: string
  parts_read?: number[]
  rounds?: number
}

export type ChatEvent =
  | { event: 'thread'; data: { thread_id: string } }
  | { event: 'delta'; data: { text: string } }
  | { event: 'tool_call'; data: ToolCallData }
  | { event: 'subagent'; data: SubagentData }
  | { event: 'done'; data: { sources?: string[]; next?: NextStep } }
  | { event: 'error'; data: { message: string } }

export type ChatOptions = {
  /** Search only this document (the user picked it after "not in your documents"). */
  onlyFilename?: string
  /** The user agreed to a web search. */
  allowWeb?: boolean
}

/** POST to /api/chat and yield parsed SSE events as they arrive. */
export async function* streamChat(
  message: string,
  threadId: string | null,
  redact = false,
  opts: ChatOptions = {},
  signal?: AbortSignal,
): AsyncGenerator<ChatEvent> {
  const res = await fetch(`${API_URL}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(await authHeaders()) },
    body: JSON.stringify({
      message, thread_id: threadId, redact,
      only_filename: opts.onlyFilename ?? null, allow_web: opts.allowWeb ?? false,
    }),
    signal,
  })
  if (!res.ok || !res.body) throw new Error(`${res.status} ${await res.text()}`)

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx: number
    while ((idx = buffer.indexOf('\n\n')) !== -1) {
      const block = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      let event = 'message'
      let data = ''
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim()
        else if (line.startsWith('data:')) data += line.slice(5).trim()
      }
      if (data) yield { event, data: JSON.parse(data) } as ChatEvent
    }
  }
}
