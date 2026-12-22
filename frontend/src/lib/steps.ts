import type { SubagentData, ToolCallData } from './sse'

/** One action of the document sub-agent (plan 15): read a part or search inside the document. */
export type SubStep = {
  id: string
  name: string
  reason: string
  status: 'running' | 'done'
  part?: number
  parts?: number
  query?: string
  summary?: string
}

/** One tool call of the main agent, with the sub-agent's nested steps for analyze_document. */
export type Step = {
  id: string
  name: string
  reason: string
  status: 'running' | 'done'
  /** search_documents: the parallel sub-queries (Module 8) */
  subQueries: string[]
  count?: number
  filters?: Record<string, unknown>
  // analyze_document
  filename?: string
  task?: string
  mode?: 'inline' | 'parts'
  chars?: number
  parts?: number
  partsRead?: number[]
  rounds?: number
  report?: string
  children: SubStep[]
  thinking: string[]
}

function newStep(d: ToolCallData, id: string): Step {
  return { id, name: d.name, reason: d.reason ?? '', status: 'running', subQueries: [], children: [], thinking: [] }
}

/** Add or update the main-agent step for a `tool_call` event. */
export function applyToolCall(steps: Step[], d: ToolCallData): Step[] {
  // Older events (the SQL shortcut) have no id: one step per tool name
  const id = d.id || `${d.name}${d.shortcut ? '-shortcut' : ''}`
  const i = steps.findIndex((s) => s.id === id)
  const base = i >= 0 ? steps[i] : newStep(d, id)
  const next: Step = {
    ...base,
    reason: d.reason || base.reason,
    status: d.status === 'completed' ? 'done' : base.status,
    subQueries: d.sub_query && !base.subQueries.includes(d.sub_query) ? [...base.subQueries, d.sub_query] : base.subQueries,
    count: d.count ?? base.count,
    filters: d.filters && Object.keys(d.filters).length ? d.filters : base.filters,
    filename: d.filename ?? base.filename,
    task: d.task ?? base.task,
    mode: d.mode ?? base.mode,
    partsRead: d.parts_read ?? base.partsRead,
    rounds: d.rounds ?? base.rounds,
  }
  return i >= 0 ? steps.map((s, j) => (j === i ? next : s)) : [...steps, next]
}

/** Nest a `subagent` event under its analyze_document step. */
export function applySubagent(steps: Step[], d: SubagentData): Step[] {
  return steps.map((s) => {
    if (s.id !== d.parent_id) return s
    if (d.kind === 'start') return { ...s, mode: d.mode, chars: d.chars, parts: d.parts, filename: d.filename ?? s.filename }
    if (d.kind === 'thinking') return d.text ? { ...s, thinking: [...s.thinking, d.text] } : s
    if (d.kind === 'done') return { ...s, report: d.report, partsRead: d.parts_read, rounds: d.rounds }
    // tool_call: running then done, same id
    const id = d.id ?? `${d.name}-${s.children.length}`
    const child: SubStep = {
      id,
      name: d.name ?? '',
      reason: d.reason ?? '',
      status: d.status === 'done' ? 'done' : 'running',
      part: d.args?.part,
      parts: d.args?.parts,
      query: d.args?.query,
      summary: d.summary,
    }
    const k = s.children.findIndex((c) => c.id === id)
    const children = k >= 0
      ? s.children.map((c, j) => (j === k ? { ...c, ...child, reason: child.reason || c.reason } : c))
      : [...s.children, child]
    return { ...s, children }
  })
}

/** Text for a main-agent step row. */
export function stepLabel(s: Step): string {
  const done = s.status === 'done'
  switch (s.name) {
    case 'search_documents':
      return done ? `🔎 Searched your documents${s.count != null ? ` · ${s.count} passage${s.count === 1 ? '' : 's'}` : ''}`
        : '🔎 Searching your documents'
    case 'query_data':
      return done ? '🗂️ Checked your document library' : '🗂️ Checking your document library'
    case 'web_search':
      return done ? `🌐 Searched the web${s.count != null ? ` · ${s.count} result${s.count === 1 ? '' : 's'}` : ''}`
        : '🌐 Searching the web'
    case 'analyze_document':
      return `📄 ${done ? 'Read' : 'Reading'} ${s.filename || 'a document'} with a sub-agent`
    default:
      return `🔧 ${s.name}`
  }
}

/** Text for a sub-agent step row. */
export function subStepLabel(c: SubStep): string {
  if (c.name === 'read_part') return `📖 ${c.status === 'done' ? 'Read' : 'Reading'} Part ${c.part ?? '?'}${c.parts ? `/${c.parts}` : ''}`
  if (c.name === 'search_in_document') return `🔎 ${c.status === 'done' ? 'Searched' : 'Searching'} inside the document: "${c.query ?? ''}"`
  return `🔧 ${c.name}`
}
