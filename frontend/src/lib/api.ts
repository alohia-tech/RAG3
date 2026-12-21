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
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`)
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
