import { getAccessToken } from './auth'

// Single backend port. Keep in sync with BACKEND_PORT in start_backend.ps1.
export const API_URL = 'http://localhost:8002'

export type Thread = { id: string; title: string; created_at: string; updated_at: string }
export type Message = {
  id: string
  role: 'user' | 'assistant'
  content: string
}

export type Doc = {
  id: string
  filename: string
  status: 'pending' | 'processing' | 'completed' | 'failed'
  error: string | null
  chunk_count: number
  size_bytes: number | null
  created_at: string
  document_type: string | null
  topics: string[]
  doc_date: string | null
  language: string | null
  metadata: { title?: string; summary?: string; entities?: string[] }
  metadata_status: 'pending' | 'extracted' | 'failed' | 'skipped'
}

export type UploadResult = {
  document: Doc
  action: 'create' | 'update' | 'retry' | 'unchanged' | 'duplicate'
  message: string
}

export async function uploadDocument(file: File): Promise<UploadResult> {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`${API_URL}/api/documents`, { method: 'POST', headers: await authHeaders(), body: form })
  if (!res.ok) {
    let detail = await res.text()
    try { detail = JSON.parse(detail).detail ?? detail } catch { /* keep raw text */ }
    throw new Error(String(detail))
  }
  return res.json()
}

export async function authHeaders(): Promise<Record<string, string>> {
  const token = await getAccessToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(await authHeaders()), ...init.headers },
  })
  if (!res.ok) {
    let detail = await res.text()
    try { detail = JSON.parse(detail).detail ?? detail } catch { /* keep raw text */ }
    throw Object.assign(new Error(typeof detail === 'string' ? detail : `${res.status} ${JSON.stringify(detail)}`),
      { status: res.status })
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

export async function listDocuments(): Promise<Doc[]> {
  return api('/api/documents')
}

export type Vocabulary = { document_types: string[]; topics: string[] }

export async function getVocabulary(): Promise<Vocabulary> {
  return api('/api/documents/vocabulary')
}

export async function reextractMetadata(id: string): Promise<Doc> {
  return api(`/api/documents/${id}/metadata`, { method: 'POST' })
}

export async function deleteDocument(id: string): Promise<void> {
  return api(`/api/documents/${id}`, { method: 'DELETE' })
}

// ---------- Evals (plan 13) ----------

export type EvalCategory =
  | 'answerable' | 'not_in_docs' | 'false_premise' | 'fake_entity' | 'numeric_trap' | 'routing_trap'

export type EvalCase = {
  id: string
  category: EvalCategory
  question: string
  expect: {
    must_contain: string[][]
    must_not_contain: string[]
    should_abstain: boolean
    source: string | null
    reference: string
  }
}

export type EvalCaseResult = {
  case_id: string
  category: string
  question: string
  answer: string
  sources: string[]
  tools_used: string[]
  routed_to_sql_shortcut: boolean
  latency_s: number
  error: string | null
  rules: { passed: boolean; notes: string[]; abstained: boolean; source_ok: boolean | null } | null
  judge: { correct: boolean; faithful: boolean; unsupported_claims: string[]; abstained: boolean; reason: string } | null
  judge_error: string | null
}

export type EvalSummary = {
  run_id: string
  cases: number
  errors: number
  accuracy: number | null
  hallucination_rate: number | null
  abstention_recall: number | null
  false_refusals: number
  citation_rate: number | null
  median_latency_s: number | null
  by_category: Record<string, { total: number; correct: number }>
  failing: string[]
  judged: boolean
}

export type EvalResultRow = { case_index: number; passed: boolean; result: EvalCaseResult }
export type EvalRunStatus = 'running' | 'stopped' | 'completed'
export type EvalRunListItem = {
  id: string; name: string; status: EvalRunStatus; total: number; done: number
  summary: EvalSummary | null; options: { judge?: boolean; web?: boolean }; created_at: string
}
export type EvalRun = EvalRunListItem & {
  cases: EvalCase[]; results: EvalResultRow[]; next_index: number | null
}
export type EvalSet = { id: string; name: string; cases: EvalCase[]; updated_at: string }
export type EvalStepResult = {
  index: number; passed: boolean; result: EvalCaseResult; next_index: number | null
  done: boolean; summary: EvalSummary | null
}

async function apiError(res: Response): Promise<Error> {
  let detail = await res.text()
  try { detail = JSON.parse(detail).detail ?? detail } catch { /* keep raw text */ }
  return new Error(String(detail))
}

export const evalsApi = {
  sample: () => api<{ cases: EvalCase[] }>('/api/evals/sample'),
  async importCsv(file: File): Promise<EvalCase[]> {
    const form = new FormData()
    form.append('file', file)
    const res = await fetch(`${API_URL}/api/evals/import`, { method: 'POST', headers: await authHeaders(), body: form })
    if (!res.ok) throw await apiError(res)
    return (await res.json()).cases
  },
  async download(path: string, filename: string): Promise<void> {
    const res = await fetch(`${API_URL}${path}`, { headers: await authHeaders() })
    if (!res.ok) throw await apiError(res)
    const url = URL.createObjectURL(await res.blob())
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  },
  listSets: () => api<EvalSet[]>('/api/evals/sets'),
  createSet: (name: string, cases: EvalCase[]) =>
    api<EvalSet>('/api/evals/sets', { method: 'POST', body: JSON.stringify({ name, cases }) }),
  updateSet: (id: string, name: string, cases: EvalCase[]) =>
    api<EvalSet>(`/api/evals/sets/${id}`, { method: 'PUT', body: JSON.stringify({ name, cases }) }),
  deleteSet: (id: string) => api<void>(`/api/evals/sets/${id}`, { method: 'DELETE' }),
  createRun: (body: { name: string; set_id: string | null; cases: EvalCase[]; judge: boolean; web: boolean }) =>
    api<EvalRun>('/api/evals/runs', { method: 'POST', body: JSON.stringify(body) }),
  listRuns: () => api<EvalRunListItem[]>('/api/evals/runs'),
  getRun: (id: string) => api<EvalRun>(`/api/evals/runs/${id}`),
  async runCase(id: string, index: number): Promise<EvalStepResult> {
    const res = await fetch(`${API_URL}/api/evals/runs/${id}/cases/${index}`, {
      method: 'POST', headers: await authHeaders(),
    })
    if (!res.ok) throw Object.assign(await apiError(res), { status: res.status })
    return res.json()
  },
  stopRun: (id: string) => api<EvalRun>(`/api/evals/runs/${id}/stop`, { method: 'POST' }),
  resumeRun: (id: string) =>
    api<{ id: string; status: EvalRunStatus; next_index: number | null }>(`/api/evals/runs/${id}/resume`, { method: 'POST' }),
  deleteRun: (id: string) => api<void>(`/api/evals/runs/${id}`, { method: 'DELETE' }),
}
